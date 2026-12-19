"""Explicit async multi-turn Gemini agent loop.

Key guarantees (from simulations & independent review):
- Non-streaming `client.aio.models.generate_content()` per turn (faster, intact candidate.content)
- Preserves thought_signature by appending raw `resp.candidates[0].content`
- Guards empty candidates / content is None / transient 503 & 429 errors
- Executes parallel tool calls concurrently via asyncio.gather
- Per-chat asyncio.Lock + copy-on-write memory commit only on valid final answer
- Tool-less final synthesis call if max_steps is reached with pending function_calls
- Guaranteed secret-sanitized Markdown log written in try...finally
"""
import asyncio
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Awaitable, Callable
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from backend.agent.logger import RunTraceLogger, sanitize_secrets
from backend.agent.memory import ChatMemoryStore
from backend.agent.prompts import SYSTEM_PROMPT
from backend.config import get_settings
from backend.tools.registry import TOOL_FUNCTIONS, dispatch_tool

EventCallback = Callable[[dict[str, Any]], Awaitable[None]]

# Shared default memory store across Telegram & FastAPI
DEFAULT_MEMORY = ChatMemoryStore(ttl_hours=get_settings().chat_memory_ttl_hours)


@dataclass
class AgentRunResult:
    answer: str
    elapsed_s: float
    turns: int
    thought_chunks: int
    actions: list[str] = field(default_factory=list)
    log_path: str = ""
    hit_max_steps: bool = False
    error: str | None = None


def _extract_usage(resp: Any) -> dict[str, int | None]:
    um = getattr(resp, "usage_metadata", None)
    if um is None:
        return {"prompt": None, "candidates": None, "thoughts": None, "total": None}
    return {
        "prompt": getattr(um, "prompt_token_count", None),
        "candidates": getattr(um, "candidates_token_count", None),
        "thoughts": getattr(um, "thoughts_token_count", None),
        "total": getattr(um, "total_token_count", None),
    }


async def _call_gemini_with_retry(
    client: genai.Client,
    *,
    model: str,
    contents: list[types.Content],
    config: types.GenerateContentConfig,
    retries: int = 3,
    fallback_model: str = "gemini-2.5-flash-lite",
) -> tuple[Any, str]:
    active_model = model
    last_exc: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            resp = await client.aio.models.generate_content(
                model=active_model, contents=contents, config=config
            )
            return resp, active_model
        except Exception as exc:
            last_exc = exc
            msg = str(exc)
            if ("429" in msg or "RESOURCE_EXHAUSTED" in msg) and active_model != fallback_model:
                active_model = fallback_model
                await asyncio.sleep(0.3)
                continue
            transient = any(code in msg for code in ("503", "504", "429", "UNAVAILABLE", "DEADLINE_EXCEEDED"))
            if not transient or attempt >= retries:
                raise
            await asyncio.sleep(0.8 * attempt)
    raise last_exc or RuntimeError("Gemini request failed")


class CriticVerdict(BaseModel):
    approved: bool = Field(
        description="True if the draft accurately satisfies user constraints and retrieved tool facts."
    )
    issues: list[str] = Field(
        default_factory=list,
        description="Any constraint mismatches, unverified claims, or formatting flaws found.",
    )
    revised_answer: str | None = Field(
        default=None,
        description="Corrected card-formatted answer ONLY if approved is False.",
    )


async def _run_critic(
    client: genai.Client,
    *,
    fast_model: str,
    user_query: str,
    actions: list[str],
    draft_answer: str,
) -> tuple[str, dict[str, Any]]:
    """Fast verification pass checking language, recency (<=6m), genre/tone, OTT & card format."""
    t0 = time.perf_counter()
    today_str = date.today().isoformat()
    actions_text = "\n".join(f"- {a}" for a in actions[-20:]) or "(No tool calls made)"
    critic_prompt = (
        f"Today's date: {today_str}\n"
        f"User Query: {user_query}\n\n"
        f"Tool Actions Observed:\n{actions_text}\n\n"
        f"Draft Answer:\n{draft_answer}\n\n"
        "Verify:\n"
        "1. Does the draft match the user's requested language, genre/tone (e.g. family entertainer), and recency (if 'recent', within last 6 months)?\n"
        "2. Are all platforms and ratings consistent with the tool actions (no invented platforms, no slash-joined scores like 90/85)?\n"
        "3. Is it formatted as clean spaced cards (not a dense paragraph)?\n"
        "If everything is solid, set approved=True and revised_answer=null. "
        "Only if there is a clear issue, set approved=False, list issues, and provide a concise revised_answer."
    )
    try:
        resp = await client.aio.models.generate_content(
            model=fast_model,
            contents=critic_prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=CriticVerdict,
                temperature=0.1,
            ),
        )
        verdict = CriticVerdict.model_validate_json(resp.text)
        dt = round(time.perf_counter() - t0, 2)
        final_txt = (
            verdict.revised_answer.strip()
            if (not verdict.approved and verdict.revised_answer and verdict.revised_answer.strip())
            else draft_answer
        )
        return final_txt, {"approved": verdict.approved, "issues": verdict.issues, "latency_s": dt}
    except Exception as exc:
        dt = round(time.perf_counter() - t0, 2)
        return draft_answer, {"approved": True, "issues": [f"Critic skipped: {type(exc).__name__}"], "latency_s": dt}


async def _emit(cb: EventCallback | None, event: dict[str, Any]) -> None:
    if cb is None:
        return
    try:
        await cb(event)
    except Exception:
        pass


async def run_agent(
    user_query: str,
    *,
    chat_id: str = "default",
    channel: str = "cli",
    memory: ChatMemoryStore | None = None,
    on_event: EventCallback | None = None,
) -> AgentRunResult:
    settings = get_settings()
    if not settings.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY is missing or still a placeholder in backend/.env")

    store = memory if memory is not None else DEFAULT_MEMORY
    lock = store.get_lock(chat_id)

    async with lock:
        t0 = time.perf_counter()
        logger = RunTraceLogger(
            channel=channel,
            chat_id=chat_id,
            user_query=user_query,
            main_model=settings.gemini_main_model,
            fast_model=settings.gemini_fast_model,
        )

        # Work on a copy; only commit back to memory once a valid final response exists
        history = store.get_history_copy(chat_id)
        history.append(
            types.Content(role="user", parts=[types.Part.from_text(text=user_query)])
        )

        client = genai.Client(
            api_key=settings.gemini_api_key,
            http_options=types.HttpOptions(api_version="v1beta", timeout=30000),
        )
        config = types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            tools=TOOL_FUNCTIONS,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            thinking_config=types.ThinkingConfig(include_thoughts=True, thinking_budget=1024),
            temperature=0.2,
        )

        actions: list[str] = []
        thought_chunks = 0
        final_answer = ""
        error_msg: str | None = None
        hit_max_steps = False
        max_steps = settings.agent_max_steps

        try:
            for step in range(1, max_steps + 1):
                await _emit(on_event, {"type": "turn_start", "step": step})
                s0 = time.perf_counter()
                resp, used_model = await _call_gemini_with_retry(
                    client,
                    model=settings.gemini_main_model,
                    contents=history,
                    config=config,
                )
                logger.main_model = used_model
                turn_dt = time.perf_counter() - s0

                cands = getattr(resp, "candidates", None) or []
                if not cands or getattr(cands[0], "content", None) is None:
                    reason = getattr(cands[0], "finish_reason", "EMPTY_RESPONSE") if cands else "NO_CANDIDATES"
                    logger.record_turn(
                        step=step,
                        latency_s=turn_dt,
                        usage=_extract_usage(resp),
                        has_thought_signature=False,
                        thoughts="",
                        tool_calls=[],
                        finish_reason=str(reason),
                    )
                    if "MALFORMED_FUNCTION_CALL" in str(reason):
                        await _emit(on_event, {"type": "turn_start", "step": step + 1, "synthesis": True})
                        synth_config = types.GenerateContentConfig(
                            system_instruction=SYSTEM_PROMPT,
                            temperature=0.2,
                        )
                        synth_prompt = types.Content(
                            role="user",
                            parts=[
                                types.Part.from_text(
                                    text=(
                                        "Provide your best concise, card-formatted final answer now "
                                        "using ONLY the tool results already retrieved in this conversation."
                                    )
                                )
                            ],
                        )
                        s1 = time.perf_counter()
                        synth_resp, _ = await _call_gemini_with_retry(
                            client,
                            model=used_model,
                            contents=history + [synth_prompt],
                            config=synth_config,
                        )
                        s_cands = getattr(synth_resp, "candidates", None) or []
                        if s_cands and getattr(s_cands[0], "content", None) is not None:
                            history.append(s_cands[0].content)
                            final_answer = (getattr(synth_resp, "text", None) or "").strip()
                        logger.record_turn(
                            step=step + 1,
                            latency_s=time.perf_counter() - s1,
                            usage=_extract_usage(synth_resp),
                            has_thought_signature=False,
                            thoughts="",
                            tool_calls=[],
                            finish_reason="MALFORMED_CALL_RECOVERY_SYNTHESIS",
                        )
                    if not final_answer:
                        error_msg = f"Model returned no content on turn {step} (finish_reason={reason})."
                    break

                cand = cands[0]
                parts = getattr(cand.content, "parts", None) or []
                finish_reason = str(getattr(cand, "finish_reason", "") or "")

                thought_texts = [
                    p.text.strip()
                    for p in parts
                    if getattr(p, "thought", False) and getattr(p, "text", None)
                ]
                fn_calls = [p.function_call for p in parts if getattr(p, "function_call", None)]
                answer_texts = [
                    p.text
                    for p in parts
                    if getattr(p, "text", None) and not getattr(p, "thought", False)
                ]
                has_sig = any(getattr(p, "thought_signature", None) for p in parts)

                combined_thought = "\n".join(thought_texts).strip()
                if combined_thought:
                    thought_chunks += len(thought_texts)
                    await _emit(
                        on_event,
                        {"type": "thought", "step": step, "text": combined_thought},
                    )

                # Always append intact candidate.content to preserve thought_signature
                history.append(cand.content)

                if not fn_calls:
                    final_answer = "\n".join(answer_texts).strip()
                    logger.record_turn(
                        step=step,
                        latency_s=turn_dt,
                        usage=_extract_usage(resp),
                        has_thought_signature=has_sig,
                        thoughts=combined_thought,
                        tool_calls=[],
                        finish_reason=finish_reason,
                    )
                    break

                # Emit start events before executing tool calls in parallel
                call_specs = [
                    (fc.name, dict(fc.args) if fc.args else {})
                    for fc in fn_calls
                ]
                for idx, (t_name, t_args) in enumerate(call_specs):
                    await _emit(
                        on_event,
                        {"type": "tool_start", "step": step, "idx": idx, "name": t_name, "args": t_args},
                    )

                outcomes = await asyncio.gather(
                    *(dispatch_tool(t_name, t_args) for t_name, t_args in call_specs)
                )

                tool_logs: list[dict[str, Any]] = []
                resp_parts: list[types.Part] = []
                for idx, ((t_name, t_args), (t_res, t_dt, t_summary)) in enumerate(zip(call_specs, outcomes)):
                    actions.append(f"Turn {step}: {t_name}({t_args}) -> {t_summary} ({t_dt:.2f}s)")
                    tool_logs.append(
                        {"name": t_name, "args": t_args, "result": t_res, "latency_s": t_dt}
                    )
                    resp_parts.append(
                        types.Part.from_function_response(name=t_name, response=t_res)
                    )
                    await _emit(
                        on_event,
                        {
                            "type": "tool_done",
                            "step": step,
                            "idx": idx,
                            "name": t_name,
                            "args": t_args,
                            "summary": t_summary,
                            "latency_s": t_dt,
                            "is_error": bool(t_res.get("error")),
                        },
                    )

                logger.record_turn(
                    step=step,
                    latency_s=turn_dt,
                    usage=_extract_usage(resp),
                    has_thought_signature=has_sig,
                    thoughts=combined_thought,
                    tool_calls=tool_logs,
                    finish_reason=finish_reason,
                )

                history.append(types.Content(role="user", parts=resp_parts))

                # If this was the last allowed step, perform one final tool-less synthesis
                if step == max_steps:
                    hit_max_steps = True
                    await _emit(on_event, {"type": "turn_start", "step": step + 1, "synthesis": True})
                    synth_config = types.GenerateContentConfig(
                        system_instruction=SYSTEM_PROMPT,
                        temperature=0.2,
                    )
                    synth_prompt = types.Content(
                        role="user",
                        parts=[
                            types.Part.from_text(
                                text=(
                                    "Tool-step budget reached. Provide your best concise, card-formatted "
                                    "final answer now using ONLY the tool results already retrieved above."
                                )
                            )
                        ],
                    )
                    s1 = time.perf_counter()
                    synth_resp, _ = await _call_gemini_with_retry(
                        client,
                        model=used_model,
                        contents=history + [synth_prompt],
                        config=synth_config,
                    )
                    s_cands = getattr(synth_resp, "candidates", None) or []
                    if s_cands and getattr(s_cands[0], "content", None) is not None:
                        history.append(s_cands[0].content)
                        final_answer = (getattr(synth_resp, "text", None) or "").strip()
                    logger.record_turn(
                        step=step + 1,
                        latency_s=time.perf_counter() - s1,
                        usage=_extract_usage(synth_resp),
                        has_thought_signature=False,
                        thoughts="",
                        tool_calls=[],
                        finish_reason="MAX_STEPS_SYNTHESIS",
                    )

            if final_answer:
                if not error_msg and actions:
                    await _emit(on_event, {"type": "critic_start"})
                    final_answer, critic_report = await _run_critic(
                        client,
                        fast_model=settings.gemini_fast_model,
                        user_query=user_query,
                        actions=actions,
                        draft_answer=final_answer,
                    )
                    logger.critic_report = critic_report
                    await _emit(
                        on_event,
                        {
                            "type": "critic_done",
                            "approved": critic_report["approved"],
                            "issues": critic_report["issues"],
                            "latency_s": critic_report["latency_s"],
                        },
                    )
                store.commit(chat_id, history)
            else:
                final_answer = (
                    error_msg
                    or "I hit an issue before completing a recommendation. Please try again or run /reset."
                )

        except Exception as exc:
            error_msg = sanitize_secrets(f"{type(exc).__name__}: {str(exc)[:240]}")
            final_answer = (
                "Sorry, something went wrong while processing your request. "
                f"Error: {error_msg}"
            )
        finally:
            total_dt = time.perf_counter() - t0
            logger.total_elapsed_s = total_dt
            logger.final_answer = final_answer
            logger.error = error_msg
            logger.hit_max_steps = hit_max_steps
            saved_path = logger.save()

        await _emit(
            on_event,
            {
                "type": "final",
                "elapsed_s": total_dt,
                "thought_chunks": thought_chunks,
                "log_path": str(saved_path),
                "error": error_msg,
            },
        )

        return AgentRunResult(
            answer=final_answer,
            elapsed_s=total_dt,
            turns=len(logger.turns),
            thought_chunks=thought_chunks,
            actions=actions,
            log_path=str(saved_path),
            hit_max_steps=hit_max_steps,
            error=error_msg,
        )
