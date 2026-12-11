"""The sign-in clock (02 §16.5: an injectable clock so tests can move time instead of sleeping).

    from pg.auth import clock
    clock.now()                      # timezone-aware UTC
    clock.set_clock(lambda: when)    # tests only; set_clock(None) restores the real clock
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

_override: Callable[[], datetime] | None = None


def now() -> datetime:
    return _override() if _override is not None else datetime.now(timezone.utc)


def set_clock(fn: Callable[[], datetime] | None) -> None:
    global _override
    _override = fn
