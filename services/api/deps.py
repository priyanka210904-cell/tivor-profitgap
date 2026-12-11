"""Shared request plumbing for the API (Phase 2 contract; 02 §5.3, §7, §8, §19).

    @router.get("/api/clients")
    def list_clients(user: WebUser = Depends(current_user)):
        with user_conn(user) as conn:          # row-level security on: app.user_id set, role tivor_api
            ...
            audit(conn, user, "clients.list", "ok")

- `current_user` reads the signed-in session (services/api/auth.py, part B). No session -> 401 SESSION_EXPIRED.
- `user_conn` opens a connection that runs as the database role `tivor_api` with `app.user_id` set, so the
  RLS policies decide what rows exist for this person (services/api/db.py, part A).
- `audit` writes one hash-chained audit row (pg.audit) for every action and every refusal (S4).
- `require_roles` refuses with REFUSED_ROLE (and an audit row).
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Iterator

from fastapi import Request

from pg.audit import append
from pg.core.errors import TivorError, not_found


@dataclass(frozen=True)
class WebUser:
    user_id: str
    email: str
    display_name: str
    roles: tuple[str, ...]
    acting_role: str | None = None          # "View as" switch (R-081); permissions are always the union
    session_id_hash: str = ""
    step_up_at: str | None = None           # last password + code re-check (sign-off needs it fresh)
    extra: dict = field(default_factory=dict)


def current_user(request: Request) -> WebUser:
    from services.api.auth import session_user

    user = session_user(request)
    if user is None:
        raise TivorError("session_expired", "SESSION_EXPIRED", "Please sign in again.",
                         "Sign in with your password and 6-digit code.")
    return user


@contextmanager
def user_conn(user: WebUser) -> Iterator:
    from services.api.db import rls_connection

    with rls_connection(user.user_id) as conn:
        yield conn


def audit(conn, user: WebUser | None, action: str, outcome: str, *, reason: str | None = None,
          client_id: str | None = None, job_id: str | None = None) -> None:
    append(conn, actor_kind="person" if user else "system", channel="web", action=action, outcome=outcome,
           user_id=user.user_id if user else None, client_id=client_id, job_id=job_id, reason=reason)


def require_roles(user: WebUser, *roles: str) -> None:
    if not set(roles) & set(user.roles):
        raise TivorError("refused", "REFUSED_ROLE", "Your role in Tivor cannot do this.",
                         "Ask an admin if you need this.")


def local_only() -> None:
    """Route dependency for endpoints that serve mock or synthetic sample data (they read development-and-testing/testdata): they answer
    only when PG_ENV is local or test, and are "not found" in staging and production."""
    from pg.auth.config import is_local
    if not is_local():
        raise not_found("page")
