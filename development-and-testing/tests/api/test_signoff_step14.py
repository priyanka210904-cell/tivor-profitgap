"""Step 14 "Sign-off" (04 step 14, §16; 02 §7.4; 05 §6.6, §8; CLAUDE.md §9.2 items 22, 39, 41, 93; D-18, X-06).

A synthetic job runs steps 0-13 on scripted step definitions and step 14 on the real SignoffStep, with a locked model
(EFM) in place so steps 9+ record the version they ran on. Then, through the web routes and the engine:

  S14-01  the "Things to look at" list is built by code, has all 17 groups in order (a part with no data source says
          so), carries per-item recommendations from the rule table, is stored with its hash, and the same records
          always give the same hash
  S14-02  the step waits for a person (no approval yet) and names the sign-off page
  S14-03  the job owner cannot approve; a reviewer who did a worker task on the job cannot approve
  S14-04  approval without the tick, with a wrong password/code, or against a list or EFM that changed is refused;
          nothing is recorded
  S14-05  approval is refused while a build check is still inside its wait (step 10b)
  S14-06  approving against a send-back recommendation needs a reason, which is stored with the approval
  S14-07  a valid approval is signed and passes the step; the gate re-checks every rule server-side, so an approval row
          that names an old list never passes
  S14-08  a send-back with a note re-opens the chosen step and marks every later step stale (reason send_back), then
          the steps run again in order and sign-off waits again
  S14-09  there is no approve tool for an AI
"""

from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path

import pytest
import yaml

from pg.db.connect import connect
from services.orchestrator import engine
from services.orchestrator.queue import post_task
from services.orchestrator.signoff_step import SignoffStep
from tests.api.conftest import new_job, sql
from tests.orchestrator.test_engine import _defs

REPO = Path(__file__).resolve().parents[3]


def _defs14() -> dict:
    defs = _defs()
    defs["14"] = SignoffStep()
    return defs


def _tick(job_id: str, ticks: int = 80) -> None:
    defs = _defs14()
    for _ in range(ticks):
        with connect() as conn:
            if not engine.tick(conn, job_id, defs):
                return


def _status(job_id: str) -> dict[str, tuple]:
    return {r[0]: (r[1], r[2]) for r in sql(
        """SELECT step_no::text || coalesce(sub_step, ''), status::text, rerun_reason FROM job_steps
           WHERE job_id = %s AND file_id IS NULL AND area_key IS NULL""", (job_id,))}


def _lock_model(job_id: str) -> None:
    """A locked model (step 6 freeze + step 8 EFM) so steps 9+ record the version they run on."""
    with connect() as conn:
        client = conn.execute("SELECT client_id FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
        fs = conn.execute(
            """INSERT INTO fact_store_versions (job_id, client_id, version, merkle_root, record_count, totals_enc,
                                                r2_prefix, code_version)
               VALUES (%s, %s, 1, %s, 0, %s, 'test/', 'test') RETURNING id""",
            (job_id, client, b"\x01" * 32, b"{}")).fetchone()[0]
        efm = conn.execute(
            """INSERT INTO efm_versions (job_id, client_id, version, fact_store_id, sha256, r2_key, engine_py_sha,
                                         engine_sql_sha, engines_equal, xtests_passed, registry_sha)
               VALUES (%s, %s, 1, %s, %s, 'test/efm', %s, %s, true, true, 'test') RETURNING id""",
            (job_id, client, fs, uuid.uuid4().bytes * 2, b"\x02" * 32, b"\x02" * 32)).fetchone()[0]
        conn.execute("UPDATE jobs SET current_efm_id = %s WHERE id = %s", (efm, job_id))


def _job_waiting_for_signoff(api, world) -> str:
    job = new_job(api, world)["id"]
    with connect() as conn:
        conn.execute("""UPDATE jobs SET status = 'running', clock_started_at = now(), files_complete_at = now()
                        WHERE id = %s""", (job,))
        engine.start_job(conn, job)
    _lock_model(job)
    _tick(job)
    return job


@pytest.fixture
def job(api, world):
    job_id = _job_waiting_for_signoff(api, world)
    yield job_id
    with connect() as conn:
        conn.execute("UPDATE tasks SET status = 'cancelled' WHERE job_id = %s AND status IN ('queued', 'claimed')",
                     (job_id,))
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE id = %s", (job_id,))


@pytest.fixture
def reviewer_login(world):
    """The reviewer's password and code secret (the dev login stub; a synthetic person). Provisioning clears any
    lockout and the last used code step, so each test may use one fresh code."""
    from pg.auth.dev_stub import provision
    from pg.auth.totp import code_at

    with connect() as conn:
        password, secret = provision(conn, world.reviewer.id)
    return {"password": password, "code": lambda: code_at(secret, int(time.time()))}


def _view(api, person, job_id) -> dict:
    r = api.as_(person).get(f"/api/jobs/{job_id}/signoff")
    assert r.status_code == 200, r.text
    return r.json()


def _approve(api, person, job_id, view: dict, login: dict | None, **over):
    body = {"password": login["password"] if login else "not-the-password", "code": login["code"]() if login
            else "000000", "ticked": True, "efm_sha256": view["efmSha256"], "look_list_sha256": view["lookListSha256"]}
    body.update(over)
    return api.as_(person).post(f"/api/jobs/{job_id}/signoff/approve", body)


def _approvals(job_id: str) -> list[tuple]:
    return sql("""SELECT decision, reviewer_id::text, ticked, step_up_at IS NOT NULL, signature IS NOT NULL,
                         reason_against_recommendation_enc IS NOT NULL FROM approvals WHERE job_id = %s
                  ORDER BY created_at""", (job_id,))


# --- S14-01 / S14-02 ------------------------------------------------------------------------------------------------

def test_the_list_is_built_hashed_stored_and_the_step_waits_for_a_person(api, world, job):
    from pg.signoff import looklist

    assert _status(job)["13"][0] == "passed" and _status(job)["14"][0] == "waiting_person"
    assert sql("SELECT status::text FROM jobs WHERE id = %s", (job,))[0][0] == "in_review"
    note = sql("""SELECT reason FROM audit_events WHERE job_id = %s AND action = 'step.waiting_person'
                  ORDER BY seq DESC LIMIT 1""", (job,))[0][0]
    assert f"/jobs/{job}/signoff" in note and "Our recommendation: Approve" in note
    with connect() as conn:
        doc = looklist.build(conn, job)
        again = looklist.build(conn, job)
        stored = looklist.current(conn, job)
    assert doc["look_list_sha256"] == again["look_list_sha256"] == stored["look_list_sha256"]
    assert doc["look_list_sha256"] == looklist.digest(doc)
    assert [g["n"] for g in doc["groups"]] == list(range(1, 18))
    assert all(g["built"] for g in doc["groups"])
    notes = {g["n"]: g["note"] for g in doc["groups"]}
    assert "not recorded" not in (notes[3] or "") and "FOOTING_ROUNDED" in notes[6]   # group 3 recorded 2026-11-26
    assert notes[8] and notes[14] == "No edits."
    assert doc["recommendation"]["decision"] == "approve"
    rows = sql("SELECT encode(look_list_sha256, 'hex'), recommendation FROM signoff_lists WHERE job_id = %s", (job,))
    assert rows == [(doc["look_list_sha256"], "approve")]

    v = _view(api, world.reviewer, job)
    assert v["canSignOff"] is True and v["blockedReason"] is None
    assert v["lookListSha256"] == doc["look_list_sha256"] and v["efmSha256"] == doc["efm_sha256"]
    assert v["recommendation"]["decision"] == "approve" and v["reasonRequired"] is False
    from tests.api.conftest import assert_numbers_are_strings, check_schema
    check_schema("signoff.view", "response", v)
    assert_numbers_are_strings(v)


def test_items_carry_the_rule_tables_recommendation(api, world, job):
    from pg.signoff import looklist

    from tests.api.conftest import add_file
    add_file(job, world.synthetic_client, "Bank statement.pdf", "pdf")
    sql("UPDATE files SET trust = 'single' WHERE job_id = %s", (job,), fetch=False)
    with connect() as conn:
        doc = looklist.build(conn, job)
    one = [i for i in doc["items"] if i["group"] == "one_source"]
    assert len(one) == 1 and one[0]["n"] == 2 and "Bank statement.pdf" in one[0]["text"]
    assert one[0]["rec"]["rule_id"] == "so_one_source" and one[0]["rec"]["recommend"] == "approve"
    assert one[0]["rec"]["strength"] == "moderate"
    rules = yaml.safe_load((REPO / "registry/escalation_rules.yaml").read_text(encoding="utf-8"))["signoff"]
    assert {r["recommend"] for r in rules} == {"approve", "send_back"}
    assert all(r.get("back_to_step") in ("5", "10", "12") for r in rules if r["recommend"] == "send_back")


def test_final_checks_not_run_are_in_the_hashed_list(api, world, job):
    """Step 13's not-run checks and the tester's unconfirmed wording are group-8 items of the hashed list; a tester
    flag already listed from its findings row is not listed twice."""
    from pg.signoff import looklist

    with connect() as conn:
        before = looklist.build(conn, job)
    gate = sql("""SELECT g.id FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                  WHERE s.job_id = %s AND s.step_no = 13 AND s.sub_step IS NULL AND s.file_id IS NULL
                    AND s.area_key IS NULL AND g.passed AND g.gate_key IS NULL
                  ORDER BY g.decided_at DESC LIMIT 1""", (job,))[0][0]
    # gate_results is append-only: a newer passed step-13 record carries the checks
    checks = [{"check_id": "O3.dashboard", "pass": None, "status": "not_run", "note": "not run: no browser here"},
              {"check_id": "visual:wording", "pass": None, "status": "for_reviewer", "note": "a heading reads oddly"},
              {"check_id": "visual:F-1", "pass": None, "status": "for_reviewer", "note": "a cosmetic flag"},
              {"check_id": "O4", "pass": True, "status": "passed", "note": "ok"},
              # step 13's own shape (final_step.py): no status, pass null, not_run true (Stage 5, owner 2026-11-25)
              {"check_id": "final_visual_test (PDF pages)", "pass": None, "not_run": True,
               "note": "NOT RUN: the page images of the copy could not be drawn"},
              {"check_id": "S-5", "pass": True, "note": "disclaimer present"}]
    sql("""INSERT INTO gate_results (job_step_id, attempt, passed, checks, code_version, decided_at, run)
           SELECT job_step_id, attempt + 1, true, %s::jsonb, code_version, decided_at + interval '1 second', run
           FROM gate_results WHERE id = %s""", (json.dumps(checks), gate), fetch=False)
    with connect() as conn:
        doc = looklist.build(conn, job)
    g8 = [i for i in doc["items"] if i["n"] == 8]
    assert [i["detail"]["check_id"] for i in g8] == ["O3.dashboard", "visual:wording",
                                                     "final_visual_test (PDF pages)"]
    assert "did not run: O3.dashboard (no browser here)" in g8[0]["text"]
    assert ("did not run: final_visual_test (PDF pages) (the page images of the copy could not be drawn)"
            in g8[2]["text"])
    assert doc["look_list_sha256"] != before["look_list_sha256"]


def test_every_couldnt_verify_file_and_area_is_on_both_lists(api, world, job):
    """08 AT-6.8 (D-40): a file marked "Couldn't verify" (excluded_unproven) and an area marked so (passed_marked) are
    each on the hashed list (group 1) and on the chat list; nothing is hidden."""
    from pg.signoff import looklist
    from services.mcp.tools.signoff import look_list

    from tests.api.conftest import add_file
    fid = add_file(job, world.synthetic_client, "Card statement.pdf", "pdf")
    sql("""INSERT INTO job_steps (job_id, client_id, step_no, file_id, status, max_attempts)
           VALUES (%s, %s, 5, %s, 'excluded_unproven', 3)""", (job, world.synthetic_client, fid), fetch=False)
    sql("""INSERT INTO job_steps (job_id, client_id, step_no, area_key, status, max_attempts)
           VALUES (%s, %s, 10, 'cash_flow', 'passed_marked', 3)""", (job, world.synthetic_client), fetch=False)
    with connect() as conn:
        hashed = [i["text"] for i in looklist.build(conn, job)["items"] if i["group"] == "couldnt_verify"]
        chat = [i["text"] for i in look_list(conn, job, world.reviewer.id) if i["group"] == "couldnt_verify"]
    assert len(hashed) == 2 and chat == hashed
    assert any("Card statement.pdf" in t and "step 5" in t for t in hashed)
    assert any("the cash flow area" in t and "step 10" in t for t in hashed)


def test_every_assumption_is_on_both_lists_with_its_source(api, world, job):
    """08 AT-6.8, 04 §16 item 3 (owner answer 2026-11-26): an owner-stated number-changing fact and a registry range a
    projection uses are each listed with their source; a document-proved fact and a superseded one are not."""
    import json

    from pg.signoff import looklist
    from services.mcp.tools.signoff import look_list

    from tests.fixtures.client_facts import add_facts
    client = world.synthetic_client
    with connect() as conn:
        add_facts(conn, client, [
            {"fact_id": "F-901", "kind": "rate", "subject": "loan_rate", "value": {"type": "text", "v": "x"},
             "statement": "The owner says the loan rate is the bank's base rate", "source": {"who": "owner",
                                                                                          "channel": "call"}},
            {"fact_id": "F-902", "kind": "rate", "subject": "card_rate", "value": {"type": "text", "v": "x"},
             "statement": "The card fee comes from the card statement", "confidence": "document_verified"}],
            world.owner.id)
        conn.commit()
        sid = conn.execute(
            """INSERT INTO solutions (job_id, client_id, efm_version, problem_id, ordinal, options, pattern_id,
                                      kinds, name_enc, story_enc, status)
               VALUES (%s, %s, 1, 'F1', 1, '[]'::jsonb, 'collections_assistant', ARRAY['software'], %s, %s, 'draft')
               RETURNING id""", (job, client, b"Reminders", b"{}")).fetchone()[0]
        conn.execute(
            """INSERT INTO projections (solution_id, job_id, client_id, formula_set_id, registry_sha, efm_version,
                                        baseline, levers, why_ranges_enc)
               VALUES (%s, %s, %s, 'fs_cash_speed_days', 'x', 1, '[]'::jsonb, %s::jsonb, %s)""",
            (sid, job, client, json.dumps([{"lever_id": "effect", "range_id": "r_coll_days_smb"},
                                           {"lever_id": "adoption", "range_id": "ad_25_100_s25_p50_75_100"}]),
             b"{}"))
        conn.commit()
        hashed = [i["text"] for i in looklist.build(conn, job)["items"] if i["group"] == "assumptions"]
        chat = [i["text"] for i in look_list(conn, job, world.reviewer.id) if i["group"] == "assumptions"]
        notes = {g["n"]: g["note"] for g in looklist.build(conn, job)["groups"]}
    assert chat == hashed
    fact = [t for t in hashed if "F-901" in t]
    assert len(fact) == 1 and "loan rate is the bank's base rate" in fact[0] and "by call" in fact[0]
    assert not any("F-902" in t for t in hashed)
    effect = [t for t in hashed if "r_coll_days_smb" in t]
    assert len(effect) == 1 and "How much faster customers pay" in effect[0] and "5 to 20 days" in effect[0]
    assert "source:" in effect[0] and "no source listed" not in effect[0]
    assert any("ad_25_100_s25_p50_75_100" in t and "Your choice" in t for t in hashed)
    assert "not recorded" not in (notes[3] or "")


# --- S14-03 ----------------------------------------------------------------------------------------------------

def test_the_owner_cannot_approve(api, world, job, reviewer_login):
    v = _view(api, world.owner, job)
    assert v["canSignOff"] is False and "You ran it" in v["blockedReason"]
    v = _view(api, world.reviewer, job)
    r = _approve(api, world.owner, job, v, reviewer_login)
    assert r.status_code == 403 and r.json()["error"]["reason"] == "REFUSED_MAKER_CHECKER", r.text
    assert _approvals(job) == []


@pytest.mark.parametrize("who", ["analyst2", "builder"])
def test_an_analyst_or_a_builder_cannot_approve_even_with_their_own_password_and_code(api, world, job, who):
    """CLAUDE.md §9.2 item 22 ("Analysts never approve") and item 121 (a builder-only person cannot approve): someone
    who is not the owner and did no task on the job is still refused for their role, before any password or code is
    checked (so no code is spent), and nothing is recorded. An analyst sees the job (item 26) and is refused for the
    role; a builder does not see the job at all (item 26 names analysts and reviewers; a builder's card holds no
    client detail, item 121), so both calls answer "not found"."""
    view, act = {"analyst2": ((403, "REFUSED_ROLE"), (403, "REFUSED_MAKER_CHECKER")),
                 "builder": ((404, "NOT_FOUND"), (404, "NOT_FOUND"))}[who]
    from pg.auth.dev_stub import provision
    from pg.auth.totp import code_at

    person = getattr(world, who)
    with connect() as conn:
        password, secret = provision(conn, person.id)
    r = api.as_(person).get(f"/api/jobs/{job}/signoff")
    assert (r.status_code, r.json()["error"]["reason"]) == view, r.text
    v = _view(api, world.reviewer, job)
    r = _approve(api, person, job, v, {"password": password, "code": lambda: code_at(secret, int(time.time()))})
    assert (r.status_code, r.json()["error"]["reason"]) == act, r.text
    assert _approvals(job) == []
    assert sql("""SELECT count(*) FROM audit_events WHERE user_id = %s AND action = 'auth.stepup'""",
               (person.id,)) == [(0,)]                                         # refused before the code was checked


def test_a_person_who_did_a_task_on_the_job_cannot_approve(api, world, job, reviewer_login):
    with connect() as conn:
        task = post_task(conn, job_id=job, step_no=4, kind="scope", role_class="worker", input_slice_ids=[],
                         prompt_id="scope", prompt_version="v1", schema_id="scoping", schema_version="v1",
                         model_tier="judgment", priority=100)
        ws = conn.execute("""INSERT INTO work_sessions (user_id, oauth_client_id, vendor, surface, canary, expires_at)
                             VALUES (%s, 'test-api-claude', 'claude', 'claude_code', %s, now() + interval '2 hours')
                             RETURNING id""", (world.reviewer2.id, f"c-{uuid.uuid4().hex[:8]}")).fetchone()[0]
        lease = conn.execute("""INSERT INTO leases (task_id, user_id, vendor, oauth_client_id, work_session_id,
                                                    work_token_hash, expires_at, ended_at, end_reason)
                                VALUES (%s, %s, 'claude', 'test-api-claude', %s, %s, now() + interval '15 minutes',
                                        now(), 'submitted') RETURNING id""",
                             (task, world.reviewer2.id, ws, b"\x00" * 32)).fetchone()[0]
        conn.execute("""INSERT INTO submissions (task_id, lease_id, attempt, user_id, vendor, payload_r2_key,
                                                 payload_sha256, verdict)
                        VALUES (%s, %s, 1, %s, 'claude', 'submissions/none', %s, 'accepted')""",
                     (task, lease, world.reviewer2.id, b"\x00" * 32))
        conn.execute("UPDATE tasks SET status = 'accepted' WHERE id = %s", (task,))
    v = _view(api, world.reviewer2, job)
    assert v["canSignOff"] is False and "worked on this job" in v["blockedReason"]
    r = _approve(api, world.reviewer2, job, _view(api, world.reviewer, job), reviewer_login)
    assert r.status_code == 403 and r.json()["error"]["reason"] == "REFUSED_MAKER_CHECKER", r.text
    assert _approvals(job) == []


def test_a_person_who_did_only_tester_tasks_may_approve_and_the_tasks_are_listed(api, world, job):
    """08 AT-6.3, CLAUDE.md §9.2 item 22: tester work does not disqualify; it is listed on the sign-off list (group 6)."""
    from pg.signoff import looklist

    with connect() as conn:
        task = post_task(conn, job_id=job, step_no=5, kind="extraction_test", role_class="tester", input_slice_ids=[],
                         prompt_id="extraction_test", prompt_version="v1", schema_id="test_findings", schema_version="v1",
                         model_tier="standard", priority=100)
        ws = conn.execute("""INSERT INTO work_sessions (user_id, oauth_client_id, vendor, surface, canary, expires_at)
                             VALUES (%s, 'test-api-claude', 'claude', 'claude_code', %s, now() + interval '2 hours')
                             RETURNING id""", (world.reviewer2.id, f"c-{uuid.uuid4().hex[:8]}")).fetchone()[0]
        lease = conn.execute("""INSERT INTO leases (task_id, user_id, vendor, oauth_client_id, work_session_id,
                                                    work_token_hash, expires_at, ended_at, end_reason)
                                VALUES (%s, %s, 'claude', 'test-api-claude', %s, %s, now() + interval '15 minutes',
                                        now(), 'submitted') RETURNING id""",
                             (task, world.reviewer2.id, ws, b"\x00" * 32)).fetchone()[0]
        conn.execute("""INSERT INTO submissions (task_id, lease_id, attempt, user_id, vendor, payload_r2_key,
                                                 payload_sha256, verdict)
                        VALUES (%s, %s, 1, %s, 'claude', 'submissions/none', %s, 'accepted')""",
                     (task, lease, world.reviewer2.id, b"\x00" * 32))
        conn.execute("UPDATE tasks SET status = 'accepted' WHERE id = %s", (task,))
        doc = looklist.build(conn, job)
    v = _view(api, world.reviewer2, job)
    assert v["canSignOff"] is True and v["blockedReason"] is None
    listed = [i for i in doc["items"] if i["group"] == "tester_by_person"]
    assert [(i["n"], i["detail"]["user_id"]) for i in listed] == [(6, world.reviewer2.id)]


# --- S14-04 / S14-05 ---------------------------------------------------------------------------------------------

def test_approval_without_tick_step_up_or_with_a_stale_list_is_refused(api, world, job, reviewer_login):
    v = _view(api, world.reviewer, job)
    r = _approve(api, world.reviewer, job, v, reviewer_login, ticked=False)
    assert r.status_code == 422 and "Tick" in r.json()["error"]["message"], r.text
    r = _approve(api, world.reviewer, job, v, None)                                  # wrong password and code
    assert r.status_code == 403 and "password or code" in r.json()["error"]["message"], r.text
    r = _approve(api, world.reviewer, job, v, reviewer_login, look_list_sha256="0" * 64)
    assert r.status_code == 409, r.text
    r = _approve(api, world.reviewer, job, v, reviewer_login, efm_sha256="0" * 64)
    assert r.status_code == 409, r.text
    r = api.as_(world.reviewer).post(f"/api/jobs/{job}/signoff/approve",
                                     {"ticked": True, "efm_sha256": v["efmSha256"],
                                      "look_list_sha256": v["lookListSha256"]})        # no password, no code
    assert r.status_code == 422, r.text
    assert _approvals(job) == []
    _tick(job)
    assert _status(job)["14"][0] == "waiting_person"


def test_a_code_already_used_cannot_approve(api, world, job, reviewer_login):
    """08 AT-6.4, 06 S-10 (d): the sign-off step-up refuses a code that was already used (here: spent by a check
    on the same login provider, as a sign-in would), and records nothing."""
    from pg.auth import provider

    code = reviewer_login["code"]()
    with connect() as conn:
        assert provider().verify_totp(conn, world.reviewer.id, code).ok
    v = _view(api, world.reviewer, job)
    r = _approve(api, world.reviewer, job, v, reviewer_login, code=code)
    assert r.status_code == 403 and "password or code" in r.json()["error"]["message"], r.text
    assert _approvals(job) == []


def test_a_changed_approval_record_fails_its_signature(api, world, job, reviewer_login):
    """08 AT-6.4: the signed record verifies with the public key and covers the EFM hash; any changed field fails."""
    from pg.signoff import approval as A

    v = _view(api, world.reviewer, job)
    assert _approve(api, world.reviewer, job, v, reviewer_login).status_code == 200
    with connect() as conn:
        row = A.latest_approval(conn, job, None)
    assert A.signature_ok(row)
    for field, other in (("efm_sha256", b"\x09" * 32), ("look_list_sha256", b"\x09" * 32),
                         ("reviewer_id", str(uuid.uuid4())), ("decision", "sent_back")):
        assert not A.signature_ok(dict(row, **{field: other})), field
    assert not A.signature_ok(dict(row, signature=bytes(row["signature"])[:-1] + b"\x00"))


def test_approval_waits_while_a_build_check_is_inside_its_wait(api, world, job, reviewer_login, monkeypatch):
    from pg.signoff import approval
    monkeypatch.setattr(approval, "build_check_wait",
                        lambda conn, job_id: "Waiting for Tivor engineering on 1 solution (up to 21 Nov 2026 10:00 UTC).")
    v = _view(api, world.reviewer, job)
    assert v["canSignOff"] is False and "Waiting for Tivor engineering" in v["blockedReason"]
    assert v["items"] is not None                                    # the reviewer can read everything meanwhile
    r = _approve(api, world.reviewer, job, v, reviewer_login)
    assert r.status_code == 403 and r.json()["error"]["reason"] == "REFUSED_STAGE_LOCKED", r.text
    assert _approvals(job) == []


# --- S14-06 / S14-07 ---------------------------------------------------------------------------------------------

def test_a_valid_approval_is_signed_and_passes_the_step(api, world, job, reviewer_login):
    v = _view(api, world.reviewer, job)
    r = _approve(api, world.reviewer, job, v, reviewer_login)
    assert r.status_code == 200, r.text
    assert r.json()["approval"]["decision"] == "approved" and r.json()["approval"]["signed"] is True
    assert _approvals(job) == [("approved", world.reviewer.id, True, True, True, False)]
    again = _approve(api, world.reviewer, job, v, reviewer_login)
    assert again.status_code == 409                                   # one approval per sign-off
    _tick(job)
    assert _status(job)["14"][0] == "passed"
    checks = sql("""SELECT g.checks FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                    WHERE s.job_id = %s AND s.step_no = 14 AND s.file_id IS NULL ORDER BY g.decided_at DESC LIMIT 1""",
                 (job,))[0][0]
    ids = {c["check_id"] for c in checks if c["pass"]}
    assert {"efm_current", "look_list_current", "maker_checker", "step_up", "ticked", "signature",
            "reason_against_recommendation", "no_build_check_waiting"} <= ids
    assert all(c["pass"] for c in checks)


def test_approving_against_a_send_back_recommendation_needs_a_reason(api, world, job, reviewer_login):
    with connect() as conn:                   # an open blocking point from a separate check (step 4)
        task = post_task(conn, job_id=job, step_no=4, kind="scope", role_class="tester", input_slice_ids=[],
                         prompt_id="scope", prompt_version="v1", schema_id="scoping", schema_version="v1",
                         model_tier="judgment", priority=100)
        client = conn.execute("SELECT client_id FROM jobs WHERE id = %s", (job,)).fetchone()[0]
        conn.execute("""INSERT INTO findings (job_id, client_id, task_id, severity, category, locator, status)
                        VALUES (%s, %s, %s, 'blocking', 'unsupported_claim', '{"page": 1}'::jsonb, 'open')""",
                     (job, client, task))
        conn.execute("UPDATE tasks SET status = 'cancelled' WHERE id = %s", (task,))
    old = _view(api, world.reviewer, job)
    _tick(job)                                                        # the engine rebuilds and stores the list
    v = _view(api, world.reviewer, job)
    assert v["lookListSha256"] != old["lookListSha256"]
    assert v["recommendation"]["decision"] == "send_back" and v["recommendation"]["backToStep"] == "10"
    assert v["reasonRequired"] is True
    assert any(i["rec"] and i["rec"]["recommend"] == "send_back" for i in v["items"])
    assert _approve(api, world.reviewer, job, old, reviewer_login).status_code == 409    # the list changed
    r = _approve(api, world.reviewer, job, v, reviewer_login)
    assert r.status_code == 422 and "why you approve" in r.json()["error"]["message"], r.text
    r = _approve(api, world.reviewer, job, v, reviewer_login, reason="The client confirmed this by phone.")
    assert r.status_code == 200, r.text
    assert _approvals(job) == [("approved", world.reviewer.id, True, True, True, True)]
    said = sql("""SELECT reason FROM audit_events WHERE job_id = %s AND action = 'signoff.approve' AND outcome = 'ok'""",
               (job,))
    assert said == [("approved against our send-back recommendation",)]                    # U-REC-08: in the audit log
    _tick(job)
    assert _status(job)["14"][0] == "passed"


def test_the_gate_refuses_an_approval_row_for_an_old_list(world, job):
    """Server-side, not only the route: an approval row naming another list never passes the step."""
    from pg.auth import clock
    from pg.signoff import approval, looklist
    from services.orchestrator.engine import StepCtx

    with connect() as conn:
        j = engine._job(conn, job)
        approval.record(conn, job=j, reviewer_id=world.reviewer.id, efm_sha256=looklist.efm_sha256(conn, job),
                        look_list_sha256=b"	" * 32, step_up_at=clock.now(), ticked=True, reason=None)
    _tick(job)
    assert _status(job)["14"][0] == "waiting_person"
    with connect() as conn:
        step = engine._steps(conn, job)["14"]
        result = SignoffStep().gate(StepCtx(conn, engine._job(conn, job), step, [], {}))
    assert result.outcome == "waiting_person" and "look list current" in result.note
    assert sql("""SELECT count(*) FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                  WHERE s.job_id = %s AND s.step_no = 14 AND g.passed""", (job,))[0][0] == 0


# --- the chat hand-off link (03 #49; 05 §6.6; 06 S-10 f) ----------------------------------------------------------

def _link(job_id: str, user_id: str, minutes: int = 30) -> str:
    """A hand-off link as pg_signoff_start writes it (the token is never stored, only its hash)."""
    import hashlib
    import secrets

    token = secrets.token_urlsafe(24)
    sql("""INSERT INTO signoff_links (job_id, client_id, user_id, token_hash, look_list_sha256, expires_at)
           SELECT id, client_id, %s, %s, %s, now() + make_interval(mins => %s) FROM jobs WHERE id = %s""",
        (user_id, hashlib.sha256(token.encode()).digest(), b"\x00" * 32, minutes, job_id), fetch=False)
    return token


def _open(api, person, token):
    return api.as_(person).post(f"/api/signoff-links/{token}/open", {})


def _used(token: str):
    import hashlib
    return sql("SELECT used_at IS NOT NULL FROM signoff_links WHERE token_hash = %s",
               (hashlib.sha256(token.encode()).digest(),))[0][0]


def test_a_signoff_link_opened_by_another_reviewer_is_refused_and_logged(api, world, job):
    token = _link(job, world.reviewer.id)
    r = _open(api, world.reviewer2, token)
    assert r.status_code == 403 and r.json()["error"]["reason"] == "NOT_MEMBER", r.text
    assert "made for someone else" in r.json()["error"]["message"] and _used(token) is False
    rows = sql("""SELECT outcome FROM audit_events WHERE job_id = %s AND action = 'signoffLinks.open'
                    AND user_id = %s""", (job, world.reviewer2.id))
    assert rows == [("refused",)]


def test_a_signoff_link_opens_once_for_its_person_and_approves_nothing(api, world, job):
    token = _link(job, world.reviewer.id)
    r = _open(api, world.reviewer, token)
    assert r.status_code == 200 and r.json()["jobId"] == job, r.text
    assert _used(token) is True and _approvals(job) == []
    again = _open(api, world.reviewer, token)
    assert again.status_code == 403 and again.json()["error"]["reason"] == "INTENT_EXPIRED", again.text


def test_an_expired_or_unknown_signoff_link_is_refused(api, world, job):
    token = _link(job, world.reviewer.id, minutes=-1)
    r = _open(api, world.reviewer, token)
    assert r.status_code == 403 and r.json()["error"]["reason"] == "INTENT_EXPIRED", r.text
    assert _used(token) is False
    assert _open(api, world.reviewer, "not-a-link").status_code == 404


def test_a_signoff_link_for_the_job_owner_is_refused(api, world, job):
    """Even a link made for them: the owner may not sign off (maker-checker)."""
    token = _link(job, world.owner.id)
    r = _open(api, world.owner, token)
    assert r.status_code == 403 and r.json()["error"]["reason"] == "REFUSED_MAKER_CHECKER", r.text
    assert _used(token) is False


# --- S14-08 ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("back", [10, 12])
def test_send_back_reopens_the_chosen_step_and_marks_later_steps_stale(api, world, job, back):
    r = api.as_(world.owner).post(f"/api/jobs/{job}/signoff/send-back", {"back_to_step": back, "note": "Fix it."})
    assert r.status_code == 403 and r.json()["error"]["reason"] == "REFUSED_MAKER_CHECKER"
    r = api.as_(world.reviewer).post(f"/api/jobs/{job}/signoff/send-back", {"back_to_step": back, "note": ""})
    assert r.status_code == 422
    r = api.as_(world.reviewer).post(f"/api/jobs/{job}/signoff/send-back",
                                     {"back_to_step": back, "note": "The pricing finding needs the credit notes."})
    assert r.status_code == 200, r.text
    assert r.json()["approval"]["decision"] == "sent_back"
    assert sql("SELECT decision, back_to_step FROM approvals WHERE job_id = %s", (job,)) == [("sent_back", back)]
    with connect() as conn:                                          # one engine pass applies it
        engine.tick(conn, job, _defs14())
    st = _status(job)
    order = engine.ORDER
    for key in order:
        if key in ("0", "1") or order.index(key) < order.index(str(back)):
            assert st[key][0] == "passed", (key, st[key])
        else:
            assert st[key] in (("stale", "send_back"), ("locked", None)), (key, st[key])
    assert st[str(back)] == ("stale", "send_back") and st["14"] == ("stale", "send_back")
    assert sql("SELECT status::text FROM jobs WHERE id = %s", (job,))[0][0] != "in_review"
    _tick(job)                                                       # they run again in order; sign-off waits again
    st = _status(job)
    assert st["13"][0] == "passed" and st["14"][0] == "waiting_person"
    assert sql("SELECT count(*) FROM audit_events WHERE job_id = %s AND action = 'signoff.sendBack.applied'",
               (job,))[0][0] == 1


# --- S14-09 ------------------------------------------------------------------------------------------------------

def test_there_is_no_approve_tool_for_an_ai():
    actions = {a["id"]: a for a in yaml.safe_load((REPO / "registry/actions.yaml").read_text(encoding="utf-8"))}
    assert actions["signoff.approve"]["mcp"] == [] and actions["signoff.approve"]["class"] == "web_only"
    tools = set()
    for path in (REPO / "services" / "mcp").rglob("*.py"):
        tools |= set(re.findall(r"^def (pg_\w+)\(", path.read_text(encoding="utf-8"), flags=re.M))
    assert tools and not {t for t in tools if "approve" in t or "signoff_complete" in t}
    src = (REPO / "services/mcp/tools/signoff.py").read_text(encoding="utf-8")
    assert "approval.record" not in src and "INSERT INTO approvals" not in src
    assert "INSERT INTO approvals" not in "".join(p.read_text(encoding="utf-8")
                                                 for p in (REPO / "services" / "mcp").rglob("*.py"))
    assert json.dumps(actions["signoff.sendBack"]["mcp"]) == '["pg_signoff_send_back_prepare", "pg_signoff_send_back"]'
