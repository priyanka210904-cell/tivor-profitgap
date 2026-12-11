"""Sign-in for people (02 §7.1, §16.5): password, then a 6-digit app code (TOTP), then a browser session.

    from pg.auth import provider
    p = provider()                                   # the dev login stub when PG_ENV is local (the default)
    check = p.authenticate_password(conn, email, password)
    check = p.verify_totp(conn, user_id, code)       # pg.auth.totp.verify(conn, user_id, code) -> bool also works
    raw = p.create_session(conn, user_id)            # cookie value; web_sessions keeps only its SHA-256

Modules: clock (injectable time), config (settings, no fallback secret), passwords (scrypt), totp (RFC 6238),
lockout (5 wrong tries in 15 min -> locked 15 min), sessions (web_sessions, 12 h absolute / 30 min idle),
dev_stub (the local double), dev_logins (`python app.py dev-logins`).
The WorkOS adapter (staging, production) is not built yet: provider() refuses outside local.
"""

from __future__ import annotations

from typing import Protocol

from pg.auth.config import is_local, pg_env


class Provider(Protocol):
    name: str

    def authenticate_password(self, conn, email: str, password: str): ...
    def start_totp_enrolment(self, conn, user_id: str) -> tuple[str, str]: ...
    def verify_totp(self, conn, user_id: str, code: str): ...
    def step_up(self, conn, user_id: str, password: str, code: str): ...
    def create_session(self, conn, user_id: str) -> str: ...
    def revoke_session(self, conn, raw: str | None) -> str | None: ...


def provider() -> Provider:
    if not is_local():
        raise RuntimeError(f"PG_ENV={pg_env()}: the dev login stub never runs outside local development, and the "
                           "WorkOS sign-in adapter is not built yet. Refusing to start.")
    from pg.auth.dev_stub import DevLoginStub

    return DevLoginStub()
