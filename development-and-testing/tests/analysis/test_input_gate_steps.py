"""Analysis input gate in the step runner (Task 1, D3): step 10 (Analyse) asks the gate, so the mock job loop
(`python app.py steps`, `POST /api/jobs/{id}/run`) can no longer walk past analysis without a pass. No database:
the gate's decision is replaced by a recorder.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from pg.core.errors import TivorError
from services.orchestrator import steps as steps_mod
from services.orchestrator.main import run_job

JOB_ID = "00000000-0000-4000-8000-00000000a101"


@pytest.fixture(autouse=True)
def only_step10_is_real(monkeypatch):
    """Steps 6-8 run for real on files (2bca874); here every step but 10 is a placeholder, so only the gate decides."""
    from dataclasses import replace

    from services.orchestrator import main

    monkeypatch.setattr(main, "STEPS", [s if s.no == 10 else replace(s, runner=None) for s in steps_mod.STEPS])


@pytest.fixture()
def gate_says(monkeypatch):
    calls = []

    def set_status(status: str):
        def fake_admit_now(request, actor=None, *, refusal_action=None):
            calls.append((request.job_id, request.efm_version, refusal_action))
            if isinstance(status, Exception):
                raise status
            return SimpleNamespace(status=status, admitted=status == "PASS")
        monkeypatch.setattr(steps_mod, "admit_now", fake_admit_now)
        return calls
    return set_status


def _by_step(results: list[dict]) -> dict[int, str]:
    return {r["step"]: r["status"] for r in results}


def test_a_job_with_no_locked_model_stops_at_analysis(gate_says):
    calls = gate_says("PASS")
    results = _by_step(run_job({"id": "demo", "code": "J-DEMO-0001"}))
    assert results[9] == "skipped" and results[10] == "locked"     # a placeholder is skipped, never passed
    assert max(results) == 10                                 # steps 11-15 never run
    assert calls == []                                        # no version, nothing to ask the gate


def test_pass_lets_the_job_run_on(gate_says):
    calls = gate_says("PASS")
    results = _by_step(run_job({"id": JOB_ID, "code": "J-1", "efm_version": 2}))
    assert results[10] == "passed" and max(results) == 15
    assert calls == [(JOB_ID, 2, "steps.run")]


@pytest.mark.parametrize("status, step_status", [("REVIEW", "waiting_person"), ("FAIL", "locked")])
def test_review_and_fail_stop_the_job_at_analysis(gate_says, status, step_status):
    gate_says(status)
    results = _by_step(run_job({"id": JOB_ID, "code": "J-1", "efm_version": 1}))
    assert results[10] == step_status and max(results) == 10


def test_the_gate_runs_on_every_run(gate_says):
    calls = gate_says("PASS")
    job = {"id": JOB_ID, "code": "J-1", "efm_version": 1}
    run_job(job)
    run_job(job)
    assert len(calls) == 2


def test_a_gate_that_cannot_decide_never_passes_the_step(gate_says):
    gate_says(TivorError("server", "INTERNAL", "The checks before analysis could not run.", "Try again."))
    with pytest.raises(TivorError) as err:
        run_job({"id": JOB_ID, "code": "J-1", "efm_version": 1})
    assert err.value.reason == "INTERNAL"


def test_the_mock_api_run_no_longer_reports_a_delivered_job(gate_says):
    from services.api import mock
    from services.api.routes.jobs import run_all_steps_mock

    gate_says("PASS")
    job_id = next(iter(mock.JOBS))
    saved = {**mock.JOBS[job_id], "steps": dict(mock.JOBS[job_id]["steps"])}
    try:
        view = run_all_steps_mock(job_id)
        assert mock.JOBS[job_id]["steps"][10] == "locked"
        assert mock.JOBS[job_id]["status"] != "delivered" and view["status"] != "delivered"
    finally:
        mock.JOBS[job_id] = saved
