"""AT-2.9: unknown fields are refused with 422 (the SCHEMA envelope); an Idempotency-Key replays without a second
effect; the same key with a different body is refused (02 §19.3); "That's all the files" sets files_complete_at
once and writes an audit row with action jobs.filesComplete."""

from __future__ import annotations

import uuid

from tests.api.conftest import add_file, audit_rows, check_schema, new_job, sql


def _job_count(owner_id: str) -> int:
    return sql("SELECT count(*) FROM jobs WHERE owner_id = %s", (owner_id,))[0][0]


def test_unknown_field_is_refused_with_422(api, world):
    for path, body in [
        ("/api/jobs", {"client_id": world.synthetic_client, "problem": "Margins fell last year.",
                       "reviewer_id": world.reviewer.id, "approve_now": True}),
        ("/api/jobs/drafts", {"client_id": world.synthetic_client, "owner_id": world.admin.id}),
        ("/api/clients", {"name": "Sample Mills (synthetic)", "country": "US", "industry_group": "wholesale",
                          "secret_flag": "x"}),
    ]:
        r = api.as_(world.owner).post(path, body)
        assert r.status_code == 422, (path, r.text)
        err = r.json()["error"]
        assert err["code"] == "invalid" and err["reason"] == "SCHEMA"
        assert any(fe["field"].endswith(next(k for k in body if k in ("approve_now", "owner_id", "secret_flag")))
                   for fe in err["details"]["field_errors"])
    r = api.as_(world.admin).patch("/api/rules", {"changes": {"approver_rule": "any_eligible"}, "force": True})
    assert r.status_code == 422 and r.json()["error"]["reason"] == "SCHEMA"


def test_missing_idempotency_key_is_refused(api, world):
    before = _job_count(world.owner.id)
    r = api.as_(world.owner).post("/api/jobs", {"client_id": world.synthetic_client, "problem": "Margins fell last year.",
                                                "reviewer_id": world.reviewer.id}, key=False)
    assert r.status_code == 422 and r.json()["error"]["reason"] == "SCHEMA"
    assert "Idempotency-Key" in r.json()["error"]["message"]
    assert _job_count(world.owner.id) == before


def test_same_key_same_body_replays_without_a_second_job(api, world):
    key = str(uuid.uuid4())
    body = {"client_id": world.synthetic_client, "problem": "Double click on Start job.", "reviewer_id": world.reviewer.id}
    before = _job_count(world.owner.id)
    audits_before = len(audit_rows(world.owner.id, "jobs.create"))
    first = api.as_(world.owner).post("/api/jobs", body, key=key)
    second = api.as_(world.owner).post("/api/jobs", body, key=key)
    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    assert second.headers.get("Idempotent-Replay") == "true"
    assert _job_count(world.owner.id) == before + 1
    assert len(audit_rows(world.owner.id, "jobs.create")) == audits_before + 1


def test_same_key_different_body_is_refused(api, world):
    key = str(uuid.uuid4())
    body = {"client_id": world.synthetic_client, "problem": "First problem text.", "reviewer_id": world.reviewer.id}
    assert api.as_(world.owner).post("/api/jobs", body, key=key).status_code == 201
    r = api.as_(world.owner).post("/api/jobs", body | {"problem": "A different problem text."}, key=key)
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["reason"] == "IDEMPOTENCY_KEY_REUSED"
    assert err["message"] == "This request was already used for something else."
    assert audit_rows(world.owner.id, "jobs.create")[-1][:2] == ("refused", "IDEMPOTENCY_KEY_REUSED")


def test_keys_are_per_person(api, world):
    key = str(uuid.uuid4())
    body = {"client_id": world.synthetic_client, "problem": "Same key, two people.", "reviewer_id": world.reviewer.id}
    a = api.as_(world.owner).post("/api/jobs", body, key=key)
    b = api.as_(world.admin).post("/api/jobs", body, key=key)
    assert a.status_code == b.status_code == 201
    assert a.json()["job"]["id"] != b.json()["job"]["id"]


# ---- "That's all the files" ---------------------------------------------------------------------------------------

def test_files_complete_sets_the_time_once_and_audits(api, world):
    job = new_job(api, world)
    add_file(job["id"], world.synthetic_client, "sales_2024.xlsx", "xlsx")
    key = str(uuid.uuid4())
    r = api.as_(world.owner).post(f"/api/jobs/{job['id']}/files-complete", {"accept_gaps": False}, key=key)
    assert r.status_code == 200, r.text
    check_schema("jobs.filesComplete", "request", {"accept_gaps": False})
    check_schema("jobs.filesComplete", "response", r.json())
    first_time = sql("SELECT files_complete_at FROM jobs WHERE id = %s", (job["id"],))[0][0]
    assert first_time is not None
    rows = [x for x in audit_rows(world.owner.id, "jobs.filesComplete") if x[2] == job["id"]]
    assert [x[0] for x in rows] == ["ok"]
    # A replay of the same click changes nothing and writes no second row
    again = api.as_(world.owner).post(f"/api/jobs/{job['id']}/files-complete", {"accept_gaps": False}, key=key)
    assert again.status_code == 200 and again.json() == r.json()
    # A new click is refused (already complete) and logged
    third = api.as_(world.owner).post(f"/api/jobs/{job['id']}/files-complete", {"accept_gaps": False})
    assert third.status_code == 409 and third.json()["error"]["reason"] == "VERSION_MOVED"
    assert sql("SELECT files_complete_at FROM jobs WHERE id = %s", (job["id"],))[0][0] == first_time
    rows = [x for x in audit_rows(world.owner.id, "jobs.filesComplete") if x[2] == job["id"]]
    assert [x[0] for x in rows] == ["ok", "refused"]


def test_files_complete_is_the_owners_and_needs_files(api, world):
    job = new_job(api, world)
    r = api.as_(world.owner).post(f"/api/jobs/{job['id']}/files-complete", {"accept_gaps": False})
    assert r.status_code == 422 and r.json()["error"]["reason"] == "INPUTS_NOT_READY"
    add_file(job["id"], world.synthetic_client, "bank.csv", "csv")
    r = api.as_(world.reviewer).post(f"/api/jobs/{job['id']}/files-complete", {"accept_gaps": False})
    assert r.status_code == 403 and r.json()["error"]["reason"] == "REFUSED_ROLE"
    assert audit_rows(world.reviewer.id, "jobs.filesComplete")[-1][:3] == ("refused", "REFUSED_ROLE", job["id"])


def test_accept_gaps_is_recorded(api, world):
    job = new_job(api, world)
    add_file(job["id"], world.synthetic_client, "bank.csv", "csv")
    r = api.as_(world.owner).post(f"/api/jobs/{job['id']}/files-complete", {"accept_gaps": True})
    assert r.status_code == 200, r.text
    assert sql("SELECT gaps_accepted_at IS NOT NULL FROM jobs WHERE id = %s", (job["id"],))[0][0] is True


# ---- "Check every number" ----------------------------------------------------------------------------------------

def test_check_every_number_switch(api, world):
    job = new_job(api, world)
    r = api.as_(world.owner).post(f"/api/jobs/{job['id']}/check-every-number", {"on": True})
    assert r.status_code == 200, r.text
    check_schema("jobs.checkEveryNumber", "response", r.json())
    assert sql("SELECT check_every_number FROM jobs WHERE id = %s", (job["id"],))[0][0] is True
    r = api.as_(world.reviewer).post(f"/api/jobs/{job['id']}/check-every-number", {"on": False})
    assert r.status_code == 403
    r = api.as_(world.admin).post(f"/api/jobs/{job['id']}/check-every-number", {"on": False})
    assert r.status_code == 200
    # Locked once step 5 has passed for every file
    fid = add_file(job["id"], world.synthetic_client, "bank.csv", "csv")
    sql("""INSERT INTO job_steps (job_id, client_id, step_no, file_id, status, max_attempts)
           VALUES (%s, %s, 5, %s, 'passed', 3)""", (job["id"], world.synthetic_client, fid), fetch=False)
    r = api.as_(world.owner).post(f"/api/jobs/{job['id']}/check-every-number", {"on": True})
    assert r.status_code == 403 and r.json()["error"]["reason"] == "REFUSED_STAGE_LOCKED"


def test_writes_need_the_page_token(api, world):
    """02 §19.2: every non-GET carries X-CSRF-Token (part B's require_csrf on every part-G write router)."""
    from services.api.auth import require_csrf
    from services.api.main import app

    api.as_(world.owner)
    app.dependency_overrides.pop(require_csrf, None)
    r = api.post("/api/jobs/drafts", {"client_id": world.synthetic_client})
    assert r.status_code == 401 and r.json()["error"]["reason"] == "SESSION_EXPIRED"
    assert api.get("/api/home").status_code == 200, "reads need no page token"
