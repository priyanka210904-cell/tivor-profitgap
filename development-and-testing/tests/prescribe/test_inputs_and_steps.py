"""Prescribe P0-B: the input contract (pg.prescribe.inputs) and the 10a / 10b / 10c StepDef skeletons.

Inputs: one read-only view a Prescribe step works from: the admitted locked model (figures exactly as the model
holds them, with V / D tags and provenance), the confirmed areas, and the step-10 findings, actions and levers
(accepted analyst_tree.v2 submissions, reached only through the `step10_findings` hook). Money stays a decimal
string (Decimal on request), never a float (N3).

Steps: 10a, 10b, 10c are registered; until their real work is built (phases P2-P4) their gate waits "blocked"
and names what is missing. The engine never marks them passed. Order: they open after step 10's job row passes;
step 12 waits for 10a and 10b (02 §9.2); 10c is a sub-step of step 10 like the others (02 §5.5b additive list).

Synthetic data only (CLAUDE.md S6).
"""

from __future__ import annotations

import dataclasses
import json
import uuid
from decimal import Decimal
from pathlib import Path

import pytest

import tests.mcp.conftest  # noqa: F401  (loads .env the same way as the MCP tests)
from pg.core.errors import TivorError
from pg.db.connect import connect
from services.api import mock
from services.orchestrator import engine, hooks
from services.orchestrator.engine import GateResult, StepCtx
from tests.analysis import model_builder as mb
from tests.analysis.conftest import build_world, remove_world

PRESCRIBE_KEYS = ("10a", "10b", "10c")


# --- fixtures ----------------------------------------------------------------------------------------------

@pytest.fixture()
def storage_dir(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv("FILES_DIR", str(tmp_path / "files"))
    return tmp_path / "files"


@pytest.fixture()
def metrics_registry(tmp_path: Path, monkeypatch) -> Path:
    from pg.analysis.input_gate import evidence

    from tests.registry_copy import use_real_registry

    path = use_real_registry(tmp_path, monkeypatch)   # the real registry (Task G3)
    return path


@pytest.fixture()
def no_step10(monkeypatch):
    """The step-10 part is not built: the hook points at a module that does not exist (stays true even after
    the step-10 owner's module lands, so these tests keep testing the 'missing' path)."""
    monkeypatch.setitem(hooks.HOOKS, "step10_findings",
                        ("pg.analysis._not_built_step10", "step10_findings", hooks.HOOKS["step10_findings"][2]))
    monkeypatch.delitem(hooks.OVERRIDES, "step10_findings", raising=False)


@pytest.fixture()
def world(storage_dir, metrics_registry):
    with connect() as conn:
        w = build_world(conn)
        conn.execute("""INSERT INTO job_areas (job_id, area_key, proposed, tester_agreed, confirmed_by, confirmed_at)
                        VALUES (%s, 'M1', true, true, %s, now()), (%s, 'M2', true, true, %s, now()),
                               (%s, 'M4', true, false, NULL, NULL)""",
                     (w.job_id, w.owner_id, w.job_id, w.owner_id, w.job_id))
    yield w
    with connect() as conn:
        conn.execute("DELETE FROM job_areas WHERE job_id = %s", (w.job_id,))
        remove_world(conn, w)


def _analysis(area_key: str, task_id: str) -> dict:
    """A recorded synthetic accepted analyst_tree.v2 submission (only the parts Prescribe reads)."""
    return {"task_id": task_id, "area_key": area_key, "payload": {
        "findings": [{"finding_id": f"f_{area_key}_1", "tag": "VERIFIED",
                      "claim_template_with_placeholders": "Sales fell to {{m:revenue_invoiced@FY2023}}.",
                      "cites": ["m:revenue_invoiced@FY2023", "m:revenue_invoiced@FY2022"]}],
        "actions": [{"action_id": f"a_{area_key}_1", "owner_role": "owner", "target_metric": "revenue_invoiced",
                     "by": "next_quarter_end"}],
        "levers": [{"lever_id": f"l_{area_key}_1", "action_id": f"a_{area_key}_1",
                    "metric_ref": "revenue_invoiced@FY2023", "target_basis": "past_period",
                    "target_ref": "revenue_invoiced@FY2022"}],
    }}


def _walk(value):
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        for f in dataclasses.fields(value):
            yield from _walk(getattr(value, f.name))
    elif isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from _walk(v)
    elif isinstance(value, (list, tuple, frozenset, set)):
        for v in value:
            yield from _walk(v)
    else:
        yield value


# --- 1. the input contract ---------------------------------------------------------------------------------

def test_inputs_read_the_admitted_model_with_tags_and_provenance(world, no_step10) -> None:
    from pg.prescribe.inputs import ModelFigure, PrescribeInputs, read_inputs

    with connect() as conn:
        got = read_inputs(conn, world.job_id, 1)
    assert isinstance(got, PrescribeInputs)
    m = got.model
    assert (m.job_id, m.efm_version, m.efm_sha256, m.currency) == (world.job_id, 1, world.sha, "USD")
    assert m.periods == mb.YEARS
    rev = m.figure("revenue_invoiced", "FY2022")
    assert isinstance(rev, ModelFigure)
    assert (rev.value, rev.tag, rev.status, rev.type) == ("1000.000000", "V", "verified", "money")
    assert rev.amount() == Decimal("1000.000000") and isinstance(rev.amount(), Decimal)
    assert rev.provenance["locators_ref"] == "prov/revenue_invoiced/FY2022.json"
    gm = m.figure("contribution_pct", "FY2023")
    assert (gm.tag, gm.depends_on, gm.provenance) == ("D", ("revenue_invoiced",), None)
    assert m.figure("revenue_invoiced", "FY1999") is None
    assert {f.tag for f in m.proved()} <= {"V", "D"} and len(m.proved()) == 6


def test_inputs_hold_no_float_anywhere(world, monkeypatch) -> None:
    from pg.prescribe.inputs import read_inputs

    monkeypatch.setitem(hooks.OVERRIDES, "step10_findings", lambda conn, job_id, v: [_analysis("M1", "t1")])
    with connect() as conn:
        got = read_inputs(conn, world.job_id, 1)
    assert not any(isinstance(v, float) for v in _walk(got))


def test_only_confirmed_areas_are_served(world, no_step10) -> None:
    from pg.prescribe.inputs import read_inputs

    with connect() as conn:
        got = read_inputs(conn, world.job_id, 1)
    assert [a.area_key for a in got.areas] == ["M1", "M2"]
    assert all(a.confirmed_by == world.owner_id and a.confirmed_at is not None for a in got.areas)


def test_missing_step10_part_is_named_never_faked(world, no_step10) -> None:
    from pg.prescribe.inputs import read_inputs

    with connect() as conn:
        got = read_inputs(conn, world.job_id, 1)
    assert got.step10 is None
    assert got.missing == (hooks.missing("step10_findings"),)
    assert "step-10" in got.missing[0] and "not built yet" in got.missing[0]
    assert not got.ready


def test_step10_findings_actions_and_levers_come_through_the_hook(world, monkeypatch) -> None:
    from pg.prescribe.inputs import Step10Finding, Step10Lever, read_inputs

    seen = {}

    def hook(conn, job_id, efm_version):
        seen["args"] = (job_id, efm_version)
        return [_analysis("M1", "t1"), _analysis("M2", "t2")]

    monkeypatch.setitem(hooks.OVERRIDES, "step10_findings", hook)
    with connect() as conn:
        got = read_inputs(conn, world.job_id, 1)
    assert seen["args"] == (world.job_id, 1)
    assert got.missing == () and got.ready
    s10 = got.step10
    assert [f.finding_id for f in s10.findings] == ["f_M1_1", "f_M2_1"]
    f = s10.findings[0]
    assert isinstance(f, Step10Finding)
    assert (f.area_key, f.task_id, f.tag) == ("M1", "t1", "VERIFIED")
    assert f.cites == ("m:revenue_invoiced@FY2023", "m:revenue_invoiced@FY2022")
    assert [a.action_id for a in s10.actions] == ["a_M1_1", "a_M2_1"]
    lever = s10.levers[0]
    assert isinstance(lever, Step10Lever)
    assert (lever.action_id, lever.target_basis, lever.target_ref) == ("a_M1_1", "past_period",
                                                                         "revenue_invoiced@FY2022")


def test_step10_hook_with_nothing_accepted_yet_is_missing_not_empty(world, monkeypatch) -> None:
    from pg.prescribe.inputs import read_inputs

    monkeypatch.setitem(hooks.OVERRIDES, "step10_findings", lambda conn, job_id, v: None)
    with connect() as conn:
        got = read_inputs(conn, world.job_id, 1)
    assert got.step10 is None and len(got.missing) == 1 and "accepted" in got.missing[0]


def test_a_float_from_the_step10_hook_is_refused(world, monkeypatch) -> None:
    from pg.prescribe.inputs import read_inputs

    bad = _analysis("M1", "t1")
    bad["payload"]["levers"][0]["target_ref"] = 0.25
    monkeypatch.setitem(hooks.OVERRIDES, "step10_findings", lambda conn, job_id, v: [bad])
    with connect() as conn, pytest.raises(TivorError) as err:
        read_inputs(conn, world.job_id, 1)
    assert err.value.reason == "SCHEMA"


def test_a_version_the_gate_did_not_admit_is_refused(world, no_step10) -> None:
    from pg.prescribe.inputs import read_inputs

    with connect() as conn, pytest.raises(TivorError) as err:
        read_inputs(conn, world.job_id, 2)
    assert err.value.reason == "REFUSED_STAGE_LOCKED"


# --- 2. the step skeletons: registered, keyed, honest ------------------------------------------------------

def test_the_three_sub_steps_are_registered_under_their_engine_keys() -> None:
    from services.orchestrator.steps_registry import STEP_DEFS

    for key in PRESCRIBE_KEYS:
        assert key in STEP_DEFS, key
        assert STEP_DEFS[key].key == key
        assert engine.split_key(key) == (10, key[-1])
        assert not getattr(STEP_DEFS[key], "per_file", False)
    assert "step10_findings" in hooks.HOOKS


@pytest.mark.parametrize("key", PRESCRIBE_KEYS)
def test_skeleton_gate_is_blocked_and_names_the_missing_step10_part(key: str, no_step10) -> None:
    from services.orchestrator.steps_registry import STEP_DEFS

    ctx = StepCtx(conn=None, job={"id": "job", "settings": {}}, step={"key": key}, tasks=[], settings={})
    assert STEP_DEFS[key].make_tasks(ctx) == []
    result = STEP_DEFS[key].gate(ctx)
    assert isinstance(result, GateResult)
    assert result.outcome == "blocked"
    assert hooks.missing("step10_findings") in result.note


@pytest.mark.parametrize("key", ())     # 10a, 10b, 10c are built: development-and-testing/tests/prescribe/test_radar.py, test_solutions.py, test_forecast_step.py
def test_skeleton_gate_stays_blocked_even_with_step10_present(key: str, monkeypatch) -> None:
    from services.orchestrator.steps_registry import STEP_DEFS

    monkeypatch.setitem(hooks.OVERRIDES, "step10_findings", lambda conn, job_id, v: [])
    ctx = StepCtx(conn=None, job={"id": "job", "settings": {}}, step={"key": key}, tasks=[], settings={})
    result = STEP_DEFS[key].gate(ctx)
    assert result.outcome == "blocked"
    assert "step-10" not in result.note and "not built yet" in result.note


# --- 3. through the engine: never passed, order holds ------------------------------------------------------

@dataclasses.dataclass
class PassStep:
    key: str

    def make_tasks(self, ctx):
        return []

    def gate(self, ctx):
        return GateResult.passed([{"check_id": "fake", "pass": True, "note": "fake step"}])


@pytest.fixture()
def test_job():
    ids = []

    def make(settings: dict | None = None) -> str:
        snap = {"retry_limit": {"default": 3, "write": 2}, **(settings or {})}
        with connect() as conn:
            job_id = str(conn.execute(
                """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status,
                                     settings_snapshot, files_complete_at, clock_started_at)
                   VALUES (%s, %s, %s, %s, %s, 'claude', 'running', %s::jsonb, now(), now()) RETURNING id""",
                (mock.CLIENT_ID, f"T-{uuid.uuid4().hex[:8]}", mock.ANALYST_ID, mock.REVIEWER_ID,
                 b"synthetic test problem", json.dumps(snap))).fetchone()[0])
            engine.start_job(conn, job_id)
        ids.append(job_id)
        return job_id

    yield make
    with connect() as conn:
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE id = ANY(%s::uuid[])", (ids,))


def _defs() -> dict:
    from services.orchestrator.steps_registry import STEP_DEFS

    defs = {k: PassStep(k) for k in engine.ORDER}
    defs.update({k: STEP_DEFS[k] for k in PRESCRIBE_KEYS})
    return defs


def _run(job_id: str, defs: dict) -> None:
    for _ in range(80):
        with connect() as conn:
            if not engine.tick(conn, job_id, defs):
                return


def _rows(job_id: str) -> dict[str, tuple]:
    with connect() as conn:
        rows = conn.execute(
            """SELECT step_no::text || coalesce(sub_step, ''), status::text, escalation_note, skip_reason
               FROM job_steps WHERE job_id = %s AND file_id IS NULL AND area_key IS NULL""", (job_id,)).fetchall()
    return {r[0]: r[1:] for r in rows}


def _passed_gates(job_id: str) -> set[str]:
    with connect() as conn:
        rows = conn.execute(
            """SELECT s.step_no::text || coalesce(s.sub_step, '') FROM gate_results g
               JOIN job_steps s ON s.id = g.job_step_id WHERE s.job_id = %s AND g.passed""", (job_id,)).fetchall()
    return {r[0] for r in rows}


def test_engine_keeps_10a_10b_blocked_with_the_reason_and_never_passes_them(test_job, no_step10) -> None:
    job = test_job()
    defs = _defs()
    _run(job, defs)
    rows = _rows(job)
    missing = hooks.missing("step10_findings")
    for key in ("10a", "10b"):
        status, note, _ = rows[key]
        assert status == "working" and note.startswith("blocked: ") and missing in note, (key, rows[key])
    assert rows["10"][0] == "passed" and rows["11"][0] == "passed"       # 11 runs alongside, not blocked by them
    assert rows["12"][0] == "locked"                                     # 02 §9.2: 12 waits for 10a and 10b
    assert not {"10a", "10b", "10c"} & _passed_gates(job)
    with connect() as conn:
        report = engine.status(conn, job, defs)
        assert report["job"] != "delivered"
    whys = {b["step"]: b["why"] for b in report["blocked"]}
    assert missing in whys["10a"] and missing in whys["10b"]


def test_blocked_sub_steps_stay_blocked_on_every_later_tick(test_job, no_step10) -> None:
    job = test_job()
    defs = _defs()
    _run(job, defs)
    before = _rows(job)
    with connect() as conn:
        assert engine.tick(conn, job, defs) is False                      # nothing changes, nothing passes
    assert _rows(job) == before


def test_sub_steps_wait_for_step_10(test_job, no_step10) -> None:
    job = test_job()
    defs = _defs()
    defs["10"] = type("Waits", (), {"key": "10", "make_tasks": lambda self, ctx: [],
                                    "gate": lambda self, ctx: GateResult.waiting_person("a person decides")})()
    _run(job, defs)
    rows = _rows(job)
    assert rows["10"][0] == "waiting_person"
    assert rows["10a"][0] == "locked" and rows["10b"][0] == "locked" and rows["11"][0] == "locked"


def test_radar_switched_off_is_skipped_with_its_reason(test_job, no_step10) -> None:
    job = test_job({"radar_enabled": False})
    _run(job, _defs())
    rows = _rows(job)
    assert rows["10a"][0] == "skipped" and rows["10a"][2] == "radar_off"
    assert rows["10b"][0] == "working" and rows["12"][0] == "locked"      # 10b still blocked: 12 still waits


def test_prerequisites_follow_the_spec() -> None:
    assert engine.PREREQS["10a"] == ["10"] and engine.PREREQS["10b"] == ["10"]
    assert engine.PREREQS["11"] == ["10"]
    assert {"10a", "10b", "11"} <= set(engine.PREREQS["12"])
    assert engine.ORDER.index("10a") > engine.ORDER.index("10")
    assert engine.ORDER.index("10b") > engine.ORDER.index("10")


def test_10c_is_a_job_step_row_after_step_10(test_job) -> None:
    assert "10c" in engine.ORDER and engine.PREREQS["10c"] == ["10"]
    job = test_job()
    assert "10c" in _rows(job)
