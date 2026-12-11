"""Analysis input gate (Task 1): the door into analysis, without a database.

`post_task` is the only code that creates AI tasks, so it is where analysis work (Task 2) enters. These tests
use a recording fake connection and a stubbed gate decision to prove: REVIEW and FAIL queue nothing; PASS
queues the work bound to the exact version; database trouble never admits. The real database path is in
test_input_gate_db.py.
"""

from __future__ import annotations

from dataclasses import replace

import psycopg
import pytest

import pg.analysis.input_gate as gate
from pg.analysis.input_gate.checks import evaluate
from pg.core.errors import TivorError
from services.orchestrator import queue
from tests.analysis.model_builder import JOB_ID, MODEL_KEY, good_evidence


class FakeConn:
    """Records every statement; answers the three post_task statements and the time-of-use re-check."""

    def __init__(self, still_current: bool = True, holds_audit_lock: bool = False) -> None:
        self.sql: list[tuple[str, tuple]] = []
        self.still_current = still_current
        self.holds_audit_lock = holds_audit_lock

    def execute(self, sql: str, params=()):
        self.sql.append((" ".join(sql.split()), tuple(params)))
        return self

    def fetchone(self):
        last = self.sql[-1][0]
        if last.startswith("SELECT client_id, ai_vendor::text, settings_snapshot FROM jobs"):    # 7671fde: + snapshot
            return ("00000000-0000-4000-8000-00000000c101", "claude", {})
        if last.startswith("SELECT id FROM job_steps"):
            return ("step-10-row",)
        if last.startswith("INSERT INTO tasks"):
            return ("task-1",)
        if last.startswith("SELECT EXISTS (SELECT 1 FROM pg_locks"):
            return (self.holds_audit_lock,)
        raise AssertionError(f"unexpected statement: {last}")

    def inserts(self) -> list[str]:
        return [s for s, _ in self.sql if s.startswith("INSERT")]


def _decision(status: str):
    ev = good_evidence()
    if status == "REVIEW":
        ev = replace(ev, open_questions=1)
    elif status == "FAIL":
        ev = replace(ev, models=(replace(ev.models[0], engines_equal=False),))
    d = evaluate(ev)
    assert d.status == status
    return replace(d, gate_result_id="00000000-0000-4000-8000-0000000097a1", attempt=1, audit_seq=10)


def _post(conn, **overrides):
    args = dict(job_id=JOB_ID, step_no=10, kind="analyse", role_class="worker", vendor_required="claude",
                input_slice_ids=[], prompt_id="analyse", prompt_version="v2", schema_id="analyst_tree",
                schema_version="v2", model_tier="judgment", priority=100, efm_version=1)
    args.update(overrides)
    return queue.post_task(conn, **args)


@pytest.fixture()
def gate_says(monkeypatch):
    """Stub the committed decision (admit_now) and the time-of-use re-check query."""
    calls = {"admit": 0}

    def set_status(status: str, still_current: bool = True):
        decision = _decision(status)

        def fake_admit_now(request, actor=gate.CODE, *, refusal_action=None):
            calls["admit"] += 1
            calls["request"], calls["refusal_action"] = request, refusal_action
            return decision

        def fake_current(conn, job_id, efm_version_id, gate_result_id, gate_key):
            if not still_current:
                return None
            return {"version": decision.efm_version, "sha256": bytes.fromhex(decision.efm_sha256), "r2_key": MODEL_KEY}

        monkeypatch.setattr(gate, "admit_now", fake_admit_now)
        monkeypatch.setattr(gate.q, "admission_still_current", fake_current)
        return decision

    set_status.calls = calls
    return set_status


@pytest.mark.parametrize("status", ["REVIEW", "FAIL"])
def test_review_and_fail_stop_analysis_before_anything_is_queued(gate_says, status):
    gate_says(status)
    conn = FakeConn()
    with pytest.raises(TivorError) as err:
        _post(conn)
    assert (err.value.code, err.value.reason) == ("refused", "REFUSED_STAGE_LOCKED")
    assert err.value.details["status"] == status and err.value.details["reason_codes"]
    assert err.value.fix                                     # the next step, in plain words
    assert conn.inserts() == []                              # no task, no step row: Task 2 never starts
    assert gate_says.calls["refusal_action"] == "task.post"  # the refusal is audited with the decision


@pytest.mark.parametrize("kind", ["analyse", "analyse_blind"])
def test_pass_queues_the_work_bound_to_the_exact_version(gate_says, kind):
    decision = gate_says("PASS")
    conn = FakeConn()
    assert _post(conn, kind=kind) == "task-1"
    insert_sql, params = next((s, p) for s, p in conn.sql if s.startswith("INSERT INTO tasks"))
    assert params[21] == decision.efm_version == 1          # tasks.efm_version
    request = gate_says.calls["request"]
    assert (request.job_id, request.efm_version) == (JOB_ID, 1)


def test_the_gate_runs_again_for_every_post(gate_says):
    gate_says("PASS")
    _post(FakeConn())
    _post(FakeConn(), kind="analyse_blind")
    assert gate_says.calls["admit"] == 2                     # never reuses an older pass


def test_version_moved_between_check_and_use_is_refused(gate_says):
    gate_says("PASS", still_current=False)
    conn = FakeConn()
    with pytest.raises(TivorError) as err:
        _post(conn)
    assert err.value.reason == "VERSION_MOVED" and conn.inserts() == []


def test_analysis_work_needs_the_exact_version(gate_says):
    gate_says("PASS")
    with pytest.raises(TivorError) as err:
        _post(FakeConn(), efm_version=None)
    assert err.value.reason == "SCHEMA" and gate_says.calls["admit"] == 0


@pytest.mark.parametrize("overrides", [{"step_no": 9}, {"step_no": 11, "kind": "analyse_blind"}])
def test_analysis_kinds_cannot_enter_through_another_step(gate_says, overrides):
    gate_says("PASS")
    with pytest.raises(TivorError) as err:
        _post(FakeConn(), **overrides)
    assert err.value.reason == "SCHEMA"


def test_any_job_level_step10_work_is_gated(gate_says):
    gate_says("FAIL")
    with pytest.raises(TivorError) as err:
        _post(FakeConn(), kind="attack_claims")              # not an analyse kind, but step 10 job-level work
    assert err.value.reason == "REFUSED_STAGE_LOCKED"


def test_other_steps_do_not_touch_the_gate(gate_says):
    gate_says("FAIL")
    conn = FakeConn()
    assert _post(conn, step_no=4, kind="read_b", efm_version=None) == "task-1"
    assert gate_says.calls["admit"] == 0


def test_database_error_never_admits(monkeypatch):
    def down(*a, **k):
        raise psycopg.OperationalError("connection refused")

    audited = []
    monkeypatch.setattr(gate, "connect", down)
    monkeypatch.setattr(gate, "append_now", lambda **k: audited.append(k) or 1)
    with pytest.raises(TivorError) as err:
        gate.require_admitted(FakeConn(), JOB_ID, 1)
    assert (err.value.code, err.value.reason, err.value.retryable) == ("server", "INTERNAL", True)
    assert audited and audited[0]["outcome"] == "error" and audited[0]["action"] == "gate.decide"
    assert audited[0]["lock_timeout"] == gate.LOCK_TIMEOUT            # the error record never waits forever


def test_a_transaction_that_already_wrote_the_audit_log_decides_in_that_transaction(gate_says, monkeypatch):
    """A second connection could never get the audit lock this transaction holds (the Task 2 two-calls hang), so
    post_task never waits for one: the job engine's tick decides inside its own transaction, with the post."""
    decision = gate_says("PASS")
    seen = []

    def in_this_transaction(conn, request, actor=gate.CODE, *, refusal_action=None):
        seen.append((conn, request.efm_version, refusal_action))
        return decision

    monkeypatch.setattr(gate, "admit", in_this_transaction)
    conn = FakeConn(holds_audit_lock=True)
    assert _post(conn) == "task-1"
    assert seen == [(conn, 1, "task.post")] and gate_says.calls["admit"] == 0     # never on a second connection


def test_in_that_transaction_a_review_still_queues_nothing(gate_says, monkeypatch):
    decision = gate_says("REVIEW")
    monkeypatch.setattr(gate, "admit", lambda conn, request, actor=gate.CODE, *, refusal_action=None: decision)
    conn = FakeConn(holds_audit_lock=True)
    with pytest.raises(TivorError) as err:
        _post(conn)
    assert err.value.reason == "REFUSED_STAGE_LOCKED" and conn.inserts() == []


def test_storage_error_never_admits(monkeypatch):
    class Conn:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, *a, **k):
            return self

    def broken_admit(conn, request, actor, *, refusal_action=None):
        raise PermissionError("storage refused")

    monkeypatch.setattr(gate, "connect", lambda: Conn())
    monkeypatch.setattr(gate, "admit", broken_admit)
    monkeypatch.setattr(gate, "append_now", lambda **k: 1)
    with pytest.raises(TivorError) as err:
        gate.require_admitted(FakeConn(), JOB_ID, 1)
    assert err.value.reason == "INTERNAL"


def test_a_bug_in_the_gate_is_not_turned_into_a_decision(monkeypatch):
    class Conn:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, *a, **k):
            return self

    monkeypatch.setattr(gate, "connect", lambda: Conn())
    monkeypatch.setattr(gate, "admit", lambda *a, **k: (_ for _ in ()).throw(KeyError("bug")))
    with pytest.raises(KeyError):
        gate.require_admitted(FakeConn(), JOB_ID, 1)


def test_task2_reads_only_the_exact_bytes_that_were_checked(monkeypatch):
    ev = good_evidence()
    admitted = gate.AdmittedModel(job_id=JOB_ID, efm_version_id=ev.models[0].id, efm_version=1,
                                  efm_sha256=bytes(ev.models[0].sha256).hex(), r2_key=MODEL_KEY,
                                  gate_result_id="g")
    from pg.analysis.input_gate import evidence

    class Conn:                     # the model is stored encrypted with the client's key: the read asks for the client
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, *a, **k):
            return self

        def fetchone(self):
            return ("00000000-0000-4000-8000-00000000c101",)

    stored = {"raw": ev.model_raw}
    monkeypatch.setattr(gate, "connect", lambda: Conn())
    monkeypatch.setattr(evidence, "_read", lambda key, conn, client_id: (stored["raw"], None))
    doc = gate.read_admitted_model(admitted)
    assert doc["efm_version"] == 1
    stored["raw"] = ev.model_raw.replace(b'"1000.000000"', b'"9000.000000"', 1)
    with pytest.raises(TivorError) as err:
        gate.read_admitted_model(admitted)
    assert err.value.reason == "VERSION_MOVED"
