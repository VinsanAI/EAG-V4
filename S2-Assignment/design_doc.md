# Design Document: Page-to-Action & Summary Assistant

## 1. Overview
A lightweight, high-utility Chrome Extension (Manifest V3) backed by a **Python (FastAPI)** agent powered by **Google Gemini**. It reads any webpage, selected text, or picked page section and returns a **strictly structured JSON response** containing a TL;DR, a dynamic list of key points (scaled to content length), and actionable next steps.

---

## 2. Triggering & Extraction Modes
Users can trigger the agent in three ways:
1. **Selected Text (Auto-detected or Context Menu):**
   - Highlight text on any page → right-click **"Summarize & Extract Actions"**, *or* open the Side Panel and click **Analyze** (auto-detects `window.getSelection()`).
2. **Whole Page:**
   - If no text is selected, clicking **Analyze** extracts `document.body.innerText` along with the page title and URL.
3. **Specific Page Section ("Pick Section" Mode):**
   - Clicking **Pick Section** in the Side Panel activates a lightweight hover highlighter on the active tab. Clicking any block (`<article>`, `<section>`, `<div>`, email thread, etc.) extracts only that element's text.

---

## 3. Architecture
```
┌───────────────────────────┐       HTTP POST /analyze       ┌──────────────────────────────┐
│   Chrome Extension (MV3)  │ ─────────────────────────────▶ │   Python FastAPI Backend     │
│                           │                                │                              │
│ • Side Panel UI           │ ◀───────────────────────────── │ • Validates request          │
│ • Content Script          │   Strict JSON Schema Response  │ • Calls Gemini API           │
│   (Selection / Page /     │                                │   (response_schema enforced) │
│    Element Picker)        │                                └──────────────────────────────┘
│ • Context Menu            │
└───────────────────────────┘
```

---

## 4. API Contract & Response Schema

### Request (`POST /analyze`)
```json
{
  "content": "string",
  "url": "string | null",
  "page_title": "string | null",
  "source_mode": "selection | section | page"
}
```

### Response (`PageAnalysisResponse`)
Enforced via Gemini's `response_schema` + Pydantic:
```json
{
  "title": "string",
  "content_type": "article | email | documentation | issue | meeting_notes | other",
  "tldr": "string",
  "key_points": [
    "string (variable count based on content length & density)"
  ],
  "action_items": [
    {
      "task": "string",
      "priority": "high | medium | low",
      "due_date": "string | null"
    }
  ]
}
```

---

## 5. Side Panel UI & Features
- **Stays Open:** Uses Chrome's `sidePanel` API so users can read the summary and check off tasks while scrolling the page.
- **Header & Context Badge:** Displays the detected `content_type` badge (e.g., `email`, `article`, `issue`) and `source_mode`.
- **TL;DR Card:** 1–2 sentence executive summary.
- **Key Points:** Bulleted list dynamically sized by the agent.
- **Interactive Action Items:** Checkboxes with priority pills (`high`, `medium`, `low`) and optional due dates.
- **Copy as Markdown:** One-click button to copy the full summary + checklist as clean Markdown for Notion, Slack, or email.

---

## 6. Project Structure
- `backend/` — FastAPI server (`main.py`, `requirements.txt`, `.env.example`)
- `extension/` — Chrome Extension MV3 (`manifest.json`, `background.js`, `content.js`, `sidepanel.html`, `sidepanel.js`, `sidepanel.css`)
