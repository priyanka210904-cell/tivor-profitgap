"""Analysis input gate at claim time (Task 1, D3/D4; PROGRESS D16): when an AI session claims analysis work, the
gate runs again for the task's exact model version before the task is handed out. No database: the queue's other
rules and the gate are replaced by recorders, so only the claim-time wiring is under test.
"""

from __future__ import annotations

import datetime as dt

import pytest

from pg.core.errors import TivorError
from services.orchestrator.queue import claim as claim_mod
from services.orchestrator.queue import is_analysis_work
from services.orchestrator.queue.claim import Claimer

WHO = Claimer(user_id="u-1", roles=("analyst",), vendor="claude", oauth_client_id="dev", plan_tag="business_verified",
              client_ids=("c-1",))
SESSION = "ws-uuid"


class FakeConn:
    """Records every statement; answers the lease INSERT with an expiry time."""

    def __init__(self) -> None:
        self.statements: list[str] = []

    def execute(self, sql: str, params=()):
        self.statements.append(" ".join(sql.split()))
        return self

    def fetchone(self):
        return (dt.datetime(2026, 10, 21, 12, 15, tzinfo=dt.timezone.utc),)

    @property
    def leases(self) -> list[str]:
        return [s for s in self.statements if s.startswith("INSERT INTO leases")]


def _task(task_id: str, *, step_no: int = 10, kind: str = "analyse", efm_version: int | None = 1,
          sub_step: str | None = None) -> dict:
    return {"id": task_id, "job_id": "j-1", "client_id": "c-1", "step_no": step_no, "kind": kind, "role_class": "worker",
            "vendor_required": "claude", "chain_owner": None, "differ_session_from": [], "prefer_other_person_from": [],
            "window_minutes_left": None, "route_required": [], "route_forbidden": [], "prompt_id": "analyse",
            "prompt_version": "v2", "schema_id": "analyst_tree", "schema_version": "v2", "model_tier": "judgment",
            "input_count": 0, "attempt": 1, "reviewer_id": None, "is_synthetic": True, "efm_version": efm_version,
            "sub_step": sub_step}


def _refusal(reason: str = "REFUSED_STAGE_LOCKED", code: str = "refused") -> TivorError:
    return TivorError(code, reason, "Analysis cannot start yet.", "Do what the gate says.")


@pytest.fixture()
def queue(monkeypatch):
    """Queue with the person and task rules passing; `gate` decides per task id."""
    state = {"candidates": [], "gate": {}, "calls": []}

    monkeypatch.setattr(claim_mod, "check_rate_limit", lambda conn, who: None)
    monkeypatch.setattr(claim_mod, "check_person", lambda conn, who: None)
    monkeypatch.setattr(claim_mod, "check_task", lambda conn, who, task, session: False)
    monkeypatch.setattr(claim_mod, "_candidates",
                        lambda conn, task_id, kind, lock=True: [t for t in state["candidates"]
                                                                if task_id is None or t["id"] == task_id])

    def fake_require(conn, job_id, efm_version, *, actor, purpose):
        state["calls"].append({"job_id": job_id, "efm_version": efm_version, "actor": actor, "purpose": purpose})
        outcome = state["gate"].get(job_id + f"@{efm_version}", "pass")
        if outcome != "pass":
            raise outcome
        return object()

    monkeypatch.setattr(claim_mod, "require_admitted", fake_require)
    return state


# --- which work is analysis work ----------------------------------------------------------------------------------

@pytest.mark.parametrize("step_no, kind, sub_step, expected", [
    (10, "analyse", None, True), (10, "analyse_blind", None, True), (10, "attack_claims", None, True),
    (10, "design_solution", "a", False), (10, "analyse", "a", True), (4, "read_b", None, False),
    (11, "attack_story", None, False),
])
def test_analysis_work_is_the_same_rule_for_posting_and_claiming(step_no, kind, sub_step, expected):
    assert is_analysis_work(step_no, kind, sub_step) is expected


# --- claim-time re-check ------------------------------------------------------------------------------------------

def test_pass_hands_out_the_task_after_checking_its_exact_version(queue):
    queue["candidates"] = [_task("t-1", efm_version=3)]
    conn = FakeConn()
    claimed = claim_mod.claim(conn, WHO, SESSION, task_id="t-1")
    assert claimed["task_id"] == "t-1" and len(conn.leases) == 1
    [call] = queue["calls"]
    assert (call["job_id"], call["efm_version"], call["purpose"]) == ("j-1", 3, "task.claim")
    assert (call["actor"].kind, call["actor"].channel, call["actor"].user_id) == ("person", "mcp", "u-1")
    assert call["actor"].client_ids == ("c-1",)


@pytest.mark.parametrize("reason, code", [("REFUSED_STAGE_LOCKED", "refused"), ("VERSION_MOVED", "changed")])
def test_a_named_task_the_gate_does_not_pass_is_refused_and_not_handed_out(queue, reason, code):
    queue["candidates"] = [_task("t-1")]
    queue["gate"]["j-1@1"] = _refusal(reason, code)
    conn = FakeConn()
    with pytest.raises(TivorError) as err:
        claim_mod.claim(conn, WHO, SESSION, task_id="t-1")
    assert err.value.reason == reason
    assert conn.leases == [] and not any(s.startswith("UPDATE tasks") for s in conn.statements)


def test_an_automatic_pick_skips_analysis_the_gate_does_not_pass(queue):
    queue["candidates"] = [_task("t-1"), _task("t-2", step_no=4, kind="read_b")]
    queue["gate"]["j-1@1"] = _refusal()
    conn = FakeConn()
    assert claim_mod.claim(conn, WHO, SESSION)["task_id"] == "t-2"
    assert len(conn.leases) == 1 and len(queue["calls"]) == 1


def test_when_only_blocked_analysis_is_queued_there_is_nothing_to_do(queue):
    queue["candidates"] = [_task("t-1")]
    queue["gate"]["j-1@1"] = _refusal()
    with pytest.raises(TivorError) as err:
        claim_mod.claim(FakeConn(), WHO, SESSION)
    assert err.value.reason == "QUEUE_EMPTY"


@pytest.mark.parametrize("reason, code", [("INTERNAL", "server"), ("TRANSACTION_ORDER", "invalid")])
def test_a_gate_that_cannot_decide_stops_the_claim_even_on_an_automatic_pick(queue, reason, code):
    queue["candidates"] = [_task("t-1"), _task("t-2", step_no=4, kind="read_b")]
    queue["gate"]["j-1@1"] = _refusal(reason, code)
    conn = FakeConn()
    with pytest.raises(TivorError) as err:
        claim_mod.claim(conn, WHO, SESSION)
    assert err.value.reason == reason and conn.leases == []


def test_analysis_without_a_version_is_refused_without_asking_the_gate(queue):
    queue["candidates"] = [_task("t-1", efm_version=None)]
    with pytest.raises(TivorError) as err:
        claim_mod.claim(FakeConn(), WHO, SESSION, task_id="t-1")
    assert err.value.reason == "REFUSED_STAGE_LOCKED" and queue["calls"] == []


def test_other_work_never_touches_the_gate(queue):
    queue["candidates"] = [_task("t-1", step_no=4, kind="read_b"), _task("t-2", kind="design_solution", sub_step="a")]
    claim_mod.claim(FakeConn(), WHO, SESSION, task_id="t-1")
    claim_mod.claim(FakeConn(), WHO, SESSION, task_id="t-2")
    assert queue["calls"] == []


def test_the_gate_runs_again_on_every_claim(queue):
    queue["candidates"] = [_task("t-1")]
    claim_mod.claim(FakeConn(), WHO, SESSION, task_id="t-1")
    claim_mod.claim(FakeConn(), WHO, SESSION, task_id="t-1")
    assert len(queue["calls"]) == 2


def test_a_task_the_person_may_not_take_is_refused_before_the_gate_runs(queue, monkeypatch):
    def wrong_ai(conn, who, task, session):
        raise _refusal("REFUSED_WRONG_AI")

    monkeypatch.setattr(claim_mod, "check_task", wrong_ai)
    queue["candidates"] = [_task("t-1")]
    with pytest.raises(TivorError) as err:
        claim_mod.claim(FakeConn(), WHO, SESSION, task_id="t-1")
    assert err.value.reason == "REFUSED_WRONG_AI" and queue["calls"] == []
