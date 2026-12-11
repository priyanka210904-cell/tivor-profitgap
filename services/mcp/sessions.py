"""Work-session checks for AI-work tools (03 §6.2): every W tool carries a session_id from pg_session_start."""

from __future__ import annotations

import uuid

from pg.core.errors import TivorError
from services.mcp.caller import Caller
from services.mcp.pack import PACK

SESSION_IDLE_HOURS = 2


def session_expired() -> TivorError:
    return TivorError("session_expired", "SESSION_EXPIRED", "This work session is not valid any more.",
                      "Start a fresh chat or sub-agent and call pg_session_start.")


def require_session(conn, caller: Caller, session_id: str) -> uuid.UUID:
    """The session must belong to this person and this AI app, and be within its idle window.
    Using it slides the idle window forward."""
    sid = PACK.session_uuid(session_id)
    if sid is None:
        raise session_expired()
    row = conn.execute(
        """UPDATE work_sessions SET last_used_at = now(),
                                    expires_at = now() + make_interval(hours => %s)
           WHERE id = %s AND user_id = %s AND oauth_client_id = %s AND expires_at > now()
           RETURNING id""",
        (SESSION_IDLE_HOURS, sid, caller.user_id, caller.oauth_client_id),
    ).fetchone()
    if row is None:
        raise session_expired()
    return sid
