"""Who is signed in, and the CSRF check (02 §7.1, §19.2; Phase 2 part B, local dev login stub of 02 §16.5).

`session_user(request) -> WebUser | None`
    Reads the `tivor_session` cookie, finds the SHA-256 of it in `web_sessions`, and returns the person when the
    session is not revoked, younger than 12 hours and used within the last 30 minutes (then moves last-seen).
    Roles come from `users.roles`. `services.api.deps.current_user` calls it (401 SESSION_EXPIRED on None).

`require_csrf` (FastAPI dependency) — put it on EVERY state-changing route (POST/PUT/PATCH/DELETE):

    from fastapi import Depends
    from services.api.auth import require_csrf
    from services.api.deps import WebUser, current_user

    @router.post("/api/jobs/{job_id}/files-complete", dependencies=[Depends(require_csrf)])
    def files_complete(job_id: str, user: WebUser = Depends(current_user)): ...

    # or for a whole router:  router = APIRouter(dependencies=[Depends(require_csrf)])   (GETs pass through)

    The browser gets the token from `GET /api/csrf` -> {"csrf_token": "..."} and sends it on every non-GET as the
    header `X-CSRF-Token`. The token is an HMAC (key WEB_SESSION_SECRET) of the session cookie, so it changes at
    sign-in (the sign-in response returns the new one) and is useless with another person's session. Before
    sign-in it is tied to a random `tivor_csrf` cookie instead. A missing or wrong token is refused with
    401 SESSION_EXPIRED ("refresh the page") and an audit row.

Tests that do not exercise sign-in can still override `services.api.deps.current_user` with
`app.dependency_overrides`; override `require_csrf` the same way if they post without a browser.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

from fastapi import Request, Response

from pg.audit import append_now
from pg.auth import sessions
from pg.auth.config import (CSRF_COOKIE, CSRF_HEADER, SESSION_COOKIE, cookie_domain, cookie_secure,
                            session_secret)
from pg.core.errors import TivorError
from pg.db.connect import connect
from services.api.deps import WebUser

SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def session_user(request: Request) -> WebUser | None:
    raw = request.cookies.get(SESSION_COOKIE)
    if not raw:
        return None
    with connect() as conn:
        s = sessions.touch(conn, raw)
    if s is None:
        return None
    step_up = s["step_up_at"]
    return WebUser(user_id=s["user_id"], email=s["email"], display_name=s["display_name"], roles=s["roles"],
                   session_id_hash=s["id_hash"], step_up_at=iso(step_up) if step_up else None)


def iso(when) -> str:
    from datetime import timezone

    return when.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def ip_hash(request: Request) -> bytes | None:
    host = request.client.host if request.client else None
    return hashlib.sha256(host.encode("utf-8")).digest() if host else None


def _token(kind: str, value: str) -> str:
    mac = hmac.new(session_secret(), f"{kind}:{value}".encode("utf-8"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).decode("ascii").rstrip("=")


def csrf_for_session(raw_session: str) -> str:
    return _token("session", raw_session)


def _expected(request: Request) -> str | None:
    raw = request.cookies.get(SESSION_COOKIE)
    if raw:
        return csrf_for_session(raw)
    nonce = request.cookies.get(CSRF_COOKIE)
    return _token("nonce", nonce) if nonce else None


def issue_csrf(request: Request, response: Response) -> str:
    """The token for this browser (GET /api/csrf). Sets the pre-sign-in `tivor_csrf` cookie when needed."""
    expected = _expected(request)
    if expected:
        return expected
    nonce = secrets.token_urlsafe(32)
    response.set_cookie(CSRF_COOKIE, nonce, httponly=True, secure=cookie_secure(), samesite="lax", path="/",
                        domain=cookie_domain())
    return _token("nonce", nonce)


def require_csrf(request: Request) -> None:
    if request.method in SAFE_METHODS:
        return
    expected = _expected(request)
    sent = request.headers.get(CSRF_HEADER, "")
    if expected and sent and hmac.compare_digest(expected.encode("utf-8"), sent.encode("utf-8")):
        return
    append_now(actor_kind="person", channel="web", action="auth.csrf", outcome="refused",
               reason="missing or wrong page token", ip_hash=ip_hash(request))
    raise TivorError("session_expired", "SESSION_EXPIRED", "This page is out of date.",
                     "Refresh the page and try again.")
