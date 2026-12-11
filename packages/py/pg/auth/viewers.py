"""Client viewer sign-in on the local dev login stub (02 §13.3 step 2, §19.5 `viewers.login`; CLAUDE.md §9.2 items
74 and 79). A viewer is a client's person who may open that client's published dashboards and nothing else: a row
in `client_viewers`, never a team member in `users`. They sign in with the same three steps as the team (password,
then a 6-digit code, then a browser session), against their own tables (0031). WorkOS replaces this in staging and
production (the same surface), so `pg.auth.provider()`'s local-only rule applies here too.

    password, secret = provision(conn, viewer_id)          # tests and dev only; returned once, stored hashed
    check = authenticate_password(conn, email, password)    # Check(ok, viewer_id, locked_until)
    check = verify_totp(conn, viewer_id, code)
    raw = create_session(conn, viewer_id)                   # cookie value; web_sessions keeps only its SHA-256
    v = touch(conn, raw)                                    # live viewer session dict, or None

Every method works inside the caller's transaction; commit it even when a check fails (the lockout keeps wrong tries).
"""

from __future__ import annotations

import secrets

from pg.auth import clock, lockout, totp
from pg.auth.config import SESSION_ABSOLUTE, SESSION_IDLE, is_local, pg_env
from pg.auth.dev_stub import Check
from pg.auth.passwords import check_password, hash_password
from pg.auth.sessions import id_hash


def require_local() -> None:
    if not is_local():
        raise RuntimeError(f"PG_ENV={pg_env()}: the viewer dev login stub never runs outside local development, and "
                           "the WorkOS viewer sign-in is not built yet. Refusing.")


def provision(conn, viewer_id: str) -> tuple[str, str]:
    """A fresh random password and code secret for a synthetic viewer (dev and tests only)."""
    require_local()
    password, secret = secrets.token_urlsafe(12), totp.new_secret()
    conn.execute(
        """INSERT INTO dev_viewers (viewer_id, password_hash, totp_secret, totp_last_step, enrolled_at)
           VALUES (%s, %s, %s, NULL, %s)
           ON CONFLICT (viewer_id) DO UPDATE SET password_hash = EXCLUDED.password_hash,
                 totp_secret = EXCLUDED.totp_secret, totp_last_step = NULL, enrolled_at = EXCLUDED.enrolled_at""",
        (viewer_id, hash_password(password), secret, clock.now()))
    lockout.clear(conn, viewer_id, "viewer")
    return password, secret


def authenticate_password(conn, email: str, password: str) -> Check:
    require_local()
    row = conn.execute(
        """SELECT v.id::text, v.status, d.password_hash FROM client_viewers v
             LEFT JOIN dev_viewers d ON d.viewer_id = v.id WHERE v.email = %s""", (email,)).fetchone()
    if row is None:
        check_password(password, None)                    # same work as a real check: no timing hint
        return Check(False)
    viewer_id, status, stored = row
    if (until := lockout.locked_until(conn, viewer_id, "viewer")) is not None:
        return Check(False, viewer_id, until)
    if check_password(password, stored) and status == "active":
        return Check(True, viewer_id)
    return Check(False, viewer_id, lockout.record_failure(conn, viewer_id, "password", "viewer"))


def verify_totp(conn, viewer_id: str, code: str) -> Check:
    require_local()
    if (until := lockout.locked_until(conn, viewer_id, "viewer")) is not None:
        return Check(False, viewer_id, until)
    row = conn.execute("SELECT totp_secret, totp_last_step FROM dev_viewers WHERE viewer_id = %s FOR UPDATE",
                       (viewer_id,)).fetchone()
    step = totp.matching_step(row[0], code, int(clock.now().timestamp())) if row else None
    if step is None or (row[1] is not None and step <= row[1]):
        return Check(False, viewer_id, lockout.record_failure(conn, viewer_id, "totp", "viewer"))
    conn.execute("UPDATE dev_viewers SET totp_last_step = %s WHERE viewer_id = %s", (step, viewer_id))
    lockout.clear(conn, viewer_id, "viewer")
    return Check(True, viewer_id)


def create_session(conn, viewer_id: str) -> str:
    raw = secrets.token_urlsafe(32)
    now = clock.now()
    conn.execute(
        """INSERT INTO web_sessions (id_hash, viewer_id, workos_session_id, created_at, last_seen_at, expires_at)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        (id_hash(raw), viewer_id, f"dev_{secrets.token_hex(12)}", now, now, now + SESSION_ABSOLUTE))
    return raw


def touch(conn, raw: str | None) -> dict | None:
    """The live viewer session for this cookie value; None when missing, revoked, past 12 hours, idle for more than
    30 minutes, or the viewer is suspended. A team member's session is never a viewer session (and the reverse:
    pg.auth.sessions.touch joins `users`, so a viewer's cookie never signs anyone in to the team screens)."""
    if not raw:
        return None
    row = conn.execute(
        """SELECT ws.viewer_id::text, ws.expires_at, ws.last_seen_at, ws.revoked_at,
                  v.client_id::text, v.email::text, v.status
             FROM web_sessions ws JOIN client_viewers v ON v.id = ws.viewer_id
            WHERE ws.id_hash = %s FOR UPDATE OF ws""", (id_hash(raw),)).fetchone()
    if row is None:
        return None
    viewer_id, expires_at, last_seen, revoked_at, client_id, email, status = row
    now = clock.now()
    if revoked_at is not None or now >= expires_at or now - last_seen > SESSION_IDLE or status != "active":
        return None
    conn.execute("UPDATE web_sessions SET last_seen_at = %s WHERE id_hash = %s", (now, id_hash(raw)))
    return {"viewer_id": viewer_id, "client_id": client_id, "email": email}


def revoke_all(conn, viewer_id: str) -> int:
    """End every live session of this viewer (on suspension). Returns how many."""
    return conn.execute("UPDATE web_sessions SET revoked_at = %s WHERE viewer_id = %s AND revoked_at IS NULL",
                        (clock.now(), viewer_id)).rowcount


INACTIVE_DAYS = 90   # CLAUDE.md §9.2 item 74; owner F3 2026-12-02: not signed in for 90 days (since the invite if never)


def suspend_inactive(conn, now=None, days: int = INACTIVE_DAYS) -> list[str]:
    """The daily 90-day suspension (item 10 plan §4 task 4): every active viewer with no successful sign-in in the last
    `days` days, counted from the invite when there is none, is suspended, its sessions end, and code writes one
    `viewers.suspend` audit row each. Returns the suspended viewer ids. Deactivating the WorkOS user waits for staging."""
    from datetime import timedelta

    from pg.audit import append

    cutoff = (now or clock.now()) - timedelta(days=days)
    rows = conn.execute(
        """SELECT v.id::text, v.client_id::text FROM client_viewers v
           WHERE v.status = 'active'
             AND COALESCE((SELECT max(a.at) FROM audit_events a WHERE a.action = 'viewers.login' AND a.outcome = 'ok'
                           AND a.user_id = v.id), v.created_at) < %s
           ORDER BY v.id""", (cutoff,)).fetchall()
    for vid, client_id in rows:
        conn.execute("UPDATE client_viewers SET status = 'suspended' WHERE id = %s", (vid,))
        ended = revoke_all(conn, vid)
        append(conn, actor_kind="code", channel="code", action="viewers.suspend", outcome="ok", user_id=vid,
               client_id=client_id, reason=f"not signed in for {days} days; sessions ended: {ended}")
    return [r[0] for r in rows]
