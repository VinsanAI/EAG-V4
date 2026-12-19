# Simulation 2: TMDB Live API Probe (India / `IN`)

- **Date:** 2026-12-19
- **Auth Mode:** Bearer Read Access Token (`TMBD_API_READ_ACCESS_TOKEN` loaded from `.env`; zero secrets printed)
- **Script:** [sim2_tmdb_probe.py](sim2_tmdb_probe.py)

---

## 1. Key Results

### Trending TV (`GET /trending/tv/week`) — `HTTP 200` (`0.86s`, 20 titles/page)
| TMDB ID | Title | Rating | `IN` Flatrate | `IN` Rent/Buy | Reviews |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `337372` | Eshref Tek | `8.7` | — | — | `0` |
| `259909` | Dexter: Resurrection | `8.5` | `Amazon Prime Video`, `Amazon Prime Video with Ads` | — | `3` |
| `256726` | Tantara | `7.8` | `Netflix` | — | `0` |
| `153312` | Tulsa King | `8.3` | `JioHotstar` | — | `3` |
| `296244` | Frisco King | `8.8` | — | — | `0` |
| `289729` | Unaccustomed Earth | `5.8` | `Netflix` | — | `0` |

### Trending Movies (`GET /trending/movie/week`) — `HTTP 200` (`0.29s`, 20 titles/page)
| TMDB ID | Title | Rating | `IN` Flatrate | `IN` Rent/Buy | Reviews |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `1003596` | Avengers: Doomsday | `6.7` | — | — | `8` |
| `1170608` | Dune: Part Three | `7.3` | — | — | `2` |
| `940009` | Ray Gunn | `8.0` | `Netflix` | — | `1` |
| `969681` | Spider-Man: Brand New Day | `8.41` | `Netflix` | Rent: `Apple TV Store`, `Zee5`, `Amazon Video`; Buy: `Apple TV Store` | `20` |
| `1286656` | I Play Rocky | `8.12` | — | — | `5` |
| `1623160` | Proxies | `7.93` | `Netflix` | — | `0` |

### Discover Anime Probe (`GET /discover/tv?with_genres=16&with_original_language=ja`) — `HTTP 200` (`0.29s`)
- Returned 20 titles (top 3: *Doraemon*, *Chibi Maruko-chan*, *Pokémon*, none with `IN` flatrate in this sample).

### Invalid ID Error Probe (`GET /tv/999999999/watch/providers`) — `HTTP 404` (`0.29s`)
- Message: `"The resource you requested could not be found."`

---

## 2. Design Takeaways from Live TMDB Data

1. **Use Connection Pooling + Retries:** First run without `requests.Session()` hit a transient SSL `ConnectionResetError(10054)` on Windows. Switching to `requests.Session()` (or `httpx.AsyncClient`) with 3 retries eliminated it completely and dropped per-call latency from `~0.85s` down to **`~0.20–0.29s`**.
2. **Exact `IN` Provider Names Confirmed:**
   - `"Hotstar"` is returned as **`"JioHotstar"`** → `filter_and_rank_watchlist` must map aliases (`hotstar` → `jiohotstar`, `prime` → `amazon prime video`, etc.) with case-insensitive matching.
   - Prime appears as **both** `"Amazon Prime Video"` and `"Amazon Prime Video with Ads"`.
   - Movies also have separate `rent` and `buy` lists (e.g., `Apple TV Store`, `Zee5`, `Amazon Video`).
3. **TMDB Reviews Availability Is Sparse for New/Trending Titles:** Many trending titles have `reviews=0`, so `TMDB /reviews` alone is helpful as a **supplement/fallback** rather than the sole source for web buzz.
4. **`.env` Key Spelling Note:** Current root `.env` uses `TMBD_API_KEY`, `TMBD_API_READ_ACCESS_TOKEN`, and `TELEGRAM_BIT_NAME` (minor typos for `TMDB_` / `BOT`). We should normalize them when moving to `backend/.env` (or support both during transition).
