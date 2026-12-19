"""Web buzz & review search tool: Tavily primary -> DuckDuckGo (ddgs) automatic fallback.

All sync search SDK calls are wrapped in asyncio.to_thread() + asyncio.wait_for()
so concurrent tool calls never block the Telegram/FastAPI event loop.
Summarization uses gemini-3.5-flash-lite asynchronously with raw-snippet fallback.
"""
import asyncio
from typing import Any
from ddgs import DDGS
from google import genai
from google.genai import types
from tavily import TavilyClient

from backend.config import get_settings

SEARCH_TIMEOUT_SECONDS = 12.0


def _tavily_search_sync(api_key: str, query: str, max_results: int = 4) -> list[dict[str, str]]:
    client = TavilyClient(api_key=api_key)
    resp = client.search(query=query, search_depth="basic", max_results=max_results)
    return [
        {
            "title": (r.get("title") or "").strip(),
            "url": (r.get("url") or "").strip(),
            "snippet": (r.get("content") or "").strip()[:350],
        }
        for r in resp.get("results", [])
    ]


def _ddgs_search_sync(query: str, max_results: int = 4) -> list[dict[str, str]]:
    with DDGS() as ddgs:
        raw = list(ddgs.text(query, max_results=max_results))
    return [
        {
            "title": (r.get("title") or "").strip(),
            "url": (r.get("href") or "").strip(),
            "snippet": (r.get("body") or "").strip()[:350],
        }
        for r in raw
    ]


async def _summarize_snippets(
    title: str,
    media_type: str,
    snippets: list[dict[str, str]],
) -> str:
    """Summarize web snippets with gemini-3.5-flash-lite; fall back to raw snippets on error."""
    settings = get_settings()
    raw_fallback = " | ".join(
        f"{s['title']}: {s['snippet'][:140]}" for s in snippets[:3] if s.get("snippet")
    )
    if not settings.gemini_api_key:
        return raw_fallback or "Snippets retrieved."

    bullet_input = "\n".join(
        f"- {s['title']}: {s['snippet']}" for s in snippets[:4]
    )
    prompt = (
        f"Summarize current audience buzz, critic sentiment, and any Rotten Tomatoes / IMDb "
        f"scores for the {media_type} '{title}' in 1-2 short sentences using ONLY the snippets below. "
        f"Write scores as '90% critic / 85% audience' (never slash-joined numbers like 90/85). "
        f"Do not invent ratings missing from the snippets.\n\n{bullet_input}"
    )
    try:
        client = genai.Client(
            api_key=settings.gemini_api_key,
            http_options=types.HttpOptions(api_version="v1beta", timeout=15000),
        )
        resp = await client.aio.models.generate_content(
            model=settings.gemini_fast_model,
            contents=prompt,
            config=types.GenerateContentConfig(temperature=0.2),
        )
        text = (resp.text or "").strip()
        return text or raw_fallback
    except Exception:
        return raw_fallback or "Snippets retrieved (summary unavailable)."


async def search_web_buzz(
    title: str = "",
    media_type: str = "tv",
    year: str | None = None,
    query: str | None = None,
) -> dict[str, Any]:
    """Search live web buzz, reviews, or open regional OTT recommendations via Tavily -> DuckDuckGo.

    Supports two modes:
    1. Title buzz: pass `title` (and optional `year`) for critic/audience consensus.
    2. Open web discovery: pass `query` (e.g. 'best recent Telugu Kannada family movies OTT India 2026')
       to discover regional titles, Aha/SunNXT/JioHotstar/Netflix picks, and user ratings in parallel with TMDB.

    Args:
        title: Exact title of the movie or TV show (optional if `query` is provided).
        media_type: 'movie' or 'tv'.
        year: Optional release year (e.g. '2026').
        query: Optional open discovery search query when looking for regional/genre OTT recommendations.
    """
    clean_title = (title or "").strip()
    clean_query = (query or "").strip()
    if not clean_title and not clean_query:
        return {"error": "Provide either 'title' (for a specific title) or 'query' (for open OTT discovery)."}

    mt = (media_type or "tv").strip().lower()
    if clean_query:
        primary_query = clean_query
        short_query = " ".join(clean_query.split()[:6])
        subject_label = clean_query
    else:
        year_part = f" {year.strip()}" if year and str(year).strip() else ""
        primary_query = f"{clean_title}{year_part} {mt} reviews Rotten Tomatoes IMDb audience buzz"
        short_query = f"{clean_title} reviews Rotten Tomatoes"
        subject_label = clean_title

    settings = get_settings()
    provider = "tavily"
    fallback_reason: str | None = None
    snippets: list[dict[str, str]] = []

    # 1. Primary: Tavily (catch ALL exceptions: 429, 432, 433, InvalidAPIKeyError, timeout)
    if settings.tavily_api_key:
        try:
            snippets = await asyncio.wait_for(
                asyncio.to_thread(_tavily_search_sync, settings.tavily_api_key, primary_query, 4),
                timeout=SEARCH_TIMEOUT_SECONDS,
            )
            if not snippets:
                fallback_reason = "Tavily returned empty results"
        except Exception as exc:
            fallback_reason = f"{type(exc).__name__}: {str(exc)[:140]}"
    else:
        fallback_reason = "TAVILY_API_KEY not configured"

    # 2. Automatic Fallback: DuckDuckGo (ddgs) with 1 shorter-query retry
    if not snippets:
        provider = "duckduckgo_fallback"
        last_ddg_err: str | None = None
        for attempt_query in (primary_query, short_query):
            try:
                snippets = await asyncio.wait_for(
                    asyncio.to_thread(_ddgs_search_sync, attempt_query, 4),
                    timeout=SEARCH_TIMEOUT_SECONDS,
                )
                if snippets:
                    break
                last_ddg_err = "DDGS returned empty results"
            except Exception as exc:
                last_ddg_err = f"{type(exc).__name__}: {str(exc)[:120]}"

        if not snippets:
            return {
                "title": subject_label,
                "provider": "none",
                "fallback_reason": f"Tavily: {fallback_reason}; DDGS: {last_ddg_err}",
                "error": (
                    f"Could not retrieve web buzz for '{subject_label}' from Tavily or DuckDuckGo. "
                    "Proceed using TMDB rating/overview or retry with a shorter exact title."
                ),
            }

    summary = await _summarize_snippets(subject_label, mt, snippets)
    return {
        "title": subject_label,
        "provider": provider,
        "fallback_reason": fallback_reason,
        "summary": summary,
        "sources": [{"title": s["title"], "url": s["url"]} for s in snippets[:3]],
    }
