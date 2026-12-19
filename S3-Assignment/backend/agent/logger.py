"""Submission-ready Markdown trace logger with mandatory secret sanitization.

Writes every agent run (even failures / max-step exits) to logs/run_YYYYMMDD_HHMMSS_fff.md.
"""
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.config import LOGS_DIR, get_settings

_SECRET_PATTERNS = [
    (re.compile(r"tvly-[A-Za-z0-9_\-]{8,}"), "[REDACTED_TAVILY_KEY]"),
    (re.compile(r"(api_key=)[^&\s\"']+"), r"\1[REDACTED]"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9\-_\.=]+", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"(bot)\d{6,}:[A-Za-z0-9_\-]{20,}"), r"\1[REDACTED_TG_TOKEN]"),
]


def sanitize_secrets(text: str) -> str:
    """Redact all configured secret values and common credential patterns."""
    if not text:
        return text
    settings = get_settings()
    out = text
    for secret in settings.secret_values():
        if secret in out:
            out = out.replace(secret, "[REDACTED]")
    for pattern, repl in _SECRET_PATTERNS:
        out = pattern.sub(repl, out)
    return out


def anonymize_chat_id(chat_id: str) -> str:
    return hashlib.sha256(chat_id.encode("utf-8")).hexdigest()[:10]


def _safe_json(obj: Any, limit: int = 3000) -> str:
    try:
        raw = json.dumps(obj, indent=2, ensure_ascii=False, default=str)
    except Exception:
        raw = str(obj)
    raw = sanitize_secrets(raw)
    if len(raw) > limit:
        raw = raw[:limit] + "\n... [truncated for readability]"
    return raw


class RunTraceLogger:
    def __init__(
        self,
        *,
        channel: str,
        chat_id: str,
        user_query: str,
        main_model: str,
        fast_model: str,
    ) -> None:
        self.started_at = datetime.now(timezone.utc)
        self.channel = channel
        self.chat_hash = anonymize_chat_id(chat_id)
        self.user_query = user_query
        self.main_model = main_model
        self.fast_model = fast_model
        self.turns: list[dict[str, Any]] = []
        self.final_answer: str = ""
        self.error: str | None = None
        self.total_elapsed_s: float = 0.0
        self.hit_max_steps: bool = False
        self.critic_report: dict[str, Any] | None = None
        self.log_path: Path | None = None

    def record_turn(
        self,
        *,
        step: int,
        latency_s: float,
        usage: dict[str, int | None],
        has_thought_signature: bool,
        thoughts: str,
        tool_calls: list[dict[str, Any]],
        finish_reason: str | None = None,
    ) -> None:
        self.turns.append(
            {
                "step": step,
                "latency_s": round(latency_s, 2),
                "usage": usage,
                "has_thought_signature": has_thought_signature,
                "thoughts": thoughts,
                "tool_calls": tool_calls,
                "finish_reason": finish_reason,
            }
        )

    def save(self) -> Path:
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        stamp = self.started_at.strftime("%Y%m%d_%H%M%S_%f")[:-3]
        path = LOGS_DIR / f"run_{stamp}.md"

        lines: list[str] = [
            f"# Agent Run Trace (`{stamp}`)",
            "",
            f"- **Timestamp (UTC):** {self.started_at.isoformat()}",
            f"- **Channel:** `{self.channel}`",
            f"- **Chat Hash:** `{self.chat_hash}`",
            f"- **Main Model:** `{self.main_model}`",
            f"- **Fast Model (Buzz Summary):** `{self.fast_model}`",
            f"- **Total Latency:** `{self.total_elapsed_s:.2f}s`",
            f"- **Total Turns:** `{len(self.turns)}`",
            f"- **Hit Max Steps:** `{self.hit_max_steps}`",
        ]
        if self.error:
            lines.append(f"- **Error:** `{sanitize_secrets(self.error)}`")

        lines += [
            "",
            "## User Query",
            "```text",
            sanitize_secrets(self.user_query),
            "```",
            "",
            "## Execution Trace",
        ]

        for t in self.turns:
            u = t["usage"]
            lines += [
                f"### Turn {t['step']} (`{t['latency_s']}s`)",
                f"- **Finish Reason:** `{t.get('finish_reason') or 'unknown'}`",
                f"- **Thought Signature Present:** `{t['has_thought_signature']}`",
                (
                    f"- **Tokens:** prompt={u.get('prompt')}, "
                    f"candidates={u.get('candidates')}, "
                    f"thoughts={u.get('thoughts')}, total={u.get('total')}"
                ),
            ]
            if t["thoughts"]:
                lines += [
                    "- **Model Thought Summary:**",
                    "```text",
                    sanitize_secrets(t["thoughts"]),
                    "```",
                ]
            if t["tool_calls"]:
                lines.append("- **Tool Calls:**")
                for tc in t["tool_calls"]:
                    lines += [
                        f"  - **`{tc['name']}`** (`{tc['latency_s']:.2f}s`)",
                        "    - Args:",
                        "```json",
                        _safe_json(tc["args"], limit=1200),
                        "```",
                        "    - Result:",
                        "```json",
                        _safe_json(tc["result"], limit=2500),
                        "```",
                    ]
            lines.append("")

        if self.critic_report:
            verdict = "APPROVED" if self.critic_report.get("approved") else "REVISED"
            lines += [
                "## Critic Verification (`gemini-3.5-flash-lite`)",
                f"- **Verdict:** `{verdict}` (`{self.critic_report.get('latency_s', 0):.2f}s`)",
                f"- **Issues Found:** `{self.critic_report.get('issues') or []}`",
                "",
            ]

        lines += [
            "## Final Answer",
            sanitize_secrets(self.final_answer) if self.final_answer else "_(No final answer generated)_",
            "",
        ]

        content = sanitize_secrets("\n".join(lines))
        path.write_text(content, encoding="utf-8")
        self.log_path = path
        return path
