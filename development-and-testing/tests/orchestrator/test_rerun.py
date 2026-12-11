"""KM-10: re-running after changes (stale steps). CLAUDE.md §9.2 items 35, 39, 93, 110; 02 §9.2; 04 §10.4 rule 4,
step 10b, step 10c.

A row that already ran on inputs that have since changed turns `stale` with a rerun reason; the engine returns it
to `ready` with attempt 0 once everything before it is done, and it re-runs through its own step definition and
gate. Checks: which rows turn stale (ran rows only, from the named step on; a late file's rows for steps 1-5 only),
each trigger (late file, send-back on step 5, a new EFM version, check every number, a known event, a changed
finding cited by a solution), attempt reset, tries per EFM version, and that a stale row is never shown as passed.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from pg.db.connect import connect
from services.api import mock
from services.orchestrator import engine, rerun
from services.orchestrator.engine import GateResult, StepCtx
from tests.orchestrator.test_engine import (_cancel_test_jobs, _defs, _file_rows, _new_job, _run, _steps,  # noqa: F401
                                            add_file, FakeStep, PerFileStep)


# --- helpers ----------------------------------------------------------------------------------------------------

@dataclass
class Paused(FakeStep):
    """Plays its script; on 'pause' the gate says blocked (and stays there) until the test edits the script."""

    def gate(self, ctx: StepCtx) -> GateResult:
        if self.script[min(self.calls, len(self.script) - 1)] == "pause":
            return GateResult.blocked("paused by the test")
        return super().gate(ctx)


@dataclass
class FileStep(PerFileStep):
    """A per-file step whose script can pause, and (step 5) calls the engine hook a step-5 gate calls on a pass."""
    hook: bool = False
    paused: set = field(default_factory=set)

    def gate(self, ctx: StepCtx) -> GateResult:
        if ctx.step["file_id"] in self.paused:
            return GateResult.blocked("paused by the test")
        result = super().gate(ctx)
        if self.hook and result.outcome == "passed":
            rerun.late_file_passed_step5(ctx.conn, ctx.job["id"], ctx.step["file_id"])
        return result


def _rows(job_id: str) -> dict[str, tuple]:
    """Job rows: key -> (status, attempt, rerun_reason, efm_version)."""
    with connect() as conn:
        return {r[0]: r[1:] for r in conn.execute(
            """SELECT step_no::text || coalesce(sub_step, ''), status::text, attempt, rerun_reason, efm_version
               FROM job_steps WHERE job_id = %s AND file_id IS NULL AND area_key IS NULL""", (job_id,)).fetchall()}


def _file_reasons(job_id: str, step: int) -> dict[str, tuple]:
    with connect() as conn:
        return {r[0]: r[1:] for r in conn.execute(
            """SELECT file_id::text, status::text, attempt, rerun_reason FROM job_steps
               WHERE job_id = %s AND step_no = %s AND file_id IS NOT NULL""", (job_id, step)).fetchall()}


def _to_step_11(**over) -> tuple[str, dict]:
    """A job with every step up to 10c passed and step 11 paused (still running)."""
    job = _new_job()
    with connect() as conn:
        engine.start_job(conn, job)
    defs = _defs(s11=Paused("11", ["pause"]), **over)
    _run(job, defs)
    return job, defs


def _efm(job_id: str, version: int) -> None:
    """A minimal locked-model row (synthetic) and make it the job's current version."""
    with connect() as conn:
        fs = conn.execute(
            """INSERT INTO fact_store_versions (job_id, client_id, version, merkle_root, record_count, totals_enc,
                                                r2_prefix, trace_sample_passed, code_version)
               SELECT id, client_id, %s, %s, 1, %s, 'facts/test', true, 'test' FROM jobs WHERE id = %s RETURNING id""",
            (version, b"\x02" * 32, b"synthetic", job_id)).fetchone()[0]
        efm = conn.execute(
            """INSERT INTO efm_versions (job_id, client_id, version, fact_store_id, sha256, r2_key, engine_py_sha,
                                         engine_sql_sha, engines_equal, xtests_passed, registry_sha)
               SELECT id, client_id, %s, %s, %s, 'efm/test', %s, %s, true, true, 'test' FROM jobs WHERE id = %s
               RETURNING id""",
            (version, fs, bytes([version]) * 32, b"\x01" * 32, b"\x01" * 32, job_id)).fetchone()[0]
        conn.execute("UPDATE jobs SET current_efm_id = %s WHERE id = %s", (efm, job_id))


# --- mark_stale -------------------------------------------------------------------------------------------------

def test_mark_stale_marks_rows_that_ran_from_the_step_on_and_leaves_the_rest() -> None:
    job, _ = _to_step_11()
    with connect() as conn:
        marked = rerun.mark_stale(conn, job, from_step="10", reason="efm_changed")
    rows = _rows(job)
    assert {k for k, v in rows.items() if v[0] == "stale"} == {"10", "10a", "10b", "10c", "11"}
    assert len(marked) == 5
    assert all(rows[k][2] == "efm_changed" for k in ("10", "10a", "10b", "10c", "11"))
    assert all(rows[k][0] == "passed" for k in ("0", "5", "9"))                      # before the step: untouched
    assert all(rows[k][0] == "locked" for k in ("12", "12b", "13", "14", "15"))      # never ran: untouched
    with connect() as conn:
        audit = conn.execute("""SELECT count(*) FROM audit_events WHERE job_id = %s AND action = 'step.stale'""",
                             (job,)).fetchone()[0]
    assert audit == 5


def test_an_unknown_reason_is_refused() -> None:
    job, _ = _to_step_11()
    with connect() as conn, pytest.raises(ValueError):
        rerun.mark_stale(conn, job, from_step="10", reason="because")


def test_a_stale_row_reruns_through_its_gate_with_attempt_reset() -> None:
    job, defs = _to_step_11(s10=FakeStep("10", ["fail:x", "pass", "pass"]))
    assert _rows(job)["10"][:2] == ("passed", 2)
    with connect() as conn:
        rerun.mark_stale(conn, job, from_step="10", reason="efm_changed")
    _run(job, defs)
    rows = _rows(job)
    assert rows["10"][:3] == ("passed", 1, "efm_changed")                # attempt 0 -> one fresh try, gate ran again
    assert defs["10"].calls == 3
    assert rows["10a"][0] == "passed" and rows["11"][0] == "working"     # 11 waits again (paused), never passed
    with connect() as conn:
        gates = conn.execute("""SELECT g.run, g.attempt, g.passed FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                                WHERE s.job_id = %s AND s.step_no = 10 AND s.sub_step IS NULL ORDER BY decided_at""",
                             (job,)).fetchall()
    assert gates == [(0, 1, False), (0, 2, True), (1, 1, True)]          # a new run keeps the old results


def test_stale_rows_are_never_shown_as_passed() -> None:
    job, defs = _to_step_11(s10=Paused("10", ["pass", "pause"]))
    with connect() as conn:
        rerun.mark_stale(conn, job, from_step="10", reason="send_back")
        report = engine.status(conn, job, defs)
    shown = {s["step"]: s for s in report["steps"]}
    assert shown["10"]["status"] == "stale" and shown["10"]["rerun_reason"] == "send_back"
    assert {"step": "10", "file_id": None, "reason": "send_back"} in report["stale"]
    _run(job, defs)                                                      # re-running, paused: still not passed
    assert _rows(job)["10"][0] == "working"
    assert _rows(job)["10a"][0] == "stale"                               # waits for 10 to pass again


# --- tries per EFM version --------------------------------------------------------------------------------------

def test_tries_count_per_efm_version() -> None:
    job = _new_job()
    _efm(job, 1)
    with connect() as conn:
        engine.start_job(conn, job)
    step = Paused("10", ["fail:a", "pause"])
    defs = _defs(s10=step)
    _run(job, defs)
    assert _rows(job)["10"][:2] == ("working", 2) and _rows(job)["10"][3] == 1
    _efm(job, 2)                                                         # an answer arrived: locked numbers v2
    step.script = ["fail:a", "fail:b", "pass"]
    _run(job, defs)
    assert _rows(job)["10"][0] == "passed"
    assert _rows(job)["10"][1] == 1 and _rows(job)["10"][3] == 2         # the v2 try counts from 1, not 3


# --- triggers ---------------------------------------------------------------------------------------------------

def _late_file_job(step5_hook: bool = True):
    job = _new_job()
    a = add_file(job, "a.csv")
    with connect() as conn:
        engine.start_job(conn, job)
    per = {f"s{k}": FileStep(k, hook=(k == "5" and step5_hook)) for k in ("1", "3", "4", "5")}
    defs = _defs(s11=Paused("11", ["pause"]), **per)
    _run(job, defs)
    assert _rows(job)["10"][0] == "passed" and _rows(job)["11"][0] == "working"
    return job, a, defs


def test_a_late_file_runs_steps_1_to_5_for_that_file_only_then_later_steps_rerun() -> None:
    job, a, defs = _late_file_job()
    calls_a = {k: defs[k].calls_by_file.get(a) for k in ("1", "3", "4", "5")}
    six = defs["6"].calls
    late = add_file(job, "late.csv")
    _run(job, defs)
    for k in ("1", "3", "4", "5"):
        rows = _file_reasons(job, int(k))
        assert rows[a] == ("passed", 1, None)                            # the first file is not read again
        assert rows[late] == ("passed", 1, "late_file")
        assert defs[k].calls_by_file.get(a) == calls_a[k]
    rows = _rows(job)
    assert rows["2"][2] is None                                          # step 2 is not a per-file step
    assert rows["6"][:3] == ("passed", 1, "late_file")                   # automatic re-freeze, then 7+ re-run
    assert defs["6"].calls == six + 1
    assert all(rows[k][2] == "late_file" for k in ("7", "8", "9", "10", "10a", "10b", "10c", "11"))
    assert rows["12"][0] == "locked"


def test_until_the_late_file_passes_step_5_later_steps_are_left_alone() -> None:
    job, a, defs = _late_file_job()
    defs["5"].paused = set()
    late = add_file(job, "late.csv")
    defs["5"].paused.add(late)
    _run(job, defs)
    rows = _rows(job)
    assert rows["5"][0] == "working" and _file_reasons(job, 5)[late][0] == "working"
    assert rows["6"][:3] == ("passed", 1, None) and rows["10"][0] == "passed"   # the clock keeps running
    defs["5"].paused.clear()
    _run(job, defs)
    assert _rows(job)["6"][2] == "late_file"


def test_late_file_passed_step5_is_a_no_op_for_a_file_that_was_not_late() -> None:
    job, a, _ = _late_file_job()
    with connect() as conn:
        assert rerun.late_file_passed_step5(conn, job, a) == []
    assert _rows(job)["6"][0] == "passed"


def test_send_back_on_step_5_refreezes_when_step_5_passes_again() -> None:
    job, a, defs = _late_file_job(step5_hook=False)
    late = add_file(job, "late.csv")
    defs["5"].scripts[late] = ["fail:a", "fail:b", "fail:c", "pass"]
    _run(job, defs)
    assert _file_reasons(job, 5)[late][0] == "escalated"
    assert _rows(job)["6"][0] == "passed"
    with connect() as conn:
        esc = conn.execute("SELECT id FROM escalations WHERE job_id = %s AND closed_at IS NULL", (job,)).fetchone()[0]
        engine.decide_escalation(conn, str(esc), decided_by=mock.ANALYST_ID, kind="send_back", via="web")
    assert _file_reasons(job, 5)[late][2] == "send_back"
    _run(job, defs)
    assert _file_reasons(job, 5)[late][0] == "passed"
    rows = _rows(job)
    assert rows["6"][:3] == ("passed", 1, "refreeze")
    assert rows["11"][2] == "refreeze"


def test_a_new_efm_version_by_default_treats_everything_as_changed() -> None:
    job, defs = _to_step_11()
    with connect() as conn:
        assert rerun.changed_since(conn, job, 1, 2) == {rerun.EVERYTHING}
        rerun.efm_changed(conn, job, 1, 2)
    rows = _rows(job)
    assert all(rows[k][0] == "stale" and rows[k][2] == "efm_changed" for k in ("10", "10a", "10b", "10c", "11"))
    assert rows["9"][0] == "passed"                                     # only step 10 onward


def test_a_new_efm_version_marks_only_rows_whose_cited_values_changed(monkeypatch) -> None:
    job, defs = _to_step_11()
    monkeypatch.setattr(rerun, "changed_since", lambda conn, job_id, old, new: {"m:revenue_invoiced@FY2025"})
    monkeypatch.setattr(rerun, "cited_ids", lambda conn, job_id, row:
                        {"m:revenue_invoiced@FY2025"} if row["key"] == "10a" else {"m:closing_cash@FY2025"})
    with connect() as conn:
        rerun.efm_changed(conn, job, 1, 2)
    rows = _rows(job)
    assert rows["10a"][::2][:2] == ("stale", "efm_changed")
    for k in ("10", "10b", "10c"):
        assert rows[k][0] == "passed" and rows[k][3] == 2              # reused; records the version it was checked on
    _run(job, defs)
    assert _rows(job)["10a"][:3] == ("passed", 1, "efm_changed")


def test_check_every_number_replans_step_5_for_unfinished_files_only() -> None:
    job = _new_job()
    a, b = add_file(job, "a.csv"), add_file(job, "b.csv")
    with connect() as conn:
        engine.start_job(conn, job)
    s5 = FileStep("5", scripts={b: ["fail:x", "pass"]})
    s5.paused = {b}
    defs = _defs(s5=s5)
    _run(job, defs)
    assert _file_reasons(job, 5)[a][0] == "passed"
    with connect() as conn:
        conn.execute("UPDATE jobs SET check_every_number = true WHERE id = %s", (job,))
        rerun.check_every_number_on(conn, job)
    assert _file_reasons(job, 5)[b][:3:2] == ("stale", "check_every_number")
    assert _file_reasons(job, 5)[a] == ("passed", 1, None)
    s5.paused.clear()
    _run(job, defs)
    assert _file_reasons(job, 5)[b] == ("passed", 2, "check_every_number")   # fresh tries: fail, then pass
    assert _rows(job)["6"][0] == "passed"


def test_a_known_event_marks_only_step_10c() -> None:
    job, defs = _to_step_11()
    with connect() as conn:
        assert len(rerun.known_event_changed(conn, job)) == 1
    rows = _rows(job)
    assert rows["10c"][::2][:2] == ("stale", "known_event")
    assert rows["10a"][0] == "passed" and rows["10b"][0] == "passed" and rows["11"][0] == "working"
    _run(job, defs)
    assert _rows(job)["10c"][:2] == ("passed", 1)


def test_a_solution_goes_stale_when_step_11_changes_a_finding_it_cites() -> None:
    job, defs = _to_step_11()
    _efm(job, 1)
    with connect() as conn:
        conn.execute("""INSERT INTO solutions (job_id, client_id, efm_version, problem_id, ordinal, options)
                        SELECT id, client_id, 1, 'F-03', 1, '[]'::jsonb FROM jobs WHERE id = %s""", (job,))
        assert rerun.findings_changed(conn, job, {"F-07"}) == []          # not cited by any solution
        assert len(rerun.findings_changed(conn, job, {"F-03"})) == 1
    rows = _rows(job)
    assert rows["10b"][::2][:2] == ("stale", "finding_changed")
    assert rows["10a"][0] == "passed" and rows["10c"][0] == "passed"
