# Decision Record: `search_web_buzz` Provider Architecture

- **Date:** 2026-12-19
- **Status:** Finalized

## Problem
Simulation 1 proved Gemini's native `google_search` grounding returns `429 RESOURCE_EXHAUSTED` on both the S2 and S3 API keys because the consumer Google AI Pro membership does not grant API billing/tier entitlement (grounding quota is `0` on the Free API tier).

## Options Considered
| Option | Free Quota | Pros | Cons |
| :--- | :--- | :--- | :--- |
| Gemini native `google_search` (Tier 1) | 1,500 req/day (after billing) | Built-in | Requires billing / prepay balance |
| Serper | 2,500 one-time | Great Google SERP | Non-recurring |
| DuckDuckGo (`ddgs`) | Unlimited, keyless | Zero setup | Unofficial scraping; prone to rate limits |
| **Tavily** | **1,000 renewing credits/month** | Pre-cleaned, LLM-ready snippets | Monthly cap (HTTP 432/433) |

## Final Decision
1. **Primary:** `tavily-python` using `TAVILY_API_KEY`
2. **Automatic Fallback:** `ddgs` (maintained DuckDuckGo package — **not** deprecated `duckduckgo-search`)
3. **Summarizer:** `gemini-3.5-flash-lite` (fast, ~0.4–0.6s)
4. **Error Handling:** Catch **all** exceptions from Tavily (not only `429` — Tavily signals monthly quota exhaustion with HTTP `432` and usage cap with HTTP `433`).
5. **Trace Visibility:** Return `"provider": "tavily"` or `"provider": "duckduckgo_fallback"` in the tool result so the live Telegram reasoning trace displays which provider answered.
