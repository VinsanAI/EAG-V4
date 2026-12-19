"""In-memory per-chat short-term conversation store with 4-hour TTL and per-chat locking.

- Copy-on-write safety: callers receive a shallow copy of history and only call commit()
  after a valid final response so failures never corrupt chat history.
- Safe trimming: caps stored turns by removing oldest complete user->final_model cycles
  (never slices between a function_call and its function_response).
"""
import asyncio
import time
from dataclasses import dataclass, field
from google.genai import types

MAX_USER_TURNS = 8  # Keep last 8 complete user prompt cycles per chat


@dataclass
class ChatSession:
    contents: list[types.Content] = field(default_factory=list)
    last_active: float = field(default_factory=time.monotonic)


class ChatMemoryStore:
    def __init__(self, ttl_hours: float = 4.0) -> None:
        self._ttl_seconds = ttl_hours * 3600.0
        self._sessions: dict[str, ChatSession] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def get_lock(self, chat_id: str) -> asyncio.Lock:
        lock = self._locks.get(chat_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[chat_id] = lock
        return lock

    def _prune_expired(self, now: float) -> None:
        expired = [
            cid for cid, sess in self._sessions.items()
            if (now - sess.last_active) > self._ttl_seconds
        ]
        for cid in expired:
            self._sessions.pop(cid, None)
            lock = self._locks.get(cid)
            if lock is not None and not lock.locked():
                self._locks.pop(cid, None)

    def get_history_copy(self, chat_id: str) -> list[types.Content]:
        now = time.monotonic()
        self._prune_expired(now)
        sess = self._sessions.get(chat_id)
        if sess is None:
            return []
        sess.last_active = now
        return list(sess.contents)

    def _is_plain_user_prompt(self, content: types.Content) -> bool:
        """True if Content is a genuine user text message (not a function_response turn)."""
        if content.role != "user" or not content.parts:
            return False
        return all(getattr(p, "function_response", None) is None for p in content.parts)

    def _trim_history(self, contents: list[types.Content]) -> list[types.Content]:
        prompt_indices = [i for i, c in enumerate(contents) if self._is_plain_user_prompt(c)]
        if len(prompt_indices) <= MAX_USER_TURNS:
            return contents
        cut_idx = prompt_indices[-MAX_USER_TURNS]
        return contents[cut_idx:]

    def commit(self, chat_id: str, new_contents: list[types.Content]) -> None:
        now = time.monotonic()
        self._prune_expired(now)
        trimmed = self._trim_history(new_contents)
        self._sessions[chat_id] = ChatSession(contents=trimmed, last_active=now)

    def reset(self, chat_id: str) -> bool:
        existed = self._sessions.pop(chat_id, None) is not None
        return existed

    def active_count(self) -> int:
        self._prune_expired(time.monotonic())
        return len(self._sessions)
