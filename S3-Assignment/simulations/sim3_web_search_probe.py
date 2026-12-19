"""Simulation 3: Web Search Probe (Tavily primary -> DuckDuckGo ddgs fallback + Gemini Flash-Lite summary).

Loads GEMINI_API_KEY and TAVILY_API_KEY from S3-Assignment/.env. Never prints secrets.
"""
import os
import time
from dotenv import load_dotenv
from google import genai
from google.genai import types
from tavily import TavilyClient
from ddgs import DDGS

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(_ROOT, "backend", ".env")
load_dotenv(ENV_PATH if os.path.exists(ENV_PATH) else os.path.join(_ROOT, ".env"))

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY")
SUMMARY_MODEL = "gemini-3.5-flash-lite"


def search_tavily(query: str, api_key: str | None = None, max_results: int = 4) -> list[dict]:
    key = api_key if api_key is not None else TAVILY_API_KEY
    if not key:
        raise ValueError("TAVILY_API_KEY is not configured")
    client = TavilyClient(api_key=key)
    resp = client.search(query=query, search_depth="basic", max_results=max_results)
    return [
        {
            "title": r.get("title", ""),
            "url": r.get("url", ""),
            "snippet": (r.get("content") or "")[:300],
        }
        for r in resp.get("results", [])
    ]


def search_ddgs(query: str, max_results: int = 4) -> list[dict]:
    with DDGS() as ddgs:
        raw = list(ddgs.text(query, max_results=max_results))
    return [
        {
            "title": r.get("title", ""),
            "url": r.get("href", ""),
            "snippet": (r.get("body") or "")[:300],
        }
        for r in raw
    ]


def search_with_fallback(query: str, force_bad_tavily_key: bool = False) -> dict:
    t0 = time.perf_counter()
    tavily_error = None
    try:
        key_override = "tvly-invalid-simulated-quota-error" if force_bad_tavily_key else None
        results = search_tavily(query, api_key=key_override, max_results=4)
        if results:
            return {
                "provider": "tavily",
                "elapsed_s": round(time.perf_counter() - t0, 2),
                "count": len(results),
                "results": results,
                "fallback_reason": None,
            }
        tavily_error = "Empty Tavily results"
    except Exception as exc:
        tavily_error = f"{type(exc).__name__}: {str(exc)[:140]}"

    # Automatic fallback to maintained ddgs package
    t1 = time.perf_counter()
    ddg_results = search_ddgs(query, max_results=4)
    return {
        "provider": "duckduckgo_fallback",
        "elapsed_s": round(time.perf_counter() - t1, 2),
        "total_with_failover_s": round(time.perf_counter() - t0, 2),
        "count": len(ddg_results),
        "results": ddg_results,
        "fallback_reason": tavily_error,
    }


def summarize_buzz(title: str, snippets: list[dict]) -> tuple[str, float]:
    client = genai.Client(
        api_key=GEMINI_API_KEY,
        http_options=types.HttpOptions(api_version="v1beta", timeout=20000),
    )
    bullet_input = "\n".join(
        f"- {s['title']}: {s['snippet']}" for s in snippets[:4]
    )
    prompt = (
        f"Summarize current audience buzz, critic sentiment, and any IMDb/Rotten Tomatoes "
        f"consensus for '{title}' in 2-3 concise bullet points using ONLY the snippets below. "
        f"Do not invent scores not present in the snippets.\n\n{bullet_input}"
    )
    t0 = time.perf_counter()
    resp = client.models.generate_content(
        model=SUMMARY_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(temperature=0.2),
    )
    return (resp.text or "").strip(), round(time.perf_counter() - t0, 2)


def main() -> None:
    print(f"TAVILY_API_KEY present: {bool(TAVILY_API_KEY)} | GEMINI_API_KEY present: {bool(GEMINI_API_KEY)}")

    queries = [
        ("Dexter: Resurrection", "Dexter Resurrection TV show reviews Rotten Tomatoes IMDb audience buzz"),
        ("Spider-Man: Brand New Day", "Spider-Man Brand New Day movie reviews Rotten Tomatoes IMDb audience buzz"),
    ]

    for title, q in queries:
        print(f"\n=== 1. Tavily Primary: {title} ===")
        try:
            t0 = time.perf_counter()
            t_res = search_tavily(q, max_results=4)
            dt = time.perf_counter() - t0
            print(f"  provider=tavily | count={len(t_res)} | elapsed={dt:.2f}s")
            for r in t_res[:2]:
                print(f"    - {r['title'][:70]} | {r['url'][:65]}")
            if GEMINI_API_KEY and t_res:
                summary, sdt = summarize_buzz(title, t_res)
                print(f"  Summary ({SUMMARY_MODEL}, {sdt:.2f}s):\n    " + "\n    ".join(summary.splitlines()))
        except Exception as exc:
            print(f"  FAIL: {type(exc).__name__}: {str(exc)[:180]}")

        print(f"\n=== 2. DuckDuckGo (ddgs) Direct: {title} ===")
        try:
            t0 = time.perf_counter()
            d_res = search_ddgs(q, max_results=4)
            dt = time.perf_counter() - t0
            print(f"  provider=duckduckgo_direct | count={len(d_res)} | elapsed={dt:.2f}s")
            for r in d_res[:2]:
                print(f"    - {r['title'][:70]} | {r['url'][:65]}")
        except Exception as exc:
            print(f"  FAIL: {type(exc).__name__}: {str(exc)[:180]}")

    print("\n=== 3. Forced Failover Test (bad Tavily key -> ddgs fallback) ===")
    fo = search_with_fallback(queries[0][1], force_bad_tavily_key=True)
    print(
        f"  provider={fo['provider']} | count={fo['count']} | "
        f"ddg_elapsed={fo['elapsed_s']}s | total={fo['total_with_failover_s']}s"
    )
    print(f"  fallback_reason={fo['fallback_reason']}")
    for r in fo["results"][:2]:
        print(f"    - {r['title'][:70]} | {r['url'][:65]}")


if __name__ == "__main__":
    main()
