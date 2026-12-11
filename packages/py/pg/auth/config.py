"""Sign-in settings (S1: no fallback secrets; a missing secret stops the service).

- `WEB_SESSION_SECRET` (required, at least 32 characters): keys the CSRF tokens. Generate one with
  `python -c "import secrets; print(secrets.token_urlsafe(48))"` and put it in .env.
- `PG_ENV` (not secret; `local` when unset): `local` / `test` use the dev login stub; `staging` / `production`
  refuse it (WorkOS is not wired yet, so the API refuses to start there).
- `SESSION_COOKIE_DOMAIN` (not secret, optional): the parent domain (`.<domain>`) in staging and production.
"""

from __future__ import annotations

from datetime import timedelta

from pg.core.env import require_env, setting

SESSION_COOKIE = "tivor_session"
CSRF_COOKIE = "tivor_csrf"
CSRF_HEADER = "X-CSRF-Token"

SESSION_ABSOLUTE = timedelta(hours=12)        # 02 §7.1 (default, owner can change)
SESSION_IDLE = timedelta(minutes=30)
CHALLENGE_TTL = timedelta(minutes=10)         # password checked, waiting for the code
LOCK_AFTER_FAILURES = 5                       # 5 wrong passwords or codes in 15 minutes ...
FAILURE_WINDOW = timedelta(minutes=15)
LOCK_FOR = timedelta(minutes=15)              # ... lock the account for 15 minutes

LOCAL_ENVS = ("local", "test")
MIN_SECRET_LENGTH = 32


class WeakSecretError(RuntimeError):
    pass


def session_secret() -> bytes:
    value = require_env("WEB_SESSION_SECRET")
    if len(value) < MIN_SECRET_LENGTH:
        raise WeakSecretError(f"WEB_SESSION_SECRET is shorter than {MIN_SECRET_LENGTH} characters. "
                              "Generate a new one: python -c \"import secrets; print(secrets.token_urlsafe(48))\"")
    return value.encode("utf-8")


def pg_env() -> str:
    return setting("PG_ENV", "local").lower()


def is_local() -> bool:
    return pg_env() in LOCAL_ENVS


def cookie_secure() -> bool:
    """Secure cookies everywhere except the local http:// stack."""
    return not is_local()


def cookie_domain() -> str | None:
    return setting("SESSION_COOKIE_DOMAIN", "") or None
