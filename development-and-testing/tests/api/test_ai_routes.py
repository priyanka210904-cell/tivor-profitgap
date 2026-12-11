"""Phase 3 part E: Settings → My AI helper and Team, through the web API (02 §19.5 ai.*, aiWork.*, team.*,
presence.checkin; 03 §4.5, §7.2; 05 §6.7.1–6.7.2), plus the Phase 2 bug fix "an upload to a client whose key was
wrapped by another fake-KMS key file is a plain refusal, not a 500".

Independent truth: the database rows each action must change (ai_connections, refresh_tokens, work_sessions,
leases, tasks, presence, users, audit_events), written and read here as the database owner, never through the API.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid

import pytest

from pg.db.connect import connect
from tests.api.conftest import Person, _person, assert_numbers_are_strings, audit_rows, sql

BANNED_HERE = ("task", "lease", "vendor", "model", "mcp", "connector", "token")
_JOBS: list[str] = []


@pytest.fixture(autouse=True)
def _close_jobs():
    """Jobs made by _live_work are closed afterwards: a released task goes back to the queue, and a running
    synthetic job left behind would hand it to the next test's AI session (CI found this in development-and-testing/tests/mcp/test_queue.py)."""
    yield
    if _JOBS:
        with connect() as conn:
            conn.execute("UPDATE tasks SET status = 'cancelled' WHERE job_id = ANY(%s::uuid[]) "
                         "AND status IN ('queued', 'claimed')", (_JOBS,))
            conn.execute("UPDATE jobs SET status = 'cancelled' WHERE id = ANY(%s::uuid[])", (_JOBS,))
        _JOBS.clear()


# ---------------------------------------------------------------------------------------------------------- helpers

def _fresh(world, label: str, roles=("analyst",)) -> Person:
    with connect() as conn:
        return _person(conn, f"{world.tag}{uuid.uuid4().hex[:4]}", label, roles)


def _connect(person: Person, vendor: str = "claude", plan: str = "claude_team", verified_by: str | None = None,
             seen_minutes_ago: int | None = 1) -> str:
    return str(sql("""INSERT INTO ai_connections (user_id, vendor, oauth_client_id, plan_declared, plan_verified_by,
                                                  plan_verified_at, status, last_seen_at)
                      VALUES (%s, %s, %s, %s, %s, CASE WHEN %s::uuid IS NULL THEN NULL ELSE now() END, 'connected',
                              CASE WHEN %s::int IS NULL THEN NULL ELSE now() - make_interval(mins => %s::int) END)
                      RETURNING id""",
                   (person.id, vendor, f"test-api-{vendor}", plan, verified_by, verified_by, seen_minutes_ago,
                    seen_minutes_ago))[0][0])


def _live_work(world, person: Person, vendor: str = "claude") -> dict:
    """A running synthetic job with one claimed piece of AI work held by `person` (lease + work session + token)."""
    from services.orchestrator.queue import post_task

    with connect() as conn:
        job = str(conn.execute(
            """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status,
                                 settings_snapshot)
               VALUES (%s, %s, %s, %s, 'synthetic', %s, 'running', '{}') RETURNING id""",
            (world.synthetic_client, f"J-E{uuid.uuid4().hex[:6].upper()}", world.owner.id, world.reviewer.id,
             vendor)).fetchone()[0])
        _JOBS.append(job)
        task = post_task(conn, job_id=job, step_no=4, kind="read_b", role_class="worker", input_slice_ids=[],
                         prompt_id="read_b", prompt_version="v1", schema_id="reading", schema_version="v1",
                         model_tier="standard", priority=10, vendor_required=vendor)
        ws = str(conn.execute(
            """INSERT INTO work_sessions (user_id, oauth_client_id, vendor, surface, canary, expires_at)
               VALUES (%s, %s, %s, 'claude_code', 'amber-test-1', now() + interval '2 hours') RETURNING id""",
            (person.id, f"test-api-{vendor}", vendor)).fetchone()[0])
        lease = str(conn.execute(
            """INSERT INTO leases (task_id, user_id, vendor, oauth_client_id, work_session_id, work_token_hash,
                                   expires_at) VALUES (%s, %s, %s, %s, %s, %s, now() + interval '15 minutes')
               RETURNING id""",
            (task, person.id, vendor, f"test-api-{vendor}", ws, secrets.token_bytes(32))).fetchone()[0])
        conn.execute("UPDATE tasks SET status = 'claimed' WHERE id = %s", (task,))
        token = hashlib.sha256(secrets.token_bytes(16)).digest()
        conn.execute("""INSERT INTO refresh_tokens (token_hash, user_id, client_id, expires_at)
                        VALUES (%s, %s, %s, now() + interval '30 days')""", (token, person.id, f"test-api-{vendor}"))
    return {"job": job, "task": task, "ws": ws, "lease": lease, "token": token}


def _plain(text: str) -> None:
    low = text.lower()
    for w in BANNED_HERE:
        assert f" {w}" not in f" {low}".replace("(", " "), f"technical word {w!r} in {text!r}"


# ---------------------------------------------------------------------------------------------------- ai.status

def test_status_is_honest_when_nothing_is_connected(api, world):
    r = api.as_(world.no_ai).get("/api/ai")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["claude"]["status"] == "not_connected" and body["chatgpt"]["status"] == "not_connected"
    assert body["connections"] == []
    assert body["serverSees"]["vendor"] is None and body["serverSees"]["planTag"] is None
    assert body["serverSees"]["canWorkOnRealClients"] is False
    assert body["mcpUrl"].startswith("http")


def test_status_shows_vendor_plan_tag_verified_and_last_seen(api, world):
    body = api.as_(world.owner).get("/api/ai").json()
    assert body["claude"]["status"] == "connected"
    assert body["claude"]["plan"] == "business_verified" and body["claude"]["verified"] is True
    assert body["chatgpt"]["status"] == "not_connected"
    (c,) = body["connections"]
    assert c["vendor"] == "claude" and c["planDeclared"] == "claude_team" and c["planTag"] == "business_verified"
    assert c["verifiedBy"] == world.admin.name and c["verifiedAt"]
    assert body["serverSees"]["who"]["email"] == world.owner.email
    assert body["serverSees"]["canWorkOnRealClients"] is True
    assert "token" not in json.dumps(body).lower(), "no tokens or secrets in the status (S5)"
    assert_numbers_are_strings(body)


def test_personal_plan_is_unverified_and_test_only(api, world):
    body = api.as_(world.personal).get("/api/ai").json()
    assert body["claude"]["plan"] == "unverified" and body["claude"]["personal"] is True
    assert body["serverSees"]["canWorkOnRealClients"] is False


def test_declared_business_not_verified_is_business_declared(api, world):
    p = _fresh(world, "declared")
    _connect(p, plan="claude_team", verified_by=None)
    body = api.as_(p).get("/api/ai").json()
    assert body["claude"]["plan"] == "business_declared" and body["claude"]["verified"] is False
    assert body["serverSees"]["canWorkOnRealClients"] is False


# ------------------------------------------------------------------------------------------------------ ai.test

def test_test_connection_needs_an_idempotency_key(api, world):
    r = api.as_(world.owner).post("/api/ai/test", {"app": "claude"}, key=False)
    assert r.status_code == 422 and r.json()["error"]["reason"] == "SCHEMA"


def test_test_connection_with_nothing_connected_says_so(api, world):
    r = api.as_(world.no_ai).post("/api/ai/test", {"app": "claude"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is False and body["connected"] is False
    assert body["serverSees"]["vendor"] is None
    assert audit_rows(world.no_ai.id, "ai.test")[-1][0] == "ok"


def test_test_connection_shows_what_the_server_sees(api, world):
    p = _fresh(world, "tester1")
    _connect(p, verified_by=world.admin.id, seen_minutes_ago=2)
    body = api.as_(p).post("/api/ai/test", {"app": "claude"}).json()
    assert body["ok"] is True and body["reachedRecently"] is True
    assert body["serverSees"]["vendor"] == "claude" and body["serverSees"]["planTag"] == "business_verified"
    assert body["serverSees"]["presence"]["present"] in (True, False)
    old = _fresh(world, "tester2")
    _connect(old, verified_by=world.admin.id, seen_minutes_ago=600)
    stale = api.as_(old).post("/api/ai/test", {"app": "claude"}).json()
    assert stale["connected"] is True and stale["reachedRecently"] is False and stale["ok"] is False


def test_test_connection_refuses_unknown_app(api, world):
    r = api.as_(world.owner).post("/api/ai/test", {"app": "gemini"})
    assert r.status_code == 422


# ------------------------------------------------------------------------------------------------ ai.disconnect

def test_disconnect_revokes_tokens_ends_sessions_and_hands_back_work(api, world):
    p = _fresh(world, "disc")
    _connect(p, verified_by=world.admin.id)
    w = _live_work(world, p)
    r = api.as_(p).post("/api/ai/disconnect", {"app": "claude"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["tokensRevoked"] == "1" and body["workReturned"] == "1"
    assert sql("SELECT status FROM ai_connections WHERE user_id = %s", (p.id,)) == [("disconnected",)]
    assert sql("SELECT revoked_at IS NOT NULL FROM refresh_tokens WHERE token_hash = %s", (w["token"],)) == [(True,)]
    assert sql("SELECT expires_at <= now() FROM work_sessions WHERE id = %s", (w["ws"],)) == [(True,)]
    assert sql("SELECT ended_at IS NOT NULL, end_reason FROM leases WHERE id = %s", (w["lease"],)) == [
        (True, "released_other")]
    assert sql("SELECT status::text FROM tasks WHERE id = %s", (w["task"],)) == [("queued",)]
    assert audit_rows(p.id, "ai.disconnect")[-1][0] == "ok"
    assert api.get("/api/ai").json()["claude"]["status"] == "not_connected"


def test_disconnect_with_nothing_connected_is_not_found_and_logged(api, world):
    r = api.as_(world.no_ai).post("/api/ai/disconnect", {"app": "chatgpt"})
    assert r.status_code == 404 and r.json()["error"]["reason"] == "NOT_FOUND"
    assert audit_rows(world.no_ai.id, "ai.disconnect")[-1][:2] == ("refused", "NOT_FOUND")


# ---------------------------------------------------------------------------------------------------- aiWork.*

def test_my_ai_work_lists_live_holds_in_plain_words_and_hands_back(api, world):
    p = _fresh(world, "work")
    _connect(p, verified_by=world.admin.id)
    w = _live_work(world, p)
    items = api.as_(p).get("/api/ai-work").json()["items"]
    assert [i["id"] for i in items] == [w["task"]]
    _plain(items[0]["text"])
    other = _fresh(world, "other")
    r = api.as_(other).post(f"/api/ai-work/{w['task']}/release", {})
    assert r.status_code == 404, "only the person holding it may hand it back"
    r = api.as_(p).post(f"/api/ai-work/{w['task']}/release", {})
    assert r.status_code == 200, r.text
    assert sql("SELECT ended_at IS NOT NULL FROM leases WHERE id = %s", (w["lease"],)) == [(True,)]
    assert sql("SELECT status::text FROM tasks WHERE id = %s", (w["task"],)) == [("queued",)]
    assert api.get("/api/ai-work").json()["items"] == []
    rows = audit_rows(p.id, "aiWork.release")
    assert rows[-1][0] == "ok" and rows[-1][2] == w["job"]


def test_admin_hands_back_someone_elses_work(api, world):
    p = _fresh(world, "away")
    w = _live_work(world, p)
    assert api.as_(world.owner).post(f"/api/team/{p.id}/ai-work/release", {}).status_code == 403
    r = api.as_(world.admin).post(f"/api/team/{p.id}/ai-work/release", {})
    assert r.status_code == 200, r.text
    assert r.json()["released"] == "1"
    assert sql("SELECT status::text FROM tasks WHERE id = %s", (w["task"],)) == [("queued",)]


# -------------------------------------------------------------------------------------------------------- team.*

def test_team_is_admins_only(api, world):
    r = api.as_(world.owner).get("/api/team")
    assert r.status_code == 403 and r.json()["error"]["reason"] == "REFUSED_ROLE"
    body = api.as_(world.admin).get("/api/team?limit=5").json()
    assert len(body["items"]) == 5 and body["next_cursor"], "pages of the size asked for (02 §19.2)"
    rows, cursor = {}, None
    while world.owner.id not in rows:
        page = api.get("/api/team?limit=50" + (f"&cursor={cursor}" if cursor else "")).json()
        rows |= {p["id"]: p for p in page["items"]}
        cursor = page["next_cursor"]
        assert cursor or world.owner.id in rows, "the person must be on some page"
    me = rows[world.owner.id]
    (c,) = me["connections"]
    assert c["planDeclared"] == "claude_team" and c["verified"] is True and c["verifiedBy"] == world.admin.name
    assert me["budgetHours"] and me["usedHours"] is not None
    assert_numbers_are_strings(body)


def test_admin_verifies_a_declared_business_seat_and_it_is_audited(api, world):
    p = _fresh(world, "verify")
    conn_id = _connect(p, plan="chatgpt_business", vendor="chatgpt")
    assert api.as_(p).get("/api/ai").json()["chatgpt"]["plan"] == "business_declared"
    r = api.as_(world.owner).post(f"/api/team/{p.id}", {"action": "confirm_seat", "connection_id": conn_id})
    assert r.status_code == 403
    r = api.as_(world.admin).post(f"/api/team/{p.id}", {"action": "confirm_seat", "connection_id": conn_id})
    assert r.status_code == 200, r.text
    assert sql("SELECT plan_verified_by::text, plan_verified_at IS NOT NULL FROM ai_connections WHERE id = %s",
               (conn_id,)) == [(world.admin.id, True)]
    assert audit_rows(world.admin.id, "team.change")[-1][:2] == ("ok", "confirm_seat")
    assert api.as_(p).get("/api/ai").json()["chatgpt"]["plan"] == "business_verified"


def test_a_personal_plan_cannot_be_verified_as_business(api, world):
    p = _fresh(world, "pers")
    conn_id = _connect(p, plan="personal_test_only")
    r = api.as_(world.admin).post(f"/api/team/{p.id}", {"action": "confirm_seat", "connection_id": conn_id})
    assert r.status_code == 403 and r.json()["error"]["reason"] == "REFUSED_PLAN"
    assert sql("SELECT plan_verified_by FROM ai_connections WHERE id = %s", (conn_id,)) == [(None,)]
    assert audit_rows(world.admin.id, "team.change")[-1][:2] == ("refused", "REFUSED_PLAN")


def test_declare_then_verify_and_another_persons_connection_is_not_found(api, world):
    p = _fresh(world, "decl")
    conn_id = _connect(p, plan="personal_test_only")
    r = api.as_(world.admin).post(f"/api/team/{p.id}", {"action": "declare_plan", "connection_id": conn_id,
                                                        "plan": "claude_enterprise"})
    assert r.status_code == 200, r.text
    assert sql("SELECT plan_declared::text, plan_verified_by FROM ai_connections WHERE id = %s", (conn_id,)) == [
        ("claude_enterprise", None)], "declaring is never verifying"
    other = _fresh(world, "decl2")
    r = api.post(f"/api/team/{other.id}", {"action": "confirm_seat", "connection_id": conn_id})
    assert r.status_code == 404


def test_last_admin_and_pausing_yourself_are_refused(api, world):
    r = api.as_(world.admin).post(f"/api/team/{world.admin.id}", {"action": "suspend"})
    assert r.status_code == 403
    assert "pause yourself" in r.json()["error"]["message"]
    p = _fresh(world, "pausee")
    r = api.post(f"/api/team/{p.id}", {"action": "suspend"})
    assert r.status_code == 200 and sql("SELECT status FROM users WHERE id = %s", (p.id,)) == [("suspended",)]
    r = api.post(f"/api/team/{p.id}", {"action": "set_budget", "value": "12"})
    assert r.status_code == 200
    assert str(sql("SELECT monthly_ai_hours_budget FROM users WHERE id = %s", (p.id,))[0][0]) == "12.0"
    assert api.post(f"/api/team/{p.id}", {"action": "set_budget", "value": "1.5e3"}).status_code == 422


def test_invite_creates_the_person_and_refuses_a_duplicate(api, world):
    email = f"invitee-{uuid.uuid4().hex[:8]}@test.tivor.local"
    body = {"name": "Sample Invitee", "email": email, "role": "reviewer", "client_ids": [world.synthetic_client]}
    assert api.as_(world.owner).post("/api/team/invites", body).status_code == 403
    r = api.as_(world.admin).post("/api/team/invites", body)
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["person"]["email"] == email and out["person"]["roles"] == ["reviewer"]
    assert out["emailSent"] is False, "no email system yet: say so, never pretend"
    assert sql("SELECT roles::text[] FROM users WHERE email = %s", (email,)) == [(["reviewer"],)]
    assert sql("""SELECT count(*) FROM client_members m JOIN users u ON u.id = m.user_id WHERE u.email = %s""",
               (email,)) == [(1,)]
    assert audit_rows(world.admin.id, "team.invite")[-1][0] == "ok"
    r = api.post("/api/team/invites", body)
    assert r.status_code == 422 and r.json()["error"]["reason"] == "SCHEMA"


# -------------------------------------------------------------------------------------------------- presence

def test_web_heartbeat_writes_presence_and_is_rate_limited(api, world):
    p = _fresh(world, "beat")
    r = api.as_(p).post("/api/presence", {})
    assert r.status_code == 200, r.text
    assert r.json()["present"] is True
    assert sql("SELECT last_signal_kind FROM presence WHERE user_id = %s", (p.id,)) == [("web_heartbeat",)]
    r = api.post("/api/presence", {})
    assert r.status_code == 429 and r.json()["error"]["reason"] == "RATE_LIMITED"
    assert r.json()["error"]["details"]["retry_after_s"]
    sql("UPDATE presence SET last_human_signal_at = now() - interval '2 minutes' WHERE user_id = %s", (p.id,),
        fetch=False)
    assert api.post("/api/presence", {}).status_code == 200


def test_every_write_route_here_needs_csrf():
    from services.api.auth import require_csrf
    from services.api.routes import ai, presence, team

    for mod in (ai, presence, team):
        assert any(d.dependency is require_csrf for d in mod.router.dependencies), mod.__name__


# -------------------------------------------------------------------------------------------- record_connection

def test_record_connection_creates_once_and_updates_last_seen(world):
    from services.api.routes.ai import record_connection

    p = _fresh(world, "first")
    with connect() as conn:
        a = record_connection(conn, p.id, "test-api-claude", "claude", "unverified")
        b = record_connection(conn, p.id, "test-api-claude", "claude", "unverified")
    assert a == b
    assert sql("""SELECT plan_declared::text, status, last_seen_at IS NOT NULL FROM ai_connections
                  WHERE user_id = %s""", (p.id,)) == [("personal_test_only", "connected", True)]
    q = _fresh(world, "org")
    with connect() as conn:
        record_connection(conn, q.id, "test-api-chatgpt", "chatgpt", "business_verified")
    assert sql("SELECT plan_declared::text FROM ai_connections WHERE user_id = %s", (q.id,)) == [
        ("chatgpt_business",)]


# ------------------------------------------------------------ Phase 2 bug: client key wrapped by another KMS key

@pytest.fixture
def foreign_key_client(world, tmp_path):
    from pg.crypto.fake_kms import FakeKms, create_key_file
    from pg.crypto.keys import context, drop_cache
    from tests.api.conftest import make_client

    other = tmp_path / "other-kms.json"
    create_key_file(other)
    kms = FakeKms(other)
    with connect() as conn:
        client = make_client(conn, world.admin.id, synthetic=True, tag=world.tag)
        _, wrapped = kms.generate_data_key(kms.key_id, context(client))
        conn.execute("INSERT INTO client_keys (client_id, kms_key_arn, dek_wrapped, key_version) VALUES (%s,%s,%s,1)",
                     (client, kms.key_id, wrapped))
        job = str(conn.execute("INSERT INTO jobs (client_id, code, owner_id) VALUES (%s, %s, %s) RETURNING id",
                               (client, f"J-K{uuid.uuid4().hex[:6].upper()}", world.owner.id)).fetchone()[0])
    drop_cache(client)
    return client, job


def test_upload_to_a_client_keyed_by_another_kms_key_is_a_plain_refusal(api, world, foreign_key_client):
    client, job = foreign_key_client
    api.as_(world.owner)
    r = api.client.post(f"/api/jobs/{job}/uploads", files={"file": ("sales.csv", b"a,b\n1,2\n", "text/csv")})
    assert r.status_code == 403, r.text
    err = r.json()["error"]
    assert err["reason"] == "REFUSED_PREFLIGHT"
    assert "FAKE_KMS_KEY_FILE" in err["fix"]
    assert "KMS" not in err["message"], "the message people see stays in plain words"
    r = api.client.post(f"/api/jobs/{job}/uploads",
                        json={"name": "sales.csv", "size_bytes": "8", "sha256": "0" * 64})
    assert r.status_code == 403 and r.json()["error"]["reason"] == "REFUSED_PREFLIGHT"
    rows = sql("""SELECT outcome::text, reason FROM audit_events WHERE user_id = %s AND action = 'uploads.create'
                    AND job_id = %s ORDER BY seq""", (world.owner.id, job))
    assert rows and all(r == ("refused", "REFUSED_PREFLIGHT") for r in rows)


def test_key_mismatch_is_still_a_crypto_error_for_code_callers(world, foreign_key_client):
    from pg.crypto import CryptoError
    from pg.crypto.keys import client_dek

    client, _ = foreign_key_client
    with connect() as conn, pytest.raises(CryptoError):
        client_dek(conn, client)


def test_a_hold_closed_days_late_is_not_billed_for_those_days(api, world):
    """J-2026-AFE04F: a 15-minute hold was closed three days late (the engine was off) and counted as 66 hours, so the
    analyst was refused AI work with 0.7 real hours used. A hold counts until it ends or expires, whichever is first."""
    p = _fresh(world, "latehold")
    w = _live_work(world, p)
    sql("""UPDATE leases SET claimed_at = now() - interval '3 days',
                             expires_at = now() - interval '3 days' + interval '15 minutes', ended_at = NULL
           WHERE id = %s""", (w["lease"],), fetch=False)                 # expired, never closed: counted up to now
    row = next(x for x in api.as_(world.admin).get("/api/team?limit=50").json()["items"] if x["id"] == p.id)
    assert float(row["usedHours"]) < 1, row
