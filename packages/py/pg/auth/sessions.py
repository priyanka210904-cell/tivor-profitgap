"""Browser sessions in `web_sessions` (02 §5.4, §7.1). The cookie holds a random id; the table keeps only its
SHA-256 (`id_hash`). Expiry: 12 hours absolute (`expires_at`), 30 minutes idle (`last_seen_at`, checked here).

    raw = create(conn, user_id)              # set raw as the cookie value
    s = touch(conn, raw)                     # live session dict (and moves last_seen_at), or None
    revoke(conn, raw); mark_step_up(conn, raw)
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime

from pg.auth import clock
from pg.auth.config import SESSION_ABSOLUTE, SESSION_IDLE


def id_hash(raw: str) -> bytes:
    return hashlib.sha256(raw.encode("utf-8")).digest()


def create(conn, user_id: str, workos_session_id: str | None = None) -> str:
    raw = secrets.token_urlsafe(32)
    now = clock.now()
    conn.execute(
        """INSERT INTO web_sessions (id_hash, user_id, workos_session_id, created_at, last_seen_at, expires_at)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        (id_hash(raw), user_id, workos_session_id or f"dev_{secrets.token_hex(12)}", now, now,
         now + SESSION_ABSOLUTE))
    conn.execute("UPDATE users SET last_web_seen_at = %s WHERE id = %s", (now, user_id))
    return raw


def touch(conn, raw: str | None) -> dict | None:
    """The live team-member session for this cookie value, with the person's details; None when missing,
    revoked, past 12 hours, idle for more than 30 minutes, or the person is suspended."""
    if not raw:
        return None
    row = conn.execute(
        """SELECT ws.user_id::text, ws.expires_at, ws.last_seen_at, ws.revoked_at, ws.step_up_at,
                  u.email::text, u.display_name, u.roles::text[], u.status
             FROM web_sessions ws JOIN users u ON u.id = ws.user_id
            WHERE ws.id_hash = %s FOR UPDATE OF ws""", (id_hash(raw),)).fetchone()
    if row is None:
        return None
    user_id, expires_at, last_seen, revoked_at, step_up_at, email, name, roles, status = row
    now = clock.now()
    if revoked_at is not None or now >= expires_at or now - last_seen > SESSION_IDLE or status != "active":
        return None
    conn.execute("UPDATE web_sessions SET last_seen_at = %s WHERE id_hash = %s", (now, id_hash(raw)))
    conn.execute("UPDATE users SET last_web_seen_at = %s WHERE id = %s", (now, user_id))
    return {"user_id": user_id, "email": email, "display_name": name, "roles": tuple(roles),
            "step_up_at": step_up_at, "id_hash": id_hash(raw).hex()}


def revoke(conn, raw: str | None) -> str | None:
    """Revoke the session; returns its user id (None if there was no such live session)."""
    if not raw:
        return None
    row = conn.execute("UPDATE web_sessions SET revoked_at = %s WHERE id_hash = %s AND revoked_at IS NULL "
                       "RETURNING user_id::text", (clock.now(), id_hash(raw))).fetchone()
    return row[0] if row else None


def mark_step_up(conn, raw: str) -> datetime:
    now = clock.now()
    conn.execute("UPDATE web_sessions SET step_up_at = %s WHERE id_hash = %s", (now, id_hash(raw)))
    return now
