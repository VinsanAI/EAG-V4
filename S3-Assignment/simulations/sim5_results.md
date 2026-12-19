# Simulation 5: Regional Indian OTT Discovery (`TMDB /discover` vs `Tavily`)

- **Date:** 2026-12-19
- **Trigger:** Round-1 Telegram testing ([run_20261219_162812_377.md](../logs/run_20261219_162812_377.md)) showed global `/trending/movie/week` returned 0 Telugu/Kannada films, and follow-up `"yeah sure"` hit `FinishReason.MALFORMED_FUNCTION_CALL` on `gemini-2.5-flash-lite` Turn 3.
- **Script:** [sim5_regional_ott_probe.py](sim5_regional_ott_probe.py)

---

## 1. Live Comparison Results (Last 6 Months: `2026-06-19` → `2026-12-19`, `watch_region=IN`)

| Source | Results | Examples | Strengths & Gaps |
| :--- | :--- | :--- | :--- |
| **TMDB `/discover/movie` (`te`)** | `20` | *DNK* (`2026-11-12`, Netflix), *ENE Repeat* (`2026-11-18`, Netflix), *Aadarsha Kutumbam House No 47* (`2026-10-30`, Netflix) | Exact dates & `IN` `flatrate`, but tiny `vote_count` (`3–8`) and misses regional-only OTTs (*Aha*, *SunNXT*, *ETV Win*). |
| **TMDB `/discover/movie` (`kn`)** | `12` | *Premada Oorali* (`2026-09-25`, Prime), *Spark* (Prime), *Ayogya 2* (Zee5), *City Lights* (Prime) | Exact dates & `IN` `flatrate`, but `0–6` TMDB votes. |
| **Tavily Open Web Discovery** | `4` | *"Lucky: The Superstar Brings Family Drama To JioHotstar"*, *"5 Best Feel Good Family OTT Movies You Should Watch In Telugu 2026"*, *"Telugu OTT Digital Rights Directory 2026"* | Captures *Aha / SunNXT / ETV Win / JioHotstar / Prime / Netflix* + family-entertainer tone & critic/audience buzz. |

---

## 2. Decisions Locked From Round-1 Testing + Sim 5
1. **Switch Main Model to `gemini-2.5-flash`** in `backend/.env` (stronger tool-calling reliability than `2.5-flash-lite`).
2. **Parallel Discovery (TMDB + Tavily):**
   - `fetch_trending_titles` supports `language` (`te`, `kn`, `hi`, `ta`, `ml`, `ja`, etc.) and `recent_months=6` via TMDB `/discover/{media_type}` (`primary_release_date.gte`, `watch_region=IN`, `with_watch_monetization_types=flatrate|free|ads`).
   - `search_web_buzz` supports an optional open `query` parameter so Turn 1 can run TMDB discovery + Tavily web discovery in parallel.
3. **Strict Schema + Recovery:** Use `candidates: list[CandidateItem]` in `filter_and_rank_watchlist` + `MALFORMED_FUNCTION_CALL` tool-less synthesis fallback in `loop.py`.
4. **Explicit Critic Step (`gemini-3.5-flash-lite`):** Fast post-draft verification pass checking language, recency (≤6m), genre/tone, and `IN` OTT accuracy against retrieved tool outputs, visible in the Telegram trace.
