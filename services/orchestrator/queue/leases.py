"""Leases: heartbeat, release and expiry (03 §5.5). A task whose lease ends returns to the queue with the
same attempt number; nothing is ever deleted."""

from __future__ import annotations

from pg.core.errors import TivorError
from services.orchestrator.queue import LEASE_MINUTES

RELEASE_REASONS = {"limit": "released_limit", "stuck": "released_stuck", "other": "released_other"}


def lease_expired() -> TivorError:
    return TivorError("refused", "LEASE_EXPIRED", "Your hold on this AI work ran out. It went back to the queue.",
                      "Stop working on it. Pick up new work with pg_tasks_list.")


def expire_leases(conn) -> int:
    """End every live lease past its expiry and put its task back on the queue. Safe to call any time.

    Call it in its own transaction (before the work that may raise), so a refusal never rolls it back.
    """
    rows = conn.execute(
        """UPDATE leases SET ended_at = now(), end_reason = 'expired'
           WHERE ended_at IS NULL AND expires_at < now() RETURNING task_id"""
    ).fetchall()
    if rows:
        conn.execute("UPDATE tasks SET status = 'queued' WHERE id = ANY(%s) AND status = 'claimed'",
                     ([r[0] for r in rows],))
    return len(rows)


def live_lease(conn, task_id: str, user_id: str, session_uuid) -> str:
    row = conn.execute(
        """SELECT id FROM leases WHERE task_id = %s AND user_id = %s AND work_session_id = %s
             AND ended_at IS NULL FOR UPDATE""",
        (task_id, user_id, session_uuid),
    ).fetchone()
    if row is None:
        raise lease_expired()
    return row[0]


def heartbeat(conn, task_id: str, user_id: str, session_uuid) -> str:
    lease_id = live_lease(conn, task_id, user_id, session_uuid)
    return conn.execute(
        """UPDATE leases SET heartbeat_at = now(), expires_at = now() + make_interval(mins => %s)
           WHERE id = %s RETURNING expires_at""", (LEASE_MINUTES, lease_id),
    ).fetchone()[0].isoformat()


def release(conn, task_id: str, user_id: str, session_uuid, reason: str) -> None:
    if reason not in RELEASE_REASONS:
        raise TivorError("invalid", "SCHEMA", "That reason is not one Tivor knows.",
                         "Use reason limit, stuck or other.")
    lease_id = live_lease(conn, task_id, user_id, session_uuid)
    conn.execute("UPDATE leases SET ended_at = now(), end_reason = %s WHERE id = %s",
                 (RELEASE_REASONS[reason], lease_id))
    conn.execute("UPDATE tasks SET status = 'queued' WHERE id = %s AND status = 'claimed'", (task_id,))
