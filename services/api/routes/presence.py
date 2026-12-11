"""The web tab heartbeat: `presence.checkin` (POST /api/presence; 02 §19.5; 03 §7.2; CLAUDE.md §9.2 item 11).

An open Tivor tab sends this every 60 s (apps/web/src/app.ts). It writes the person's `presence` row
(`last_signal_kind = 'web_heartbeat'`), which the claim rules read: AI work can be claimed only within 15 minutes of
a human signal and inside the person's working hours. Rate-limited: a second heartbeat within 30 s of the last one
is refused with RATE_LIMITED (several open tabs need only one signal). A human commit or `pg_checkin` is a stronger
signal and is never overwritten by a heartbeat's kind within the window.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from pg.core.errors import TivorError
from services.api.auth import require_csrf
from services.api.deps import WebUser, current_user
from services.api.idempotency import Ctx, Done, idempotency_key, run_action

router = APIRouter(tags=["presence"], dependencies=[Depends(require_csrf)])

HEARTBEAT_MIN_SECONDS = 30
PRESENCE_WINDOW_MINUTES = 15


@router.post("/api/presence")
def presence_checkin(user: WebUser = Depends(current_user), key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        last = conn.execute(
            """SELECT ceil(%s - extract(epoch FROM now() - last_human_signal_at))::int
               FROM presence WHERE user_id = %s AND last_signal_kind = 'web_heartbeat'
                 AND last_human_signal_at > now() - make_interval(secs => %s)""",
            (HEARTBEAT_MIN_SECONDS, user.user_id, HEARTBEAT_MIN_SECONDS)).fetchone()
        if last is not None:
            raise TivorError("rate_limited", "RATE_LIMITED", "Tivor already knows you are here.",
                             "Nothing to do; the page tells Tivor again in a minute.", retryable=True,
                             details={"retry_after_s": str(max(1, last[0]))})
        at = conn.execute(
            """INSERT INTO presence (user_id, last_human_signal_at, last_signal_kind)
               VALUES (%s, now(), 'web_heartbeat')
               ON CONFLICT (user_id) DO UPDATE SET last_human_signal_at = now(),
                 last_signal_kind = CASE WHEN presence.last_signal_kind <> 'web_heartbeat'
                                          AND presence.last_human_signal_at > now() - make_interval(mins => %s)
                                         THEN presence.last_signal_kind ELSE 'web_heartbeat' END
               RETURNING last_human_signal_at""", (user.user_id, PRESENCE_WINDOW_MINUTES)).fetchone()[0]
        conn.execute("UPDATE users SET last_web_seen_at = now() WHERE id = %s", (user.user_id,))
        return Done({"present": True, "lastSignalAt": at.isoformat(), "windowMinutes": str(PRESENCE_WINDOW_MINUTES)})
    return run_action(user, "presence.checkin", work, key=key, body={}, path="/api/presence")
