# Project Specification: OTT Watchlist & Buzz Agent (Telegram Bot)

## 1. Objective & Course Rubric Alignment
Build a simple, locally hosted **Agentic AI Telegram Bot** (accessed via `web.telegram.org` in Chrome) that recommends trending movies/TV series, verifies live OTT streaming availability (e.g., India / `IN`), and checks real-time web buzz/reviews—tasks a standalone LLM would hallucinate.

**Mandatory Course Requirements:**
1. **Explicit Multi-Turn Agent Loop:** Maintain full conversation history across iterations (`User Query → LLM → Tool Call → Tool Result → LLM → ... → Final Answer`) with a bounded `max_steps` (e.g., 6).
2. **Visible Reasoning Chain in UI:** Stream each step (LLM thought/decision, tool name, arguments, and tool result/error) live into Telegram—not just the final answer.
3. **4 Custom Tools (Minimum 3 Required):** Strict Pydantic/JSON schemas, clear docstrings, and helpful, actionable error messages so the LLM can self-correct.
4. **Submission-Ready Logging:** Automatically persist every run's full LLM conversation, tool calls, and tool results to `logs/run_<timestamp>.md` so it can be added directly to GitHub.
5. **Simplicity:** Reuse the local Python backend; use Telegram Long Polling (zero ngrok/webhooks required).

---

## 2. System Architecture

```text
[Chrome: web.telegram.org]
       │ (User sends message)
       ▼
[Telegram Bot API] ◄── Long Polling (python-telegram-bot) ──► [Local Python Backend]
                                                                    │
                                                        ┌───────────┴───────────┐
                                                        │  Explicit Agent Loop  │
                                                        │  (google-genai SDK)   │
                                                        └───────────┬───────────┘
                                                                    │
            ┌───────────────────────────┬───────────────────────────┼───────────────────────────┐
            ▼                           ▼                           ▼                           ▼
 [fetch_trending_titles]       [get_ott_providers]          [search_web_buzz]      [filter_and_rank_watchlist]
     (TMDB REST API)         (TMDB /watch/providers)   (Gemini + Google Search)    (Deterministic Python Math)
```

> **Critical Implementation Note (Gemini Tool Constraint):** The Gemini API does not allow mixing `google_search` grounding with custom function declarations in the *same* request. Wrapping a separate Gemini call with `google_search` enabled inside our custom Python tool `search_web_buzz` cleanly bypasses this limitation while keeping the main agent's multi-turn tool loop 100% explicit.

---

## 3. Custom Tool Specifications (Part 6: Schemas & Helpful Errors)

| Tool Name | Purpose | Inputs (Pydantic / JSON Schema) | Helpful Error Behavior |
| :--- | :--- | :--- | :--- |
| **`fetch_trending_titles`** | Pulls trending movies or TV shows from TMDB. | `media_type`: `"movie" \| "tv"`<br>`time_window`: `"day" \| "week"` (default `"week"`)<br>`limit`: `int` (1–10, default `5`) | If `media_type` is invalid (e.g., `"anime"` or `"series"`), return: `"Invalid media_type. Use 'movie' or 'tv'."` Handle HTTP timeouts/401s with clear retry/key hints. |
| **`get_ott_providers`** | Checks where a title is streaming in a region via TMDB `/watch/providers`. | `tmdb_id`: `int`<br>`media_type`: `"movie" \| "tv"`<br>`region`: `str` (ISO 3166-1, default `"IN"`) | If `tmdb_id` returns 404 or no providers exist for `region`, return: `"No streaming providers found for ID {id} in region '{region}'. It may still be in theaters or unavailable in this region."` |
| **`search_web_buzz`** | Runs a fast, grounded Gemini + Google Search call to fetch current audience buzz, critic sentiment, and Rotten Tomatoes/IMDb consensus. | `title`: `str`<br>`media_type`: `"movie" \| "tv"`<br>`year`: `Optional[str]` | If empty title or search fails, return: `"Could not retrieve web buzz for '{title}'. Proceed using TMDB rating/overview or retry with the exact title."` |
| **`filter_and_rank_watchlist`** | Deterministic Python scoring & filtering so the LLM never hallucinates ratings or platform matches. | `candidates`: `list[dict]` (title, rating, providers, buzz_summary)<br>`preferred_ott`: `Optional[str]` (e.g., `"Netflix"`)<br>`min_rating`: `float` (default `7.0`) | If `candidates` is empty or no title matches `preferred_ott` / `min_rating`, return a structured message listing the closest runner-up and available platforms so the agent can explain the gap to the user. |

---

## 4. Live Thinking-Trace UX in Telegram
To satisfy Requirement #2 cleanly in `web.telegram.org`:
1. On receiving a user message, immediately send a placeholder message: `🤖 Starting agent loop...`
2. As the loop executes, update that message in place using **`editMessageText`** (throttled to ~1 update/second to respect Telegram rate limits; optionally upgradeable to Bot API 9.5's `sendMessageDraft` for token streaming):
   ```text
   🧠 Agent Reasoning Trace:
   • Turn 1 → Calling fetch_trending_titles(media_type="tv", time_window="week") ✅ (5 titles)
   • Turn 2 → Calling get_ott_providers(tmdb_id=12345, region="IN") ✅ (Netflix)
   • Turn 3 → Calling search_web_buzz(title="...", media_type="tv") ✅ (Buzz fetched)
   • Turn 4 → Calling filter_and_rank_watchlist(preferred_ott="Netflix", min_rating=7.5) ✅
   ```
3. Once the loop terminates, send the **Final Recommendation** as a clean, formatted Markdown message (keeping the reasoning trace visible right above it for easy video recording).

---

## 5. Proposed Folder Structure

```text
S3-Assignment/
├── backend/
│   ├── main.py                 # Entrypoint: starts Telegram bot (long polling)
│   ├── config.py               # Loads env vars via pydantic-settings
│   ├── agent/
│   │   ├── loop.py             # Explicit multi-turn Gemini tool-calling loop
│   │   ├── prompts.py          # System prompt instructing step-by-step tool use
│   │   └── logger.py           # Exports full LLM trace to logs/run_<ts>.md
│   ├── tools/
│   │   ├── registry.py         # Tool schemas + dispatcher
│   │   ├── tmdb_tools.py       # fetch_trending_titles, get_ott_providers
│   │   ├── buzz_tool.py        # search_web_buzz (Gemini + Google Search)
│   │   └── ranker_tool.py      # filter_and_rank_watchlist
│   ├── bot/
│   │   └── telegram_handler.py # Message handler + live trace updater
│   ├── .env.example            # TELEGRAM_BOT_TOKEN, GEMINI_API_KEY, TMDB_API_KEY
│   └── requirements.txt        # google-genai, python-telegram-bot, httpx, pydantic
├── logs/                       # Auto-generated markdown logs for GitHub submission
└── README.md                   # Architecture, setup, and Example-to-Tool mapping table
```

---

## 6. Demo & Test Scenarios (For YouTube Video & README)
Include these 3 test prompts in `README.md` (with a table mapping each prompt to the exact tools invoked):
1. **Happy Path (Multi-Step):** *"What are the top trending TV shows this week on Netflix in India with a rating above 7.5, and what is the current web buzz?"*
2. **Error Recovery Path (Part 6 Showcase):** *"Find trending anime on Hotstar"* → triggers helpful validation error on `media_type` or empty OTT match, showing the agent self-correcting in Turn 2.
3. **Cross-Platform Comparison:** *"Compare the top 2 trending movies this week—where can I stream them in India and which one has better reviews?"*

---

## 7. Next Steps for Antigravity IDE
1. Initialize `backend/` with `google-genai`, `python-telegram-bot`, `httpx`, and `pydantic`.
2. Implement and unit-test the 4 tools in `backend/tools/` independently (including intentional invalid-input error tests).
3. Wire the explicit `while step < max_steps` loop in `backend/agent/loop.py` with full message history and markdown log export.
4. Connect `backend/bot/telegram_handler.py` with live `editMessageText` trace updates and test end-to-end via `web.telegram.org`.