"""Automated local evaluation of the 3 SPEC demo scenarios + follow-up memory + /reset.

Inspired by S2-Assignment/backend/benchmark.py. Run from S3-Assignment root:
    python -m backend.eval_demos
"""
import asyncio
from pathlib import Path
from typing import Any

from backend.agent.loop import run_agent
from backend.agent.memory import ChatMemoryStore
from backend.tools.tmdb_tools import close_tmdb_client

SCENARIOS = [
    (
        "Demo 1: Happy Path (Netflix TV IN > 7.5 + buzz)",
        "demo1",
        "What are the top trending TV shows this week on Netflix in India with a rating above 7.5, and what is the current web buzz?",
    ),
    (
        "Demo 1b: Follow-up Memory Check",
        "demo1",
        "Which single pick from your previous answer should I watch first if I want the highest buzz?",
    ),
    (
        "Demo 2: Error Recovery (anime on Hotstar)",
        "demo2",
        "Find trending anime on Hotstar in India. First try fetching trending 'anime' with fetch_trending_titles, then self-correct if it errors.",
    ),
    (
        "Demo 3: Cross-Platform Movie Comparison",
        "demo3",
        "Compare the top 2 trending movies this week—where can I stream them in India and which one has better reviews?",
    ),
    (
        "Demo 4: Regional Recent OTT (Telugu/Kannada Family)",
        "demo4",
        "I'm planning to watch a movie with my family tonight. I'm looking for a nice family entertainer Telugu or Kannada film which is recent (within last 6 months) and landed on India OTT platforms. Suggest me some best options.",
    ),
]


async def _print_event(evt: dict[str, Any]) -> None:
    if evt.get("type") == "tool_done":
        icon = "WARN" if evt.get("is_error") else "OK"
        print(f"    [{icon}] T{evt['step']} {evt['name']} -> {evt['summary']} ({evt['latency_s']:.2f}s)", flush=True)
    elif evt.get("type") == "critic_done":
        verdict = "Approved" if evt.get("approved", True) else "Refined"
        print(f"    [CRITIC] {verdict} ({evt.get('latency_s', 0):.2f}s) | issues={evt.get('issues')}", flush=True)


async def main() -> None:
    memory = ChatMemoryStore(ttl_hours=4.0)
    rows: list[str] = []

    try:
        for label, chat_id, prompt in SCENARIOS:
            print(f"\n=== {label} ===", flush=True)
            res = await run_agent(
                prompt,
                chat_id=chat_id,
                channel="eval",
                memory=memory,
                on_event=_print_event,
            )
            log_name = Path(res.log_path).name if res.log_path else "none"
            status = "ERR" if res.error else "OK"
            print(f"  Status={status} | Turns={res.turns} | Time={res.elapsed_s:.2f}s | Thoughts={res.thought_chunks} | Log={log_name}")
            print("  Answer preview:\n    " + "\n    ".join(res.answer.splitlines()[:8]))
            rows.append(
                f"| {label} | {status} | {res.turns} | {res.elapsed_s:.2f}s | `{log_name}` |"
            )

        # Verify /reset clears demo1 chat
        cleared = memory.reset("demo1")
        print(f"\n=== Memory Reset Check ===\n  demo1 cleared={cleared} | active_chats={memory.active_count()}")
    finally:
        await close_tmdb_client()

    print("\n| Scenario | Status | Turns | Latency | Log |")
    print("| :--- | :--- | :--- | :--- | :--- |")
    for r in rows:
        print(r)


if __name__ == "__main__":
    asyncio.run(main())
