"""AT-7.1 (08 Phase 7; 02 §13.3 steps 2-4, §19.5 `viewers.login`, `viewers.invite`, `viewers.list`, `viewers.suspend`;
CLAUDE.md §9.2 item 74): a client viewer signs in with a password and a 6-digit code (the same three steps as the
team), gets a viewer session that opens nothing on the team side, is locked after 5 wrong tries, and is shut out when
suspended. The team invites, lists and suspends viewers with the roles of 02 §19.5. Local dev login stub; synthetic
people and clients only (S6). The dashboard data a viewer is served (and the 403 for another client's job) is tested
on a published job in tests/orchestrator/test_ship_step.py."""

from __future__ import annotations

import hashlib

import pytest

from pg.db.connect import connect
from tests.security.auth.test_signin import sign_in as team_sign_in
from tests.security.auth.viewer_kit import code, csrf, make_client, make_viewer, password_step, sign_in, totp_step

COOKIE = "tivor_session"


@pytest.fixture
def two(people, clock):
    """Two synthetic clients (created by the admin-reviewer) with one viewer each."""
    admin = people["reviewer"]["id"]
    with connect() as conn:
        a, b = make_client(conn, admin), make_client(conn, admin)
        return {"a": make_viewer(conn, a, admin), "b": make_viewer(conn, b, admin), "client_a": a, "client_b": b}


def _audit(user_id, action):
    with connect() as conn:
        return conn.execute("SELECT actor_kind::text, outcome::text, reason, client_id::text FROM audit_events "
                            "WHERE user_id = %s AND action = %s ORDER BY seq", (user_id, action)).fetchall()


def _reason(r) -> str:
    return r.json()["error"]["reason"]


# ---------- sign-in ----------

def test_a_viewer_signs_in_with_password_and_code(client, two):
    v = two["a"]
    body = sign_in(client, v)
    assert body["viewer"] == {"id": v["id"], "email": v["email"], "clientId": two["client_a"]}
    assert body["csrf_token"]
    me = client.get("/v1/viewer/me")
    assert me.status_code == 200 and me.json()["clientId"] == two["client_a"]
    raw = client.cookies.get(COOKIE)
    with connect() as conn:
        row = conn.execute("SELECT user_id, viewer_id::text, revoked_at FROM web_sessions WHERE id_hash = %s",
                           (hashlib.sha256(raw.encode()).digest(),)).fetchone()
    assert row == (None, v["id"], None)                     # a viewer session, never a team one
    assert [(k, o) for k, o, _, _ in _audit(v["id"], "viewers.login")] == [("client_viewer", "ok")] * 2


def test_a_viewer_session_opens_nothing_on_the_team_side(client, two):
    sign_in(client, two["a"])
    assert client.get("/api/me").status_code == 401
    assert client.get("/api/clients").status_code == 401
    assert client.get(f"/api/clients/{two['client_a']}/viewers").status_code == 401


def test_the_password_alone_does_not_sign_in(client, two):
    r = password_step(client, two["a"])
    assert r.status_code == 200 and r.json()["next"] == "totp"
    assert client.cookies.get(COOKIE) is None
    me = client.get("/v1/viewer/me")
    assert me.status_code == 401 and _reason(me) == "SESSION_EXPIRED"


def test_a_wrong_code_is_refused_and_logged(client, two):
    v = two["a"]
    pending = password_step(client, v).json()["pending_token"]
    right = {code(v, s) for s in (-1, 0, 1)}
    wrong = next(c for c in ("000000", "111111", "222222", "333333") if c not in right)
    r = totp_step(client, pending, wrong)
    assert r.status_code == 401 and _reason(r) == "SESSION_EXPIRED"
    assert ("client_viewer", "refused", "wrong code", None) in _audit(v["id"], "viewers.login")
    assert client.get("/v1/viewer/me").status_code == 401


def test_five_wrong_passwords_lock_the_viewer(client, two):
    v = two["a"]
    for _ in range(4):
        assert password_step(client, v, password="not-the-password").status_code == 401
    r = password_step(client, v, password="not-the-password")
    assert r.status_code == 429 and _reason(r) == "RATE_LIMITED"
    r = password_step(client, v)                            # the right password while locked
    assert r.status_code == 429


def test_a_team_member_cannot_sign_in_as_a_viewer(client, people):
    p = people["analyst"]
    r = client.post("/v1/viewer/auth/password", headers=csrf(client),
                    json={"email": p["email"], "password": p["password"]})
    assert r.status_code == 401 and _reason(r) == "SESSION_EXPIRED"


def test_signing_in_needs_the_csrf_header(client, two):
    r = client.post("/v1/viewer/auth/password", json={"email": two["a"]["email"], "password": two["a"]["password"]})
    assert r.status_code == 401


def test_logout_ends_the_viewer_session(client, two):
    sign_in(client, two["a"])
    assert client.post("/v1/viewer/auth/logout", headers=csrf(client)).status_code == 200
    assert client.get("/v1/viewer/me").status_code == 401


def test_a_session_ends_after_thirty_idle_minutes(client, two, clock):
    sign_in(client, two["a"])
    clock.advance(minutes=31)
    assert client.get("/v1/viewer/me").status_code == 401


# ---------- D160: the viewer's database connection (owner, 2026-12-01) ----------
# "pg_viewer calls one function that returns only the published dashboard for the viewer's own client; it gets no
# direct read access to jobs, approvals or key tables." Postgres reserves role names starting with pg_, so the role
# is tivor_viewer (as the other service roles, 0000_roles.sql).

@pytest.mark.parametrize("table", ["jobs", "approvals", "client_keys", "publications", "renders", "efm_versions",
                                   "files", "clients", "client_viewers", "users", "web_sessions"])
def test_a_viewers_connection_cannot_read_tables_directly(two, table):
    import psycopg

    from services.api.routes.viewers import Viewer, viewer_conn

    v = Viewer(two["a"]["id"], two["client_a"], two["a"]["email"])
    with viewer_conn(v) as conn:
        assert conn.execute("SELECT current_user").fetchone()[0] == "tivor_viewer"
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(f"SELECT 1 FROM {table} LIMIT 1")


def test_a_viewers_connection_can_only_call_the_dashboard_function_and_write_its_audit_row(two):
    from services.api.routes.viewers import Viewer, audit_viewer, viewer_conn

    v = Viewer(two["a"]["id"], two["client_a"], two["a"]["email"])
    with viewer_conn(v) as conn:
        assert conn.execute("SELECT count(*) FROM viewer_dashboard('NO-SUCH-JOB')").fetchone()[0] == 0
        audit_viewer(conn, v.viewer_id, "dashboards.get", "refused", client_id=v.client_id, reason="test")
    assert ("client_viewer", "refused", "test", two["client_a"]) in _audit(v.viewer_id, "dashboards.get")


# ---------- the team: invite, list, suspend ----------

def _team(client, person, clock) -> dict:
    team_sign_in(client, person, clock)
    return csrf(client)


def test_an_analyst_invites_and_lists_viewers_and_the_same_email_again_changes_nothing(client, people, clock, two):
    h = _team(client, people["analyst"], clock)
    import uuid

    url = f"/api/clients/{two['client_a']}/viewers"
    new = f"new-{uuid.uuid4().hex[:10]}@example.test"       # unique per run: viewer emails are unique across clients
    r = client.post(url, headers=h, json={"email": new})
    assert r.status_code == 200, r.text
    assert r.json()["invited"] is True and r.json()["viewer"]["status"] == "active"
    again = client.post(url, headers=h, json={"email": new})
    assert again.status_code == 200 and again.json()["invited"] is False
    assert again.json()["viewer"]["id"] == r.json()["viewer"]["id"]
    listed = client.get(url).json()["viewers"]
    assert {v["email"] for v in listed} == {two["a"]["email"], new}
    assert "password" not in str(listed).lower()
    assert [o for _, o, _, _ in _audit(people["analyst"]["id"], "viewers.invite")][-2:] == ["ok", "ok"]


def test_an_email_that_already_sees_another_client_is_refused(client, people, clock, two):
    h = _team(client, people["analyst"], clock)
    r = client.post(f"/api/clients/{two['client_a']}/viewers", headers=h, json={"email": two["b"]["email"]})
    assert r.status_code == 403 and _reason(r) == "NOT_MEMBER"
    assert _audit(people["analyst"]["id"], "viewers.invite")[-1][1] == "refused"


def test_a_bad_email_is_refused(client, people, clock, two):
    h = _team(client, people["analyst"], clock)
    r = client.post(f"/api/clients/{two['client_a']}/viewers", headers=h, json={"email": "not an email"})
    assert r.status_code == 422 and _reason(r) == "SCHEMA"


def test_only_an_admin_suspends_and_a_suspended_viewer_is_shut_out(client, people, clock, two):
    from fastapi.testclient import TestClient
    from services.api.main import app

    v = two["a"]
    with TestClient(app) as browser:                        # the viewer's own browser, signed in
        sign_in(browser, v)
        assert browser.get("/v1/viewer/me").status_code == 200
        url = f"/api/clients/{two['client_a']}/viewers/{v['id']}/suspend"

        h = _team(client, people["analyst"], clock)
        r = client.post(url, headers=h)
        assert r.status_code == 403 and _reason(r) == "REFUSED_ROLE"
        client.post("/api/logout", headers=h)

        h = _team(client, people["reviewer"], clock)        # reviewer + admin
        r = client.post(url, headers=h)
        assert r.status_code == 200 and r.json()["viewer"]["status"] == "suspended"
        assert browser.get("/v1/viewer/me").status_code == 401             # the live session ended
        assert password_step(browser, v).status_code == 401                # and no new one starts


def test_suspend_refuses_a_viewer_of_another_client(client, people, clock, two):
    h = _team(client, people["reviewer"], clock)
    r = client.post(f"/api/clients/{two['client_a']}/viewers/{two['b']['id']}/suspend", headers=h)
    assert r.status_code == 404
    with connect() as conn:
        assert conn.execute("SELECT status FROM client_viewers WHERE id = %s", (two["b"]["id"],)).fetchone()[0] == "active"
