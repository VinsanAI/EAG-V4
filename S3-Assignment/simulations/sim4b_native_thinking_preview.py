"""Simulation 4B (Part 2): Live Native Thinking-Token Streaming Preview in Telegram.

Streams real Gemini native thought parts (`part.thought == True`) into a Telegram
`<blockquote expandable>` block via throttled `editMessageText` so the user can
verify the exact visual UX in web.telegram.org before building the backend.

Never prints TELEGRAM_BOT_TOKEN or GEMINI_API_KEY.
"""
import html
import os
import time
import requests
from dotenv import load_dotenv
from google import genai
from google.genai import types

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(_ROOT, "backend", ".env")
load_dotenv(ENV_PATH if os.path.exists(ENV_PATH) else os.path.join(_ROOT, ".env"))

TG_BASE = f"https://api.telegram.org/bot{os.getenv('TELEGRAM_BOT_TOKEN')}"
MODEL = "gemini-2.5-flash"


def tg_send(chat_id: int, text_html: str) -> int:
    r = requests.post(
        f"{TG_BASE}/sendMessage",
        json={"chat_id": chat_id, "text": text_html[:4000], "parse_mode": "HTML"},
        timeout=15,
    )
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"sendMessage failed: {data}")
    return int(data["result"]["message_id"])


def tg_edit(chat_id: int, message_id: int, text_html: str) -> None:
    r = requests.post(
        f"{TG_BASE}/editMessageText",
        json={
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text_html[:4000],
            "parse_mode": "HTML",
        },
        timeout=15,
    )
    data = r.json()
    if not data.get("ok") and "message is not modified" not in data.get("description", "").lower():
        print(f"  [tg_edit warning]: {data.get('description')}")


def main() -> None:
    updates = requests.get(f"{TG_BASE}/getUpdates", timeout=15).json().get("result", [])
    if not updates:
        raise RuntimeError("No Telegram updates found. Send /start to the bot first.")
    chat_id = int(updates[-1]["message"]["chat"]["id"])

    msg_id = tg_send(chat_id, "💭 <i>Streaming live Gemini native thinking tokens...</i>")

    client = genai.Client(
        api_key=os.getenv("GEMINI_API_KEY"),
        http_options=types.HttpOptions(api_version="v1beta", timeout=30000),
    )

    prompt = (
        "I have 120 minutes tonight, want a gripping thriller (not slow-burn), "
        "and subscribe to Netflix and JioHotstar in India. Compare whether I should pick "
        "a limited series, an ongoing prestige drama, or a movie tonight. Give a crisp recommendation."
    )

    t0 = time.perf_counter()
    thoughts = ""
    answer = ""
    thought_chunks = 0
    last_edit = 0.0

    stream = client.models.generate_content_stream(
        model=MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            thinking_config=types.ThinkingConfig(include_thoughts=True, thinking_budget=2048),
            temperature=0.3,
        ),
    )

    for chunk in stream:
        cands = getattr(chunk, "candidates", None) or []
        if not cands:
            continue
        for p in getattr(cands[0].content, "parts", None) or []:
            text = getattr(p, "text", None)
            if not text:
                continue
            if getattr(p, "thought", False):
                thoughts += text
                thought_chunks += 1
            else:
                answer += text

            now = time.perf_counter()
            if now - last_edit >= 0.8:
                preview = (
                    f"<b>🧠 Native Thinking Tokens Preview</b> <i>(streaming... {now - t0:.1f}s)</i>\n"
                    f"<blockquote expandable>{html.escape(thoughts[-1200:])}</blockquote>\n"
                    f"<i>Chunks received: {thought_chunks}</i>"
                )
                tg_edit(chat_id, msg_id, preview)
                last_edit = now

    total_dt = time.perf_counter() - t0
    final_trace = (
        f"<b>🧠 Native Thinking Tokens Preview</b> <i>(done in {total_dt:.2f}s • {thought_chunks} chunks)</i>\n"
        f"<blockquote expandable>{html.escape(thoughts[-1500:] if thoughts else '(No thought text emitted)')}</blockquote>\n\n"
        f"<b>✅ Final Response Preview:</b>\n{html.escape(answer[:1800])}"
    )
    tg_edit(chat_id, msg_id, final_trace)
    print(f"DONE in {total_dt:.2f}s | thought_chunks={thought_chunks} | thought_chars={len(thoughts)} | answer_chars={len(answer)}")


if __name__ == "__main__":
    main()
