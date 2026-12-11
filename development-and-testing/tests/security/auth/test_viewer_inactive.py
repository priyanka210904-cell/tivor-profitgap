"""The daily 90-day viewer suspension (CLAUDE.md §9.2 item 74; owner F3 2026-12-02; item 10 plan §4 task 4)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from pg.audit import append
from pg.auth.viewers import suspend_inactive
from pg.db.connect import connect
from tests.security.auth.viewer_kit import make_client, make_viewer


def test_only_viewers_not_signed_in_for_90_days_are_suspended(people):
    admin = people["reviewer"]["id"]
    now = datetime.now(timezone.utc)
    with connect() as conn:
        c = make_client(conn, admin)
        old, back, new = (make_viewer(conn, c, admin)["id"] for _ in range(3))
        conn.execute("UPDATE client_viewers SET created_at = %s WHERE id = ANY(%s::uuid[])",
                     (now - timedelta(days=120), [old, back]))
        append(conn, actor_kind="client_viewer", channel="web", action="viewers.login", outcome="ok", user_id=back,
               client_id=c)                                   # signed in today: stays active
        conn.commit()
        gone = suspend_inactive(conn, now=now)
        conn.commit()
        status = dict(conn.execute("SELECT id::text, status FROM client_viewers WHERE client_id = %s", (c,)).fetchall())
        rows = conn.execute("SELECT actor_kind::text, reason FROM audit_events WHERE user_id = %s "
                            "AND action = 'viewers.suspend'", (old,)).fetchall()
    assert old in gone and back not in gone and new not in gone
    assert status == {old: "suspended", back: "active", new: "active"}
    assert len(rows) == 1 and rows[0][0] == "code" and rows[0][1].startswith("not signed in for 90 days")
