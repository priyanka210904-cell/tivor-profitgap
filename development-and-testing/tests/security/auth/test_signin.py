"""AT-2.2 (08 Phase 2; 02 §7.1, §16.5, §19.2, §19.4): sign-in needs a password and a valid 6-digit code; 5 wrong
tries lock the account for 15 minutes; a session ends after 30 minutes idle (and 12 hours in all); logout revokes;
every state change needs the CSRF header; a missing session secret stops the API (S1). Synthetic people only."""

from __future__ import annotations

import hashlib
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from pg.db.connect import connect

COOKIE = "tivor_session"
REPO = Path(__file__).resolve().parents[4]


# ---------- helpers ----------

def csrf(client) -> dict:
    r = client.get("/api/csrf")
    assert r.status_code == 200, r.text
    return {"X-CSRF-Token": r.json()["csrf_token"]}


def code_now(person, clock, steps: int = 0) -> str:
    from pg.auth.totp import code_at

    return code_at(person["secret"], clock.unix() + 30 * steps)


def wrong_code(person, clock) -> str:
    right = {code_now(person, clock, s) for s in (-1, 0, 1)}
    return next(c for c in ("000000", "111111", "222222", "333333") if c not in right)


def password_step(client, person, password=None):
    return client.post("/api/auth/password", headers=csrf(client),
                       json={"email": person["email"], "password": password if password is not None
                             else person["password"]})


def totp_step(client, pending, code):
    return client.post("/api/auth/totp", headers=csrf(client), json={"pending_token": pending, "code": code})


def sign_in(client, person, clock) -> dict:
    r = password_step(client, person)
    assert r.status_code == 200, r.text
    r2 = totp_step(client, r.json()["pending_token"], code_now(person, clock))
    assert r2.status_code == 200, r2.text
    return r2.json()


def reason(r) -> str:
    return r.json()["error"]["reason"]


def audit_rows(user_id, action):
    with connect() as conn:
        return conn.execute(
            "SELECT outcome::text, reason FROM audit_events WHERE user_id = %s AND action = %s ORDER BY seq",
            (user_id, action)).fetchall()


# ---------- the code maths (independent truth: RFC 6238 appendix B, SHA-1 vectors, last 6 digits) ----------

@pytest.mark.parametrize("t, expected", [(59, "287082"), (1111111109, "081804"), (1234567890, "005924"),
                                         (2000000000, "279037")])
def test_totp_matches_rfc6238_vectors(t, expected):
    import base64

    from pg.auth.totp import code_at

    secret = base64.b32encode(b"12345678901234567890").decode()
    assert code_at(secret, t) == expected


# ---------- AT-2.2 ----------

def test_right_password_and_code_signs_in(client, people, clock):
    p = people["reviewer"]
    body = sign_in(client, p, clock)
    assert body["me"]["email"] == p["email"]
    assert body["csrf_token"]

    raw = client.cookies.get(COOKIE)
    assert raw
    me = client.get("/api/me")
    assert me.status_code == 200, me.text
    assert me.json()["email"] == p["email"]
    assert sorted(me.json()["roles"]) == sorted(p["roles"])

    with connect() as conn:
        row = conn.execute("SELECT user_id::text, expires_at, created_at, revoked_at FROM web_sessions "
                           "WHERE id_hash = %s", (hashlib.sha256(raw.encode()).digest(),)).fetchone()
    assert row is not None, "the server keeps only the SHA-256 of the cookie value"
    assert row[0] == p["id"] and row[3] is None
    assert row[1] - row[2] == timedelta(hours=12)
    assert ("ok", None) in [(o, None) for o, _ in audit_rows(p["id"], "auth.totp")]


def test_session_cookie_flags(client, people, clock):
    p = people["analyst"]
    r = password_step(client, p)
    r2 = totp_step(client, r.json()["pending_token"], code_now(p, clock))
    set_cookie = r2.headers["set-cookie"].lower()
    assert f"{COOKIE}=" in set_cookie and "httponly" in set_cookie and "samesite=lax" in set_cookie


def test_password_alone_does_not_sign_in(client, people, clock):
    r = password_step(client, people["analyst"])
    assert r.status_code == 200 and r.json()["pending_token"]
    assert client.cookies.get(COOKIE) is None
    me = client.get("/api/me")
    assert me.status_code == 401 and reason(me) == "SESSION_EXPIRED"


def test_wrong_password_refused_and_logged(client, people, clock):
    p = people["analyst"]
    r = password_step(client, p, password=p["password"] + "x")
    assert r.status_code == 401 and reason(r) == "SESSION_EXPIRED"
    assert "pending_token" not in r.text
    assert any(o == "refused" for o, _ in audit_rows(p["id"], "auth.password"))


def test_unknown_email_refused_with_same_message(client, people, clock):
    p = people["analyst"]
    bad_pw = password_step(client, p, password="not-the-password")
    unknown = client.post("/api/auth/password", headers=csrf(client),
                          json={"email": "nobody-here@tivor.local", "password": "whatever"})
    assert unknown.status_code == 401
    assert unknown.json()["error"]["message"] == bad_pw.json()["error"]["message"]


def test_wrong_code_refused_and_same_code_cannot_be_replayed(client, people, clock):
    p = people["analyst"]
    pending = password_step(client, p).json()["pending_token"]
    bad = totp_step(client, pending, wrong_code(p, clock))
    assert bad.status_code == 401 and reason(bad) == "SESSION_EXPIRED"
    assert any(o == "refused" for o, _ in audit_rows(p["id"], "auth.totp"))

    good = code_now(p, clock)
    assert totp_step(client, pending, good).status_code == 200
    client.cookies.clear()
    clock.advance(seconds=5)                                  # same 30-second window
    pending2 = password_step(client, p).json()["pending_token"]
    replay = totp_step(client, pending2, good)
    assert replay.status_code == 401, "a code already used must not work twice"


def test_unknown_fields_rejected(client, people, clock):
    r = client.post("/api/auth/password", headers=csrf(client),
                    json={"email": people["analyst"]["email"], "password": "x", "remember": True})
    assert r.status_code == 422 and reason(r) == "SCHEMA"


def test_five_wrong_codes_lock_for_15_minutes(client, people, clock):
    p = people["analyst"]
    pending = password_step(client, p).json()["pending_token"]
    for i in range(4):
        r = totp_step(client, pending, wrong_code(p, clock))
        assert r.status_code == 401, (i, r.text)
    fifth = totp_step(client, pending, wrong_code(p, clock))
    assert fifth.status_code == 429 and reason(fifth) == "RATE_LIMITED"
    assert fifth.json()["error"]["details"]["retry_after_s"] == "900"

    # Locked: even the right password and the right code are refused.
    clock.advance(seconds=31)
    locked = password_step(client, p)
    assert locked.status_code == 429 and reason(locked) == "RATE_LIMITED"
    still = totp_step(client, pending, code_now(p, clock))
    assert still.status_code == 429
    assert any(o == "refused" for o, _ in audit_rows(p["id"], "auth.lockout"))

    clock.advance(minutes=14)                                 # 14 min 31 s after the lock
    assert password_step(client, p).status_code == 429

    clock.advance(seconds=30)                                 # 15 min 1 s after the lock
    sign_in(client, p, clock)
    assert client.get("/api/me").status_code == 200


def test_five_wrong_passwords_lock_too(client, people, clock):
    p = people["analyst"]
    for _ in range(4):
        assert password_step(client, p, password="wrong").status_code == 401
    assert password_step(client, p, password="wrong").status_code == 429
    assert password_step(client, p).status_code == 429


def test_failures_older_than_15_minutes_do_not_count(client, people, clock):
    p = people["analyst"]
    for _ in range(4):
        assert password_step(client, p, password="wrong").status_code == 401
    clock.advance(minutes=16)
    assert password_step(client, p, password="wrong").status_code == 401
    sign_in(client, p, clock)


def test_idle_30_minutes_expires_the_session(client, people, clock):
    p = people["analyst"]
    sign_in(client, p, clock)
    clock.advance(minutes=29)
    assert client.get("/api/me").status_code == 200          # activity moves the idle timer
    clock.advance(minutes=29)
    assert client.get("/api/me").status_code == 200
    clock.advance(minutes=30, seconds=1)
    r = client.get("/api/me")
    assert r.status_code == 401 and reason(r) == "SESSION_EXPIRED"


def test_absolute_12_hours_expires_the_session(client, people, clock):
    p = people["analyst"]
    sign_in(client, p, clock)
    for _ in range(28):                                       # 28 x 25 min = 11 h 40 min, always active
        clock.advance(minutes=25)
        assert client.get("/api/me").status_code == 200
    clock.advance(minutes=25)                                 # 12 h 5 min
    r = client.get("/api/me")
    assert r.status_code == 401 and reason(r) == "SESSION_EXPIRED"


def test_logout_revokes_the_session(client, people, clock):
    p = people["analyst"]
    body = sign_in(client, p, clock)
    raw = client.cookies.get(COOKIE)
    r = client.post("/api/logout", headers={"X-CSRF-Token": body["csrf_token"]})
    assert r.status_code == 200, r.text
    with connect() as conn:
        revoked = conn.execute("SELECT revoked_at FROM web_sessions WHERE id_hash = %s",
                               (hashlib.sha256(raw.encode()).digest(),)).fetchone()[0]
    assert revoked is not None
    client.cookies.set(COOKIE, raw)                           # an old copy of the cookie is dead too
    me = client.get("/api/me")
    assert me.status_code == 401 and reason(me) == "SESSION_EXPIRED"
    assert any(o == "ok" for o, _ in audit_rows(p["id"], "auth.logout"))


def test_state_changes_need_the_csrf_header(client, people, clock):
    p = people["analyst"]
    no_header = client.post("/api/auth/password", json={"email": p["email"], "password": p["password"]})
    assert no_header.status_code == 401 and reason(no_header) == "SESSION_EXPIRED"

    sign_in(client, p, clock)
    assert client.post("/api/logout").status_code == 401
    assert client.post("/api/logout", headers={"X-CSRF-Token": "forged"}).status_code == 401
    assert client.get("/api/me").status_code == 200           # still signed in: the forged logout did nothing


def test_csrf_token_is_tied_to_the_session(client, people, clock):
    p = people["analyst"]
    sign_in(client, p, clock)
    mine = csrf(client)
    other = TestClient(client.app)
    sign_in(other, people["reviewer"], clock)
    theirs = csrf(other)
    assert mine != theirs
    assert client.post("/api/logout", headers=theirs).status_code == 401
    assert client.post("/api/logout", headers=mine).status_code == 200


def test_step_up_needs_password_and_fresh_code(client, people, clock):
    p = people["reviewer"]
    body = sign_in(client, p, clock)
    h = {"X-CSRF-Token": body["csrf_token"]}
    assert client.get("/api/me").json()["stepUpAt"] is None

    bad = client.post("/api/auth/step-up", headers=h, json={"password": "wrong", "code": code_now(p, clock, 1)})
    assert bad.status_code == 401
    clock.advance(seconds=30)
    ok = client.post("/api/auth/step-up", headers=h, json={"password": p["password"], "code": code_now(p, clock)})
    assert ok.status_code == 200, ok.text
    assert ok.json()["step_up_at"]
    assert client.get("/api/me").json()["stepUpAt"] == ok.json()["step_up_at"]
    assert any(o == "ok" for o, _ in audit_rows(p["id"], "auth.stepup"))


def test_session_user_contract(client, people, clock):
    """services.api.auth.session_user returns deps.WebUser with roles from users.roles."""
    from starlette.requests import Request

    from services.api.auth import session_user
    from services.api.deps import WebUser

    p = people["reviewer"]
    sign_in(client, p, clock)
    raw = client.cookies.get(COOKIE)
    user = session_user(Request({"type": "http", "method": "GET", "path": "/",
                                 "headers": [(b"cookie", f"{COOKIE}={raw}".encode())]}))
    assert isinstance(user, WebUser)
    assert user.user_id == p["id"] and user.email == p["email"]
    assert sorted(user.roles) == sorted(p["roles"])
    assert user.session_id_hash == hashlib.sha256(raw.encode()).hexdigest()
    assert session_user(Request({"type": "http", "method": "GET", "path": "/", "headers": []})) is None


# ---------- S1: no fallback secret; the dev stub never runs in staging or production ----------

def test_missing_session_secret_refuses_to_start(monkeypatch):
    from pg.core.env import MissingSettingError
    from services.api.main import app

    monkeypatch.delenv("WEB_SESSION_SECRET", raising=False)
    with pytest.raises(MissingSettingError):
        with TestClient(app):
            pass


def test_short_session_secret_refuses_to_start(monkeypatch):
    from services.api.main import app

    monkeypatch.setenv("WEB_SESSION_SECRET", "short")
    with pytest.raises(Exception, match="WEB_SESSION_SECRET"):
        with TestClient(app):
            pass


def test_csrf_without_secret_never_uses_a_default(monkeypatch):
    from pg.auth.config import session_secret
    from pg.core.env import MissingSettingError

    monkeypatch.delenv("WEB_SESSION_SECRET", raising=False)
    with pytest.raises(MissingSettingError):
        session_secret()


@pytest.mark.parametrize("env", ["staging", "production"])
def test_dev_stub_refuses_outside_local(monkeypatch, env):
    from pg.auth import provider

    monkeypatch.setenv("PG_ENV", env)
    with pytest.raises(RuntimeError, match="dev login stub"):
        provider()


def test_no_secrets_in_the_migration_and_fresh_ones_each_time(people, clock):
    sql = (REPO / "db" / "migrations" / "0007_dev_login.sql").read_text(encoding="utf-8").lower()
    assert "insert into dev_users" not in sql
    from pg.auth import dev_stub

    with connect() as conn:
        first = dev_stub.provision(conn, people["analyst"]["id"])
        second = dev_stub.provision(conn, people["analyst"]["id"])
        stored = conn.execute("SELECT password_hash FROM dev_users WHERE user_id = %s",
                              (people["analyst"]["id"],)).fetchone()[0]
    assert first[0] != second[0] and first[1] != second[1]
    assert second[0] not in stored, "only a hash of the password is stored"
