"""Simulation 4C: Formatted Telegram HTML + Live Streaming Thinking & Actions Demo.

Fixes the two issues caught in Simulation 4B:
1. Converts LLM Markdown (**bold**, *italic*, ### headers, `code`, [text](url), bullets)
   into clean Telegram HTML so zero raw `**` or `###` ever appears.
2. Uses a live `<blockquote expandable>` box that streams BOTH:
   - Real Gemini native thought chunks (when emitted) using a reasoning prompt that triggers them
   - Live tool action steps (`⏳ Running...` -> `✅ Done` with provider & latency)

Never prints TELEGRAM_BOT_TOKEN or GEMINI_API_KEY.
"""
import html
import os
import re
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


def markdown_to_telegram_html(text: str) -> str:
    """Convert common LLM Markdown to safe Telegram HTML (never leaves raw ** or ###)."""
    # 1. Extract inline code & code blocks first so their contents stay untouched
    code_tokens: list[str] = []

    def save_code(match: re.Match, tag: str) -> str:
        idx = len(code_tokens)
        inner = html.escape(match.group(1))
        code_tokens.append(f"<{tag}>{inner}</{tag}>")
        return f"\x00CODE{idx}\x00"

    text = re.sub(r"```(?:\w+\n)?(.*?)```", lambda m: save_code(m, "pre"), text, flags=re.DOTALL)
    text = re.sub(r"`([^`\n]+)`", lambda m: save_code(m, "code"), text)

    # 2. Escape remaining HTML entities
    text = html.escape(text)

    # 3. Headings: ### Title -> <b>Title</b>
    text = re.sub(r"^#{1,6}\s+(.+)$", r"<b>\1</b>", text, flags=re.MULTILINE)

    # 4. Bold (**text** or __text__)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text, flags=re.DOTALL)
    text = re.sub(r"__(.+?)__", r"<b>\1</b>", text, flags=re.DOTALL)

    # 5. Bullet lines: "* item" or "- item" at line start -> "• item" (before italic regex!)
    text = re.sub(r"^[ \t]*[\*\-][ \t]+", "• ", text, flags=re.MULTILINE)

    # 6. Italic (*text*)
    text = re.sub(r"(?<!\*)\*([^\*\n]+?)\*(?!\*)", r"<i>\1</i>", text)

    # 7. Markdown links: [label](https://...)
    text = re.sub(r"\[([^\]]+)\]\((https?://[^\s\)]+)\)", r'<a href="\2">\1</a>', text)

    # 8. Restore code blocks
    for idx, token in enumerate(code_tokens):
        text = text.replace(f"\x00CODE{idx}\x00", token)

    return text


def tg_send(chat_id: int, text_html: str) -> int:
    r = requests.post(
        f"{TG_BASE}/sendMessage",
        json={"chat_id": chat_id, "text": text_html[:4000], "parse_mode": "HTML", "disable_web_page_preview": True},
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
            "disable_web_page_preview": True,
        },
        timeout=15,
    )
    data = r.json()
    if not data.get("ok") and "message is not modified" not in data.get("description", "").lower():
        print(f"  [tg_edit warning]: {data.get('description')}")


def render_trace(status: str, thoughts: str, actions: list[str]) -> str:
    lines = [f"<b>🧠 Agent Trace</b> <i>• {html.escape(status)}</i>"]
    if thoughts.strip():
        snippet = thoughts.strip()[-1000:]
        lines.append(f"<blockquote expandable>{html.escape(snippet)}</blockquote>")
    if actions:
        lines.append("\n<b>🔧 Actions:</b>")
        for a in actions:
            lines.append(a)
    return "\n".join(lines)


def main() -> None:
    updates = requests.get(f"{TG_BASE}/getUpdates", timeout=15).json().get("result", [])
    if not updates:
        raise RuntimeError("No Telegram updates found. Send /start to the bot first.")
    chat_id = int(updates[-1]["message"]["chat"]["id"])

    # 1. Start trace message
    t0 = time.perf_counter()
    actions: list[str] = ["⏳ <i>Turn 1: Planning tool calls...</i>"]
    msg_id = tg_send(chat_id, render_trace("Starting...", "", actions))
    time.sleep(0.9)

    # 2. Simulate live tool action progression (mirrors real tool loop timings)
    actions[0] = "✅ <b>Turn 1:</b> <code>fetch_trending_titles(media_type='tv', region='IN')</code> — 5 shows (0.3s)"
    actions.append("⏳ <b>Turn 2:</b> Checking OTT providers in parallel (3 titles)...")
    tg_edit(chat_id, msg_id, render_trace("Checking OTT availability...", "", actions))
    time.sleep(1.0)

    actions[1] = "✅ <b>Turn 2:</b> <code>get_ott_providers</code> × 3 — Prime, Netflix, JioHotstar (0.3s)"
    actions.append("⏳ <b>Turn 3:</b> Running <code>search_web_buzz</code> (provider: tavily)...")
    tg_edit(chat_id, msg_id, render_trace("Fetching web buzz...", "", actions))
    time.sleep(1.0)

    actions[2] = "✅ <b>Turn 3:</b> <code>search_web_buzz</code> — <i>provider: tavily</i> (1.3s)"
    actions.append("⏳ <b>Turn 4:</b> Model reasoning & ranking final pick...")
    tg_edit(chat_id, msg_id, render_trace("Streaming model thinking...", "", actions))

    # 3. Stream REAL Gemini native thinking tokens into the expandable blockquote
    client = genai.Client(
        api_key=os.getenv("GEMINI_API_KEY"),
        http_options=types.HttpOptions(api_version="v1beta", timeout=30000),
    )
    reasoning_prompt = (
        "Compare these 3 candidate shows for someone in India with 120 minutes tonight who hates slow burns. "
        "Carefully weigh runtime, episode pacing, rating, and OTT access before committing to ONE winner:\n"
        "- Dexter: Resurrection (TMDB 8.5, RT 90% critic / 85% audience, Amazon Prime Video)\n"
        "- Tulsa King (TMDB 8.3, JioHotstar, punchy 40-min episodes)\n"
        "- Tantara (TMDB 7.8, Netflix, slower character drama)\n"
        "Use Markdown with a ### heading, **bold** winner, bullet points, and a 1-line verdict."
    )

    thoughts = ""
    answer = ""
    thought_chunks = 0
    last_edit = 0.0

    stream = client.models.generate_content_stream(
        model=MODEL,
        contents=reasoning_prompt,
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
            txt = getattr(p, "text", None)
            if not txt:
                continue
            if getattr(p, "thought", False):
                thoughts += txt
                thought_chunks += 1
                now = time.perf_counter()
                if now - last_edit >= 0.7:
                    tg_edit(
                        chat_id,
                        msg_id,
                        render_trace(f"Thinking live... ({thought_chunks} chunks)", thoughts, actions),
                    )
                    last_edit = now
            else:
                answer += txt

    total_dt = time.perf_counter() - t0
    actions[3] = f"✅ <b>Turn 4:</b> <code>filter_and_rank_watchlist</code> + final synthesis"
    tg_edit(
        chat_id,
        msg_id,
        render_trace(f"Done in {total_dt:.2f}s • {thought_chunks} thought chunks", thoughts, actions),
    )

    # 4. Send CLEAN HTML-formatted final recommendation right below the trace
    formatted_answer = markdown_to_telegram_html(answer.strip())
    tg_send(
        chat_id,
        f"<b>🎬 Final Recommendation</b>\n\n{formatted_answer}\n\n"
        f"<i>Completed in {total_dt:.2f}s • Trace above stays visible</i>",
    )
    print(f"DONE in {total_dt:.2f}s | thought_chunks={thought_chunks} | thought_chars={len(thoughts)} | answer_chars={len(answer)}")


if __name__ == "__main__":
    main()
