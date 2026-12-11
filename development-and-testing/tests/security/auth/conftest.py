"""Fixtures for the sign-in tests (AT-2.2). Synthetic users only; their passwords and code secrets are generated
fresh for every test by the dev login stub (never hardcoded)."""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

# Fixed ids for the synthetic sign-in test people (not used by any other suite).
AUTH_USERS = {
    "analyst": ("00000000-0000-4000-8000-00000000a201", "auth-analyst@tivor.local", ["analyst"]),
    "reviewer": ("00000000-0000-4000-8000-00000000a202", "auth-reviewer@tivor.local", ["reviewer", "admin"]),
}


@pytest.fixture(scope="session", autouse=True)
def database() -> None:
    """Migrate only: these tests create their own synthetic people and need none of the demo seed."""
    from pg.db.connect import ping
    from pg.db.migrate import migrate

    if not ping():
        pytest.fail("No database. Start it with: python app.py db")
    migrate()


@pytest.fixture(autouse=True)
def session_secret(monkeypatch):
    """The API needs WEB_SESSION_SECRET (no fallback). Tests use a fresh random one."""
    monkeypatch.setenv("WEB_SESSION_SECRET", secrets.token_urlsafe(48))
    monkeypatch.setenv("PG_ENV", "local")


class Clock:
    def __init__(self, start: datetime) -> None:
        self.now = start

    def advance(self, **delta) -> None:
        self.now = self.now + timedelta(**delta)

    def unix(self) -> int:
        return int(self.now.timestamp())


@pytest.fixture
def clock():
    """Injectable clock for the stub (02 §16.5): tests move time instead of sleeping."""
    from pg.auth import clock as auth_clock

    # A fresh time far from other tests, aligned to the start of a 30-second code window.
    base = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=secrets.randbelow(3000) + 1)
    base = base - timedelta(seconds=int(base.timestamp()) % 30)
    c = Clock(base)
    auth_clock.set_clock(lambda: c.now)
    yield c
    auth_clock.set_clock(None)


@pytest.fixture
def people(clock):
    """Create (or reset) the synthetic sign-in users and give each a fresh dev login. Returns
    {name: {"id", "email", "password", "secret"}}."""
    from pg.auth import dev_stub
    from pg.db.connect import connect

    out = {}
    with connect() as conn:
        for name, (uid, email, roles) in AUTH_USERS.items():
            conn.execute(
                """INSERT INTO users (id, workos_user_id, email, display_name, roles, working_hours)
                   VALUES (%s, %s, %s, %s, %s::role_t[], '{"tz":"UTC","start":"07:00","end":"21:00"}')
                   ON CONFLICT (id) DO UPDATE SET roles = EXCLUDED.roles, status = 'active'""",
                (uid, f"dev_{uid}", email, f"Auth test {name}", roles))
            password, secret = dev_stub.provision(conn, uid)
            out[name] = {"id": uid, "email": email, "password": password, "secret": secret, "roles": roles}
    return out


@pytest.fixture
def client():
    from services.api.main import app

    with TestClient(app) as c:      # runs startup checks (refuses with a missing secret)
        yield c

