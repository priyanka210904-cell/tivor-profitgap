"""The local dev login stub (02 §16.5; CLAUDE.md §9.2 item 79): the same surface as the WorkOS adapter will have.

Every method takes the caller's connection and works inside its transaction; commit it even when a check fails,
so wrong tries are kept for the lockout. `provision(conn, user_id)` (used by `python app.py dev-logins` and the
tests) creates a fresh random password and code secret for a synthetic person and returns them once.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import datetime

from pg.auth import clock, lockout, sessions, totp
from pg.auth.passwords import check_password, hash_password


@dataclass(frozen=True)
class Check:
    ok: bool
    user_id: str | None = None
    locked_until: datetime | None = None      # set when the person is (or just became) locked out


def provision(conn, user_id: str) -> tuple[str, str]:
    """New random password + code secret for this person (dev only). Returns (password, secret); store nothing
    else. Clears any lockout and makes old codes unusable."""
    password = secrets.token_urlsafe(12)
    secret = totp.new_secret()
    conn.execute(
        """INSERT INTO dev_users (user_id, password_hash, totp_secret, totp_last_step, enrolled_at)
           VALUES (%s, %s, %s, NULL, %s)
           ON CONFLICT (user_id) DO UPDATE SET password_hash = EXCLUDED.password_hash,
                 totp_secret = EXCLUDED.totp_secret, totp_last_step = NULL, enrolled_at = EXCLUDED.enrolled_at""",
        (user_id, hash_password(password), secret, clock.now()))
    lockout.clear(conn, user_id)
    return password, secret


class DevLoginStub:
    name = "dev_stub"

    def authenticate_password(self, conn, email: str, password: str) -> Check:
        row = conn.execute(
            """SELECT u.id::text, u.status, d.password_hash FROM users u LEFT JOIN dev_users d ON d.user_id = u.id
                WHERE u.email = %s""", (email,)).fetchone()
        if row is None:
            check_password(password, None)            # same work as a real check: no timing hint
            return Check(False)
        user_id, status, stored = row
        if (until := lockout.locked_until(conn, user_id)) is not None:
            return Check(False, user_id, until)
        if check_password(password, stored) and status == "active":
            return Check(True, user_id)
        return Check(False, user_id, lockout.record_failure(conn, user_id, "password"))

    def start_totp_enrolment(self, conn, user_id: str) -> tuple[str, str]:
        secret = totp.new_secret()
        email = conn.execute("SELECT email::text FROM users WHERE id = %s", (user_id,)).fetchone()[0]
        conn.execute("UPDATE dev_users SET totp_secret = %s, totp_last_step = NULL WHERE user_id = %s",
                     (secret, user_id))
        return secret, totp.otpauth_uri(secret, email)

    def verify_totp(self, conn, user_id: str, code: str) -> Check:
        if (until := lockout.locked_until(conn, user_id)) is not None:
            return Check(False, user_id, until)
        if totp.verify(conn, user_id, code):
            lockout.clear(conn, user_id)
            return Check(True, user_id)
        return Check(False, user_id, lockout.locked_until(conn, user_id))

    def step_up(self, conn, user_id: str, password: str, code: str) -> Check:
        """Password and a fresh code again (sign-off and admin changes, 02 §7.4). Both must pass."""
        if (until := lockout.locked_until(conn, user_id)) is not None:
            return Check(False, user_id, until)
        stored = conn.execute("SELECT password_hash FROM dev_users WHERE user_id = %s", (user_id,)).fetchone()
        if not check_password(password, stored[0] if stored else None):
            return Check(False, user_id, lockout.record_failure(conn, user_id, "password"))
        return self.verify_totp(conn, user_id, code)

    def create_session(self, conn, user_id: str) -> str:
        return sessions.create(conn, user_id)

    def revoke_session(self, conn, raw: str | None) -> str | None:
        return sessions.revoke(conn, raw)
