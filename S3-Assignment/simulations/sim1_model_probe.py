"""Simulation 1 (Part A): Gemini Model & Capability Probe.

Checks plain generation, function calling, and google_search grounding across candidate models.
Loads GEMINI_API_KEY from S2-Assignment/backend/.env or environment. Never prints secrets.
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
    http_options=types.HttpOptions(api_version="v1beta", timeout=20000),
)


def dummy_trending(media_type: str) -> dict:
    """Fetch trending movies or tv shows. media_type must be 'movie' or 'tv'."""
    return {"results": [{"title": "Severance", "rating": 8.4}]}


def main() -> None:
    print(f"Configured S2 GEMINI_MODEL = {os.getenv('GEMINI_MODEL')}")
    for m in ["gemini-3.5-flash-lite", "gemini-2.5-flash", "gemini-3.5-flash"]:
        print(f"\n--- Model: {m} ---")
        for label, fn in [
            ("Plain", lambda: client.models.generate_content(model=m, contents="Reply with OK")),
            (
                "FnCall",
                lambda: client.models.generate_content(
                    model=m,
                    contents="Get trending tv shows",
                    config=types.GenerateContentConfig(
                        tools=[dummy_trending],
                        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                        temperature=0.0,
                    ),
                ),
            ),
            (
                "Search",
                lambda: client.models.generate_content(
                    model=m,
                    contents="Latest rating of Severance TV show on IMDb? One line.",
                    config=types.GenerateContentConfig(
                        tools=[types.Tool(google_search=types.GoogleSearch())],
                        temperature=0.0,
                    ),
                ),
            ),
        ]:
            t0 = time.perf_counter()
            try:
                r = fn()
                dt = time.perf_counter() - t0
                if label == "FnCall":
                    parts = r.candidates[0].content.parts or []
                    fcs = [p.function_call for p in parts if getattr(p, "function_call", None)]
                    print(f"  {label}: OK in {dt:.2f}s -> calls={[(fc.name, dict(fc.args or {})) for fc in fcs]}")
                else:
                    print(f"  {label}: OK in {dt:.2f}s -> {(r.text or '').strip()[:100]}")
            except Exception as e:
                print(f"  {label}: FAIL ({time.perf_counter()-t0:.2f}s) -> {type(e).__name__}: {str(e)[:140]}")


if __name__ == "__main__":
    main()
