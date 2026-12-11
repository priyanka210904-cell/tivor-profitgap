"""Prescribe P5: the writer / dashboard hand-off and the delivery wait (`pg.prescribe.handoff`).

Spec: CLAUDE.md §9.2 items 114, 118, 120-122, 132; 04 §16, §17.1a, §19.2b; 10 §3.3, §6.7, §10; 02 §9 sub-steps
(delivery waits for open build checks until `wait_until`, then leaves them out: A-36); 04 step 10b P10b-5.

- writer_data never carries a held-back, unconfirmed or blocked item, nor a client-forbidden field (build price,
  payback, curve, builder estimate).
- block 1 actions are the shown solution-panel recommendations, strongest first; a blocked one is never there.
- delivery waits while a build check is open and younger than its wait; afterwards it delivers without the
  solution and lists it; with the "wait" setting (no wait_until) it waits without a limit.

Synthetic data only (S6). Solutions and build checks are written directly in the states part a and b produce.
"""

from __future__ import annotations

import json
import uuid
from datetime import timedelta

import pytest

import tests.mcp.conftest  # noqa: F401  (loads .env the same way as the MCP tests)
from pg.db.connect import connect
from services.api import mock
from services.orchestrator.queue import post_task
from tests.prescribe.test_build_check import new_person, spec_json

FORBIDDEN = {"payback", "payback_from_curve", "curve", "build", "cost_low", "cost_high", "running_monthly",
             "build_price", "band", "risks", "team", "estimate", "build_check", "typical_band", "suggested_weeks"}


def _keys(node):
    if isinstance(node, dict):
        for k, v in node.items():
            yield k
            yield from _keys(v)
    elif isinstance(node, (list, tuple)):
        for v in node:
            yield from _keys(v)


def make_job(conn, owner_id: str) -> dict:
    job = str(conn.execute(
        """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status, settings_snapshot)
           VALUES (%s, %s, %s, %s, 'synthetic', 'claude', 'running', '{}') RETURNING id""",
        (mock.CLIENT_ID, f"HO-{uuid.uuid4().hex[:8]}", owner_id, mock.REVIEWER_ID)).fetchone()[0])
    task = post_task(conn, job_id=job, step_no=10, sub_step="b", kind="build_spec", role_class="worker",
                     input_slice_ids=[], prompt_id="build_spec", prompt_version="v1", schema_id="build_spec",
                     schema_version="v1", model_tier="standard", priority=100, efm_version=1)
    conn.execute("UPDATE tasks SET status = 'accepted' WHERE id = %s", (task,))
    return {"job": job, "task": task, "n": 0}


def add_solution(conn, w: dict, state: str, name: str | None = None) -> dict:
    """state: yes | not_now | waiting (24 h ahead) | overdue (past its wait) | nowait (the "wait" setting)."""
    w["n"] += 1
    status, visible, left = {"yes": ("confirmed", True, None), "not_now": ("not_now", False, "not_now")}.get(
        state, ("waiting_build_check", False, None))
    sol = str(conn.execute(
        """INSERT INTO solutions (job_id, client_id, efm_version, problem_id, ordinal, options, pattern_id, kinds,
                                  name_enc, story_enc, status, client_visible, left_out_reason)
           VALUES (%s, %s, 1, %s, %s, '[{"option_key":"A","pattern_id":"collections_assistant"}]',
                   'collections_assistant', ARRAY['ai_assistant'], %s, '{"parts":"synthetic"}', %s, %s, %s)
           RETURNING id""",
        (w["job"], mock.CLIENT_ID, f"F-{uuid.uuid4().hex[:6]}", w["n"],
         (name or f"Helper {state}").encode(), status, visible, left)).fetchone()[0])
    code = conn.execute("SELECT code FROM clients WHERE id = %s", (mock.CLIENT_ID,)).fetchone()[0]
    hours = {"waiting": 24, "overdue": -1, "nowait": None}.get(state, 24)
    check = str(conn.execute(
        """INSERT INTO build_checks (solution_id, job_id, client_id, client_code, industry_pack_id, country, spec_enc,
                                     scale_enc, created_by_task, opened_at, wait_until)
           VALUES (%s, %s, %s, %s, 'services', 'US', %s, '[]', %s, now() - interval '25 hours',
                   CASE WHEN %s::int IS NULL THEN NULL ELSE now() + make_interval(hours => %s::int) END)
           RETURNING id""",
        (sol, w["job"], mock.CLIENT_ID, code, spec_json(), w["task"], hours, hours)).fetchone()[0])
    if state == "yes":
        conn.execute(
            """UPDATE build_checks SET status = 'answered', answer = 'yes', weeks_low = 6, weeks_high = 8,
                      currency = 'USD', cost_low = 18000, cost_high = 26000, running_monthly = 400,
                      team_enc = 'two', risks_enc = 'few', reuse_enc = 'none', answered_by = %s, answered_via = 'web',
                      answered_at = now() WHERE id = %s""", (mock.ADMIN_ID, check))
    elif state == "not_now":
        conn.execute(
            """UPDATE build_checks SET status = 'answered', answer = 'not_now', reason_enc = %s, answered_by = %s,
                      answered_via = 'web', answered_at = now() WHERE id = %s""",
            (b"No one free this quarter.", mock.ADMIN_ID, check))
    return {"solution": sol, "check": check}


def add_action(conn, w: dict, *, strength: str, rank: int, status: str = "shown",
               subject: str = "solution_action") -> str:
    rec = str(conn.execute(
        """INSERT INTO recommendations (job_id, client_id, subject_type, subject_id, option_id, strength, rank,
                                        reasoning_enc, counter_evidence_enc, flip_condition_enc, created_by_task,
                                        efm_version)
           VALUES (%s, %s, %s, %s, NULL, %s, %s, %s, 'None found.', 'A later month.', %s, 1) RETURNING id""",
        (w["job"], mock.CLIENT_ID, subject, str(uuid.uuid4()), strength, rank,
         f"Why {strength} {rank}.".encode(), w["task"])).fetchone()[0])
    conn.execute("""INSERT INTO recommendation_evidence (rec_id, client_id, ordinal, kind, ref, printed_value_enc,
                                                         confirmed, confirmed_at, confirm_note)
                    VALUES (%s, %s, 1, 'metric', '{"metric_id":"revenue_invoiced","period_id":"FY2025"}', '$4.9M',
                            %s, now(), %s)""",
                 (rec, mock.CLIENT_ID, status != "blocked", None if status != "blocked" else "not in the model"))
    conn.execute("UPDATE recommendations SET status = %s WHERE id = %s", (status, rec))
    return rec


@pytest.fixture()
def world():
    with connect() as conn:
        owner, _ = new_person(conn)
        w = make_job(conn, owner)
    yield w
    with connect() as conn:
        conn.execute("UPDATE build_checks SET status = 'cancelled' WHERE job_id = %s AND status = 'waiting'",
                     (w["job"],))
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE id = %s", (w["job"],))


def ho():
    from pg.prescribe import handoff
    return handoff


@pytest.fixture()
def fakes(monkeypatch):
    """The rendering parts need a locked model these synthetic rows do not have: they return a client view that
    still carries forbidden fields and held-back items, so the hand-off's own filters are what the tests prove."""
    from pg.prescribe import radar, solutions, whats_coming_view as wcv
    seen = {"roles": [], "radar": []}

    def get_solution(conn, sid, *, viewer_roles):
        seen["roles"].append(tuple(viewer_roles))
        return {"solution_id": sid, "client_visible": True, "story": [{"key": "why_it_keeps_happening"}],
                "projection": {"expected": {"outputs": [{"id": "gain", "display": "$10K"},
                                                        {"id": "payback", "internal": True, "display": "4"}],
                                            "curve": [1, 2]},
                               "spec": {"build": {"cost_low": "1"}, "outputs": []}},
                "build_check": {"estimate": {"cost_low": "$18K"}}, "status": "confirmed"}

    def list_items(conn, job_id, *, include_proposed=False, efm_version=None):
        seen["radar"].append(include_proposed)
        return [{"candidate_id": "never-stored", "status": "shown", "created_by_task": "t", "tester_task": "t"}]

    held = {"impact_id": str(uuid.uuid4()), "label": "Held back", "facts": {}, "actions": []}
    monkeypatch.setattr(solutions, "get_solution", get_solution)
    monkeypatch.setattr(radar, "list_items", list_items)
    monkeypatch.setattr(wcv, "block_5b", lambda conn, j: {"include": True, "ready": True, "impacts": [held],
                                                          "series": [], "data_note": None})
    monkeypatch.setattr(wcv, "section_2a", lambda conn, j: {"include": True, "ready": True, "impacts": [held],
                                                            "forecasts": [], "data_note": None})
    monkeypatch.setattr(wcv, "data_note", lambda conn, j: None)
    return seen


# --- writer_data ---------------------------------------------------------------------------------------------------

def test_writer_data_holds_only_confirmed_solutions_in_the_client_view(world, fakes) -> None:
    with connect() as conn:
        yes = add_solution(conn, world, "yes")
        others = [add_solution(conn, world, s) for s in ("not_now", "waiting", "overdue", "nowait")]
        out = ho().writer_data(conn, world["job"])
    shown = [s["solution_id"] for s in out["block7_solutions"]["solutions"]]
    assert shown == [yes["solution"]]
    assert [s["solution_id"] for s in out["section12"]["solutions"]] == [yes["solution"]]
    assert not {o["solution"] for o in others} & set(json.dumps(out).split('"'))
    assert all(set(r) and not set(r) & {"admin", "analyst", "reviewer", "builder"} for r in fakes["roles"])
    assert not FORBIDDEN & set(_keys(out))
    assert all(not o.get("internal") for s in out["block7_solutions"]["solutions"]
               for o in s["projection"]["expected"]["outputs"])


def test_no_confirmed_solution_prints_the_fixed_lines(world, fakes) -> None:
    with connect() as conn:
        add_solution(conn, world, "not_now")
        out = ho().writer_data(conn, world["job"])
    assert out["block7_solutions"] == {"include": False, "solutions": [], "none_line": ho().BLOCK7_NONE}
    assert out["section12"]["solutions"] == [] and out["section12"]["none_line"] == ho().S12_NONE


def test_held_back_impacts_and_unshown_radar_items_never_reach_the_writer(world, fakes) -> None:
    with connect() as conn:
        out = ho().writer_data(conn, world["job"])
    assert out["block5b"]["impacts"] == [] and out["section2a"]["impacts"] == []
    assert out["block6_radar"]["items"] == []                    # not a shown radar_items row
    assert fakes["radar"] == [False]


def test_block_1_actions_are_shown_recommendations_strongest_first(world, fakes) -> None:
    with connect() as conn:
        moderate = add_action(conn, world, strength="moderate", rank=2)
        strong = add_action(conn, world, strength="strong", rank=1)
        add_action(conn, world, strength="strong", rank=3, status="blocked")
        add_action(conn, world, strength="weak", rank=4, status="pending_confirm")
        out = ho().writer_data(conn, world["job"])
    acts = out["block1_actions"]
    assert [a["rec_id"] for a in acts] == [strong, moderate]
    assert acts[0]["recommendation"]["strength"] == "strong" and acts[0]["proof"][0]["printed_value"] == "$4.9M"


def test_turnaround_placeholders_only_for_confirmed_solutions(world, fakes, monkeypatch) -> None:
    from pg.prescribe import impact
    got = {}

    def placeholders(inputs, *, is_synthetic, main_finding, solutions=(), **kw):
        got["solutions"] = [s["solution_id"] for s in solutions]
        return {"block": {"turnaround": {}}, "b": {}, "pj": {}}
    monkeypatch.setattr(impact, "placeholders", placeholders)
    with connect() as conn:
        yes = add_solution(conn, world, "yes")
        waiting = add_solution(conn, world, "waiting")
        out = ho().writer_data(conn, world["job"], turnaround={
            "inputs": object(), "is_synthetic": True, "main_finding": "f1",
            "solutions": [{"solution_id": yes["solution"], "finding_id": "f1"},
                          {"solution_id": waiting["solution"], "finding_id": "f1"}]})
    assert got["solutions"] == [yes["solution"]]
    assert out["placeholders"]["block"] == {"turnaround": {}}


# --- delivery_readiness (A-36, P10b-5) -----------------------------------------------------------------------------

def test_delivery_waits_for_an_open_check_younger_than_its_wait(world) -> None:
    with connect() as conn:
        add_solution(conn, world, "yes")
        waiting = add_solution(conn, world, "waiting")
        r = ho().delivery_readiness(conn, world["job"])
    assert r["ready"] is False
    assert [x["solution_id"] for x in r["waiting_for"]] == [waiting["solution"]] and r["deliver_without"] == []
    assert r["reason"].startswith("Waiting for Tivor engineering on 1 solution (up to ")


def test_after_the_wait_delivery_goes_ahead_without_it_and_lists_it(world) -> None:
    with connect() as conn:
        waiting = add_solution(conn, world, "waiting")
        overdue = add_solution(conn, world, "overdue")
        until = conn.execute("SELECT wait_until FROM build_checks WHERE id = %s", (waiting["check"],)).fetchone()[0]
        later = ho().delivery_readiness(conn, world["job"], now=until + timedelta(minutes=1))
        now = ho().delivery_readiness(conn, world["job"])
    assert later["ready"] is True and later["waiting_for"] == []
    assert {x["solution_id"] for x in later["deliver_without"]} == {waiting["solution"], overdue["solution"]}
    assert now["ready"] is False and [x["solution_id"] for x in now["deliver_without"]] == [overdue["solution"]]


def test_the_wait_setting_waits_without_a_limit(world) -> None:
    with connect() as conn:
        nowait = add_solution(conn, world, "nowait")
        far = conn.execute("SELECT now() + interval '400 days'").fetchone()[0]
        r = ho().delivery_readiness(conn, world["job"], now=far)
    assert r["ready"] is False and [x["solution_id"] for x in r["waiting_for"]] == [nowait["solution"]]
    assert r["waiting_for"][0]["wait_until"] is None


def test_leaving_out_marks_no_answer_in_time_and_the_writer_never_shows_it(world, fakes) -> None:
    with connect() as conn:
        overdue = add_solution(conn, world, "overdue")
        waiting = add_solution(conn, world, "waiting")
        left = ho().leave_out_unanswered(conn, world["job"])
        rows = dict(conn.execute("SELECT id::text, left_out_reason FROM solutions WHERE job_id = %s",
                                 (world["job"],)).fetchall())
        checks = dict(conn.execute("SELECT solution_id::text, status FROM build_checks WHERE job_id = %s",
                                   (world["job"],)).fetchall())
        r = ho().delivery_readiness(conn, world["job"])
        out = ho().writer_data(conn, world["job"])
        assert ho().leave_out_unanswered(conn, world["job"]) == []          # idempotent
    assert left == [overdue["solution"]]
    assert rows[overdue["solution"]] == "no_answer_in_time" and rows[waiting["solution"]] is None
    assert checks == {overdue["solution"]: "expired", waiting["solution"]: "waiting"}
    assert [x["solution_id"] for x in r["deliver_without"]] == [overdue["solution"]]
    assert out["block7_solutions"]["solutions"] == []


# --- phase-check maps the Prescribe spec IDs -----------------------------------------------------------------------

def test_phase_check_maps_every_prescribe_spec_id_to_existing_tests() -> None:
    from scripts import phase_check_prescribe as pc
    ats = pc.NAMED["prescribe"]
    ids = [at.id for at in ats]
    want = ([f"P10a-{n}" for n in range(1, 7)] + [f"P10b-{n}" for n in range(1, 9)]
            + [f"P10c-{n}" for n in range(1, 7)] + [f"REC-T0{n}" for n in range(1, 6)])
    assert ids == want
    for at in ats:
        assert at.tests, at.id
        assert [s for s in at.tests if pc._missing(s)] == [], at.id
