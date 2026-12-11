"""Sign-in routes (02 §7.1, §19.5 actions auth.csrf, auth.password, auth.totp, auth.logout, me.get; plus the
step-up re-check of §7.4). Local dev login stub behind pg.auth.provider(); WorkOS replaces it later.

    GET  /api/csrf             -> {"csrf_token"}                      (send it as X-CSRF-Token on every non-GET)
    POST /api/auth/password    {"email","password"} -> {"pending_token","next":"totp"}
    POST /api/auth/totp        {"pending_token","code"} -> {"me":{…},"csrf_token"}  + sets the session cookie
    POST /api/auth/step-up     {"password","code"} -> {"step_up_at"}    (signed in; sign-off and admin changes)
    POST /api/logout           -> {"signed_out": true}                 (revokes the session, clears the cookie)
    GET  /api/me               -> {"id","email","displayName","roles","actingRole","stepUpAt"}

Every success, refusal and lockout writes an audit row (channel web). Errors: 401 SESSION_EXPIRED (wrong
password or code, sign-in expired, bad page token), 429 RATE_LIMITED (locked for 15 minutes), 422 SCHEMA.
The API refuses to start without WEB_SESSION_SECRET (S1) or outside local development (no WorkOS adapter yet).
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict

from pg.audit import append
from pg.auth import clock, provider, sessions
from pg.auth.config import CHALLENGE_TTL, SESSION_ABSOLUTE, SESSION_COOKIE, cookie_domain, cookie_secure, \
    session_secret
from pg.core.errors import TivorError
from pg.db.connect import connect
from services.api.auth import csrf_for_session, ip_hash, iso, issue_csrf, require_csrf
from services.api.deps import WebUser, current_user


def startup_check() -> None:
    """Refuse to start without the session secret, or with the dev stub outside local development (S1)."""
    session_secret()
    provider()


router = APIRouter(on_startup=[startup_check])


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PasswordIn(_Body):
    email: str
    password: str


class TotpIn(_Body):
    pending_token: str
    code: str


class StepUpIn(_Body):
    password: str
    code: str


def _wrong_password() -> TivorError:
    return TivorError("session_expired", "SESSION_EXPIRED", "That email and password don't match.",
                      "Check them and try again. After 5 wrong tries the account is locked for 15 minutes.")


def _wrong_code() -> TivorError:
    return TivorError("session_expired", "SESSION_EXPIRED", "That code didn't work.",
                      "Enter the 6-digit code your app shows now. It changes every 30 seconds.")


def _locked(until: datetime) -> TivorError:
    seconds = -(-(until - clock.now()) // timedelta(seconds=1))          # whole seconds, rounded up
    return TivorError("rate_limited", "RATE_LIMITED", "Too many wrong tries. Your account is locked for 15 minutes.",
                      "Wait 15 minutes, then try again. Ask your admin if you are stuck.", retryable=True,
                      details={"retry_after_s": str(max(seconds, 1))})


def _audit(conn, request: Request, action: str, outcome: str, user_id: str | None, reason: str | None = None):
    append(conn, actor_kind="person", channel="web", action=action, outcome=outcome, user_id=user_id,
           reason=reason, ip_hash=ip_hash(request))


def _audit_lock(conn, request: Request, user_id: str) -> None:
    _audit(conn, request, "auth.lockout", "refused", user_id, "locked for 15 minutes after 5 wrong tries")


def _me(user_id: str, email: str, name: str, roles, step_up_at) -> dict:
    return {"id": user_id, "email": email, "displayName": name, "roles": list(roles), "actingRole": None,
            "stepUpAt": step_up_at}


@router.get("/api/csrf")
def get_csrf(request: Request, response: Response) -> dict:
    return {"csrf_token": issue_csrf(request, response)}


@router.post("/api/auth/password", dependencies=[Depends(require_csrf)])
def password_step(body: PasswordIn, request: Request) -> dict:
    p = provider()
    pending = None
    with connect() as conn:
        check = p.authenticate_password(conn, body.email.strip(), body.password)
        if check.ok:
            pending = secrets.token_urlsafe(32)
            now = clock.now()
            conn.execute("INSERT INTO auth_challenges (id_hash, user_id, created_at, expires_at) "
                         "VALUES (%s, %s, %s, %s)",
                         (hashlib.sha256(pending.encode()).digest(), check.user_id, now, now + CHALLENGE_TTL))
            _audit(conn, request, "auth.password", "ok", check.user_id)
        else:
            _audit(conn, request, "auth.password", "refused", check.user_id,
                   "locked" if check.locked_until else "wrong email or password")
            if check.locked_until:
                _audit_lock(conn, request, check.user_id)
    if check.locked_until:
        raise _locked(check.locked_until)
    if not check.ok:
        raise _wrong_password()
    return {"pending_token": pending, "next": "totp"}


@router.post("/api/auth/totp", dependencies=[Depends(require_csrf)])
def totp_step(body: TotpIn, request: Request, response: Response) -> dict:
    p = provider()
    raw = me = None
    check = None
    with connect() as conn:
        row = conn.execute("SELECT user_id::text, expires_at, used_at FROM auth_challenges WHERE id_hash = %s "
                           "FOR UPDATE", (hashlib.sha256(body.pending_token.encode()).digest(),)).fetchone()
        if row is None or row[2] is not None or clock.now() >= row[1]:
            _audit(conn, request, "auth.totp", "refused", row[0] if row else None, "sign-in step expired")
        else:
            user_id = row[0]
            check = p.verify_totp(conn, user_id, body.code)
            if check.ok:
                conn.execute("UPDATE auth_challenges SET used_at = %s WHERE id_hash = %s",
                             (clock.now(), hashlib.sha256(body.pending_token.encode()).digest()))
                sessions.revoke(conn, request.cookies.get(SESSION_COOKIE))      # never reuse an older cookie
                raw = p.create_session(conn, user_id)
                u = conn.execute("SELECT email::text, display_name, roles::text[] FROM users WHERE id = %s",
                                 (user_id,)).fetchone()
                me = _me(user_id, u[0], u[1], u[2], None)
                _audit(conn, request, "auth.totp", "ok", user_id)
            else:
                _audit(conn, request, "auth.totp", "refused", user_id,
                       "locked" if check.locked_until else "wrong code")
                if check.locked_until:
                    _audit_lock(conn, request, user_id)
    if check is None:
        raise TivorError("session_expired", "SESSION_EXPIRED", "Your sign-in took too long.",
                         "Start again with your email and password.")
    if check.locked_until:
        raise _locked(check.locked_until)
    if not check.ok:
        raise _wrong_code()
    response.set_cookie(SESSION_COOKIE, raw, httponly=True, secure=cookie_secure(), samesite="lax", path="/",
                        domain=cookie_domain(), max_age=SESSION_ABSOLUTE // timedelta(seconds=1))
    return {"me": me, "csrf_token": csrf_for_session(raw)}


@router.post("/api/auth/step-up", dependencies=[Depends(require_csrf)])
def step_up(body: StepUpIn, request: Request, user: WebUser = Depends(current_user)) -> dict:
    p = provider()
    at = None
    with connect() as conn:
        check = p.step_up(conn, user.user_id, body.password, body.code)
        if check.ok:
            at = sessions.mark_step_up(conn, request.cookies.get(SESSION_COOKIE))
            _audit(conn, request, "auth.stepup", "ok", user.user_id)
        else:
            _audit(conn, request, "auth.stepup", "refused", user.user_id,
                   "locked" if check.locked_until else "wrong password or code")
            if check.locked_until:
                _audit_lock(conn, request, user.user_id)
    if check.locked_until:
        raise _locked(check.locked_until)
    if not check.ok:
        raise TivorError("session_expired", "SESSION_EXPIRED", "That password or code didn't work.",
                         "Type your password again and the 6-digit code your app shows now.")
    return {"step_up_at": iso(at)}


@router.post("/api/logout", dependencies=[Depends(require_csrf)])
def logout(request: Request, response: Response) -> dict:
    with connect() as conn:
        user_id = sessions.revoke(conn, request.cookies.get(SESSION_COOKIE))
        _audit(conn, request, "auth.logout", "ok", user_id)
    response.delete_cookie(SESSION_COOKIE, path="/", domain=cookie_domain())
    return {"signed_out": True}


@router.get("/api/me")
def me(user: WebUser = Depends(current_user)) -> dict:
    return _me(user.user_id, user.email, user.display_name, user.roles, user.step_up_at)
