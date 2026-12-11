"""Password hashing for the dev login stub: scrypt from the standard library, constant-time compare.

    h = hash_password("…")          # 'scrypt$16384$8$1$<salt b64>$<hash b64>'
    check_password("…", h)          # True / False, never raises on a bad stored value
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

_N, _R, _P, _LEN = 2 ** 14, 8, 1, 32


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=_LEN, maxmem=64 * 1024 * 1024)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = _scrypt(password, salt, _N, _R, _P)
    b64 = lambda b: base64.b64encode(b).decode("ascii")  # noqa: E731
    return f"scrypt${_N}${_R}${_P}${b64(salt)}${b64(digest)}"


# A real hash of a random password, used when the email is unknown so both paths cost the same time.
_DUMMY = hash_password(secrets.token_urlsafe(16))


def check_password(password: str, stored: str | None) -> bool:
    if not stored:
        check_password(password, _DUMMY)
        return False
    try:
        algo, n, r, p, salt, digest = stored.split("$")
        if algo != "scrypt":
            return False
        got = _scrypt(password, base64.b64decode(salt), int(n), int(r), int(p))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, base64.b64decode(digest))
