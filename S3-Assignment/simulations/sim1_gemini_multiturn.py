"""Simulation 1: Gemini Model Probe, Multi-Turn Function Calling & Grounded Search.

Loads GEMINI_API_KEY from S2-Assignment/backend/.env (or local env). Never prints secrets.
"""
import os
import time
from dotenv import load_dotenv
from google import genai
from google.genai import types

S2_ENV_PATH = r"D:\Santosh_learning\EAG-V4\S2-Assignment\backend\.env"
if os.path.exists(S2_ENV_PATH):
    load_dotenv(S2_ENV_PATH)

api_key = os.getenv("GEMINI_API_KEY")
if not api_key:
    raise RuntimeError("GEMINI_API_KEY not found in environment or S2 backend .env")

client = genai.Client(
    api_key=api_key,
    http_options=types.HttpOptions(api_version="v1beta", timeout=25000),
)


def fetch_trending_titles(media_type: str, time_window: str = "week") -> dict:
    """Fetches trending movies or TV shows from TMDB.

    Args:
        media_type: Must be 'movie' or 'tv'.
        time_window: Must be 'day' or 'week'.
    """
    if media_type not in ("movie", "tv"):
        return {"error": "Invalid media_type. Use 'movie' or 'tv'."}
    return {
        "results": [
            {"tmdb_id": 95396, "title": "Severance", "media_type": "tv", "rating": 8.4},
            {"tmdb_id": 100088, "title": "The Last of Us", "media_type": "tv", "rating": 8.6},
        ]
    }


def get_ott_providers(tmdb_id: int, media_type: str, region: str = "IN") -> dict:
    """Checks where a title is streaming in a region."""
    mapping = {95396: ["Apple TV+"], 100088: ["JioHotstar"]}
    return {"tmdb_id": tmdb_id, "region": region, "flatrate": mapping.get(tmdb_id, [])}


def run_multiturn_test(model_name: str, with_thinking: bool = True) -> None:
    label = f"{model_name} (thinking={with_thinking})"
    print(f"\n=== Multi-Turn Tool Loop: {label} ===")
    t0 = time.perf_counter()
    contents = [
        types.Content(
            role="user",
            parts=[
                types.Part.from_text(
                    text=(
                        "Find trending TV shows this week and check where each one "
                        "is streaming in India (IN). Return a short summary."
                    )
                )
            ],
        )
    ]
    tool_map = {
        "fetch_trending_titles": fetch_trending_titles,
        "get_ott_providers": get_ott_providers,
    }
    cfg_kwargs = dict(
        system_instruction=(
            "You are an OTT watchlist assistant. Use tools step-by-step: "
            "first fetch trending titles, then check OTT providers for each title."
        ),
        tools=[fetch_trending_titles, get_ott_providers],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        temperature=0.2,
    )
    if with_thinking:
        cfg_kwargs["thinking_config"] = types.ThinkingConfig(include_thoughts=True)

    config = types.GenerateContentConfig(**cfg_kwargs)

    for step in range(1, 6):
        s0 = time.perf_counter()
        resp = client.models.generate_content(
            model=model_name, contents=contents, config=config
        )
        dt = time.perf_counter() - s0
        cand = resp.candidates[0]
        parts = cand.content.parts or []
        thoughts = [p.text.strip() for p in parts if getattr(p, "thought", False) and getattr(p, "text", None)]
        fn_calls = [p.function_call for p in parts if getattr(p, "function_call", None)]
        texts = [p.text for p in parts if getattr(p, "text", None) and not getattr(p, "thought", False)]
        sig_count = sum(1 for p in parts if getattr(p, "thought_signature", None))

        print(
            f"  Turn {step} ({dt:.2f}s): thoughts={len(thoughts)}, "
            f"fn_calls={len(fn_calls)}, text_parts={len(texts)}, thought_sigs={sig_count}"
        )
        if thoughts:
            print(f"    Thought: {thoughts[0][:140].replace(chr(10), ' ')}...")
        contents.append(cand.content)

        if not fn_calls:
            print(f"  Final ({time.perf_counter() - t0:.2f}s total):")
            print("  " + "\n  ".join("\n".join(texts).splitlines()[:8]))
            return

        resp_parts = []
        for fc in fn_calls:
            args = dict(fc.args) if fc.args else {}
            print(f"    -> Call: {fc.name}({args})")
            res = tool_map[fc.name](**args)
            resp_parts.append(types.Part.from_function_response(name=fc.name, response=res))
        contents.append(types.Content(role="user", parts=resp_parts))

    print("  WARNING: Reached max steps without final answer.")


def run_error_recovery_test(model_name: str) -> None:
    print(f"\n=== Error Recovery Test: {model_name} ===")
    t0 = time.perf_counter()
    contents = [
        types.Content(
            role="user",
            parts=[
                types.Part.from_text(
                    text=(
                        "Find trending anime this week using fetch_trending_titles. "
                        "If you get an error, self-correct and fetch trending TV shows instead."
                    )
                )
            ],
        )
    ]
    config = types.GenerateContentConfig(
        tools=[fetch_trending_titles],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        temperature=0.0,
    )
    for step in range(1, 5):
        s0 = time.perf_counter()
        resp = client.models.generate_content(
            model=model_name, contents=contents, config=config
        )
        dt = time.perf_counter() - s0
        cand = resp.candidates[0]
        parts = cand.content.parts or []
        fn_calls = [p.function_call for p in parts if getattr(p, "function_call", None)]
        texts = [p.text for p in parts if getattr(p, "text", None) and not getattr(p, "thought", False)]
        contents.append(cand.content)
        print(f"  Turn {step} ({dt:.2f}s): fn_calls={len(fn_calls)}")
        if not fn_calls:
            print(f"  Final ({time.perf_counter() - t0:.2f}s total): " + " ".join(texts)[:220])
            return
        resp_parts = []
        for fc in fn_calls:
            args = dict(fc.args) if fc.args else {}
            res = fetch_trending_titles(**args)
            print(f"    -> {fc.name}({args}) => {res}")
            resp_parts.append(types.Part.from_function_response(name=fc.name, response=res))
        contents.append(types.Content(role="user", parts=resp_parts))


if __name__ == "__main__":
    run_multiturn_test("gemini-2.5-flash", with_thinking=True)
    run_error_recovery_test("gemini-2.5-flash")
    run_multiturn_test("gemini-3.5-flash-lite", with_thinking=False)
