# Simulation 3: Web Search Probe (`tavily-python` → `ddgs` Fallback + `gemini-3.5-flash-lite`)

- **Date:** 2026-12-19
- **Environment:** `S3-Assignment/backend/.venv` (Python `3.13.5`, `tavily-python`, `ddgs`, `google-genai`, `python-dotenv`)
- **Secret Handling:** `TAVILY_API_KEY` and `GEMINI_API_KEY` loaded from `.env`; zero secrets printed or committed.
- **Script:** [sim3_web_search_probe.py](sim3_web_search_probe.py)

---

## 1. Benchmark & Latency Results

| Title | Provider | Results | Search Time | Summary Time (`gemini-3.5-flash-lite`) | Total | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| *Dexter: Resurrection* | `tavily` | `4` | **`1.33s`** | `0.95s` | **`2.28s`** | ✅ Rich IMDb/ScreenRant snippets (RT 90% critic, 85% audience) |
| *Dexter: Resurrection* | `duckduckgo_direct` (`ddgs`) | `0` | — | — | — | ❌ `DDGSException: No results found.` (intermittent) |
| *Spider-Man: Brand New Day* | `tavily` | `4` | **`1.27s`** | `1.19s` | **`2.46s`** | ✅ Rich critic & audience snippets (RT 91% critic, 97–98% audience, IMDb 8.2) |
| *Spider-Man: Brand New Day* | `duckduckgo_direct` (`ddgs`) | `4` | `4.29s` | — | `4.29s` | ✅ Rotten Tomatoes URLs returned |
| *Dexter: Resurrection* *(forced bad key)* | `duckduckgo_fallback` | `4` | `2.63s` | — | **`3.25s`** | ✅ Caught `InvalidAPIKeyError`, cleanly fell back to `ddgs` |

---

## 2. Key Findings for Implementation

1. **Tavily is ~2–3x faster and dramatically more reliable than `ddgs`** (`~1.3s` vs `2.6–4.3s`, zero empty-result exceptions).
2. **`ddgs` can intermittently throw `DDGSException: No results found.`** even on valid queries (it failed once on *Dexter: Resurrection*, then succeeded on the very next call during the failover test).
   - **Design fix:** Inside the `ddgs` fallback, wrap the call in `try/except Exception`, optionally retry once with a shorter query (`"{title} reviews Rotten Tomatoes"`), and if both Tavily and `ddgs` fail, return a structured helpful error message (plus optional TMDB `/reviews` count/hint) so the agent never crashes.
3. **Catch ALL exceptions from Tavily** (as planned): `tavily-python` raises typed errors like `InvalidAPIKeyError` (and HTTP `432` / `433` for monthly quota exhaustion / usage cap, plus `429`). Using `except Exception as exc:` cleanly triggers failover and logs `fallback_reason`.
4. **End-to-end `search_web_buzz` latency is ~`2.3–2.5s` per title** (Tavily `1.3s` + `gemini-3.5-flash-lite` summary `1.0–1.2s`). Because Gemini batches multiple tool calls in a single turn, running them concurrently with `asyncio.gather` keeps even 4 buzz checks under ~`3–4s` total!
5. **Trace Visibility Works Cleanly:** Returning `{"provider": "tavily" | "duckduckgo_fallback", "fallback_reason": ..., "summary": ..., "sources": [...]}` lets the live Telegram trace clearly show which engine answered.
