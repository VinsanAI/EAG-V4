# Simulations & Pre-Build Evidence

This folder stores reproducible verification scripts and documented results run before (and during) building the S3 OTT Watchlist & Buzz Agent. **No secrets or `.env` files are stored here**—all artifacts are safe to commit.

| # | Simulation | Status | Findings |
| :--- | :--- | :--- | :--- |
| 1 | Gemini Model Probe, Multi-Turn Tool Loop & Grounded Search | ✅ Done | [sim1_results.md](sim1_results.md) — `gemini-2.5-flash` + `gemini-3.5-flash-lite` work cleanly (~1.9s total for 3-turn loop with parallel calls & error recovery). **`google_search` grounding returned `429 RESOURCE_EXHAUSTED` on both S2 and S3 `.env` keys.** |
| 2 | TMDB API Live Probe (`/trending`, `/watch/providers` for `IN`) | ✅ Done | [sim2_results.md](sim2_results.md) — Bearer token works (`0.20–0.29s` with Session). Confirmed `"JioHotstar"` & `"Amazon Prime Video with Ads"` naming, sparse `/reviews`, and need for connection pooling + retries (saw transient `WinError 10054`). |
| 3 | Web Search Probe (`tavily-python` → `ddgs` fallback + `gemini-3.5-flash-lite`) | ✅ Done | [sim3_results.md](sim3_results.md) — Tavily ~`1.3s` + summary ~`1.0–1.2s` (`2.3–2.5s` total). Forced bad-key failover caught `InvalidAPIKeyError` and switched to `ddgs` (`2.63s`). `ddgs` can intermittently throw `DDGSException: No results found.` (needs retry/graceful fallback). |
| 4 | Telegram Bot Connectivity & Live Thinking-Token UX | ✅ Done | [sim4_results.md](sim4_results.md) — `@ott_watchlist_agent_bot` verified via `getMe`. Live HTML `editMessageText` trace delivered in `5.80s` across 3 turns (parallel calls). Confirmed `gemini-2.5-flash` emits native `thought=True` tokens selectively (309 tokens on a reasoning puzzle, 0 on simple OTT lookups). |
| 5 | Regional Indian OTT Discovery (`TMDB /discover` vs `Tavily`) | ✅ Done | [sim5_results.md](sim5_results.md) — Proved `/discover/movie` returns 20 Telugu & 12 Kannada `IN` OTT titles in last 6m (but sparse `0–8` votes), while Tavily captures *Aha/SunNXT/JioHotstar* & family-entertainer buzz. Drives parallel Turn-1 TMDB+Tavily + `gemini-2.5-flash` + Critic step. |
| — | Web Search Architecture Decision | ✅ Finalized | [decision_web_search.md](decision_web_search.md) — Tavily primary + `ddgs` fallback. |
