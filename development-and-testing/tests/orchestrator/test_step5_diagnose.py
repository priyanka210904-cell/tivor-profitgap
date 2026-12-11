"""Step 5 "Diagnosis on failure" (04 §3 step 5, §4.8; services/orchestrator/diagnose_step.py, pg.checks.diagnosis).

When step 5's code layers fail, a fresh AI session proposes a RULE change to a reading plan; code applies it, re-reads
the whole file with both engines and keeps it only if every code check passes and none that passed before breaks.
A changed reader-A plan waits for the job owner's confirmation; a changed reader-B plan does not.

Found on J-2026-A7D807 (2026-11-18): two export registers whose readings agreed on every amount and date failed
layer (b) only because reader A's plan skipped the description column, and "Try once more" re-read with the same
plans, so nothing could change. Negative: a change that does not fix the failure is not kept and the try fails; a
change outside the plan's rule parts, or holding a number, is refused at submit; the evidence shows no amounts.
"""

from __future__ import annotations

import copy
import json
import uuid

import pytest

from pg.checks import diagnosis
from pg.db.connect import connect
from services.api import mock
from services.orchestrator.reading import load, plans
from services.orchestrator.rerun import mark_stale
from tests.mcp.test_queue import _call, _new_analyst, _session
from tests.orchestrator.test_engine import _steps
from tests.orchestrator.test_read_gate import (COMMON, CSV, OK, RECIPE, _cleanup, _confirm_recipe, _do,  # noqa: F401
                                                _job, _open, _recipe_b, _tick, _verifications, people)
from tests.orchestrator.test_scope import _user_id, _web, _web_cleanup  # noqa: F401

OWNER = "analyst@tivor.local"
DIAG = {"explanation": "The column rule was wrong; the change maps each column to what it holds.",
        "basis": "The failing checks and both plans.", "model_self_report": "scripted (no AI)", "canaries_seen": []}


def _to_step_5(url, people, recipe_a: dict, recipe_b: dict, ext_a: dict | None = None) -> tuple[str, str]:
    """A job whose step 3 confirmed `recipe_a` (+ `ext_a` as recipe_extensions) and whose reader B wrote
    `recipe_b`; returns (job, file)."""
    a, b, c, _ = people
    job, (f,) = _job(CSV)
    _tick(job)
    _do(url, a, _open(job, "recipe")[0], "pg_submit_recipe",
        {"recipe": recipe_a, **({"recipe_extensions": ext_a} if ext_a else {}), **COMMON})
    _tick(job)
    _do(url, b, _open(job, "recipe_test")[0], "pg_submit_test_findings",
        {"checklist": OK, "findings": [], "verifications": [], "verdict": "pass", **COMMON})
    _tick(job)
    _confirm_recipe(url, job)
    _tick(job)
    assert _steps(job)["3"][0] == "passed"
    _do(url, c, _open(job, "read_b")[0], "pg_submit_recipe", {"recipe": recipe_b, **COMMON})
    _tick(job)
    assert _steps(job)["4"][0] == "passed"
    return job, f


def _s5(job: str, f: str) -> str:
    """The file's own step-5 row (the job row stays "working" while a file waits)."""
    with connect() as conn:
        return conn.execute("SELECT status::text FROM job_steps WHERE job_id = %s AND step_no = 5 AND file_id = %s",
                            (job, f)).fetchone()[0]


def _colleague() -> str:
    with connect() as conn:                     # did none of the file's earlier work (W3)
        return _new_analyst(conn)


def _swapped_b() -> dict:
    b = _recipe_b()
    b["columns"]["amount_out"], b["columns"]["amount_in"] = {"col": 5}, {"col": 4}
    return b


SWAP_BACK = [{"op": "replace", "path": "/columns/amount_out", "value": {"col": 4}},
             {"op": "replace", "path": "/columns/amount_in", "value": {"col": 5}}]


def test_a_rule_fix_to_reader_b_is_re_proved_by_code_and_the_tester_follows(mcp_url: str, people) -> None:
    job, f = _to_step_5(mcp_url, people, RECIPE, _swapped_b())
    diag = _open(job, "diagnose")
    assert len(diag) == 1 and not _open(job, "extraction_test")
    seen = _do(mcp_url, _colleague(), diag[0], "pg_submit_diagnosis",
               {"delta_signature_seen": "column_swap", "patch": [], "patch_b": SWAP_BACK, **DIAG})
    evidence = next(v for k, v in seen.items() if k.startswith("gate_evidence"))
    assert "b:readers_agree" in evidence and "‹amount›" in evidence and '"amount_out"' in evidence
    assert "500.00" not in evidence                           # amounts are masked (04 §4.8)
    _tick(job)
    assert _s5(job, f) == "waiting_ai"                # code kept the change: the page tester is asked for
    outcome = load(job, f, "diagnosis_run0_try1")
    assert outcome["accepted"] is True and "recipe_a_id" not in outcome        # reader A unchanged: no confirmation
    assert load(job, f, "recipe_b")["columns"]["amount_out"] == {"col": 4}
    assert load(job, f, "extraction_b_before_diagnosis_run0_try1") is not None      # the old reading is kept
    testers = _open(job, "extraction_test")
    assert len(testers) == 1
    _do(mcp_url, _colleague(), testers[0], "pg_submit_test_findings", _verifications(job, f))
    _tick(job)
    assert _s5(job, f) == "passed"


def test_a_change_that_does_not_fix_the_failure_is_not_kept_and_the_try_fails(mcp_url: str, people) -> None:
    job, f = _to_step_5(mcp_url, people, RECIPE, _swapped_b())
    useless = [{"op": "replace", "path": "/scale", "value": {"default": "units"}}]      # changes nothing that matters
    _do(mcp_url, _colleague(), _open(job, "diagnose")[0], "pg_submit_diagnosis",
        {"delta_signature_seen": "unexplained", "patch": [], "patch_b": useless, **DIAG})
    _tick(job)
    outcome = load(job, f, "diagnosis_run0_try1")
    assert outcome["accepted"] is False and "still failing" in outcome["reason"]
    with connect() as conn:
        checks = conn.execute("""SELECT g.checks FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                                 WHERE s.file_id = %s AND s.step_no = 5 AND g.attempt = 1""", (f,)).fetchone()[0]
    ids = {c["check_id"] for c in checks if not c["pass"]}
    assert {"b:readers_agree", "diagnosis"} <= ids
    assert load(job, f, "recipe_b")["columns"]["amount_out"] == {"col": 5}      # nothing was changed
    _tick(job)
    assert len(_open(job, "diagnose")) == 1                   # the next try asks for a new diagnosis


def test_a_rerun_does_not_reuse_the_first_runs_diagnosis(mcp_url: str, people) -> None:
    """A re-run counts its tries from 1 again: run 1 try 1 must apply its own diagnosis, not answer with run 0 try 1's."""
    job, f = _to_step_5(mcp_url, people, RECIPE, _swapped_b())
    _do(mcp_url, _colleague(), _open(job, "diagnose")[0], "pg_submit_diagnosis",
        {"delta_signature_seen": "unexplained", "patch": [], **DIAG})
    _tick(job)
    assert load(job, f, "diagnosis_run0_try1")["accepted"] is False
    with connect() as conn:                                  # the engine's own re-run: cancels the open try
        mark_stale(conn, job, from_step="5", through_step="5", file_id=f, reason="send_back")
    _tick(job)
    _do(mcp_url, _colleague(), _open(job, "diagnose")[0], "pg_submit_diagnosis",
        {"delta_signature_seen": "column_swap", "patch": [], "patch_b": SWAP_BACK, **DIAG})
    _tick(job)
    again = load(job, f, "diagnosis_run1_try1")
    assert again is not None and again["accepted"] is True
    assert load(job, f, "diagnosis_run0_try1")["accepted"] is False          # the first run's result is kept
    assert load(job, f, "recipe_b")["columns"]["amount_out"] == {"col": 4}


def test_an_empty_diagnosis_fails_the_try_and_changes_nothing(mcp_url: str, people) -> None:
    job, f = _to_step_5(mcp_url, people, RECIPE, _swapped_b())
    _do(mcp_url, _colleague(), _open(job, "diagnose")[0], "pg_submit_diagnosis",
        {"delta_signature_seen": "unexplained", "patch": [], **DIAG})
    _tick(job)
    assert load(job, f, "diagnosis_run0_try1")["accepted"] is False
    assert not _open(job, "extraction_test")


def test_a_change_to_reader_a_waits_for_the_owner_then_is_the_plan_used(mcp_url: str, people,
                                                                        _web_cleanup) -> None:
    """Reader A's confirmed plan skips a column reader B keeps (the A7D807 case): the readings differ on that field.
    The fix changes reader A's plan, so step 5 waits for the owner to confirm the corrected plan on the web."""
    job, f = _to_step_5(mcp_url, people, RECIPE, _recipe_b(), ext_a={"column_output": {"check_number": False}})
    _do(mcp_url, _colleague(), _open(job, "diagnose")[0], "pg_submit_diagnosis",
        {"delta_signature_seen": "field_not_read", "patch": [{"op": "remove", "path": "/columns/check_number/output"}],
         **DIAG})
    _tick(job)
    assert _s5(job, f) == "waiting_ai"                # the tester runs while the owner looks
    outcome = load(job, f, "diagnosis_run0_try1")
    assert outcome["accepted"] is True and outcome["recipe_a_id"]
    _do(mcp_url, _colleague(), _open(job, "extraction_test")[0], "pg_submit_test_findings", _verifications(job, f))
    _tick(job)
    assert _s5(job, f) == "waiting_person"            # never passes on a plan nobody confirmed
    with connect() as conn:
        assert plans(conn, job, f)["recipe_a"]["columns"]["check_number"] == {"col": 3, "output": False}

    other = _web(_user_id(people[0]), people[0])
    assert other.get(f"/api/files/{f}/recipe").json()["canConfirm"] is False       # only the job owner
    owner = _web(mock.ANALYST_ID, OWNER)
    needs = owner.get(f"/api/jobs/{job}").json()["needs"]                       # the job page points to the card
    assert any(n["href"] == f"/jobs/{job}/questions" and "corrected" in n["text"] for n in needs), needs
    view = owner.get(f"/api/files/{f}/recipe").json()
    assert view["canConfirm"] is True and view["readingPlanId"] == outcome["recipe_a_id"]
    assert view["message"].startswith("We corrected how we read this file")
    r = owner.post(f"/api/recipes/{view['readingPlanId']}/confirm", json={},
                   headers={"Idempotency-Key": uuid.uuid4().hex})
    assert r.status_code == 200, r.text
    _tick(job)
    assert _s5(job, f) == "passed"
    with connect() as conn:
        p = plans(conn, job, f)
    assert p["recipe_a_id"] == outcome["recipe_a_id"] and "output" not in p["recipe_a"]["columns"]["check_number"]


def test_a_change_outside_the_rule_parts_is_refused_at_submit(mcp_url: str, people) -> None:
    job, f = _to_step_5(mcp_url, people, RECIPE, _swapped_b())
    task = _open(job, "diagnose")[0]
    who = _colleague()
    ws = _session(mcp_url, who)
    assert not _call(mcp_url, who, "pg_task_claim", {"session_id": ws, "task_id": task}).is_error
    bad = _call(mcp_url, who, "pg_submit_diagnosis",
                {"task_id": task, "session_id": ws, "delta_signature_seen": "x", **DIAG,
                 "patch": [{"op": "replace", "path": "/doc_type", "value": "sales_register"}]})
    assert bad.is_error and json.loads(bad.content[0].text)["error"]["reason"] == "SCHEMA"
    bad = _call(mcp_url, who, "pg_submit_diagnosis",
                {"task_id": task, "session_id": ws, "delta_signature_seen": "x", **DIAG,
                 "patch_b": [{"op": "add", "path": "/constants/total", "value": 500}]})
    assert bad.is_error and json.loads(bad.content[0].text)["error"]["reason"] == "SCHEMA"


# --- the pure rules (no database) ----------------------------------------------------------------------------------

def test_apply_patch_add_replace_remove_and_column_output() -> None:
    r = copy.deepcopy(RECIPE)
    out = diagnosis.apply_patch(r, [
        {"op": "add", "path": "/row_classes/0", "value": {"class": "informational", "when": {"description_regex": "^X$"}}},
        {"op": "remove", "path": "/columns/check_number"},
        {"op": "add", "path": "/column_output/description", "value": False}])
    assert out["row_classes"][0]["class"] == "informational" and "check_number" not in out["columns"]
    assert out["columns"]["description"]["output"] is False
    assert r == RECIPE                                                       # the input is never touched
    for ops in ([{"op": "replace", "path": "/schema", "value": "x"}],          # not a rule part
                [{"op": "remove", "path": "/columns/nothing_here"}],
                [{"op": "replace", "path": "/row_classes/9", "value": {}}]):
        with pytest.raises(diagnosis.PatchError):
            diagnosis.apply_patch(r, ops)


def test_a_patched_plan_holding_a_number_or_breaking_the_grammar_is_refused() -> None:
    _, _, problems = diagnosis.patched_pair(RECIPE, None, {"patch": [
        {"op": "add", "path": "/constants", "value": {"opening": 1000}}]})
    assert any("numbers" in p for p in problems)
    _, _, problems = diagnosis.patched_pair(RECIPE, None, {"patch": [{"op": "remove", "path": "/row_classes/2"}]})
    assert any("last row class" in p for p in problems)
    _, _, problems = diagnosis.patched_pair(RECIPE, None, {"patch_b": [
        {"op": "remove", "path": "/columns/date"}]})
    assert problems == ["reader B's plan: there is no plan to change (reader B submitted records)"]


def test_a_plan_holding_its_own_positions_and_counts_can_be_patched() -> None:
    """recipe.v1's own integers (a region's table_index or pages, the fingerprint's column_count) are positions and
    counts, not amounts: a rule patch on a plan holding them is not refused (J-2026-844864, 2026-12-09)."""
    plan = copy.deepcopy(RECIPE)
    plan["regions"] = [{"id": "t", "where": {"table_index": 0}}]
    plan["format_fingerprint"] = {**plan.get("format_fingerprint", {}), "column_count": 8}
    _, _, problems = diagnosis.patched_pair(plan, None, {"patch": [
        {"op": "add", "path": "/row_classes/0", "value": {"class": "informational", "when": {"description_regex": "^X$"}}}]})
    assert not any("numbers" in p for p in problems), problems
    _, _, problems = diagnosis.patched_pair(plan, None, {"patch": [                # an amount is still refused
        {"op": "add", "path": "/constants", "value": {"opening": 1000}}]})
    assert any("numbers" in p for p in problems)


def test_accept_refuses_a_change_that_breaks_a_check_that_passed() -> None:
    before = [{"check_id": "b:readers_agree", "pass": False}]
    after = [{"check_id": "b:readers_agree", "pass": True}]
    ok_a = {"checks": [{"check_id": "A-03", "passed": True}, {"check_id": "A-10", "passed": True}]}
    broke_a = {"checks": [{"check_id": "A-03", "passed": False}, {"check_id": "A-10", "passed": True}]}
    assert diagnosis.accept(before, after, {"reader_a": ok_a, "reader_b": ok_a},
                            {"reader_a": ok_a, "reader_b": ok_a})[0] is True
    assert diagnosis.accept(before, before, {"reader_a": ok_a}, {"reader_a": ok_a})[0] is False
    ok, why = diagnosis.accept(before, after, {"reader_a": ok_a, "reader_b": ok_a},
                               {"reader_a": broke_a, "reader_b": ok_a})
    assert ok is False and "A-03" in why
