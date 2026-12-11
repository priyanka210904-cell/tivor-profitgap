"""Automatic sign-in for local development (developers only; never staging or production).

Set `DEV_AUTO_SIGNIN=<email>` in .env and restart `python app.py live`: every /api request with no live session gets a
real web session for that person (a `web_sessions` row and an `auth.totp` audit line saying it was automatic), so
roles, row-level security and the audit trail work exactly as after a normal sign-in, and the console never shows the
sign-in page. Change the email to work as someone else; remove the line to get the sign-in page back.

Refused outside PG_ENV local and test (the API does not start). With it on, /api/dev/as?who=<email> signs one
browser in as someone else (a private window as the analyst while the normal window stays admin). The test suite clears it (tests/conftest.py), so the
sign-in tests always test the real sign-in.
"""

from __future__ import annotations

from datetime import timedelta

from fastapi import FastAPI, Request
from starlette.concurrency import run_in_threadpool

from pg.audit import append
from pg.auth import sessions
from pg.auth.config import SESSION_ABSOLUTE, SESSION_COOKIE, cookie_domain, cookie_secure, is_local
from pg.core.env import setting
from pg.core.log import get_logger
from pg.db.connect import connect
from services.api.auth import ip_hash

log = get_logger("api.dev_signin")

# The sign-in steps and sign-out run as they are: a sign-out ends the session, the next request starts a new one.
LEFT_ALONE = ("/api/auth/", "/api/logout", "/api/dev/as")


class DevSignInError(RuntimeError):
    pass


def auto_email() -> str:
    return setting("DEV_AUTO_SIGNIN", "").strip().lower()


def _session_for(raw: str | None, email: str, request: Request) -> str | None:
    """None when the cookie is a live session already; else the raw value of a new session for `email`."""
    with connect() as conn:
        if raw and sessions.touch(conn, raw) is not None:
            return None
        row = conn.execute("SELECT id::text FROM users WHERE lower(email::text) = %s AND status = 'active'",
                           (email,)).fetchone()
        if row is None:
            log.error("DEV_AUTO_SIGNIN names no active person", extra={"email": email})
            return None
        new = sessions.create(conn, row[0])
        append(conn, actor_kind="person", channel="web", action="auth.totp", outcome="ok", user_id=row[0],
               reason="automatic sign-in for local development (DEV_AUTO_SIGNIN)", ip_hash=ip_hash(request))
    return new


def _with_cookie(scope: dict, raw: str) -> None:
    """Put the new session in the request's Cookie header, in place of any dead one."""
    headers = [(k, v) for k, v in scope["headers"] if k != b"cookie"]
    old = dict(scope["headers"]).get(b"cookie", b"").decode("latin-1")
    kept = [p for p in (s.strip() for s in old.split(";")) if p and not p.startswith(f"{SESSION_COOKIE}=")]
    headers.append((b"cookie", "; ".join(kept + [f"{SESSION_COOKIE}={raw}"]).encode("latin-1")))
    scope["headers"] = headers


def install(api: FastAPI) -> None:
    email = auto_email()
    if not email:
        return
    if not is_local():
        raise DevSignInError("DEV_AUTO_SIGNIN is for local development only. Remove it from this server's settings.")
    log.warning("automatic sign-in is on: every visitor works as this person", extra={"email": email})

    @api.get("/api/dev/as")
    def sign_in_as(request: Request, who: str):
        """Local development only: this browser signs in as `who` (an email) from now on, while other browsers keep
        the DEV_AUTO_SIGNIN person. Open it in a private window to work as two people at once:
        http://localhost:8000/api/dev/as?who=analyst@tivor.local"""
        from fastapi.responses import RedirectResponse
        raw = _session_for(None, who.strip().lower(), request)
        if raw is None:
            return RedirectResponse(setting("DEV_CONSOLE_URL", "http://localhost:5173/"), status_code=303)
        response = RedirectResponse(setting("DEV_CONSOLE_URL", "http://localhost:5173/"), status_code=303)
        response.set_cookie(SESSION_COOKIE, raw, httponly=True, secure=cookie_secure(), samesite="lax", path="/",
                            domain=cookie_domain(), max_age=SESSION_ABSOLUTE // timedelta(seconds=1))
        return response

    @api.middleware("http")
    async def auto_signin(request: Request, call_next):
        path = request.url.path
        if not path.startswith("/api/") or path.startswith(LEFT_ALONE):
            return await call_next(request)
        new = await run_in_threadpool(_session_for, request.cookies.get(SESSION_COOKIE), email, request)
        if new is None:
            return await call_next(request)
        _with_cookie(request.scope, new)
        response = await call_next(request)
        response.set_cookie(SESSION_COOKIE, new, httponly=True, secure=cookie_secure(), samesite="lax", path="/",
                            domain=cookie_domain(), max_age=SESSION_ABSOLUTE // timedelta(seconds=1))
        return response
