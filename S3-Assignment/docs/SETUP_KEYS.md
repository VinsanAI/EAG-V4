# API Key Setup Guide (`SETUP_KEYS.md`)

This guide walks through generating all required API keys and tokens to run the **OTT Watchlist & Buzz Agent** locally.

---

## Quick Overview

| Environment Variable | Provider | Cost / Free Tier | Purpose |
| :--- | :--- | :--- | :--- |
| `TELEGRAM_BOT_TOKEN` | Telegram (`@BotFather`) | Free | Connects the local Python backend to your Telegram bot |
| `TMDB_API_KEY` | The Movie Database (TMDB) | Free (non-commercial) | Fetches trending titles and regional OTT streaming providers |
| `GEMINI_API_KEY` | Google AI Studio | Free tier available | Powers the multi-turn agent loop and tool calling |
| `TAVILY_API_KEY` | Tavily | 1,000 free credits/month | Primary web search tool for audience buzz & reviews (`ddgs` fallback requires no key) |

---

## 1. `TELEGRAM_BOT_TOKEN` (via `@BotFather`)

You can do this directly inside **Telegram Web** (`https://web.telegram.org`) or the Telegram mobile/desktop app:

1. Search for **`@BotFather`** (make sure it has the blue verified checkmark) and click **Start**.
2. Send the command:
   ```text
   /newbot
   ```
3. Enter a **display name** for your bot (e.g., `OTT Watchlist Agent`).
4. Enter a globally unique **username** that ends in `bot` (e.g., `ott_watchlist_agent_bot`).
5. BotFather will reply with your HTTP API token (format: `123456789:AAFD...`).
6. Copy that token into `TELEGRAM_BOT_TOKEN` in your `.env` file.

> **Tip:** If you ever need to view or revoke the token later, send `/mybots` to `@BotFather`, select your bot, and click **API Token**.

---

## 2. `TMDB_API_KEY` (via The Movie Database)

Complete these steps on a desktop browser:

1. Create an account at [themoviedb.org](https://www.themoviedb.org) and **verify your email address** before requesting a key (skipping verification can cause `401` errors).
2. Click your profile icon → **Settings** → **API** (left sidebar) → **Request an API Key**.
3. Select the **Developer** option (free for non-commercial use) and accept the terms.
4. Fill out the application form:
   * **Application Name:** e.g., `OTT Watchlist Agent`
   * **Application URL:** Your GitHub repository URL or `https://localhost`
   * **Application Summary:** e.g., *"Personal educational project to fetch trending movies/shows and OTT streaming availability."*
5. Submit the form. Approval is typically instant, and your API settings page will display two credentials:
   * **API Key (v3 auth):** A 32-character hex string passed as `?api_key=...`
   * **API Read Access Token (v4 auth):** A longer JWT string passed via `Authorization: Bearer <token>`
6. Copy the credential matching your backend's auth method into `TMDB_API_KEY` in your `.env` file.

---

## 3. `GEMINI_API_KEY` (via Google AI Studio)

> **Note:** A consumer **Google AI Pro** subscription does not grant Gemini Developer API billing entitlement. For this project, the free API tier is sufficient because web search is handled by Tavily + DuckDuckGo instead of Gemini's paid Search Grounding tool.

1. Go to [Google AI Studio](https://aistudio.google.com/apikey) and sign in with your Google account.
2. Click **Create API key**.
3. Select an existing Google Cloud project or create a new one.
4. Copy the generated key into `GEMINI_API_KEY` in your `.env` file.
5. *(Optional)* Monitor your free-tier rate limits anytime at [aistudio.google.com/rate-limit](https://aistudio.google.com/rate-limit).

---

## 4. `TAVILY_API_KEY` (via Tavily)

Tavily is the primary search engine for `search_web_buzz`. If your monthly credits run out or the key is omitted, the tool automatically falls back to keyless DuckDuckGo (`ddgs`).

1. Go to the Tavily Platform at [app.tavily.com](https://app.tavily.com).
2. **Sign up / Sign in** with your email (verify if prompted) or Google OAuth. No credit card is required, and new accounts include **1,000 free API credits/month**.
3. On the main **Dashboard**, locate the **API Keys** section.
4. Copy the default key generated for your account (starts with `tvly-`).
5. *(Optional)* To create a dedicated key for this project, click **`+`** next to **API Keys**, then set:
   * **Key Name:** e.g., `ott-watchlist-agent`
   * **Key Type:** **Development Key** (up to 100 req/min) or **Production Key** (up to 1,000 req/min)
   * **Monthly Limit:** Optional cap to control credit usage
6. Paste the key into `TAVILY_API_KEY` in your `.env` file.

---

## 5. Configure Your Local `.env` File

Create a `.env` file inside `backend/` (copy from `.env.example`) and populate your keys:

```env
TELEGRAM_BOT_TOKEN=your_telegram_bot_token_here
TMDB_API_KEY=your_tmdb_api_key_here
TMDB_API_READ_ACCESS_TOKEN=your_tmdb_read_access_token_here
GEMINI_API_KEY=your_gemini_api_key_here
GEMINI_MAIN_MODEL=gemini-2.5-flash
GEMINI_FAST_MODEL=gemini-3.5-flash-lite
TAVILY_API_KEY=tvly-your_tavily_api_key_here
```

> **Note:** Provide either `TMDB_API_READ_ACCESS_TOKEN` (preferred Bearer auth) or `TMDB_API_KEY` (v3 query-param auth). `TAVILY_API_KEY` is recommended; if omitted or exhausted, `search_web_buzz` automatically falls back to keyless DuckDuckGo (`ddgs`).

> **Security Reminder:** Never commit your `.env` file or real API keys to Git. Make sure `.env` is listed in your `.gitignore`.