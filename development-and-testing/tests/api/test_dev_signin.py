"""The local automatic sign-in (services/api/dev_signin.py, DEV_AUTO_SIGNIN): a real session for the named person,
kept while it lives, a sign-out still ends it, and the API refuses to start with it outside local development."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from pg.auth.config import SESSION_COOKIE
from services.api import dev_signin
from services.api.main import create_app
from tests.api.conftest import audit_rows


@pytest.fixture
def auto(world, monkeypatch) -> TestClient:
    monkeypatch.setenv("DEV_AUTO_SIGNIN", world.owner.email.upper())     # any case
    return TestClient(create_app())


def test_with_no_cookie_the_named_person_is_signed_in(auto, world) -> None:
    r = auto.get("/api/me")
    assert r.status_code == 200 and r.json()["email"] == world.owner.email
    assert r.cookies.get(SESSION_COOKIE)
    assert any(row[1] and "DEV_AUTO_SIGNIN" in row[1] for row in audit_rows(world.owner.id, "auth.totp"))


def test_a_live_session_is_kept_and_a_page_token_works(auto) -> None:
    first = auto.get("/api/me").cookies.get(SESSION_COOKIE)
    again = auto.get("/api/me")
    assert again.status_code == 200 and SESSION_COOKIE not in again.cookies      # no new session while one lives
    token = auto.get("/api/csrf").json()["csrf_token"]
    assert auto.post("/api/logout", headers={"X-CSRF-Token": token}).status_code == 200
    assert auto.get("/api/me").cookies.get(SESSION_COOKIE) not in (None, first)  # signed out: a new session next


def test_off_by_default(world, monkeypatch) -> None:
    monkeypatch.delenv("DEV_AUTO_SIGNIN", raising=False)
    assert TestClient(create_app()).get("/api/me").status_code == 401


def test_refused_outside_local_development(monkeypatch) -> None:
    monkeypatch.setenv("DEV_AUTO_SIGNIN", "someone@tivor.local")
    monkeypatch.setenv("PG_ENV", "production")
    with pytest.raises(dev_signin.DevSignInError):
        dev_signin.install(create_app.__globals__["FastAPI"]())


def test_one_browser_can_sign_in_as_someone_else(auto, world) -> None:
    """/api/dev/as?who=<email>: that browser works as that person, other browsers keep the automatic one."""
    r = auto.get(f"/api/dev/as?who={world.admin.email}", follow_redirects=False)
    assert r.status_code == 303 and r.cookies.get(SESSION_COOKIE)
    assert auto.get("/api/me").json()["email"] == world.admin.email          # this browser: the admin
    other = TestClient(create_app())
    assert other.get("/api/me").json()["email"] == world.owner.email         # a new browser: the automatic person
