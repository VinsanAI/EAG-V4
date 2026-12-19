"""Simulation 5: Regional Indian OTT Discovery Probe (TMDB /discover vs Tavily).

Compares TMDB /discover/movie (last 6 months, watch_region=IN, flatrate|free|ads)
for Telugu ('te') and Kannada ('kn') against Tavily open web discovery.
Loads credentials from backend/.env. Never prints secrets.
"""
import os
import time
import requests
from dotenv import load_dotenv
from tavily import TavilyClient

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(_ROOT, "backend", ".env")
load_dotenv(ENV_PATH if os.path.exists(ENV_PATH) else os.path.join(_ROOT, ".env"))

READ_TOKEN = os.getenv("TMDB_API_READ_ACCESS_TOKEN") or os.getenv("TMBD_API_READ_ACCESS_TOKEN")
TAVILY_KEY = os.getenv("TAVILY_API_KEY")
SESSION = requests.Session()
HEADERS = {"Authorization": f"Bearer {READ_TOKEN}", "accept": "application/json"}


def tmdb_get(path: str, params: dict | None = None) -> dict:
    for i in range(3):
        try:
            return SESSION.get(f"https://api.themoviedb.org/3{path}", headers=HEADERS, params=params, timeout=15).json()
        except Exception:
            time.sleep(0.5 * (i + 1))
    return {}


def main() -> None:
    for lang in ["te", "kn"]:
        t0 = time.perf_counter()
        data = tmdb_get(
            "/discover/movie",
            {
                "with_original_language": lang,
                "primary_release_date.gte": "2026-06-19",
                "primary_release_date.lte": "2026-12-19",
                "watch_region": "IN",
                "with_watch_monetization_types": "flatrate|free|ads",
                "sort_by": "popularity.desc",
            },
        )
        results = data.get("results", [])
        print(f"=== TMDB /discover/movie ({lang}, last 6m, IN OTT) -> {len(results)} in {time.perf_counter()-t0:.2f}s ===")
        for m in results[:4]:
            tid = m.get("id")
            prov = tmdb_get(f"/movie/{tid}/watch/providers").get("results", {}).get("IN", {})
            flat = [p["provider_name"] for p in prov.get("flatrate", [])]
            print(f"  [{tid}] {m.get('title')} | date={m.get('release_date')} | vote={m.get('vote_average')} ({m.get('vote_count')}) | flatrate={flat}")

    if TAVILY_KEY:
        t0 = time.perf_counter()
        tv = TavilyClient(api_key=TAVILY_KEY)
        tres = tv.search(
            "best recent Telugu Kannada family entertainer movies on OTT India 2026 Netflix Prime Hotstar",
            max_results=4,
        )
        print(f"\n=== Tavily Open Discovery -> {len(tres.get('results', []))} in {time.perf_counter()-t0:.2f}s ===")
        for r in tres.get("results", []):
            print(f"  - {r.get('title', '')[:75]} | {r.get('url', '')[:65]}")


if __name__ == "__main__":
    main()
