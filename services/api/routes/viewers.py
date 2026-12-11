"""Client viewers: their sign-in (action `viewers.login`, client-facing) and the team's invite / list / suspend
(actions `viewers.invite`, `viewers.list`, `viewers.suspend`). 02 §13.3 steps 2-4, §19.5; CLAUDE.md §9.2 item 74;
08 AT-7.1. Local dev login stub only (pg.auth.viewers); WorkOS replaces it on staging.

Viewer sign-in, the same three steps as the team's (services/api/routes/auth.py), viewer accounts only:
    POST /v1/viewer/auth/password   {"email","password"} -> {"pending_token","next":"totp"}
    POST /v1/viewer/auth/totp       {"pending_token","code"} -> {"viewer":{…},"csrf_token"} + the session cookie
    POST /v1/viewer/auth/logout     -> {"signed_out": true}
    GET  /v1/viewer/me              -> {"id","email","clientId"}
The CSRF token comes from GET /api/csrf as for the team. A viewer session (web_sessions.viewer_id) opens only the
dashboard data routes (services/api/routes/dashboards.py); it never signs anyone in to the team screens.

The team (session + CSRF, roles from 02 §19.5):
    GET  /api/clients/{client_id}/viewers                          analyst, admin
    POST /api/clients/{client_id}/viewers  {"email"}               analyst, admin (the same email again: no change)
    POST /api/clients/{client_id}/viewers/{viewer_id}/suspend      admin (ends the viewer's sessions)
The invite stores the viewer; sending the invite email belongs to WorkOS (not built locally), so nothing is sent.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from typing import Iterator

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict

from pg.audit import append
from pg.auth import clock, viewers
from pg.auth.config import CHALLENGE_TTL, SESSION_ABSOLUTE, SESSION_COOKIE, cookie_domain, cookie_secure
from pg.core.errors import TivorError, not_found
from pg.db.connect import connect
from services.api.auth import csrf_for_session, ip_hash, require_csrf
from services.api.deps import WebUser, audit, current_user, require_roles, user_conn

router = APIRouter(tags=["viewers"])


@dataclass(frozen=True)
class Viewer:
    viewer_id: str
    client_id: str
    email: str


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PasswordIn(_Body):
    email: str
    password: str


class TotpIn(_Body):
    pending_token: str
    code: str


class InviteIn(_Body):
    email: str


# ---------- viewer session ----------

def session_viewer(request: Request) -> Viewer | None:
    raw = request.cookies.get(SESSION_COOKIE)
    if not raw:
        return None
    with connect() as conn:
        v = viewers.touch(conn, raw)
    return Viewer(v["viewer_id"], v["client_id"], v["email"]) if v else None


def current_viewer(request: Request) -> Viewer:
    v = session_viewer(request)
    if v is None:
        raise TivorError("session_expired", "SESSION_EXPIRED", "Please sign in again.",
                         "Sign in with your password and 6-digit code.")
    return v


@contextmanager
def viewer_conn(viewer: Viewer) -> Iterator:
    """A connection for one viewer request (D160, owner 2026-12-01): role tivor_viewer with `app.client_id` = the
    viewer's client and no `app.user_id`. The role reads no table; it may call viewer_dashboard() (which answers only
    for that client) and append its own audit rows (db/migrations/0035_viewer_role.sql; 02 §13.3 step 4)."""
    client_id = str(uuid.UUID(viewer.client_id))
    with connect() as conn:
        conn.execute("SET ROLE tivor_viewer")
        conn.execute("SELECT set_config('app.user_id', '', false), set_config('app.client_id', %s, false)",
                     (client_id,))
        conn.commit()
        yield conn


def audit_viewer(conn, viewer_id: str | None, action: str, outcome: str, *, client_id: str | None = None,
                 job_id: str | None = None, reason: str | None = None, request: Request | None = None) -> None:
    append(conn, actor_kind="client_viewer", channel="web", action=action, outcome=outcome, user_id=viewer_id,
           client_id=client_id, job_id=job_id, reason=reason, ip_hash=ip_hash(request) if request else None)


# ---------- viewer sign-in ----------

def _wrong(what: str) -> TivorError:
    return TivorError("session_expired", "SESSION_EXPIRED", f"That {what} didn't work.",
                      "Check it and try again. After 5 wrong tries the account is locked for 15 minutes.")


def _locked(until) -> TivorError:
    seconds = -(-(until - clock.now()) // timedelta(seconds=1))
    return TivorError("rate_limited", "RATE_LIMITED", "Too many wrong tries. Your account is locked for 15 minutes.",
                      "Wait 15 minutes, then try again.", retryable=True,
                      details={"retry_after_s": str(max(seconds, 1))})


@router.post("/v1/viewer/auth/password", dependencies=[Depends(require_csrf)])
def viewer_password(body: PasswordIn, request: Request) -> dict:
    pending = None
    with connect() as conn:
        check = viewers.authenticate_password(conn, body.email.strip(), body.password)
        if check.ok:
            pending = secrets.token_urlsafe(32)
            now = clock.now()
            conn.execute("INSERT INTO viewer_auth_challenges (id_hash, viewer_id, created_at, expires_at) "
                         "VALUES (%s, %s, %s, %s)",
                         (hashlib.sha256(pending.encode()).digest(), check.user_id, now, now + CHALLENGE_TTL))
            audit_viewer(conn, check.user_id, "viewers.login", "ok", reason="password", request=request)
        else:
            audit_viewer(conn, check.user_id, "viewers.login", "refused", request=request,
                         reason="locked" if check.locked_until else "wrong email or password")
    if check.locked_until:
        raise _locked(check.locked_until)
    if not check.ok:
        raise _wrong("email and password")
    return {"pending_token": pending, "next": "totp"}


@router.post("/v1/viewer/auth/totp", dependencies=[Depends(require_csrf)])
def viewer_totp(body: TotpIn, request: Request, response: Response) -> dict:
    raw = out = check = None
    token = hashlib.sha256(body.pending_token.encode()).digest()
    with connect() as conn:
        row = conn.execute("SELECT viewer_id::text, expires_at, used_at FROM viewer_auth_challenges "
                           "WHERE id_hash = %s FOR UPDATE", (token,)).fetchone()
        if row is None or row[2] is not None or clock.now() >= row[1]:
            audit_viewer(conn, row[0] if row else None, "viewers.login", "refused", request=request,
                         reason="sign-in step expired")
        else:
            check = viewers.verify_totp(conn, row[0], body.code)
            if check.ok:
                conn.execute("UPDATE viewer_auth_challenges SET used_at = %s WHERE id_hash = %s", (clock.now(), token))
                old = request.cookies.get(SESSION_COOKIE)
                if old:                                               # never reuse an older cookie
                    conn.execute("UPDATE web_sessions SET revoked_at = %s WHERE id_hash = %s AND revoked_at IS NULL",
                                 (clock.now(), hashlib.sha256(old.encode()).digest()))
                raw = viewers.create_session(conn, row[0])
                v = conn.execute("SELECT email::text, client_id::text FROM client_viewers WHERE id = %s",
                                 (row[0],)).fetchone()
                out = {"id": row[0], "email": v[0], "clientId": v[1]}
                audit_viewer(conn, row[0], "viewers.login", "ok", client_id=v[1], reason="code", request=request)
            else:
                audit_viewer(conn, row[0], "viewers.login", "refused", request=request,
                             reason="locked" if check.locked_until else "wrong code")
    if check is None:
        raise TivorError("session_expired", "SESSION_EXPIRED", "Your sign-in took too long.",
                         "Start again with your email and password.")
    if check.locked_until:
        raise _locked(check.locked_until)
    if not check.ok:
        raise _wrong("code")
    response.set_cookie(SESSION_COOKIE, raw, httponly=True, secure=cookie_secure(), samesite="lax", path="/",
                        domain=cookie_domain(), max_age=SESSION_ABSOLUTE // timedelta(seconds=1))
    return {"viewer": out, "csrf_token": csrf_for_session(raw)}


@router.post("/v1/viewer/auth/logout", dependencies=[Depends(require_csrf)])
def viewer_logout(request: Request, response: Response) -> dict:
    raw = request.cookies.get(SESSION_COOKIE)
    with connect() as conn:
        row = conn.execute("UPDATE web_sessions SET revoked_at = %s WHERE id_hash = %s AND revoked_at IS NULL "
                           "AND viewer_id IS NOT NULL RETURNING viewer_id::text",
                           (clock.now(), hashlib.sha256(raw.encode()).digest())).fetchone() if raw else None
        audit_viewer(conn, row[0] if row else None, "viewers.logout", "ok", request=request)
    response.delete_cookie(SESSION_COOKIE, path="/", domain=cookie_domain())
    return {"signed_out": True}


@router.get("/v1/viewer/me")
def viewer_me(viewer: Viewer = Depends(current_viewer)) -> dict:
    return {"id": viewer.viewer_id, "email": viewer.email, "clientId": viewer.client_id}


# ---------- the team: invite, list, suspend ----------

def _row(r) -> dict:
    return {"id": r[0], "email": r[1], "status": r[2], "invitedBy": r[3], "createdAt": r[4].isoformat()}


_COLUMNS = "id::text, email::text, status, invited_by::text, created_at"


def _client(conn, user: WebUser, client_id: str, action: str) -> None:
    """The client must exist for this person (row-level security); otherwise 404, audited as refused."""
    try:
        cid = str(uuid.UUID(client_id))
    except ValueError:
        raise not_found("client") from None
    if conn.execute("SELECT 1 FROM clients WHERE id = %s", (cid,)).fetchone() is None:
        audit(conn, user, action, "refused", reason="client not found or not visible")
        conn.commit()
        raise not_found("client")


def _refuse_role(conn, user: WebUser, action: str, client_id: str, *roles: str) -> None:
    try:
        require_roles(user, *roles)
    except TivorError:
        audit(conn, user, action, "refused", client_id=client_id, reason="role")
        conn.commit()
        raise


@router.get("/api/clients/{client_id}/viewers")
def viewers_list(client_id: str, user: WebUser = Depends(current_user)) -> dict:
    with user_conn(user) as conn:
        _client(conn, user, client_id, "viewers.list")
        _refuse_role(conn, user, "viewers.list", client_id, "admin", "analyst")
        rows = conn.execute(f"SELECT {_COLUMNS} FROM client_viewers WHERE client_id = %s ORDER BY created_at, email",
                            (client_id,)).fetchall()
        audit(conn, user, "viewers.list", "ok", client_id=client_id)
        return {"viewers": [_row(r) for r in rows]}


@router.post("/api/clients/{client_id}/viewers", dependencies=[Depends(require_csrf)])
def viewers_invite(client_id: str, body: InviteIn, user: WebUser = Depends(current_user)) -> dict:
    email = body.email.strip()
    if "@" not in email or " " in email or len(email) > 254:
        raise TivorError("invalid", "SCHEMA", "That email address doesn't look right.", "Check it and try again.",
                         details={"field_errors": [{"field": "email", "problem": "not an email address"}]})
    with user_conn(user) as conn:
        _client(conn, user, client_id, "viewers.invite")
        _refuse_role(conn, user, "viewers.invite", client_id, "admin", "analyst")
        same = conn.execute(f"SELECT {_COLUMNS} FROM client_viewers WHERE client_id = %s AND email = %s",
                            (client_id, email)).fetchone()
        if same is not None:                                  # idempotent: the same person again changes nothing
            audit(conn, user, "viewers.invite", "ok", client_id=client_id, reason="already invited")
            return {"viewer": _row(same), "invited": False}
        with connect() as owner:                              # a viewer email belongs to one client only
            elsewhere = owner.execute("SELECT 1 FROM client_viewers WHERE email = %s AND client_id <> %s",
                                      (email, client_id)).fetchone()
        if elsewhere is not None:
            audit(conn, user, "viewers.invite", "refused", client_id=client_id,
                  reason="this email can already see another client's dashboards")
            conn.commit()
            raise TivorError("refused", "NOT_MEMBER", "This person can already see another client's dashboards.",
                             "Use a different email address for this client.")
        row = conn.execute(
            f"""INSERT INTO client_viewers (client_id, workos_user_id, email, invited_by)
                VALUES (%s, %s, %s, %s) RETURNING {_COLUMNS}""",
            (client_id, f"dev_viewer_{uuid.uuid4().hex}", email, user.user_id)).fetchone()
        audit(conn, user, "viewers.invite", "ok", client_id=client_id)
        return {"viewer": _row(row), "invited": True}


@router.post("/api/clients/{client_id}/viewers/{viewer_id}/suspend", dependencies=[Depends(require_csrf)])
def viewers_suspend(client_id: str, viewer_id: str, user: WebUser = Depends(current_user)) -> dict:
    with user_conn(user) as conn:
        _client(conn, user, client_id, "viewers.suspend")
        _refuse_role(conn, user, "viewers.suspend", client_id, "admin")
        try:
            vid = str(uuid.UUID(viewer_id))
        except ValueError:
            raise not_found("viewer") from None
        row = conn.execute(f"UPDATE client_viewers SET status = 'suspended' WHERE id = %s AND client_id = %s "
                           f"RETURNING {_COLUMNS}", (vid, client_id)).fetchone()
        if row is None:
            audit(conn, user, "viewers.suspend", "refused", client_id=client_id, reason="viewer not found")
            conn.commit()
            raise not_found("viewer")
        with connect() as owner:                              # web_sessions has no client row-level policy
            ended = viewers.revoke_all(owner, vid)
        audit(conn, user, "viewers.suspend", "ok", client_id=client_id, reason=f"sessions ended: {ended}")
        return {"viewer": _row(row)}
