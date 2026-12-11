"""Sign-in lockout (02 §7.1): 5 wrong passwords or codes within 15 minutes lock the person for 15 minutes.

    locked_until(conn, user_id)                  # datetime while locked, else None
    record_failure(conn, user_id, "totp")        # returns the lock end if this failure locked the account
    clear(conn, user_id)                         # after a successful sign-in

Failures are stored in `auth_failures`; `auth_lockouts.counted_from` makes older failures stop counting after a
success (from that moment) or a lock (from the lock's end). Call inside the caller's transaction and commit it
even when the request is refused.

Client viewers (0031) are counted the same way in their own tables: pass `who="viewer"` and the viewer id.
"""

from __future__ import annotations

from datetime import datetime

from pg.auth import clock
from pg.auth.config import FAILURE_WINDOW, LOCK_AFTER_FAILURES, LOCK_FOR

# who -> (lockouts table, failures table, id column); fixed names only, never taken from input
_TABLES = {"user": ("auth_lockouts", "auth_failures", "user_id"),
           "viewer": ("viewer_auth_lockouts", "viewer_auth_failures", "viewer_id")}


def _row(conn, user_id: str, who: str = "user"):
    locks, _, col = _TABLES[who]
    conn.execute(f"INSERT INTO {locks} ({col}) VALUES (%s) ON CONFLICT ({col}) DO NOTHING", (user_id,))
    return conn.execute(f"SELECT counted_from, locked_until FROM {locks} WHERE {col} = %s FOR UPDATE",
                        (user_id,)).fetchone()


def locked_until(conn, user_id: str, who: str = "user") -> datetime | None:
    locks, _, col = _TABLES[who]
    row = conn.execute(f"SELECT locked_until FROM {locks} WHERE {col} = %s", (user_id,)).fetchone()
    if row and row[0] is not None and row[0] > clock.now():
        return row[0]
    return None


def record_failure(conn, user_id: str, kind: str, who: str = "user") -> datetime | None:
    locks, failures, col = _TABLES[who]
    now = clock.now()
    counted_from, _ = _row(conn, user_id, who)
    conn.execute(f"INSERT INTO {failures} ({col}, kind, at) VALUES (%s, %s, %s)", (user_id, kind, now))
    count = conn.execute(
        f"""SELECT count(*) FROM {failures}
            WHERE {col} = %s AND at > %s AND at <= %s AND (%s::timestamptz IS NULL OR at >= %s)""",
        (user_id, now - FAILURE_WINDOW, now, counted_from, counted_from)).fetchone()[0]
    if count >= LOCK_AFTER_FAILURES:
        until = now + LOCK_FOR
        # Failures before the lock ends never count again (none are recorded while locked).
        conn.execute(f"UPDATE {locks} SET locked_until = %s, counted_from = %s WHERE {col} = %s",
                     (until, until, user_id))
        return until
    return None


def clear(conn, user_id: str, who: str = "user") -> None:
    locks, _, col = _TABLES[who]
    _row(conn, user_id, who)
    conn.execute(f"UPDATE {locks} SET counted_from = %s, locked_until = NULL WHERE {col} = %s",
                 (clock.now(), user_id))
