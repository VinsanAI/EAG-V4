"""Telegram bot handlers using python-telegram-bot long polling.

Features:
- Commands: /start, /help, /reset, /health
- Live throttled editMessageText (~0.9s) showing ⏳ -> ✅ actions + search provider
- Optional <blockquote expandable> box when Gemini emits native thought=True summaries
- Hides thought-chunk counter when 0
- RetryAfter handling & plain-text fallback on Telegram HTML BadRequest
- Sends ChatAction.TYPING and cleanly closes TMDB AsyncClient on shutdown
"""
import asyncio
import html
import time
from typing import Any
from telegram import Update
from telegram.constants import ChatAction, ParseMode
from telegram.error import BadRequest, RetryAfter, TelegramError
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from backend.agent.loop import DEFAULT_MEMORY, run_agent
from backend.bot.formatting import (
    markdown_to_telegram_html,
    render_trace_html,
    split_markdown_chunks,
    strip_html_tags,
)
from backend.config import get_settings
from backend.tools.tmdb_tools import close_tmdb_client

EDIT_THROTTLE_S = 0.9


async def _safe_send(bot: Any, chat_id: int, text_html: str) -> int:
    try:
        msg = await bot.send_message(
            chat_id=chat_id,
            text=text_html,
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
        )
        return msg.message_id
    except RetryAfter as exc:
        await asyncio.sleep(float(exc.retry_after) + 0.5)
        msg = await bot.send_message(
            chat_id=chat_id,
            text=text_html,
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
        )
        return msg.message_id
    except BadRequest:
        msg = await bot.send_message(
            chat_id=chat_id,
            text=strip_html_tags(text_html)[:4000],
            disable_web_page_preview=True,
        )
        return msg.message_id


async def _safe_edit(bot: Any, chat_id: int, message_id: int, text_html: str) -> None:
    try:
        await bot.edit_message_text(
            chat_id=chat_id,
            message_id=message_id,
            text=text_html,
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
        )
    except RetryAfter as exc:
        await asyncio.sleep(min(float(exc.retry_after), 3.0))
    except BadRequest as exc:
        if "message is not modified" in str(exc).lower():
            return
        try:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=message_id,
                text=strip_html_tags(text_html)[:4000],
                disable_web_page_preview=True,
            )
        except TelegramError:
            pass
    except TelegramError:
        pass


def _short_args(args: dict[str, Any], limit: int = 70) -> str:
    s = ", ".join(f"{k}={v!r}" for k, v in args.items())
    if len(s) > limit:
        s = s[: limit - 1] + "…"
    return s


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    await update.message.reply_text(
        "<b>🎬 OTT Watchlist &amp; Buzz Agent</b>\n\n"
        "Ask me about trending movies/TV shows, where to stream them in India (<code>IN</code>), "
        "and real-time audience/critic buzz.\n\n"
        "<b>Try:</b>\n"
        "• <i>Top trending TV shows on Netflix in India above 7.5 + buzz</i>\n"
        "• <i>Find trending anime on Hotstar</i>\n"
        "• <i>Compare the top 2 trending movies this week</i>\n\n"
        "<b>Commands:</b> /reset • /health • /help\n"
        "<i>I remember follow-ups for 4 hours per chat.</i>",
        parse_mode=ParseMode.HTML,
    )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await cmd_start(update, context)


async def cmd_reset(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_chat:
        return
    existed = DEFAULT_MEMORY.reset(str(update.effective_chat.id))
    text = (
        "🧹 Chat memory cleared. Starting fresh!"
        if existed
        else "🧹 Chat memory was already empty—ready for a fresh query."
    )
    await update.message.reply_text(text)


async def cmd_health(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    s = get_settings()
    search_mode = "tavily → ddgs fallback" if s.tavily_api_key else "ddgs only (no Tavily key)"
    await update.message.reply_text(
        f"<b>✅ Bot Healthy</b>\n"
        f"• Main model: <code>{html.escape(s.gemini_main_model)}</code>\n"
        f"• Buzz model: <code>{html.escape(s.gemini_fast_model)}</code>\n"
        f"• Web search: <code>{html.escape(search_mode)}</code>\n"
        f"• Active chats: <code>{DEFAULT_MEMORY.active_count()}</code>\n"
        f"• Memory TTL: <code>{s.chat_memory_ttl_hours:g}h</code>",
        parse_mode=ParseMode.HTML,
    )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.message.text or not update.effective_chat:
        return

    chat_id = update.effective_chat.id
    user_text = update.message.text.strip()
    if not user_text:
        return

    try:
        await context.bot.send_chat_action(chat_id=chat_id, action=ChatAction.TYPING)
    except TelegramError:
        pass

    status = "Starting…"
    thoughts = ""
    thought_chunks = 0
    action_lines: list[str] = []
    # Map (step, idx) -> index in action_lines
    slot_map: dict[tuple[int, int], int] = {}
    last_edit = 0.0

    msg_id = await _safe_send(
        context.bot,
        chat_id,
        render_trace_html(status=status, thoughts="", action_lines=[]),
    )

    async def flush(force: bool = False) -> None:
        nonlocal last_edit
        now = time.monotonic()
        if not force and (now - last_edit) < EDIT_THROTTLE_S:
            return
        last_edit = now
        await _safe_edit(
            context.bot,
            chat_id,
            msg_id,
            render_trace_html(
                status=status,
                thoughts=thoughts,
                action_lines=action_lines,
                thought_chunks=thought_chunks,
            ),
        )

    async def on_event(evt: dict[str, Any]) -> None:
        nonlocal status, thoughts, thought_chunks
        etype = evt.get("type")
        if etype == "turn_start":
            step = evt.get("step", 1)
            status = "Synthesizing…" if evt.get("synthesis") else f"Turn {step} thinking…"
            try:
                await context.bot.send_chat_action(chat_id=chat_id, action=ChatAction.TYPING)
            except TelegramError:
                pass
            await flush(force=False)
        elif etype == "thought":
            txt = (evt.get("text") or "").strip()
            if txt:
                thought_chunks += 1
                thoughts = f"{thoughts}\n\n{txt}".strip() if thoughts else txt
                await flush(force=False)
        elif etype == "tool_start":
            step = evt["step"]
            idx = evt["idx"]
            name = html.escape(evt["name"])
            args_str = html.escape(_short_args(evt.get("args") or {}))
            line = f"⏳ <b>Turn {step}:</b> <code>{name}({args_str})</code>"
            slot_map[(step, idx)] = len(action_lines)
            action_lines.append(line)
            status = f"Turn {step} running tools…"
            await flush(force=False)
        elif etype == "tool_done":
            step = evt["step"]
            idx = evt["idx"]
            name = html.escape(evt["name"])
            summary = html.escape(evt.get("summary") or "ok")
            dt = evt.get("latency_s", 0.0)
            icon = "⚠️" if evt.get("is_error") else "✅"
            line = f"{icon} <b>Turn {step}:</b> <code>{name}</code> — <i>{summary}</i> ({dt:.1f}s)"
            pos = slot_map.get((step, idx))
            if pos is not None:
                action_lines[pos] = line
            else:
                action_lines.append(line)
            await flush(force=True)
        elif etype == "critic_start":
            status = "Critic verifying…"
            action_lines.append("⏳ <b>Critic:</b> Verifying constraints &amp; formatting…")
            await flush(force=False)
        elif etype == "critic_done":
            approved = evt.get("approved", True)
            dt = evt.get("latency_s", 0.0)
            verdict_txt = "Approved" if approved else "Refined draft"
            # Replace the last critic placeholder line
            for i in range(len(action_lines) - 1, -1, -1):
                if "<b>Critic:</b>" in action_lines[i]:
                    action_lines[i] = f"✅ <b>Critic:</b> <i>{verdict_txt}</i> ({dt:.1f}s)"
                    break
            await flush(force=True)

    result = await run_agent(
        user_text,
        chat_id=str(chat_id),
        channel="telegram",
        memory=DEFAULT_MEMORY,
        on_event=on_event,
    )

    final_status = f"Done in {result.elapsed_s:.2f}s"
    if result.hit_max_steps:
        final_status += " (step cap reached)"
    elif result.error:
        final_status += " (error)"

    await _safe_edit(
        context.bot,
        chat_id,
        msg_id,
        render_trace_html(
            status=final_status,
            thoughts=thoughts,
            action_lines=action_lines,
            thought_chunks=thought_chunks,
        ),
    )

    # Split raw Markdown BEFORE converting to HTML so tags/entities are never sliced
    raw_chunks = split_markdown_chunks(result.answer, max_chars=3400)
    if not raw_chunks:
        raw_chunks = ["_(Empty response)_"]

    for i, chunk in enumerate(raw_chunks):
        body_html = markdown_to_telegram_html(chunk)
        header = "<b>🎬 Recommendation</b>\n\n" if i == 0 else ""
        footer = (
            f"\n\n<i>{result.turns} turns • {result.elapsed_s:.2f}s</i>"
            if i == len(raw_chunks) - 1
            else ""
        )
        await _safe_send(context.bot, chat_id, f"{header}{body_html}{footer}")


async def _on_shutdown(app: Application) -> None:
    await close_tmdb_client()


def build_application() -> Application:
    settings = get_settings()
    if not settings.telegram_bot_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is missing or still a placeholder in backend/.env")

    app = (
        Application.builder()
        .token(settings.telegram_bot_token)
        .post_shutdown(_on_shutdown)
        .build()
    )
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("reset", cmd_reset))
    app.add_handler(CommandHandler("health", cmd_health))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    return app
