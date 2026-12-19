"""Interactive local CLI runner (no Telegram API limits).

Run from S3-Assignment root:
    python -m backend.cli
"""
import asyncio
from typing import Any

from backend.agent.loop import DEFAULT_MEMORY, run_agent
from backend.config import get_settings
from backend.tools.tmdb_tools import close_tmdb_client


async def _print_event(evt: dict[str, Any]) -> None:
    etype = evt.get("type")
    if etype == "turn_start":
        tag = "synthesis" if evt.get("synthesis") else "thinking"
        print(f"  [Turn {evt.get('step')}] {tag}...", flush=True)
    elif etype == "thought":
        snippet = (evt.get("text") or "").replace("\n", " ")[:180]
        print(f"  [Thought] {snippet}...", flush=True)
    elif etype == "tool_start":
        print(f"  -> Calling {evt['name']}({evt.get('args', {})})...", flush=True)
    elif etype == "tool_done":
        icon = "WARN" if evt.get("is_error") else "OK"
        print(f"  [{icon}] {evt['name']} => {evt.get('summary')} ({evt.get('latency_s', 0):.2f}s)", flush=True)
    elif etype == "critic_start":
        print("  [Critic] Verifying constraints & formatting...", flush=True)
    elif etype == "critic_done":
        verdict = "Approved" if evt.get("approved", True) else "Refined"
        print(f"  [Critic] {verdict} ({evt.get('latency_s', 0):.2f}s)", flush=True)


async def _repl() -> None:
    settings = get_settings()
    chat_id = "local-cli"
    print(
        f"OTT Watchlist & Buzz Agent (CLI)\n"
        f"Main: {settings.gemini_main_model} | Fast: {settings.gemini_fast_model} | "
        f"Search: {'tavily->ddgs' if settings.tavily_api_key else 'ddgs'}\n"
        f"Commands: /reset to clear memory, /exit to quit.\n"
    )
    try:
        while True:
            try:
                user_text = input("\nYou> ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not user_text:
                continue
            if user_text.lower() in ("/exit", "/quit", "exit", "quit"):
                break
            if user_text.lower() == "/reset":
                DEFAULT_MEMORY.reset(chat_id)
                print("Chat memory cleared.")
                continue

            res = await run_agent(
                user_text,
                chat_id=chat_id,
                channel="cli",
                memory=DEFAULT_MEMORY,
                on_event=_print_event,
            )
            print(f"\nAgent ({res.turns} turns, {res.elapsed_s:.2f}s):\n{res.answer}")
            print(f"\n[Trace saved: {res.log_path}]")
    finally:
        await close_tmdb_client()


if __name__ == "__main__":
    asyncio.run(_repl())
