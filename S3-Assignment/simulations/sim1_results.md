# Simulation 1: Gemini Model Probe, Multi-Turn Tool Loop & Grounded Search

- **Date:** 2026-12-19
- **Environment:** Python `3.13.5`, `google-genai 3.9.0` (from `S2-Assignment/backend/.venv`), `api_version="v1beta"`
- **Secret Handling:** `GEMINI_API_KEY` loaded from `S2-Assignment/backend/.env` at runtime; zero credentials logged or committed.
- **Configured S2 `GEMINI_MODEL`:** `gemini-2.5-flash-lite`
- **Scripts:**
  - [sim1_model_probe.py](sim1_model_probe.py)
  - [sim1_gemini_multiturn.py](sim1_gemini_multiturn.py)

---

## 1. Model Capability Probe Results

| Model | Plain Call | Function Calling | `google_search` Grounding | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `gemini-3.5-flash-lite` | ✅ `0.60s` | ✅ `0.42s` | ❌ `429 RESOURCE_EXHAUSTED` (`0.16s`) | Fast & reliable for tool/text calls |
| `gemini-2.5-flash` | ✅ `0.72s` | ✅ `0.39s` | ❌ `429 RESOURCE_EXHAUSTED` (`0.16s`) | Fast & reliable for main agent loop |
| `gemini-3.5-flash` | ❌ `503 UNAVAILABLE` (`1.45s`) | ❌ `503 UNAVAILABLE` (`0.79s`) | ❌ `429 RESOURCE_EXHAUSTED` (`0.16s`) | Also hit `504 DEADLINE_EXCEEDED` (`24.37s`) on an earlier multi-turn run |

---

## 2. Multi-Turn Tool Loop & Error Recovery Results

### A. `gemini-2.5-flash` (`ThinkingConfig(include_thoughts=True)`)
- **Turn 1 (`0.73s`):** `thoughts=0`, `fn_calls=1`, `thought_sigs=1` → `fetch_trending_titles({'media_type': 'tv', 'time_window': 'week'})`
- **Turn 2 (`0.51s`):** `thoughts=0`, `fn_calls=2` (**parallel!**), `thought_sigs=1`
  - `get_ott_providers({'tmdb_id': 95396, 'region': 'IN', 'media_type': 'tv'})`
  - `get_ott_providers({'tmdb_id': 100088, 'region': 'IN', 'media_type': 'tv'})`
- **Turn 3 (`0.67s`):** `fn_calls=0`, `text_parts=1`, `thought_sigs=1` → Final summary returned.
- **Total elapsed:** **`1.93s`**

### B. Error Recovery (`gemini-2.5-flash`)
- **Turn 1 (`0.50s`):** `fetch_trending_titles({'media_type': 'anime', 'time_window': 'week'})` → `{'error': "Invalid media_type. Use 'movie' or 'tv'."}`
- **Turn 2 (`0.49s`):** Self-corrected → `fetch_trending_titles({'media_type': 'tv', 'time_window': 'week'})` → returned 2 mock shows.
- **Turn 3 (`0.76s`):** Explained the error and presented the self-corrected results.
- **Total elapsed:** **`1.75s`**

### C. `gemini-3.5-flash-lite` (`thinking=False`)
- **Turn 1 (`0.42s`):** `fetch_trending_titles({'media_type': 'tv', 'time_window': 'week'})`
- **Turn 2 (`0.87s`):** 2 parallel `get_ott_providers` calls.
- **Turn 3 (`0.57s`):** Final summary returned.
- **Total elapsed:** **`1.86s`**

---

## 3. Critical Findings & Design Adjustments

1. **Built-in `google_search` grounding is quota-blocked (`429 RESOURCE_EXHAUSTED`)** on **both** the S2 `.env` key and the new S3 `.env` key across *all* tested models (`gemini-3.5-flash-lite`, `gemini-2.5-flash`, `gemini-3.5-flash`).
   - **Impact:** We cannot rely on Gemini's built-in `google_search` tool for `search_web_buzz` unless billing/quota is enabled on the Google AI Studio key.
   - **Options for `search_web_buzz`:**
     - **Option A (Recommended, Free API Key):** Use **Tavily Search API** (1,000 free searches/month, built for AI agents) + summarize with `gemini-3.5-flash-lite`.
     - **Option B (Free, No Key Required):** Use **DuckDuckGo (`ddgs` / `duckduckgo-search`)** or **TMDB `/reviews` endpoint** (already included with `TMDB_API_KEY`!) + summarize with `gemini-3.5-flash-lite`.
     - **Option C (Paid/Billing):** Enable billing on your Google AI Studio key so `google_search` grounding works.
2. **Model Choice Adjustment:**
   - Use **`gemini-2.5-flash`** (reliable, ~`1.93s` for 3 turns) as the default main agent model instead of `gemini-3.5-flash` (which hit transient `503`/`504` errors today), with `gemini-3.5-flash` configurable via `GEMINI_MAIN_MODEL` env var.
   - Use **`gemini-3.5-flash-lite`** (`~0.4–0.6s`) for parallel buzz summarization / helper calls.
3. **Thought Signatures:**
   - Both `gemini-2.5-flash` and `gemini-3.5-flash-lite` emit `thought_signature` on parts (`thought_sigs=1`). Always append the raw `candidate.content` object to conversation history (never reconstruct only text/function_call parts) to preserve thought signatures cleanly.
4. **Parallel Tool Calling Confirmed:**
   - Both models naturally batch multiple `get_ott_providers` calls into a single turn. Our explicit agent loop must iterate over all `function_call` parts in a turn and send all `function_response` parts back together.
