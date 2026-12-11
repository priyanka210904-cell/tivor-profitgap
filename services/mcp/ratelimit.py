"""MCP request rate per person (03 §4.8, 02 §3 limits table): 600 tool calls per minute per person, default
(owner can change: env `MCP_RATE_LIMIT_PER_MINUTE`). Over the limit a call is refused `RATE_LIMITED`
(429, 02 §19.4) with `details.retry_after_s`; the server wrapper audits the refusal.

    from services.mcp.ratelimit import LIMITER, rate_limited
    wait = LIMITER.hit(user_id)
    if wait is not None:
        raise rate_limited(wait)

A sliding window per person, kept in this process's memory. Only allowed calls are counted, so a runaway
loop that keeps calling while refused is let back in as soon as its oldest counted call leaves the window.

Honest limit: with several MCP server processes each counts on its own, so a person could make up to
600 x (number of processes) calls a minute. The MVP runs one process (PROGRESS.md D28, MCP_STATELESS=false).
Before running more than one, move the window to Postgres: count the person's `audit_events` rows with
channel 'mcp' in the last 60 s (every tool call is already audited), which needs an index on
audit_events (user_id, at).
"""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Callable

from pg.core.env import setting
from pg.core.errors import TivorError

REQUESTS_PER_MINUTE = int(setting("MCP_RATE_LIMIT_PER_MINUTE", "600"))
WINDOW_MS = 60_000                 # integer milliseconds (no floats in services/, rules check)


class SlidingWindowLimiter:
    def __init__(self, limit: int = REQUESTS_PER_MINUTE, window_ms: int = WINDOW_MS,
                 clock: Callable[[], int] = lambda: time.monotonic_ns() // 1_000_000) -> None:
        self.limit, self.window_ms, self.clock = limit, window_ms, clock
        self._hits: dict[str, deque[int]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str) -> int | None:
        """Count one call for `key`. None when allowed; otherwise the milliseconds until the next call is allowed."""
        now = self.clock()
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= now - self.window_ms:
                hits.popleft()
            if len(hits) >= self.limit:
                return max(hits[0] + self.window_ms - now, 1)
            hits.append(now)
            if len(self._hits) > 10_000:          # forget people with no call in the window
                for k in [k for k, v in self._hits.items() if not v or v[-1] <= now - self.window_ms]:
                    del self._hits[k]
            return None

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


LIMITER = SlidingWindowLimiter()


def rate_limited(retry_after_ms: int) -> TivorError:
    wait = max(1, -(-retry_after_ms // 1000))       # whole seconds, rounded up
    return TivorError("rate_limited", "RATE_LIMITED",
                      "Too many requests to Tivor in the last minute. Slow down.",
                      f"Wait {wait} seconds before the next call. Do not retry in a loop.",
                      retryable=True, details={"retry_after_s": wait})
