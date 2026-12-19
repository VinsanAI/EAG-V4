# Implementation Plan: OTT Watchlist & Buzz Agent (S3 Assignment)

> Grounded in real, commit-safe pre-build simulations ([simulations/](../simulations/README.md)) and hardened with findings from an independent **Gemini Hydrogen (High)** architecture review (`Verdict: Go-with-Tweaks`).

---

## 1. Evidence-Backed Technology Decisions

| Component | Decision | Evidence & Review Hardening |
| :--- | :--- | :--- |
| **Python Runtime** | `S3-Assignment/backend/.venv` (Python `3.13.5`) | Isolated from S2; all dependencies installed. Pin upper major bounds in `backend/requirements.txt` (e.g., `google-genai>=3.9.0,<4.0.0`, `python-telegram-bot>=22.0,<23.0`, `ddgs>=9.0.0,<10.0.0`). |
| **Main Agent Model** | `gemini-2.5-flash` (`GEMINI_MAIN_MODEL`) | [sim1_results.md](../simulations/sim1_results.md): 3-turn loop + parallel calls in **`1.93s`**, error recovery in **`1.75s`**. Use **non-streaming** `await client.aio.models.generate_content(...)` per turn (faster & safer than streaming delta parts) with `HttpOptions(api_version="v1beta", timeout=30000)` and retry/backoff on transient `503`/`429`. |
| **Fast Summarizer Model** | `gemini-3.5-flash-lite` (`GEMINI_FAST_MODEL`) | [sim1_results.md](../simulations/sim1_results.md) & [sim3_results.md](../simulations/sim3_results.md): **`0.95–1.19s`** buzz summaries. Wrap in `try/except`: if summarization fails, return raw retrieved snippets instead of failing the tool call. |
| **Thought Signatures & Guards** | Append intact `resp.candidates[0].content` | [sim1_results.md](../simulations/sim1_results.md): Both models emit `thought_signature`. Guard `if not resp.candidates or not resp.candidates[0].content:` (log `finish_reason` cleanly on safety/malformed call). |
| **Web Search Engine** | `tavily-python` (primary) → `ddgs` (auto fallback) | [decision_web_search.md](../simulations/decision_web_search.md) & [sim3_results.md](../simulations/sim3_results.md): Native Gemini `google_search` returned `429` on Free tier. Run sync `TavilyClient.search()` & `DDGS().text()` via `asyncio.to_thread()` + `asyncio.wait_for(..., timeout=12.0)` so parallel calls never block the event loop. Catch **all** Tavily exceptions (incl. HTTP `432`/`433`/`429`, `InvalidAPIKeyError`). Skip Tavily immediately if key is missing/placeholder. Retry `ddgs` once with a shorter query on `DDGSException`. |
| **TMDB Client** | Pooled `httpx.AsyncClient` + 3 retries | [sim2_results.md](../simulations/sim2_results.md): Bearer token auth (`0.20–0.29s`); eliminated transient `WinError 10054`. Manage `AsyncClient` lifecycle safely per running event loop (FastAPI `lifespan` / PTB `post_shutdown` / CLI `try...finally aclose()`), retrying on `httpx.TransportError` and `429`/`5xx`. |
| **OTT Matching (`IN`)** | Strict `flatrate` vs `rent`/`buy` + alias map | [sim2_results.md](../simulations/sim2_results.md): Normalize `"jiohotstar"`/`"hotstar"`/`"disney+ hotstar"`, `"prime"`/`"amazon prime video"` (never confuse with `"Amazon Video"` rent/buy), `"apple tv+"` (not `"Apple TV Store"`), `"zee5"`, `"sony liv"`/`"sonyliv"`, `"crunchyroll"`. Capture `free`/`ads` buckets too. |
| **Chat Memory** | Per-chat history, **4-hour TTL**, `/reset` | Per-`chat_id` `asyncio.Lock`. Work on a copy during each run and commit **only** after a valid final response. Strip noisy TMDB fields (`poster_path`, `backdrop_path`). Trim oldest complete `user → final_model` turn pairs on size cap (never slice between `function_call` and `function_response`). Opportunistically prune expired chats on `get`/`set`. |
| **Config Loading** | CWD-independent `pydantic-settings` | Resolve `.env` via `Path(__file__).resolve().parent / ".env"` (fallback to repo root `.env`). Support `AliasChoices("TMDB_API_KEY", "TMBD_API_KEY")` and `AliasChoices("TMDB_API_READ_ACCESS_TOKEN", "TMBD_API_READ_ACCESS_TOKEN")`. Treat `"your_..._here"` placeholders as unset. |
| **Local Testing** | CLI (`backend.cli`) + FastAPI (`backend.api`) + `backend.eval_demos` | Standardize on `backend.*` imports launched from `S3-Assignment/`. Share one async `loop.py` with an `on_event` callback across Telegram, CLI, and FastAPI (incl. `/health`, `/chat`, optional SSE `/chat/stream`, `/reset`). Reuse S2's `CORSMiddleware` and `benchmark.py` pattern. |
| **Telegram Bot** | `python-telegram-bot` long polling (`@ott_watchlist_agent_bot`) | [sim4_results.md](../simulations/sim4_results.md): Send `ChatAction.TYPING`, throttled `editMessageText` (~1/sec) with `RetryAfter` handling, live `⏳ → ✅` actions + search `provider` (`tavily` vs `duckduckgo_fallback`). **Never raw-slice compiled HTML**—truncate raw strings *before* escaping/wrapping, split long final answers on `\n\n` into ≤3,800-char chunks before HTML conversion, and fall back to plain text on `BadRequest` entity-parse errors. Hide `thought chunks` label when `0`; render `<blockquote expandable>` only when `thought=True` text is emitted. Support `/start`, `/help`, `/reset`, `/health`. |
| **Submission Logging** | `logs/run_YYYYMMDD_HHMMSS_fff.md` | Write inside `try...finally` (even on failures/max-step exits). Mandatory `sanitize_secrets()` redacts all configured env secrets + `tvly-[A-Za-z0-9_-]+`, `api_key=[^&\s]+`, and `Bearer\s+\S+`. Log: ISO timestamp, channel, anonymized `chat_id` hash, models, per-turn latency, `usage_metadata` token counts, `has_thought_signature` bool, native thoughts (when emitted), tool args/results, and search `provider` + `fallback_reason`. |

---

## 2. Folder Structure

```text
S3-Assignment/
├── .gitignore                   # Protects .env, backend/.env, .venv/, __pycache__/
├── docs/
│   ├── SPEC.md                  # Original spec (keep drift noted in README.md)
│   ├── IMPLEMENTATION_PLAN.md   # This hardened plan
│   └── SETUP_KEYS.md            # Step-by-step API key guide (no secrets)
├── simulations/                 # Commit-safe verification scripts & evidence (Sim 1-4C)
├── logs/                        # Auto-generated, secret-sanitized run_*.md submission traces
├── backend/
│   ├── .env                     # Active local secrets (ignored by git)
│   ├── .env.example             # Commit-safe template
│   ├── requirements.txt         # Upper-bounded dependencies
│   ├── __init__.py
│   ├── config.py                # CWD-independent pydantic-settings + placeholder checks
│   ├── main.py                  # Entrypoint: python -m backend.main (Telegram long polling)
│   ├── cli.py                   # Entrypoint: python -m backend.cli (interactive local runner)
│   ├── api.py                   # Entrypoint: uvicorn backend.api:app --reload (FastAPI)
│   ├── eval_demos.py            # Automated dry-run of 3 SPEC demos + follow-up + /reset
│   ├── agent/
│   │   ├── __init__.py
│   │   ├── prompts.py           # Card-formatted Telegram UX, India/OTT & truthfulness rules
│   │   ├── memory.py            # Per-chat 4h TTL store + asyncio.Lock + safe turn-pair trimming
│   │   ├── logger.py            # Secret-sanitized markdown exporter (try/finally)
│   │   └── loop.py              # Explicit async non-streaming multi-turn loop (max_steps=8)
│   ├── tools/
│   │   ├── __init__.py
│   │   ├── registry.py          # Tool declarations + async dispatcher + trace formatter
│   │   ├── tmdb_tools.py        # fetch_trending_titles, get_ott_providers (per-loop httpx + retries)
│   │   ├── buzz_tool.py         # search_web_buzz (to_thread Tavily -> ddgs + aio flash-lite)
│   │   └── ranker_tool.py       # filter_and_rank_watchlist (CandidateItem + strict OTT aliases)
│   └── bot/
│       ├── __init__.py
│       ├── formatting.py        # markdown_to_telegram_html() + safe chunk splitter
│       └── telegram_handler.py  # Typing action, live trace edits, RetryAfter, /start /help /reset /health
└── README.md                    # Added after implementation (architecture + Example-to-Tool table)
```

---

## 3. Custom Tools Contract (4 Tools, Strict Schemas & Self-Correcting Errors)

1. **`fetch_trending_titles(media_type: str, time_window: str = "week", limit: int = 10)`**
   - Keep `media_type: str` (not `Literal`) in the tool schema so Gemini can attempt `"anime"` on Demo #2 and demonstrate real error recovery.
   - Validate `media_type in ("movie", "tv")`, `time_window in ("day", "week")`, clamp `limit` to `1–20` (default `10`).
   - Return lean, useful fields per title: `tmdb_id`, `title`, `media_type`, `rating`, `vote_count`, `release_date` / `first_air_date`, `original_language`, mapped `genres` (e.g., `16 → "Animation"`), and short `overview` (≤200 chars). Drop noisy fields (`poster_path`, `backdrop_path`).
   - **Helpful Error:** Invalid `media_type` (e.g., `"anime"`) → `{"error": "Invalid media_type '<x>'. Use 'movie' or 'tv'. For anime, fetch 'tv' and inspect titles with genre 'Animation' and original_language 'ja'."}`

2. **`get_ott_providers(tmdb_id: int, media_type: str, region: str = "IN")`**
   - Validate `media_type in ("movie", "tv")`, `tmdb_id > 0`, and 2-letter uppercase `region` (auto-map `"india"` → `"IN"`).
   - Call `/{media_type}/{tmdb_id}/watch/providers` via per-loop pooled `httpx.AsyncClient` (3 retries).
   - Return structured `flatrate`, `free`, `ads`, `rent`, `buy`, and TMDB `link`.
   - **Helpful Error:** `404` or empty region → `{"error": "No streaming providers found for ID <id> in region '<region>'. It may still be in theaters or unavailable in this region."}`

3. **`search_web_buzz(title: str, media_type: str, year: str | None = None)`**
   - Reject empty `title` cleanly.
   - **Primary:** `await asyncio.wait_for(asyncio.to_thread(tavily_search, ...), timeout=12.0)` (skip immediately if `TAVILY_API_KEY` is missing or placeholder).
   - **Error Handling:** `except Exception as exc:` catches `InvalidAPIKeyError`, `429`, `432` (monthly quota), `433` (usage cap), timeouts, and empty results.
   - **Fallback:** `await asyncio.wait_for(asyncio.to_thread(ddgs_search, ...), timeout=12.0)` with 1 retry using shorter query `"{title} reviews Rotten Tomatoes"`.
   - **Summarizer:** `await client.aio.models.generate_content(model=FAST_MODEL, ...)` wrapped in `try/except` (returns raw snippets if summarizer fails).
   - **Output:** `{"provider": "tavily" | "duckduckgo_fallback", "fallback_reason": str | None, "summary": str, "sources": list[dict]}`. If both fail, returns a helpful error instructing the agent to proceed using TMDB rating/overview.

4. **`filter_and_rank_watchlist(candidates: list[CandidateItem], preferred_ott: str | None = None, min_rating: float = 7.0)`**
   - Define explicit Pydantic `CandidateItem` schema (`title`, `tmdb_id`, `rating`, `providers`, `rent_buy_providers`, `buzz_summary`) **plus** defensive runtime coercion (`str | list | dict` for providers, `float | int | str` for rating).
   - Match `flatrate` strictly separately from `rent`/`buy`; strip trailing `"india"` suffixes before alias matching.
   - **Helpful Error:** Empty match returns structured message listing closest runner-up and available platforms so the agent explains the gap truthfully (never mislabeling non-anime as anime).

---

## 4. Explicit Agent Loop, Telegram Formatting & Guardrails

- **Non-streaming async loop (`max_steps = 8`):**
  - Each turn calls `await client.aio.models.generate_content(...)` with retry/backoff on transient `503`/`429`.
  - Appends intact `resp.candidates[0].content` directly to working history.
  - Emits structured `on_event` callbacks (`turn_start`, `thought`, `tool_start`, `tool_done`, `final`, `error`) to Telegram / CLI / FastAPI.
  - Executes all `function_call` parts in a turn concurrently via `asyncio.gather`, returning all `Part.from_function_response(...)` parts in one `user` turn.
  - **Max-steps safety:** If `step == max_steps` and `function_call`s remain, drop the unpaired `model` turn (or execute & respond) and run one final **tool-less** synthesis call so the user gets a real answer and `user → model` history stays valid.
- **Telegram card formatting (`prompts.py` + `formatting.py`):**
  - Enforce spaced cards with blank lines between titles/sections:
    ```text
    🏆 Top Pick: Tulsa King (TMDB 8.3)
    📺 Watch on: JioHotstar (IN)
    🔥 Buzz: 90% critic / 85% audience — punchy 40-min episodes
    ✅ Why: Best fit for 120 mins tonight
    ```
  - Write `90% critic / 85% audience` (not `90/85`) to prevent Telegram phone-number auto-linking; wrap TMDB IDs in `<code>`.
  - Fix `markdown_to_telegram_html()`: avoid cross-paragraph `**` matching, support parentheses inside markdown URLs, split long responses at `\n\n` before HTML conversion, and fall back to plain text on Telegram `BadRequest`.
  - Hide `thought chunks` label when `0`.

---

## 5. Build & Verification Sequence

1. Tighten upper bounds in `backend/requirements.txt` (verify installed versions match).
2. Implement `config.py`, `tools/`, `agent/`, `bot/`, `cli.py`, `api.py`, `main.py`, and `eval_demos.py`.
3. **Local Dry-Run (`python -m backend.eval_demos`):** Run all 3 `SPEC.md` demos + follow-up turn + `/reset`:
   - *Demo 1 (Happy Path):* Trending TV shows on Netflix in India with rating > 7.5 + current web buzz.
   - *Demo 2 (Error Recovery):* *"Find trending anime on Hotstar"* → `media_type` validation error → self-corrects → truthfully reports matches/gaps.
   - *Demo 3 (Cross-Platform Comparison):* Compare top 2 trending movies this week (where to stream in India + reviews).
   - Inspect generated `logs/run_*.md` files (verify secret sanitization & full trace metadata).
4. **Live Telegram Test (`python -m backend.main`):** Verify live `⏳ → ✅` trace updates, `provider: tavily`, spaced HTML cards, follow-up memory, `/reset`, and `/health` in `web.telegram.org`.
5. **Final `README.md`:** Architecture overview, setup instructions, Example-to-Tool mapping table, and note on evidence-backed changes vs. original `SPEC.md` (`tavily`/`ddgs`, `limit=10..20`, `max_steps=8`).
6. **Git Commit Reminder:** Repo root is `D:/Santosh_learning/EAG-V4`—stage only `S3-Assignment/` files (avoiding S2's untracked 111 MB `.mp4`).

---

## 6. Post-Round-1 Testing Improvements (Logged in [sim5_results.md](../simulations/sim5_results.md))

1. **Main Model → `gemini-2.5-flash`:** Set `GEMINI_MAIN_MODEL=gemini-2.5-flash` in `backend/.env` (eliminates `2.5-flash-lite` `MALFORMED_FUNCTION_CALL` observed in `logs/run_20261219_162812_377.md`).
2. **Regional + Recent (≤6 Months) TMDB Discovery:** `fetch_trending_titles` supports optional `language` (`te`, `kn`, `hi`, `ta`, `ml`, `ja`, etc.) and `recent_months=6`, switching to TMDB `/discover/{media_type}` with `primary_release_date.gte` (6 months ago), `watch_region=IN`, and `with_watch_monetization_types=flatrate|free|ads`.
3. **Parallel Web Discovery (`search_web_buzz`):** Added optional `query` parameter so Turn 1 can fire TMDB `/discover` + Tavily web discovery in parallel (`asyncio.gather`) to capture regional OTTs (*Aha*, *SunNXT*, *ETV Win*) and family-entertainer sentiment.
4. **Strict Schema + Synthesis Recovery:** `filter_and_rank_watchlist` uses `candidates: list[CandidateItem]`, and `loop.py` recovers gracefully from any `MALFORMED_FUNCTION_CALL` via tool-less synthesis.
5. **Explicit Critic Step (`gemini-3.5-flash-lite`):** Before sending the final answer, a fast `critic` pass checks the draft against user constraints (language, recency ≤6m, genre/tone, `IN` OTT accuracy) and retrieved tool facts, emitting a visible `Critic check` step in the Telegram trace and log file.
