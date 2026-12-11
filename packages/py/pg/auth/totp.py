"""6-digit app codes (TOTP, RFC 6238: HMAC-SHA-1, 30-second steps, 6 digits; CLAUDE.md §9.2 item 46).

    verify(conn, user_id, code) -> bool
        True only when the code matches the person's secret at the current step or one step either side,
        that step (or a later one) was not already used, and the person is not locked out.
        A wrong code is counted towards the lockout (pg.auth.lockout). Commit the transaction even when
        it returns False, so the failure is kept.
    new_secret() -> base32 secret;  otpauth_uri(secret, email) -> URI for the authenticator app QR.
    code_at(secret, unix_time) -> the 6-digit code (used by tests and the dev tools).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
from urllib.parse import quote

from pg.auth import clock, lockout

STEP_SECONDS = 30
DIGITS = 6
WINDOW = 1                        # ±1 step


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii")


def otpauth_uri(secret: str, email: str, issuer: str = "Tivor") -> str:
    return (f"otpauth://totp/{quote(issuer)}:{quote(email)}?secret={secret}&issuer={quote(issuer)}"
            f"&algorithm=SHA1&digits={DIGITS}&period={STEP_SECONDS}")


def _code_for_step(secret: str, step: int) -> str:
    key = base64.b32decode(secret.upper() + "=" * (-len(secret) % 8))
    mac = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = mac[-1] & 0x0F
    value = struct.unpack(">I", mac[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(value % (10 ** DIGITS)).zfill(DIGITS)


def code_at(secret: str, unix_time: int) -> str:
    return _code_for_step(secret, unix_time // STEP_SECONDS)


def matching_step(secret: str, code: str, unix_time: int) -> int | None:
    """The step (current ±1) whose code equals `code`, compared in constant time; None if none."""
    if not (isinstance(code, str) and len(code) == DIGITS and code.isascii() and code.isdigit()):
        return None
    now_step = unix_time // STEP_SECONDS
    found = None
    for step in range(now_step - WINDOW, now_step + WINDOW + 1):
        if hmac.compare_digest(_code_for_step(secret, step), code) and found is None:
            found = step
    return found


def verify(conn, user_id: str, code: str) -> bool:
    if lockout.locked_until(conn, user_id) is not None:
        return False
    row = conn.execute("SELECT totp_secret, totp_last_step FROM dev_users WHERE user_id = %s FOR UPDATE",
                       (user_id,)).fetchone()
    step = matching_step(row[0], code, int(clock.now().timestamp())) if row else None
    if step is None or (row[1] is not None and step <= row[1]):
        lockout.record_failure(conn, user_id, "totp")
        return False
    conn.execute("UPDATE dev_users SET totp_last_step = %s WHERE user_id = %s", (step, user_id))
    return True
