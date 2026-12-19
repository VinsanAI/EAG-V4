"""Tool registry: Gemini tool declarations + async dispatcher + concise trace summaries."""
import asyncio
import time
from typing import Any

from backend.tools.tmdb_tools import fetch_trending_titles, get_ott_providers
from backend.tools.buzz_tool import search_web_buzz
from backend.tools.ranker_tool import filter_and_rank_watchlist

# Passed directly to google-genai GenerateContentConfig(tools=TOOL_FUNCTIONS)
TOOL_FUNCTIONS = [
    fetch_trending_titles,
    get_ott_providers,
    search_web_buzz,
    filter_and_rank_watchlist,
]

_DISPATCH = {
    "fetch_trending_titles": fetch_trending_titles,
    "get_ott_providers": get_ott_providers,
    "search_web_buzz": search_web_buzz,
    "filter_and_rank_watchlist": filter_and_rank_watchlist,
}


def summarize_tool_result(name: str, result: dict[str, Any]) -> str:
    """Short human-readable outcome string for live Telegram / CLI trace."""
    if result.get("error"):
        err = str(result["error"])
        return f"⚠️ {err[:95]}{'...' if len(err) > 95 else ''}"
    if name == "fetch_trending_titles":
        return f"{result.get('count', 0)} {result.get('media_type', '')} titles"
    if name == "get_ott_providers":
        flat = result.get("flatrate") or []
        rb = (result.get("rent") or []) + (result.get("buy") or [])
        if flat:
            return ", ".join(flat[:3])
        if rb:
            return f"rent/buy: {', '.join(rb[:2])}"
        return "none in region"
    if name == "search_web_buzz":
        prov = result.get("provider", "unknown")
        return f"provider: {prov}"
    if name == "filter_and_rank_watchlist":
        matches = result.get("matches") or []
        if matches:
            return f"{len(matches)} match(es)"
        return "0 matches (runner-up noted)"
    return "ok"


async def dispatch_tool(name: str, args: dict[str, Any]) -> tuple[dict[str, Any], float, str]:
    """Execute a tool asynchronously; never raises so the agent can always self-correct."""
    fn = _DISPATCH.get(name)
    t0 = time.perf_counter()
    if fn is None:
        dt = time.perf_counter() - t0
        err = {"error": f"Unknown tool '{name}'. Available tools: {sorted(_DISPATCH.keys())}"}
        return err, dt, summarize_tool_result(name, err)

    try:
        if asyncio.iscoroutinefunction(fn):
            result = await fn(**args)
        else:
            result = fn(**args)
        if not isinstance(result, dict):
            result = {"result": result}
    except TypeError as exc:
        result = {"error": f"Invalid arguments for '{name}': {exc}"}
    except Exception as exc:
        result = {"error": f"Tool '{name}' failed unexpectedly: {type(exc).__name__}: {str(exc)[:180]}"}

    dt = time.perf_counter() - t0
    return result, dt, summarize_tool_result(name, result)
