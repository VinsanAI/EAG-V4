"""Simulation 4B: Live Telegram Thinking Tokens & Reasoning Trace Demo.

Tests:
1. Triggering Gemini native thought summaries (ThinkingConfig with include_thoughts=True, thinking_budget=2048)
   alongside custom tool calling (streaming).
2. Sending a placeholder message to Telegram, updating it live via throttled editMessageText (HTML parse mode)
   to display BOTH model thinking tokens and explicit tool steps, and sending a final answer message below it.

Never prints TELEGRAM_BOT_TOKEN or GEMINI_API_KEY.
"""
import asyncio
import html
import os
import time
import requests
from dotenv import load_dotenv
from google import genai
from google.genai import types

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(_ROOT, "backend", ".env")
load_dotenv(ENV_PATH if os.path.exists(ENV_PATH) else os.path.join(_ROOT, ".env"))

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
MODEL = "gemini-2.5-flash"

TG_BASE = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"


def get_latest_chat_id() -> int | None:
    resp = requests.get(f"{TG_BASE}/getUpdates", timeout=15)
    data = resp.json()
    if not data.get("ok"):
        raise RuntimeError(f"Telegram getUpdates failed: {data}")
    results = data.get("result", [])
    print(f"getUpdates: ok=True, count={len(results)}")
    for upd in reversed(results):
        msg = upd.get("message") or upd.get("edited_message")
        if msg and msg.get("chat", {}).get("id"):
            return int(msg["chat"]["id"])
    return None


def tg_send(chat_id: int, text_html: str) -> int:
    r = requests.post(
        f"{TG_BASE}/sendMessage",
        json={"chat_id": chat_id, "text": text_html[:4000], "parse_mode": "HTML"},
        timeout=15,
    )
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"sendMessage failed: {data}")
    return int(data["result"]["message_id"])


def tg_edit(chat_id: int, message_id: int, text_html: str) -> None:
    r = requests.post(
        f"{TG_BASE}/editMessageText",
        json={
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text_html[:4000],
            "parse_mode": "HTML",
        },
        timeout=15,
    )
    data = r.json()
    if not data.get("ok") and "message is not modified" not in data.get("description", "").lower():
        print(f"  [tg_edit warning]: {data.get('description')}")


def fetch_trending_titles(media_type: str, time_window: str = "week") -> dict:
    """Fetches trending movies or TV shows. media_type must be 'movie' or 'tv'."""
    if media_type not in ("movie", "tv"):
        return {"error": "Invalid media_type. Use 'movie' or 'tv'."}
    return {
        "results": [
            {"tmdb_id": 259909, "title": "Dexter: Resurrection", "rating": 8.5},
            {"tmdb_id": 256726, "title": "Tantara", "rating": 7.8},
            {"tmdb_id": 153312, "title": "Tulsa King", "rating": 8.3},
        ]
    }


def get_ott_providers(tmdb_id: int, media_type: str, region: str = "IN") -> dict:
    """Checks streaming availability in a region (e.g. 'IN')."""
    providers = {
        259909: ["Amazon Prime Video", "Amazon Prime Video with Ads"],
        256726: ["Netflix"],
        153312: ["JioHotstar"],
    }
    return {"tmdb_id": tmdb_id, "region": region, "flatrate": providers.get(tmdb_id, [])}


TOOL_MAP = {
    "fetch_trending_titles": fetch_trending_titles,
    "get_ott_providers": get_ott_providers,
}


def render_trace_html(thoughts: str, steps: list[str], status: str) -> str:
    parts = [f"<b>🧠 Agent Reasoning Trace</b> <i>({html.escape(status)})</i>"]
    if thoughts.strip():
        snippet = thoughts.strip()[-900:]
        parts.append(f"\n<b>💭 Model Thinking:</b>\n<blockquote expandable>{html.escape(snippet)}</blockquote>")
    if steps:
        parts.append("\n<b>🔧 Tool Steps:</b>")
        for s in steps:
            parts.append(f"• {s}")
    return "\n".join(parts)


async def run_demo() -> None:
    if not GEMINI_API_KEY or not TELEGRAM_BOT_TOKEN:
        raise RuntimeError("Missing GEMINI_API_KEY or TELEGRAM_BOT_TOKEN in .env")

    chat_id = get_latest_chat_id()
    if chat_id is None:
        print("NO_CHAT_ID: Please send /start or 'hi' to @ott_watchlist_agent_bot in Telegram, then re-run.")
        return

    print(f"Target Telegram chat found (len={len(str(chat_id))}). Sending placeholder message...")
    msg_id = tg_send(chat_id, "🤖 <i>Starting live thinking-token simulation...</i>")

    client = genai.Client(
        api_key=GEMINI_API_KEY,
        http_options=types.HttpOptions(api_version="v1beta", timeout=30000),
    )

    user_prompt = (
        "Compare this week's trending TV shows in India (IN). "
        "Decide which single show offers the best balance of rating and mainstream OTT availability, "
        "and explain your reasoning clearly."
    )
    contents = [types.Content(role="user", parts=[types.Part.from_text(text=user_prompt)])]
    config = types.GenerateContentConfig(
        system_instruction=(
            "You are an OTT watchlist advisor. Always think carefully before calling tools, "
            "fetch trending TV shows first, then check OTT providers in IN for each title."
        ),
        tools=[fetch_trending_titles, get_ott_providers],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        thinking_config=types.ThinkingConfig(include_thoughts=True, thinking_budget=2048),
        temperature=0.3,
    )

    all_thoughts = ""
    steps: list[str] = []
    last_edit = 0.0
    total_thought_chunks = 0
    final_text = ""

    t0 = time.perf_counter()
    for turn in range(1, 7):
        turn_start = time.perf_counter()
        stream = client.models.generate_content_stream(
            model=MODEL, contents=contents, config=config
        )

        # Accumulate parts cleanly while streaming thoughts live to Telegram
        turn_parts = []
        turn_fn_calls = []
        turn_text = ""
        turn_thought_chars = 0

        for chunk in stream:
            cands = getattr(chunk, "candidates", None) or []
            if not cands:
                continue
            parts = getattr(cands[0].content, "parts", None) or []
            for p in parts:
                turn_parts.append(p)
                if getattr(p, "thought", False) and getattr(p, "text", None):
                    all_thoughts += p.text
                    turn_thought_chars += len(p.text)
                    total_thought_chunks += 1
                    now = time.perf_counter()
                    if now - last_edit >= 0.8:
                        tg_edit(
                            chat_id,
                            msg_id,
                            render_trace_html(all_thoughts, steps, f"Turn {turn} thinking..."),
                        )
                        last_edit = now
                elif getattr(p, "function_call", None):
                    turn_fn_calls.append(p.function_call)
                elif getattr(p, "text", None):
                    turn_text += p.text

        dt = time.perf_counter() - turn_start
        print(
            f"Turn {turn} ({dt:.2f}s): thought_chars={turn_thought_chars}, "
            f"fn_calls={len(turn_fn_calls)}, text_chars={len(turn_text)}"
        )

        # Reconstruct single model Content preserving all parts (including thought_signatures)
        contents.append(types.Content(role="model", parts=turn_parts))

        if not turn_fn_calls:
            final_text = turn_text.strip()
            break

        resp_parts = []
        for fc in turn_fn_calls:
            args = dict(fc.args) if fc.args else {}
            res = TOOL_MAP[fc.name](**args)
            step_str = f"Turn {turn} → <code>{html.escape(fc.name)}({html.escape(str(args))})</code> ✅"
            steps.append(step_str)
            resp_parts.append(types.Part.from_function_response(name=fc.name, response=res))
        contents.append(types.Content(role="user", parts=resp_parts))

        tg_edit(chat_id, msg_id, render_trace_html(all_thoughts, steps, f"Turn {turn} done"))
        last_edit = time.perf_counter()

    total_dt = time.perf_counter() - t0
    tg_edit(
        chat_id,
        msg_id,
        render_trace_html(all_thoughts, steps, f"Done in {total_dt:.2f}s • {total_thought_chunks} thought chunks"),
    )

    answer_html = (
        f"<b>🎬 Final Recommendation (Sim 4B Demo)</b>\n\n"
        f"{html.escape(final_text)}\n\n"
        f"<i>Completed in {total_dt:.2f}s • Model: {MODEL} • Thought chunks streamed: {total_thought_chunks}</i>"
    )
    tg_send(chat_id, answer_html)
    print(f"DONE in {total_dt:.2f}s | total_thought_chunks={total_thought_chunks} | thought_chars={len(all_thoughts)}")


if __name__ == "__main__":
    asyncio.run(run_demo())
