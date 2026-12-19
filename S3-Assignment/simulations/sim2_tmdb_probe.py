"""Simulation 2: TMDB Live API Probe (Trending, Watch Providers IN, Reviews).

Loads credentials from S3-Assignment/.env (supports both TMDB_* and TMBD_* key names).
Never prints API keys or tokens.
"""
import os
import time
import requests
from dotenv import load_dotenv

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(_ROOT, "backend", ".env")
load_dotenv(ENV_PATH if os.path.exists(ENV_PATH) else os.path.join(_ROOT, ".env"))

READ_TOKEN = os.getenv("TMDB_API_READ_ACCESS_TOKEN") or os.getenv("TMBD_API_READ_ACCESS_TOKEN")
API_KEY = os.getenv("TMDB_API_KEY") or os.getenv("TMBD_API_KEY")

BASE_URL = "https://api.themoviedb.org/3"
SESSION = requests.Session()


def tmdb_get(path: str, params: dict | None = None, retries: int = 3) -> tuple[int, dict, float]:
    headers = {"accept": "application/json"}
    q = dict(params or {})
    if READ_TOKEN:
        headers["Authorization"] = f"Bearer {READ_TOKEN}"
    elif API_KEY:
        q["api_key"] = API_KEY
    else:
        raise RuntimeError("No TMDB read access token or API key found in .env")

    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        t0 = time.perf_counter()
        try:
            resp = SESSION.get(f"{BASE_URL}{path}", headers=headers, params=q, timeout=15)
            dt = time.perf_counter() - t0
            data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
            return resp.status_code, data, dt
        except requests.RequestException as exc:
            last_err = exc
            print(f"    [retry {attempt}/{retries}] {path}: {type(exc).__name__}")
            time.sleep(0.5 * attempt)
    raise RuntimeError(f"TMDB GET {path} failed after {retries} attempts: {last_err}")


def probe_trending_and_providers(media_type: str, region: str = "IN", count: int = 5) -> None:
    print(f"\n=== Trending {media_type.upper()} (week) + Providers ({region}) ===")
    status, data, dt = tmdb_get(f"/trending/{media_type}/week")
    print(f"GET /trending/{media_type}/week -> HTTP {status} in {dt:.2f}s | total_on_page={len(data.get('results', []))}")
    if status != 200:
        print(f"  Error: {data.get('status_message', data)}")
        return

    all_providers: set[str] = set()
    for item in data.get("results", [])[:count]:
        tid = item.get("id")
        title = item.get("title") or item.get("name")
        rating = item.get("vote_average")
        genres = item.get("genre_ids", [])

        p_status, p_data, p_dt = tmdb_get(f"/{media_type}/{tid}/watch/providers")
        in_info = p_data.get("results", {}).get(region, {}) if p_status == 200 else {}
        flatrate = [p["provider_name"] for p in in_info.get("flatrate", [])]
        rent = [p["provider_name"] for p in in_info.get("rent", [])]
        buy = [p["provider_name"] for p in in_info.get("buy", [])]
        all_providers.update(flatrate + rent + buy)

        r_status, r_data, r_dt = tmdb_get(f"/{media_type}/{tid}/reviews")
        review_count = len(r_data.get("results", [])) if r_status == 200 else -1

        print(
            f"  - [{tid}] {title} (rating={rating}, genres={genres}) | "
            f"flatrate={flatrate} | rent={rent} | buy={buy} | reviews={review_count} ({p_dt:.2f}s/{r_dt:.2f}s)"
        )

    print(f"  Unique IN providers seen: {sorted(all_providers)}")


def probe_invalid_id() -> None:
    print("\n=== Error Handling Probe: Invalid TMDB ID ===")
    status, data, dt = tmdb_get("/tv/999999999/watch/providers")
    print(f"GET /tv/999999999/watch/providers -> HTTP {status} in {dt:.2f}s | msg={data.get('status_message')}")


def probe_anime_discover(region: str = "IN") -> None:
    print(f"\n=== Discover Anime/Animation TV Probe ({region}) ===")
    # Genre 16 = Animation, JP origin language = Japanese (common anime filter)
    status, data, dt = tmdb_get(
        "/discover/tv",
        params={"with_genres": "16", "with_original_language": "ja", "sort_by": "popularity.desc"},
    )
    print(f"GET /discover/tv (anime) -> HTTP {status} in {dt:.2f}s | count={len(data.get('results', []))}")
    if status == 200:
        for item in data.get("results", [])[:3]:
            tid = item.get("id")
            title = item.get("name")
            _, p_data, _ = tmdb_get(f"/tv/{tid}/watch/providers")
            in_info = p_data.get("results", {}).get(region, {})
            flatrate = [p["provider_name"] for p in in_info.get("flatrate", [])]
            print(f"  - [{tid}] {title} (rating={item.get('vote_average')}) | flatrate={flatrate}")


def main() -> None:
    auth_mode = "Bearer Read Access Token" if READ_TOKEN else ("v3 API Key" if API_KEY else "NONE")
    print(f"Auth mode: {auth_mode}")
    probe_trending_and_providers("tv", region="IN", count=6)
    probe_trending_and_providers("movie", region="IN", count=6)
    probe_anime_discover(region="IN")
    probe_invalid_id()


if __name__ == "__main__":
    main()
