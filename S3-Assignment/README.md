# OTT Watchlist & Buzz Agent (Telegram Bot + Python Backend)

A locally hosted **Agentic AI Telegram Bot** that recommends trending movies and TV shows, verifies live regional OTT streaming availability (default: India / `IN`), and pulls real-time critic/audience buzz—tasks a standalone LLM would hallucinate.

- **Try the Bot:** [https://t.me/ott_watchlist_agent_bot](https://t.me/ott_watchlist_agent_bot) (`@ott_watchlist_agent_bot`)
- **Demo Video:** [https://youtu.be/S0dLiX1odQI](https://youtu.be/S0dLiX1odQI)

---

## Course Rubric Alignment

| Requirement | How It's Implemented |
| :--- | :--- |
| **Explicit Multi-Turn Agent Loop** | Async non-streaming loop (`while step < max_steps`, `max_steps=8`) in [backend/agent/loop.py](backend/agent/loop.py) with intact `candidate.content` history preserving `thought_signature`, parallel `asyncio.gather` tool execution, automatic `429` fallback (`gemini-2.5-flash` → `gemini-2.5-flash-lite`), `MALFORMED_FUNCTION_CALL` synthesis recovery, and a fast `gemini-3.5-flash-lite` **Critic** verification step. |
| **Visible Reasoning Chain in UI** | Live throttled `editMessageText` in Telegram showing `⏳ → ✅` tool calls, search provider (`tavily` vs `duckduckgo_fallback`), **Critic** status (`Approved` / `Refined`), and collapsible `<blockquote expandable>` native Gemini thinking summaries whenever emitted. |
| **4 Custom Tools (≥3 required)** | Strict schemas (`list[CandidateItem]`) + actionable, self-correcting error messages across TMDB trending/regional discovery, TMDB watch providers, Tavily→DuckDuckGo web buzz/discovery, and deterministic watchlist ranking. |
| **Submission-Ready Logging** | Every run (including errors/max-step exits) is saved to `logs/run_<YYYYMMDD_HHMMSS_fff>.md` with mandatory secret redaction, anonymized `chat_id` hash, token counts, latencies, native thoughts, Critic verdict, and tool payloads. |
| **Simple Local Hosting** | Telegram **Long Polling** (`python-telegram-bot`)—zero ngrok or webhooks required. |

---

## Architecture

```text
[Telegram User: @ott_watchlist_agent_bot]
       │  ▲
       │  │ Long Polling (editMessageText + HTML cards)
       ▼  │
[backend/bot/telegram_handler.py]
       │
       │    [Local CLI: backend/cli.py] ────┐
       │    [FastAPI:   backend/api.py] ────┤
       ▼                                    ▼
┌──────────────────────────────────────────────────────────┐
│           Explicit Multi-Turn Agent Loop                 │
│   backend/agent/loop.py (max_steps=8, 4h TTL memory)     │
└────┬────────────┬───────────────┬───────────────┬────────┘
     │            │               │               │
     ▼            ▼               ▼               ▼
[fetch_trending] [get_ott_     [search_web_   [filter_and_rank_
 _titles]         providers]    buzz]          watchlist]
 (TMDB REST,      (TMDB /watch  (Tavily ->     (Deterministic
  pooled httpx)    /providers)   ddgs fallback  + OTT aliases)
                                 + flash-lite)
     │
     ├──► [Critic: gemini-3.5-flash-lite] (Verifies language, <=6m recency, OTT & card format)
     └────► [logs/run_*.md] (Secret-sanitized traces)
```

### Evidence-Backed Adjustments vs. Original [docs/SPEC.md](docs/SPEC.md)
Pre-build & Round-1 simulations (documented in [simulations/](simulations/README.md)) shaped the final implementation:
- **Web Search (`search_web_buzz`):** Gemini's native `google_search` grounding returned `429 RESOURCE_EXHAUSTED` on the Free API tier ([sim1_results.md](simulations/sim1_results.md)). Switched to **`tavily-python` primary** (catching all exceptions incl. HTTP `432`/`433`/`429` and `InvalidAPIKeyError`) with **automatic `ddgs` fallback** ([decision_web_search.md](simulations/decision_web_search.md), [sim3_results.md](simulations/sim3_results.md)), plus open `query` mode for parallel Turn-1 discovery.
- **TMDB Discovery, Reliability & Aliases:** Added per-event-loop pooled `httpx.AsyncClient` with 3 retries (eliminating transient `WinError 10054` SSL resets), `limit` up to `20`, India OTT alias normalization (`Hotstar` → `JioHotstar`, `Amazon Prime Video with Ads`, strict `flatrate` vs `rent`/`buy` separation) ([sim2_results.md](simulations/sim2_results.md)), and regional `/discover` filtering (`language` + `recent_months=6` + `watch_region=IN`) ([sim5_results.md](simulations/sim5_results.md)).
- **Agent Loop (`max_steps=8`) + Critic:** Uses non-streaming async `client.aio.models.generate_content()` per turn with parallel `asyncio.gather` tool execution, automatic `429` fallback (`gemini-2.5-flash` → `gemini-2.5-flash-lite`), `MALFORMED_FUNCTION_CALL` synthesis fallback, `gemini-3.5-flash-lite` Critic pass, and a 4-hour per-chat TTL memory store with `/reset`.

---

## Custom Tools Reference

| Tool Name | Purpose | Key Inputs | Helpful Self-Correction Behavior |
| :--- | :--- | :--- | :--- |
| **`fetch_trending_titles`** | Trending or recent regional OTT movies/TV from TMDB with mapped `genres`, `original_language`, `vote_count`, `release_date`, and short `overview`. | `media_type` (`"movie"` / `"tv"`), `time_window` (`"day"` / `"week"`), `limit` (`1–20`, default `10`), `language` (`Optional[str]`), `recent_months` (`Optional[int]`), `region` (default `"IN"`) | Passing `"anime"` returns a guided error instructing the LLM to fetch `"tv"` and filter `'Animation'` + `'ja'`. |
| **`get_ott_providers`** | Regional streaming (`flatrate`/`free`/`ads`) and `rent`/`buy` availability. | `tmdb_id` (`int`), `media_type`, `region` (default `"IN"`) | Validates `media_type` / ISO region (`"India"` → `"IN"`); handles `404` and empty regions clearly. |
| **`search_web_buzz`** | Live critic/audience buzz or open regional OTT web discovery (Aha, SunNXT, JioHotstar, etc.). | `title` (`str`), `media_type`, `year` (`Optional[str]`), `query` (`Optional[str]`) | Tavily primary → `ddgs` auto fallback (1 shorter-query retry) → `gemini-3.5-flash-lite` summary (raw snippet fallback if summarizer fails). |
| **`filter_and_rank_watchlist`** | Deterministic scoring & OTT alias filtering (no LLM math). | `candidates` (`list[CandidateItem]`), `preferred_ott` (`Optional[str]`), `min_rating` (`float`) | Strict `CandidateItem` schema; on zero matches, returns closest runner-up and available subscription platforms. |

---

## Example-to-Tool Mapping (Verified Runs)

Generated via `python -m backend.eval_demos` (see full commit-safe traces in `logs/`):

| Test Scenario | User Prompt | Tools Invoked | Turns / Time | Verified Trace Log |
| :--- | :--- | :--- | :--- | :--- |
| **Demo 1: Happy Path** | *"What are the top trending TV shows this week on Netflix in India with a rating above 7.5, and what is the current web buzz?"* | `fetch_trending_titles` → `get_ott_providers` (×3) → `search_web_buzz` (`tavily`, ×2) → `Critic (Refined)` | `4` / `12.09s` | [run_20261219_165047_771.md](logs/run_20261219_165047_771.md) |
| **Demo 1b: Follow-Up Memory** | *"Which single pick from your previous answer should I watch first if I want the highest buzz?"* | `search_web_buzz` (`tavily`, reused 4h TTL memory) → `Critic (Approved)` | `2` / `6.00s` | [run_20261219_165059_865.md](logs/run_20261219_165059_865.md) |
| **Demo 2: Error Recovery** | *"Find trending anime on Hotstar in India. First try fetching trending 'anime'..."* | `fetch_trending_titles("anime")` (⚠️ error) → `fetch_trending_titles("tv", 10)` + `search_web_buzz` → `get_ott_providers` (×2) → `search_web_buzz` | `5` / `12.82s` | [run_20261219_165105_869.md](logs/run_20261219_165105_869.md) |
| **Demo 3: Cross-Platform Comparison** | *"Compare the top 2 trending movies this week—where can I stream them in India and which one has better reviews?"* | `fetch_trending_titles("movie", 2)` → `get_ott_providers` (×2) → `search_web_buzz` (`tavily`, ×2) | `4` / `25.25s` | [run_20261219_161559_192.md](logs/run_20261219_161559_192.md) |
| **Demo 4: Regional Recent OTT** | *"I'm looking for a nice family entertainer Telugu or Kannada film which is recent (within last 6 months) and landed on India OTT platforms."* | Parallel `fetch_trending_titles(language="te", recent_months=6)` + `fetch_trending_titles(language="kn", recent_months=6)` + `search_web_buzz(query=...)` → `get_ott_providers` (×3) → `Critic (Approved)` | `3` / `8.92s` | [run_20261219_165233_376.md](logs/run_20261219_165233_376.md) |

---

## Setup Instructions

### 1. Create Virtual Environment & Install Dependencies
From the `S3-Assignment/` directory:
```powershell
python -m venv backend\.venv
.\backend\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
```

### 2. Configure API Keys
Copy the template and fill in your credentials (see [docs/SETUP_KEYS.md](docs/SETUP_KEYS.md) for step-by-step instructions):
```powershell
copy backend\.env.example backend\.env
```

Required / supported variables in `backend/.env`:
- `GEMINI_API_KEY` — Google AI Studio key (free tier works)
- `GEMINI_MAIN_MODEL` — default `gemini-2.5-flash` (also reads `GEMINI_MODEL` if set)
- `GEMINI_FAST_MODEL` — default `gemini-3.5-flash-lite` (used for buzz summarization)
- `TELEGRAM_BOT_TOKEN` — from `@BotFather`
- `TMDB_API_READ_ACCESS_TOKEN` *(preferred)* or `TMDB_API_KEY` — from The Movie Database
- `TAVILY_API_KEY` *(recommended; omits gracefully to `ddgs` fallback)* — from Tavily

---

## How to Start & Run

Run all commands from the **`S3-Assignment/`** root directory:

### Option 1: Start the Telegram Bot (Long Polling)
```powershell
.\backend\.venv\Scripts\python.exe -m backend.main
```
Then open **[https://t.me/ott_watchlist_agent_bot](https://t.me/ott_watchlist_agent_bot)** in Telegram / `web.telegram.org`.

**Bot Commands:**
- `/start` or `/help` — Welcome message and example prompts
- `/reset` — Clear the current chat's short-term memory (auto-expires after 4 hours)
- `/health` — Show active models, search mode, memory TTL, and active chat count

### Option 2: Interactive Local CLI (No Telegram Needed)
```powershell
.\backend\.venv\Scripts\python.exe -m backend.cli
```
Supports `/reset` and `/exit` with live turn-by-turn reasoning output.

### Option 3: Local FastAPI Server
```powershell
.\backend\.venv\Scripts\uvicorn.exe backend.api:app --reload --port 8000
```
Endpoints:
- `GET /health` — Server status, models, search provider, active chats
- `POST /chat` — `{"message": "...", "chat_id": "test-1"}`
- `POST /chat/stream` — Same payload, Server-Sent Events (SSE) live trace stream
- `POST /reset` — `{"chat_id": "test-1"}`

### Option 4: Run Automated Demo Evaluation
```powershell
.\backend\.venv\Scripts\python.exe -m backend.eval_demos
```

---

## Project Structure

```text
S3-Assignment/
├── backend/
│   ├── main.py                  # Telegram bot entrypoint (long polling)
│   ├── cli.py                   # Interactive local CLI runner
│   ├── api.py                   # FastAPI server (/health, /chat, /chat/stream, /reset)
│   ├── eval_demos.py            # Runs all 3 rubric demos + follow-up + /reset
│   ├── config.py                # CWD-independent pydantic-settings config
│   ├── .env.example             # Commit-safe env template
│   ├── requirements.txt         # Upper-bounded Python dependencies
│   ├── agent/                   # loop.py, memory.py, logger.py, prompts.py
│   ├── tools/                   # tmdb_tools.py, buzz_tool.py, ranker_tool.py, registry.py
│   └── bot/                     # telegram_handler.py, formatting.py
├── docs/                        # SPEC.md, IMPLEMENTATION_PLAN.md, SETUP_KEYS.md
├── simulations/                 # Pre-build verification scripts & results (Sim 1-4C)
├── logs/                        # Secret-sanitized run_<timestamp>.md traces
└── README.md
```

---

## Security Notes
- `.gitignore` excludes `.env`, `backend/.env`, `*.env` (except `.env.example`), and `backend/.venv/`.
- `backend/agent/logger.py` automatically redacts all configured secret values and credential patterns (`tvly-...`, `api_key=...`, `Bearer ...`, Telegram bot tokens) before writing any `logs/run_*.md` file.
