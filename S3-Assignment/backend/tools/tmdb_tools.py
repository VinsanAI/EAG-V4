"""TMDB REST API tools with per-event-loop pooled httpx.AsyncClient and retries.

Implements:
- fetch_trending_titles(media_type, time_window='week', limit=10)
- get_ott_providers(tmdb_id, media_type, region='IN')
"""
import asyncio
import weakref
from datetime import date, timedelta
from typing import Any
import httpx

from backend.config import get_settings

TMDB_BASE_URL = "https://api.themoviedb.org/3"

# Combined TMDB movie + TV genre IDs (covers common genres including Animation=16)
TMDB_GENRE_MAP: dict[int, str] = {
    12: "Adventure",
    14: "Fantasy",
    16: "Animation",
    18: "Drama",
    27: "Horror",
    28: "Action",
    35: "Comedy",
    36: "History",
    37: "Western",
    53: "Thriller",
    80: "Crime",
    99: "Documentary",
    878: "Sci-Fi",
    9648: "Mystery",
    10402: "Music",
    10749: "Romance",
    10751: "Family",
    10752: "War",
    10759: "Action & Adventure",
    10762: "Kids",
    10763: "News",
    10764: "Reality",
    10765: "Sci-Fi & Fantasy",
    10766: "Soap",
    10767: "Talk",
    10768: "War & Politics",
    10770: "TV Movie",
}

REGION_ALIASES: dict[str, str] = {
    "india": "IN",
    "usa": "US",
    "united states": "US",
    "uk": "GB",
    "united kingdom": "GB",
}

LANGUAGE_ALIASES: dict[str, str] = {
    "telugu": "te",
    "kannada": "kn",
    "hindi": "hi",
    "tamil": "ta",
    "malayalam": "ml",
    "marathi": "mr",
    "bengali": "bn",
    "punjabi": "pa",
    "japanese": "ja",
    "korean": "ko",
    "english": "en",
    "spanish": "es",
}

# Store one AsyncClient per running event loop so CLI/tests/FastAPI/PTB never hit "Event loop is closed"
_CLIENTS: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncClient] = weakref.WeakKeyDictionary()


def _get_client() -> httpx.AsyncClient:
    loop = asyncio.get_running_loop()
    client = _CLIENTS.get(loop)
    if client is None or client.is_closed:
        client = httpx.AsyncClient(
            base_url=TMDB_BASE_URL,
            timeout=httpx.Timeout(12.0, connect=6.0),
            headers={"accept": "application/json"},
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        )
        _CLIENTS[loop] = client
    return client


async def close_tmdb_client() -> None:
    """Close the pooled AsyncClient for the current event loop if open."""
    loop = asyncio.get_running_loop()
    client = _CLIENTS.pop(loop, None)
    if client is not None and not client.is_closed:
        await client.aclose()


def _build_auth(headers: dict[str, str], params: dict[str, Any]) -> str | None:
    settings = get_settings()
    if settings.tmdb_read_access_token:
        headers["Authorization"] = f"Bearer {settings.tmdb_read_access_token}"
        return None
    if settings.tmdb_api_key:
        params["api_key"] = settings.tmdb_api_key
        return None
    return "TMDB credentials are missing. Set TMDB_API_READ_ACCESS_TOKEN or TMDB_API_KEY in backend/.env."


async def _tmdb_get(path: str, params: dict[str, Any] | None = None, retries: int = 3) -> tuple[int, dict[str, Any]]:
    headers: dict[str, str] = {}
    q: dict[str, Any] = dict(params or {})
    auth_err = _build_auth(headers, q)
    if auth_err:
        return 0, {"error": auth_err}

    client = _get_client()
    last_exc: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            resp = await client.get(path, headers=headers, params=q)
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < retries:
                await asyncio.sleep(0.4 * attempt)
                continue
            data = resp.json() if "application/json" in resp.headers.get("content-type", "") else {}
            return resp.status_code, data
        except httpx.TransportError as exc:
            last_exc = exc
            if attempt < retries:
                await asyncio.sleep(0.4 * attempt)
    return 0, {"error": f"TMDB network error after {retries} retries: {type(last_exc).__name__}"}


def _normalize_region(region: str | None) -> tuple[str | None, str | None]:
    default_region = get_settings().default_region.upper()
    raw = (region or default_region).strip()
    if not raw:
        return default_region, None
    mapped = REGION_ALIASES.get(raw.lower(), raw.upper())
    if len(mapped) != 2 or not mapped.isalpha():
        return None, (
            f"Invalid region '{raw}'. Use a 2-letter ISO 3166-1 code such as 'IN' (India), "
            "'US' (United States), or 'GB' (United Kingdom)."
        )
    return mapped, None


async def fetch_trending_titles(
    media_type: str,
    time_window: str = "week",
    limit: int = 10,
    language: str | None = None,
    recent_months: int | None = None,
    region: str = "IN",
) -> dict[str, Any]:
    """Fetch trending or recent regional OTT movies/TV shows from TMDB.

    Args:
        media_type: Must be 'movie' or 'tv' (do not pass 'anime', 'series', or 'film').
        time_window: Must be 'day' or 'week'. Defaults to 'week'.
        limit: Number of titles to return (1 to 20). Defaults to 10.
        language: Optional original language filter (e.g. 'te'/'Telugu', 'kn'/'Kannada', 'hi'/'Hindi', 'ja').
                  When set (or when recent_months is set), uses TMDB /discover filtered by language,
                  recent release date, and regional OTT availability.
        recent_months: Optional recency window in months (e.g. 6 for last 6 months).
        region: 2-letter ISO region for OTT discovery filter (default 'IN').
    """
    mt = (media_type or "").strip().lower()
    if mt not in ("movie", "tv"):
        return {
            "error": (
                f"Invalid media_type '{media_type}'. Use 'movie' or 'tv'. "
                "For anime, call fetch_trending_titles with media_type='tv' and "
                "inspect titles with genre 'Animation' and original_language 'ja'."
            )
        }

    tw = (time_window or "week").strip().lower()
    if tw not in ("day", "week"):
        return {"error": f"Invalid time_window '{time_window}'. Use 'day' or 'week'."}

    try:
        clamped_limit = max(1, min(20, int(limit)))
    except (TypeError, ValueError):
        clamped_limit = 10

    lang_code: str | None = None
    if language and language.strip():
        raw_lang = language.strip().lower()
        lang_code = LANGUAGE_ALIASES.get(raw_lang, raw_lang)

    reg, reg_err = _normalize_region(region)
    if reg_err or not reg:
        reg = get_settings().default_region.upper()

    if lang_code or recent_months is not None:
        endpoint = f"/discover/{mt}"
        discover_params: dict[str, Any] = {
            "sort_by": "popularity.desc",
            "watch_region": reg,
            "with_watch_monetization_types": "flatrate|free|ads",
        }
        if lang_code:
            discover_params["with_original_language"] = lang_code
        if recent_months is not None:
            try:
                months = max(1, min(60, int(recent_months)))
            except (TypeError, ValueError):
                months = 6
            today = date.today()
            since = (today - timedelta(days=30 * months)).isoformat()
            date_key = "primary_release_date" if mt == "movie" else "first_air_date"
            discover_params[f"{date_key}.gte"] = since
            discover_params[f"{date_key}.lte"] = today.isoformat()
        status, data = await _tmdb_get(endpoint, params=discover_params)
    else:
        endpoint = f"/trending/{mt}/{tw}"
        status, data = await _tmdb_get(endpoint)

    if status == 401:
        return {"error": "TMDB authentication failed (HTTP 401). Check TMDB_API_READ_ACCESS_TOKEN or TMDB_API_KEY."}
    if status == 0:
        return {"error": data.get("error", "TMDB request failed.")}
    if status != 200:
        msg = data.get("status_message") or f"HTTP {status}"
        return {"error": f"TMDB {endpoint} failed: {msg}"}

    titles: list[dict[str, Any]] = []
    for item in data.get("results", [])[:clamped_limit]:
        raw_genres = item.get("genre_ids") or []
        genres = [TMDB_GENRE_MAP.get(int(g), f"Genre-{g}") for g in raw_genres]
        overview = (item.get("overview") or "").strip()
        if len(overview) > 200:
            overview = overview[:197].rstrip() + "..."
        titles.append(
            {
                "tmdb_id": item.get("id"),
                "title": item.get("title") or item.get("name") or "Unknown",
                "media_type": mt,
                "rating": round(float(item.get("vote_average") or 0.0), 1),
                "vote_count": int(item.get("vote_count") or 0),
                "release_date": item.get("release_date") or item.get("first_air_date") or "",
                "original_language": item.get("original_language") or "",
                "genres": genres,
                "overview": overview,
            }
        )

    return {
        "media_type": mt,
        "time_window": tw,
        "count": len(titles),
        "titles": titles,
    }


async def get_ott_providers(
    tmdb_id: int,
    media_type: str,
    region: str = "IN",
) -> dict[str, Any]:
    """Check where a movie or TV show is streaming, rentable, or buyable via TMDB.

    Args:
        tmdb_id: Positive integer TMDB ID returned by fetch_trending_titles.
        media_type: Must be 'movie' or 'tv'.
        region: 2-letter ISO 3166-1 country code (default 'IN' for India).
    """
    mt = (media_type or "").strip().lower()
    if mt not in ("movie", "tv"):
        return {"error": f"Invalid media_type '{media_type}'. Use 'movie' or 'tv'."}

    try:
        tid = int(tmdb_id)
        if tid <= 0:
            raise ValueError
    except (TypeError, ValueError):
        return {"error": f"Invalid tmdb_id '{tmdb_id}'. Pass a positive integer ID from fetch_trending_titles."}

    reg, reg_err = _normalize_region(region)
    if reg_err or not reg:
        return {"error": reg_err or "Invalid region."}

    status, data = await _tmdb_get(f"/{mt}/{tid}/watch/providers")
    if status == 401:
        return {"error": "TMDB authentication failed (HTTP 401). Check your TMDB token/key in backend/.env."}
    if status == 404:
        return {
            "tmdb_id": tid,
            "media_type": mt,
            "region": reg,
            "error": (
                f"No TMDB record or streaming providers found for {mt} ID {tid} in region '{reg}'. "
                "Verify the tmdb_id and media_type."
            ),
        }
    if status == 0:
        return {"error": data.get("error", "TMDB request failed.")}
    if status != 200:
        msg = data.get("status_message") or f"HTTP {status}"
        return {"error": f"TMDB /watch/providers failed: {msg}"}

    reg_data = (data.get("results") or {}).get(reg) or {}
    flatrate = [p.get("provider_name", "") for p in reg_data.get("flatrate", []) if p.get("provider_name")]
    free = [p.get("provider_name", "") for p in reg_data.get("free", []) if p.get("provider_name")]
    ads = [p.get("provider_name", "") for p in reg_data.get("ads", []) if p.get("provider_name")]
    rent = [p.get("provider_name", "") for p in reg_data.get("rent", []) if p.get("provider_name")]
    buy = [p.get("provider_name", "") for p in reg_data.get("buy", []) if p.get("provider_name")]

    if not any((flatrate, free, ads, rent, buy)):
        return {
            "tmdb_id": tid,
            "media_type": mt,
            "region": reg,
            "flatrate": [],
            "free": [],
            "ads": [],
            "rent": [],
            "buy": [],
            "message": (
                f"No streaming providers found for ID {tid} in region '{reg}'. "
                "It may still be in theaters, unreleased, or unavailable in this region."
            ),
        }

    return {
        "tmdb_id": tid,
        "media_type": mt,
        "region": reg,
        "flatrate": flatrate,
        "free": free,
        "ads": ads,
        "rent": rent,
        "buy": buy,
        "link": reg_data.get("link") or "",
    }
