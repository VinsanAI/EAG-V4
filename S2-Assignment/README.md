# Page-to-Action & Summary Assistant (Chrome Extension + Gemini Agent)

A Manifest V3 Chrome Extension with a Side Panel UI backed by a **Python (FastAPI)** agent powered by **Google Gemini**. It summarizes any webpage, selected text, or picked page section and extracts structured action items in real time.

## Features
- **3 Trigger Modes:**
  - **Selected Text:** Highlight text and click **Analyze Page / Selection** or right-click → **Summarize & Extract Actions**.
  - **Whole Page:** Automatically extracts `document.body.innerText` when no text is selected.
  - **Pick Section:** Hover-highlight any block on a webpage and click to analyze just that section.
- **Streaming + Agent Thinking:** Streams Gemini's thinking tokens live into a collapsible **Agent Thinking** box while streaming the structured JSON output.
- **Strict JSON Schema + Single-Retry:** Validates output against `PageAnalysisResponse` (Pydantic) and automatically retries once with the validation error message if schema validation fails.
- **Interactive Checklist & Markdown Export:** Check off action items in the Side Panel or click **Copy Markdown** to paste into Notion, Slack, or email.

---

## Setup & Run

### 1. Backend (FastAPI)
```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```
Add your `GEMINI_API_KEY` and `GEMINI_MODEL` in `backend\.env`, then start the server:
```powershell
uvicorn main:app --reload --port 8000
```

### 2. Chrome Extension
1. Open `chrome://extensions/` in Chrome.
2. Enable **Developer mode** (top right).
3. Click **Load unpacked** and select the `extension/` folder.

---

## Baseline Benchmark Results

Run `python benchmark.py` inside `backend/` to benchmark models on 4 baseline tasks (meeting notes, GitHub issue, release notes, client email):

| Model | Success Rate | Valid-JSON Rate | Avg Latency | Est. Cost |
|---|---|---|---|---|
| `gemini-3.5-flash` | 4/4 (100%) | 4/4 (100%) | 4.99s | Free tier / ~$0.00 |
| `gemini-3.8-flash` | 4/4 (100%) | 4/4 (100%) | 39.84s | Free tier / ~$0.00 |
| `gemini-3.5-flash-lite` | 4/4 (100%) | 4/4 (100%) | 0.96s | Free tier / ~$0.00 |

*(Re-run `python benchmark.py` with `v1beta` and your preferred `3.5`/`3.8` models to update this table.)*

---

## Demo Video
- YouTube Demo: `<Add your YouTube link here>`
