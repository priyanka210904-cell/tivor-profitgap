"""Analysis input gate (Task 1) against a real Postgres: the evidence comes from the real tables, decisions are
recorded in gate_results and the audit chain, the locked model is never changed, and post_task refuses analysis
work that the gate did not pass. Needs DATABASE_URL (python app.py db). Synthetic data only.
"""

from __future__ import annotations

import hashlib
import threading
import uuid

import psycopg
import pytest

from pg import storage
from pg.analysis.input_gate import (CODE, GateActor, GateRequest, admit_now, read_admitted_model,
                                    require_admitted)
from pg.core.errors import TivorError
from pg.db.connect import connect
from services.orchestrator.queue import post_task
from tests.analysis import model_builder as mb
from tests.analysis.conftest import release


def _sql(statement: str, params=()):
    with connect() as conn:
        return conn.execute(statement, params).fetchall() if statement.lstrip().upper().startswith("SELECT") \
            else conn.execute(statement, params)


def _gate_rows(job_id: str) -> list[tuple]:
    return _sql("""SELECT g.attempt, g.passed, g.outcome, g.efm_version_id::text, g.gate_key, g.evidence_sha256,
                          g.code_version
                   FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                   WHERE s.job_id = %s AND s.step_no = 10 AND g.gate_key = 'G10-input' ORDER BY g.attempt""",
                (job_id,))


def _audit(job_id: str, action: str) -> list[tuple]:
    return _sql("SELECT outcome::text, reason, attempt FROM audit_events WHERE job_id = %s AND action = %s ORDER BY seq",
                (job_id, action))


def _decide(w, version: int = 1, actor=CODE):
    return admit_now(GateRequest(w.job_id, version), actor)


def _post(w, version: int | None = 1, kind: str = "analyse"):
    with connect() as conn:
        return post_task(conn, job_id=w.job_id, step_no=10, kind=kind, role_class="worker", vendor_required="claude",
                         input_slice_ids=[], prompt_id="analyse", prompt_version="v2", schema_id="analyst_tree",
                         schema_version="v2", model_tier="judgment", priority=100, efm_version=version)


def _snapshot(w) -> tuple:
    model = _sql("SELECT * FROM efm_versions WHERE id = %s", (w.model_id,))
    facts = _sql("SELECT * FROM fact_store_versions WHERE id = %s", (w.fact_store_id,))
    files = {k: hashlib.sha256(storage.get_bytes(k)).hexdigest()
             for k in [w.model_key, *mb.provenance_files(w.model_key)]}
    return model, facts, files


# --- PASS, recorded ---------------------------------------------------------------------------------------------

def test_valid_locked_released_model_passes_and_is_recorded(world):
    decision = _decide(world)
    assert decision.status == "PASS" and decision.admitted, [c for c in decision.checks if c.status != "pass"]
    assert decision.efm_version_id == world.model_id and decision.efm_sha256 == world.sha
    rows = _gate_rows(world.job_id)
    assert len(rows) == 1
    attempt, passed, outcome, model_id, gate_key, evidence_sha, code_version = rows[0]
    assert (attempt, passed, outcome, model_id, gate_key) == (1, True, "pass", world.model_id, "G10-input")
    assert bytes(evidence_sha).hex() == decision.evidence_sha256 and code_version == "analysis_input_gate@2"
    bundle = storage.get_bytes(f"gate_evidence/{decision.evidence_sha256}.json")
    assert hashlib.sha256(bundle).hexdigest() == decision.evidence_sha256
    assert _audit(world.job_id, "gate.decide") == [("ok", "G10-input pass: all passed", 1)]
    status, version = _sql("""SELECT status::text, efm_version FROM job_steps
                              WHERE job_id = %s AND step_no = 10 AND sub_step IS NULL""", (world.job_id,))[0]
    assert (status, version) == ("ready", 1)


def test_the_locked_model_is_not_changed_by_the_gate(world):
    before = _snapshot(world)
    _decide(world)
    _decide(world, version=7)                    # a FAIL too
    assert _snapshot(world) == before


def test_locked_tables_refuse_updates(world):
    _decide(world)
    for statement in ("UPDATE efm_versions SET xtests_passed = false WHERE id = %s",
                      "UPDATE fact_store_versions SET trace_sample_passed = false WHERE id = %s"):
        target = world.model_id if "efm" in statement else world.fact_store_id
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            _sql(statement, (target,))
    with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
        _sql("""UPDATE gate_results SET passed = true, outcome = 'pass' WHERE job_step_id IN
                (SELECT id FROM job_steps WHERE job_id = %s)""", (world.job_id,))


# --- not admitted -----------------------------------------------------------------------------------------------

def test_nonexistent_model_and_version(world):
    missing_version = _decide(world, version=2)
    assert missing_version.status == "FAIL" and "VERSION_NOT_FOUND" in missing_version.reason_codes
    assert _gate_rows(world.job_id)[-1][2:4] == ("fail", None)
    unknown_job = admit_now(GateRequest(str(uuid.uuid4()), 1))
    assert unknown_job.status == "FAIL" and unknown_job.reason_codes[0] == "JOB_NOT_FOUND"
    assert unknown_job.gate_result_id is None and _audit(unknown_job.job_id, "gate.decide")[0][0] == "ok"


def test_changed_model_file_fails(world):
    raw = storage.get_bytes(world.model_key)
    storage.put_bytes(world.model_key, raw.replace(b'"1000.000000"', b'"9000.000000"', 1))
    decision = _decide(world)
    assert decision.status == "FAIL" and "MODEL_CHANGED" in decision.reason_codes


def test_superseded_version_fails(world):
    _sql("""INSERT INTO efm_versions (job_id, client_id, version, fact_store_id, sha256, r2_key, engine_py_sha,
                                      engine_sql_sha, engines_equal, xtests_passed, registry_sha)
            SELECT job_id, client_id, 2, fact_store_id, sha256, r2_key, engine_py_sha, engine_sql_sha, true, true,
                   registry_sha FROM efm_versions WHERE id = %s""", (world.model_id,))
    decision = _decide(world, version=1)
    assert decision.status == "FAIL" and "VERSION_SUPERSEDED" in decision.reason_codes


def _question(w, status: str, answered: bool):
    _sql("""INSERT INTO questions (job_id, client_id, fork_key, kind, origin_step, ordinal, text_enc,
                                   conservative_option, status, answered_at)
            VALUES (%s, %s, %s, 'fork', 9, 1, %s, 'A', %s, CASE WHEN %s THEN now() END)""",
         (w.job_id, w.client_id, f"fork-{uuid.uuid4().hex[:6]}", b"synthetic question", status, answered))


def test_open_question_is_review_and_a_late_answer_is_fail(world):
    _question(world, "open", False)
    assert _decide(world).status == "REVIEW"
    _sql("DELETE FROM questions WHERE job_id = %s", (world.job_id,))
    _question(world, "answered", True)           # answered after the model was built
    decision = _decide(world)
    assert decision.status == "FAIL" and "ANSWERS_NOT_APPLIED" in decision.reason_codes


def test_open_escalation_is_review(world):
    _sql("""INSERT INTO escalations (job_id, client_id, job_step_id, reason, evidence_key, choices)
            VALUES (%s, %s, %s, 'retry_limit', 'synthetic', ARRAY['send_back'])""",
         (world.job_id, world.client_id, world.step8_id))
    assert _decide(world).status == "REVIEW"


def test_failed_compute_check_fails(world):
    _sql("""INSERT INTO gate_results (job_step_id, attempt, passed, checks, code_version)
            VALUES (%s, 2, false, '[{"check_id":"G8-engines","pass":false}]'::jsonb, 'test')""", (world.step8_id,))
    _sql("UPDATE job_steps SET attempt = 2 WHERE id = %s", (world.step8_id,))
    decision = _decide(world)
    assert decision.status == "FAIL" and "COMPUTE_GATE_FAILED" in decision.reason_codes


def test_release_rules(world):
    _sql("DELETE FROM human_decisions WHERE job_id = %s", (world.job_id,))
    assert "RELEASE_MISSING" in _decide(world).reason_codes
    with connect() as conn:
        release(conn, world.job_id, world.client_id, world.model_id, world.sha, world.owner_id)
    decision = _decide(world)
    assert decision.status == "FAIL" and "RELEASE_BY_OWNER" in decision.reason_codes
    _sql("""INSERT INTO settings (key, value) VALUES ('analysis_release_required', 'false'::jsonb)
            ON CONFLICT (key) DO UPDATE SET value = 'false'::jsonb""")
    try:
        assert _decide(world).status == "PASS"
    finally:
        _sql("DELETE FROM settings WHERE key = 'analysis_release_required'")


def test_a_person_cannot_check_another_clients_job(world):
    stranger = GateActor("person", "web", user_id=world.reviewer_id, client_ids=(str(uuid.uuid4()),))
    with pytest.raises(TivorError) as err:
        _decide(world, actor=stranger)
    assert err.value.reason == "NOT_FOUND" and _gate_rows(world.job_id) == []


def test_parallel_decisions_on_one_job_are_serialised(world):
    errors: list[BaseException] = []

    def run():
        try:
            _decide(world)
        except BaseException as exc:            # noqa: BLE001 (surface any thread failure to the test)
            errors.append(exc)

    threads = [threading.Thread(target=run) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors and [r[0] for r in _gate_rows(world.job_id)] == [1, 2, 3]


# --- the door into analysis (Task 2) -----------------------------------------------------------------------------

def test_review_and_fail_prevent_analysis_and_stay_on_record(world):
    _question(world, "open", False)
    with pytest.raises(TivorError) as err:
        _post(world)
    assert err.value.reason == "REFUSED_STAGE_LOCKED" and err.value.details["status"] == "REVIEW"
    assert _sql("SELECT count(*) FROM tasks WHERE job_id = %s", (world.job_id,))[0][0] == 0
    assert _gate_rows(world.job_id)[-1][2] == "review"                       # the decision survived the refusal
    assert _audit(world.job_id, "task.post")[-1][0] == "refused"


def test_pass_lets_analysis_start_on_the_exact_version(world):
    task_id = _post(world)
    version, kind = _sql("SELECT efm_version, kind FROM tasks WHERE id = %s", (task_id,))[0]
    assert (version, kind) == (1, "analyse")
    with connect() as conn:
        admitted = require_admitted(conn, world.job_id, 1)
    assert admitted.efm_version_id == world.model_id and admitted.efm_sha256 == world.sha
    assert read_admitted_model(admitted)["efm_version"] == 1


def test_analysis_for_an_old_version_is_refused(world):
    _sql("""INSERT INTO efm_versions (job_id, client_id, version, fact_store_id, sha256, r2_key, engine_py_sha,
                                      engine_sql_sha, engines_equal, xtests_passed, registry_sha)
            SELECT job_id, client_id, 2, fact_store_id, sha256, r2_key, engine_py_sha, engine_sql_sha, true, true,
                   registry_sha FROM efm_versions WHERE id = %s""", (world.model_id,))
    with pytest.raises(TivorError) as err:
        _post(world, version=1)
    assert err.value.reason == "REFUSED_STAGE_LOCKED"
    assert _sql("SELECT count(*) FROM tasks WHERE job_id = %s", (world.job_id,))[0][0] == 0


def test_migration_is_applied_once(database):
    from pg.db.migrate import migrate

    assert migrate() == []
    names = {r[0] for r in _sql("SELECT filename FROM schema_migrations")}
    assert "0004_analysis_input_gate.sql" in names


# --- claim time (D3/D4, PROGRESS D16): the gate runs again when an AI session claims analysis work -----------------

CLAIM_CLIENT = "gate-test-claude"


@pytest.fixture()
def claimer(world):
    """The job owner, present, with a fresh work session on an approved Claude connection."""
    from services.orchestrator.queue.claim import Claimer

    _sql("""INSERT INTO oauth_clients (client_id, display_name, vendor, registration, org_connector, redirect_uris,
                                       status)
            VALUES (%s, 'Gate test connection', 'claude', 'pre_registered', true, ARRAY[]::text[], 'approved')
            ON CONFLICT (client_id) DO NOTHING""", (CLAIM_CLIENT,))
    _sql("""INSERT INTO presence (user_id, last_human_signal_at, last_signal_kind) VALUES (%s, now(), 'checkin')""",
         (world.owner_id,))
    with connect() as conn:
        session = conn.execute("""INSERT INTO work_sessions (user_id, oauth_client_id, vendor, surface, canary,
                                                             expires_at)
                                  VALUES (%s, %s, 'claude', 'claude_code', 'gate-test-canary',
                                          now() + interval '2 hours') RETURNING id""",
                               (world.owner_id, CLAIM_CLIENT)).fetchone()[0]
    who = Claimer(user_id=world.owner_id, roles=("analyst",), vendor="claude", oauth_client_id=CLAIM_CLIENT,
                  plan_tag="business_verified", client_ids=(world.client_id,))
    yield who, session
    _sql("DELETE FROM leases WHERE task_id IN (SELECT id FROM tasks WHERE job_id = %s)", (world.job_id,))
    _sql("DELETE FROM work_sessions WHERE user_id = %s", (world.owner_id,))
    _sql("DELETE FROM presence WHERE user_id = %s", (world.owner_id,))


def _claim(who, session, task_id=None):
    from services.orchestrator.queue.claim import claim

    with connect() as conn:
        return claim(conn, who, session, task_id=task_id)


def _task_state(task_id: str) -> tuple:
    return _sql("""SELECT t.status::text, count(l.id) FROM tasks t LEFT JOIN leases l ON l.task_id = t.id
                   WHERE t.id = %s GROUP BY t.status""", (task_id,))[0]


def test_claim_rechecks_the_gate_and_hands_out_a_passing_task(world, claimer):
    who, session = claimer
    task_id = _post(world)
    claimed = _claim(who, session, task_id)
    assert claimed["task_id"] == task_id and _task_state(task_id) == ("claimed", 1)
    assert [r[2] for r in _gate_rows(world.job_id)] == ["pass", "pass"]        # one at posting, one at claiming
    assert _audit(world.job_id, "task.claim") == []                            # nothing refused


def test_a_question_opened_after_posting_stops_the_claim(world, claimer):
    who, session = claimer
    task_id = _post(world)
    _question(world, "open", False)                                            # the model is no longer settled
    with pytest.raises(TivorError) as err:
        _claim(who, session, task_id)
    assert err.value.reason == "REFUSED_STAGE_LOCKED" and err.value.details["status"] == "REVIEW"
    assert _task_state(task_id) == ("queued", 0)                               # not handed out
    assert _gate_rows(world.job_id)[-1][2] == "review"                         # the decision survived the refusal
    outcome, _, _ = _audit(world.job_id, "task.claim")[-1]
    assert outcome == "refused"
    by = _sql("""SELECT actor_kind::text, channel::text, user_id::text FROM audit_events
                 WHERE job_id = %s AND action = 'task.claim' ORDER BY seq DESC LIMIT 1""", (world.job_id,))[0]
    assert by == ("person", "mcp", world.owner_id)


def test_a_new_model_version_after_posting_stops_the_claim(world, claimer):
    who, session = claimer
    task_id = _post(world, version=1)
    _sql("""INSERT INTO efm_versions (job_id, client_id, version, fact_store_id, sha256, r2_key, engine_py_sha,
                                      engine_sql_sha, engines_equal, xtests_passed, registry_sha)
            SELECT job_id, client_id, 2, fact_store_id, sha256, r2_key, engine_py_sha, engine_sql_sha, true, true,
                   registry_sha FROM efm_versions WHERE id = %s""", (world.model_id,))
    with pytest.raises(TivorError) as err:
        _claim(who, session)                                                   # automatic pick
    assert err.value.reason == "QUEUE_EMPTY"                                   # the only task was skipped
    assert _task_state(task_id) == ("queued", 0)
    assert _gate_rows(world.job_id)[-1][2] == "fail"
