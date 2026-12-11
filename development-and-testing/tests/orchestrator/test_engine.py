"""KM-09: the job engine (02 §9, 04 §2.1, §2.4). Every test runs its own fresh job and its own step
definitions, so the engine is tested on its rules, not on any one step's logic.

Checks: a job walks every step in order (W6); later steps stay locked until their gates pass; steps 2+ wait
for the clock; gate failures retry up to the limit (3; steps 12-13 share 2; steps 6 and 8 have 1), then
escalate; the same failing set twice escalates at once; a rejected submission is a failed try; a person's
send-back grants one more try; a step with no definition stays ready and says so.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field

import pytest

from pg.db.connect import connect
from services.api import mock
from services.orchestrator import engine
from services.orchestrator.engine import GateResult, StepCtx

ALL_KEYS = ["0", "1", "2", "3", "4", "5", "6", "7", "8", "8a", "9", "10", "10a", "10b", "10c", "11", "12", "12b", "13",
            "14", "15"]                                 # 8a: sub-step "Match review" (harshan, 8a.7); 10c (kamal/prescribe)


# --- fixtures and helpers -------------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _cancel_test_jobs():
    """Test jobs (code T-…) never leave open work behind for other suites or the orchestrator loop."""
    yield
    with connect() as conn:
        conn.execute("""UPDATE tasks SET status = 'cancelled' WHERE status IN ('queued', 'claimed')
                          AND job_id IN (SELECT id FROM jobs WHERE code LIKE 'T-%')""")
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE code LIKE 'T-%' AND status <> 'cancelled'")


def _new_job(clock: bool = True) -> str:
    with connect() as conn:
        return str(conn.execute(
            """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status,
                                 settings_snapshot, files_complete_at, clock_started_at)
               VALUES (%s, %s, %s, %s, %s, 'claude', %s, %s::jsonb,
                       CASE WHEN %s THEN now() END, CASE WHEN %s THEN now() END) RETURNING id""",
            (mock.CLIENT_ID, f"T-{uuid.uuid4().hex[:8]}", mock.ANALYST_ID, mock.REVIEWER_ID,
             b"synthetic test problem", "running" if clock else "waiting_files",
             json.dumps({"retry_limit": {"default": 3, "write": 2}}), clock, clock),
        ).fetchone()[0])


def _start_clock(job_id: str) -> None:
    with connect() as conn:
        conn.execute("UPDATE jobs SET clock_started_at = now(), files_complete_at = now(), status = 'running' WHERE id = %s",
                     (job_id,))


@dataclass
class FakeStep:
    """A step definition driven by a script of gate results: 'pass', 'fail:<check>', 'person'."""
    key: str
    script: list[str] = field(default_factory=lambda: ["pass"])
    tasks: int = 0
    calls: int = 0

    def make_tasks(self, ctx: StepCtx) -> list[dict]:
        return [dict(kind="scope", role_class="worker", input_slice_ids=[], prompt_id="scope", prompt_version="v1",
                     schema_id="scoping", schema_version="v1", model_tier="judgment", priority=100)
                for _ in range(self.tasks)]

    def gate(self, ctx: StepCtx) -> GateResult:
        outcome = self.script[min(self.calls, len(self.script) - 1)]
        self.calls += 1
        if outcome == "pass":
            return GateResult.passed([{"check_id": "fake", "pass": True, "note": "fake step"}])
        if outcome == "person":
            return GateResult.waiting_person("a person must confirm")
        return GateResult.failed([{"check_id": outcome.split(":", 1)[1], "pass": False, "note": "planted"}])


def _defs(**overrides: FakeStep) -> dict:
    defs = {k: FakeStep(k) for k in ALL_KEYS}
    for key, step in overrides.items():
        defs[key.replace("s", "", 1)] = step
    return defs


def _run(job_id: str, defs: dict, ticks: int = 60) -> None:
    for _ in range(ticks):
        with connect() as conn:
            changed = engine.tick(conn, job_id, defs)
        if not changed:
            return


def _steps(job_id: str) -> dict[str, tuple]:
    with connect() as conn:
        rows = conn.execute(
            """SELECT step_no::text || coalesce(sub_step, ''), status::text, attempt, max_attempts
               FROM job_steps WHERE job_id = %s AND file_id IS NULL AND area_key IS NULL""", (job_id,)).fetchall()
    return {r[0]: (r[1], r[2], r[3]) for r in rows}


def _job(job_id: str) -> tuple[str, int]:
    with connect() as conn:
        return conn.execute("SELECT status::text, stage FROM jobs WHERE id = %s", (job_id,)).fetchone()


def _escalations(job_id: str) -> list[tuple]:
    with connect() as conn:
        return conn.execute(
            """SELECT s.step_no::text || coalesce(s.sub_step, ''), e.reason, e.choices FROM escalations e
               JOIN job_steps s ON s.id = e.job_step_id WHERE e.job_id = %s AND e.closed_at IS NULL""",
            (job_id,)).fetchall()


def _gate_order(job_id: str) -> list[str]:
    with connect() as conn:
        rows = conn.execute(
            """SELECT s.step_no::text || coalesce(s.sub_step, '') FROM gate_results g
               JOIN job_steps s ON s.id = g.job_step_id WHERE s.job_id = %s AND g.passed ORDER BY g.decided_at, g.id""",
            (job_id,)).fetchall()
    return [r[0] for r in rows]


# --- start and the walk (W6) -----------------------------------------------------------------------------

def test_start_creates_one_row_per_step_and_sub_step() -> None:
    job = _new_job()
    with connect() as conn:
        engine.start_job(conn, job)
        engine.start_job(conn, job)                   # safe to repeat
    steps = _steps(job)
    assert sorted(steps) == sorted(ALL_KEYS)
    assert steps["6"][2] == 1 and steps["8"][2] == 1      # no automatic retries (04 §2.4)
    assert steps["12"][2] == 2                            # the shared write counter lives on step 12
    assert steps["2"][2] == 3


def test_a_job_walks_every_step_in_order() -> None:
    job = _new_job()
    with connect() as conn:
        engine.start_job(conn, job)
    _run(job, _defs())
    steps = _steps(job)
    assert all(s[0] == "passed" for s in steps.values()), steps
    order = _gate_order(job)
    assert sorted(order) == sorted(ALL_KEYS)
    for later, earlier in engine.PREREQS.items():
        for e in earlier:
            assert order.index(e) < order.index(later), (e, later)
    assert _job(job) == ("delivered", 4)


def test_later_steps_stay_locked_until_the_gate_passes() -> None:
    job = _new_job()
    with connect() as conn:
        engine.start_job(conn, job)
    _run(job, _defs(s2=FakeStep("2", ["person"])))
    steps = _steps(job)
    assert steps["2"][0] == "waiting_person"
    assert all(steps[k][0] == "locked" for k in ALL_KEYS[3:])
    assert _job(job)[0] == "waiting_human"


def test_steps_2_onward_wait_for_the_clock() -> None:
    job = _new_job(clock=False)
    with connect() as conn:
        engine.start_job(conn, job)
    defs = _defs()
    _run(job, defs)
    steps = _steps(job)
    assert steps["0"][0] == "passed" and steps["1"][0] == "passed"
    assert steps["2"][0] == "locked"
    assert _job(job)[0] == "waiting_files"
    _start_clock(job)
    _run(job, defs)
    assert _steps(job)["2"][0] == "passed"


# --- retries and escalation (04 §2.4) ------------------------------------------------------------------------

def test_gate_failures_retry_then_pass() -> None:
    job = _new_job()
    with connect() as conn:
        engine.start_job(conn, job)
    _run(job, _defs(s2=FakeStep("2", ["fail:a", "fail:b", "pass"])))
    assert _steps(job)["2"][:2] == ("passed", 3)
    with connect() as conn:
        n = conn.execute("""SELECT count(*) FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                            WHERE s.job_id = %s AND s.step_no = 2""", (job,)).fetchone()[0]
    assert n == 3


def test_retry_limit_escalates_and_stops_the_job() -> None:
    job = _new_job()
    with connect() as conn:
        engine.start_job(conn, job)
    _run(job, _defs(s2=FakeStep("2", ["fail:a", "fail:b", "fail:c", "pass"])))
    steps = _steps(job)
    assert steps["2"][:2] == ("escalated", 3)
    assert steps["3"][0] == "locked"
    assert _escalations(job) == [("2", "retry_limit", ["send_back"])]
    assert _job(job)[0] == "escalated"


def test_same_failing_set_twice_escalates_at_once() -> None:
    job = _new_job()
    with connect() as conn:
        engine.start_job(conn, job)
    _run(job, _defs(s2=FakeStep("2", ["fail:a", "fail:a", "pass"])))
    assert _steps(job)["2"][:2] == ("escalated", 2)
    assert _escalations(job)[0][1] == "stagnation"


def test_a_step_that_says_another_try_helps_is_not_called_stagnant() -> None:
    """J-2026-AFE04F: step 7's try 2 failed the same three checks as try 1 with fewer wrong names (9 -> 6). Step 7
    said "retrying"; the engine compared only the check names, called it stagnation and opened a card with no names."""
    class Progressing(FakeStep):
        def gate(self, ctx: StepCtx) -> GateResult:
            self.calls += 1
            if ctx.step["attempt"] >= 3:
                return GateResult.passed([{"check_id": "labels", "pass": True}])
            failed = GateResult.failed([{"check_id": "tester_found_no_wrong_label", "pass": False}])
            failed.step_retries = True
            return failed

    job = _new_job()
    with connect() as conn:
        engine.start_job(conn, job)
    _run(job, _defs(s2=Progressing("2")))
    assert _steps(job)["2"][:2] == ("passed", 3)
    assert _escalations(job) == []


@pytest.mark.parametrize("key", ["6", "8"])
def test_steps_6_and_8_have_no_retries(key: str) -> None:
    job = _new_job()
    with connect() as conn:
        engine.start_job(conn, job)
    _run(job, _defs(**{f"s{key}": FakeStep(key, ["fail:bug", "pass"])}))
    assert _steps(job)[key][:2] == ("escalated", 1)
    assert _escalations(job)[0][1] == "stop_failure"


def test_a_bug_failure_escalates_at_once_on_any_step() -> None:
    """D92: a gate that reports a bug-class failure (GateResult.bug) is never retried, on any step or sub-step."""
    class BugStep(FakeStep):
        def gate(self, ctx: StepCtx) -> GateResult:
            self.calls += 1
            return GateResult.bug([{"check_id": "engines_agree", "pass": False, "note": "planted bug"}])

    job = _new_job()
    with connect() as conn:
        engine.start_job(conn, job)
    _run(job, _defs(s10c=BugStep("10c")))
    assert _steps(job)["10c"] == ("escalated", 1, 3)
    assert _escalations(job)[0][:2] == ("10c", "stop_failure")


def test_steps_12_and_13_share_two_tries() -> None:
    job = _new_job()
    with connect() as conn:
        engine.start_job(conn, job)
    _run(job, _defs(s13=FakeStep("13", ["fail:a", "fail:b", "pass"])))
    steps = _steps(job)
    assert steps["12"][1] == 2                      # step 13's failure sent the job back to step 12 once
    assert steps["13"][0] == "escalated"
    assert _escalations(job)[0][:2] == ("13", "retry_limit")


# --- task-driven steps -------------------------------------------------------------------------------------

def _tasks(job_id: str, step: int) -> list[tuple]:
    with connect() as conn:
        return conn.execute("SELECT id::text, status::text FROM tasks WHERE job_id = %s AND step_no = %s ORDER BY created_at",
                            (job_id, step)).fetchall()


def test_a_step_with_ai_work_waits_then_gates_when_submitted() -> None:
    job = _new_job()
    with connect() as conn:
        engine.start_job(conn, job)
    defs = _defs(s2=FakeStep("2", ["pass"], tasks=2))
    _run(job, defs)
    assert _steps(job)["2"][0] == "waiting_ai"            # queued, nobody has claimed it
    assert _job(job)[0] == "waiting_ai"
    tasks = _tasks(job, 2)
    assert len(tasks) == 2
    with connect() as conn:
        conn.execute("UPDATE tasks SET status = 'submitted' WHERE id = %s", (tasks[0][0],))
    _run(job, defs)
    assert _steps(job)["2"][0] == "waiting_ai"            # one task still open: no gate yet
    with connect() as conn:
        conn.execute("UPDATE tasks SET status = 'submitted' WHERE id = %s", (tasks[1][0],))
    _run(job, defs)
    assert _steps(job)["2"][0] == "passed"


def test_a_rejected_submission_is_a_failed_try() -> None:
    job = _new_job()
    with connect() as conn:
        engine.start_job(conn, job)
    defs = _defs(s2=FakeStep("2", ["pass"], tasks=1))
    _run(job, defs)
    first = _tasks(job, 2)[0][0]
    with connect() as conn:
        conn.execute("UPDATE tasks SET status = 'rejected' WHERE id = %s", (first,))
    _run(job, defs)
    steps = _steps(job)
    assert steps["2"][:2] == ("waiting_ai", 2)            # attempt 2 posted fresh work
    tasks = _tasks(job, 2)
    assert len(tasks) == 2 and tasks[1][1] == "queued"
    with connect() as conn:
        checks = conn.execute("""SELECT g.checks FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                                 WHERE s.job_id = %s AND s.step_no = 2 AND g.attempt = 1""", (job,)).fetchone()[0]
    assert checks[0]["check_id"] == "submission_rejected"


def test_a_step_without_a_definition_stays_ready_and_says_so() -> None:
    job = _new_job()
    with connect() as conn:
        engine.start_job(conn, job)
    defs = _defs()
    del defs["3"]
    _run(job, defs)
    assert _steps(job)["3"][0] == "ready"
    with connect() as conn:
        report = engine.status(conn, job, defs)
    assert report["blocked"] == [{"step": "3", "why": "not built yet"}]


# --- a person's send-back (04 §3.18) -------------------------------------------------------------------------

def test_send_back_grants_one_more_try() -> None:
    job = _new_job()
    with connect() as conn:
        engine.start_job(conn, job)
    defs = _defs(s2=FakeStep("2", ["fail:a", "fail:b", "fail:c", "pass"]))
    _run(job, defs)
    with connect() as conn:
        esc = conn.execute("SELECT id FROM escalations WHERE job_id = %s AND closed_at IS NULL", (job,)).fetchone()[0]
        engine.decide_escalation(conn, str(esc), decided_by=mock.ANALYST_ID, kind="send_back", via="web")
    _run(job, defs)
    steps = _steps(job)
    assert steps["2"] == ("passed", 4, 4)
    assert _escalations(job) == []
    with connect() as conn:
        assert conn.execute("SELECT kind FROM human_decisions WHERE job_id = %s", (job,)).fetchall() == [("send_back",)]


def test_a_decision_recorded_on_the_web_is_applied_by_the_engine() -> None:
    """The web role may record a decision but not write job_steps (02 §5.3): the step waits until the engine's tick
    applies it, then runs again exactly as after a decision made through chat."""
    job = _new_job()
    with connect() as conn:
        engine.start_job(conn, job)
    defs = _defs(s2=FakeStep("2", ["fail:a", "fail:b", "fail:c", "pass"]))
    _run(job, defs)
    with connect() as conn:
        esc = conn.execute("SELECT id FROM escalations WHERE job_id = %s AND closed_at IS NULL", (job,)).fetchone()[0]
        engine.decide_escalation(conn, str(esc), decided_by=mock.ANALYST_ID, kind="send_back", via="web", apply=False)
    assert _steps(job)["2"][0] == "escalated"                 # recorded, not applied
    _run(job, defs)
    assert _steps(job)["2"] == ("passed", 4, 4)
    with connect() as conn:                                   # applied once: nothing is left to apply
        assert engine.apply_decided(conn, job) == []


def test_only_offered_choices_are_accepted() -> None:
    job = _new_job()
    with connect() as conn:
        engine.start_job(conn, job)
    _run(job, _defs(s2=FakeStep("2", ["fail:a", "fail:b", "fail:c"])))
    with connect() as conn:
        esc = conn.execute("SELECT id FROM escalations WHERE job_id = %s", (job,)).fetchone()[0]
        with pytest.raises(engine.TivorError) as err:
            engine.decide_escalation(conn, str(esc), decided_by=mock.ANALYST_ID, kind="mark_unproven", via="web")
    assert err.value.reason == "SCHEMA"


def test_every_transition_is_audited() -> None:
    job = _new_job()
    with connect() as conn:
        engine.start_job(conn, job)
    _run(job, _defs())
    with connect() as conn:
        n = conn.execute("SELECT count(*) FROM audit_events WHERE job_id = %s AND action LIKE 'step.%%'",
                         (job,)).fetchone()[0]
    assert n >= len(ALL_KEYS) * 2                       # at least ready and passed per step


# --- per-file steps (04 §2.1: steps 1, 3, 4 and 5 have one row per file) ------------------------------------

def add_file(job_id: str, name: str = "bank_statement_dec.csv", fmt: str = "csv", status: str = "fingerprinted") -> str:
    """A synthetic file row (no bytes needed by the engine)."""
    import hashlib

    with connect() as conn:
        return str(conn.execute(
            """INSERT INTO files (job_id, client_id, source_type, format, original_name_enc, sha256, size_bytes,
                                  original_ext, status, via)
               SELECT %s, client_id, 'export', %s::format_t, %s, %s, 100, %s, %s, 'web' FROM jobs WHERE id = %s
               RETURNING id""",
            (job_id, fmt, name.encode(), hashlib.sha256(f"{job_id}{name}".encode()).digest(), "." + fmt, status,
             job_id)).fetchone()[0])


@dataclass
class PerFileStep(FakeStep):
    per_file: bool = True
    scripts: dict = field(default_factory=dict)               # file_id -> script
    calls_by_file: dict = field(default_factory=dict)

    def gate(self, ctx: StepCtx) -> GateResult:
        file_id = ctx.step["file_id"]
        script = self.scripts.get(file_id, ["pass"])
        n = self.calls_by_file.get(file_id, 0)
        self.calls_by_file[file_id] = n + 1
        outcome = script[min(n, len(script) - 1)]
        if outcome == "pass":
            return GateResult.passed([{"check_id": "fake", "pass": True}])
        if outcome.startswith("blocked:"):
            return GateResult.blocked(outcome.split(":", 1)[1])
        return GateResult.failed([{"check_id": outcome.split(":", 1)[1], "pass": False}])


def _file_rows(job_id: str, step: int) -> dict[str, tuple]:
    with connect() as conn:
        return {r[0]: (r[1], r[2]) for r in conn.execute(
            "SELECT file_id::text, status::text, attempt FROM job_steps WHERE job_id = %s AND step_no = %s AND file_id IS NOT NULL",
            (job_id, step)).fetchall()}


def test_a_per_file_step_opens_one_row_per_file_and_passes_when_all_do() -> None:
    job = _new_job()
    a, b = add_file(job, "a.csv"), add_file(job, "b.xlsx", "xlsx")
    add_file(job, "photo.jpg", "image", status="accepted_not_read")          # scans are stored, never read
    with connect() as conn:
        engine.start_job(conn, job)
    _run(job, _defs(s3=PerFileStep("3", scripts={b: ["fail:x", "pass"]})))
    rows = _file_rows(job, 3)
    assert rows == {a: ("passed", 1), b: ("passed", 2)}
    assert _steps(job)["3"][0] == "passed" and _steps(job)["4"][0] == "passed"


def test_a_failing_file_escalates_and_can_be_left_out() -> None:
    job = _new_job()
    a, b = add_file(job, "a.csv"), add_file(job, "b.csv")
    with connect() as conn:
        engine.start_job(conn, job)
    defs = _defs(s3=PerFileStep("3", scripts={b: ["fail:x", "fail:y", "fail:z"]}))
    _run(job, defs)
    assert _file_rows(job, 3)[b] == ("escalated", 3)
    assert _steps(job)["3"][0] == "working" and _steps(job)["4"][0] == "locked"
    assert _job(job)[0] == "escalated"
    esc = _escalations(job)
    assert esc[0][1:] == ("retry_limit", ["send_back", "map_columns", "exclude_file", "mark_unproven"])  # step 3: hand map too
    with connect() as conn:
        esc_id = conn.execute("SELECT id FROM escalations WHERE job_id = %s AND closed_at IS NULL", (job,)).fetchone()[0]
        engine.decide_escalation(conn, str(esc_id), decided_by=mock.ANALYST_ID, kind="exclude_file", via="web",
                                 note="duplicate of a.csv")
    _run(job, defs)
    assert _file_rows(job, 3)[b][0] == "excluded"
    assert _steps(job)["3"][0] == "passed" and _steps(job)["4"][0] == "passed"


def test_a_file_left_out_at_one_step_is_not_read_at_the_next() -> None:
    """J-2026-11C2BC: a monthly-totals file left out at step 1 was given a reading plan at step 3 anyway."""
    job = _new_job()
    a, b, c = add_file(job, "a.csv"), add_file(job, "b.csv"), add_file(job, "c.csv")
    with connect() as conn:
        engine.start_job(conn, job)
    fail = ["fail:x", "fail:y", "fail:z"]
    defs = _defs(s3=PerFileStep("3", scripts={b: fail, c: fail}), s4=PerFileStep("4"))
    _run(job, defs)
    with connect() as conn:
        for (esc_id,) in conn.execute("SELECT id FROM escalations WHERE job_id = %s AND closed_at IS NULL",
                                      (job,)).fetchall():
            engine.decide_escalation(conn, str(esc_id), decided_by=mock.ANALYST_ID, kind="exclude_file", via="web",
                                     note="monthly totals, not transactions")
        conn.execute("""INSERT INTO job_steps (job_id, client_id, step_no, file_id, status, max_attempts)
                        SELECT %s, client_id, 4, %s, 'ready', 3 FROM jobs WHERE id = %s""", (job, c, job))
    _run(job, defs)
    # b gets no row and no work; c's row, opened before the decision (as in that job), closes as excluded
    assert _file_rows(job, 4) == {a: ("passed", 1), c: ("excluded", 0)}
    assert _steps(job)["4"][0] == "passed"


def test_blocked_waits_and_says_why() -> None:
    job = _new_job()
    a = add_file(job, "a.csv")
    with connect() as conn:
        engine.start_job(conn, job)
    defs = _defs(s3=PerFileStep("3", scripts={a: ["blocked:the reader for csv is not built yet"]}))
    _run(job, defs)
    assert _file_rows(job, 3)[a] == ("working", 1)
    assert _steps(job)["3"][0] == "working"
    with connect() as conn:
        report = engine.status(conn, job, defs)
    assert {"step": "3", "file_id": a, "why": "the reader for csv is not built yet"} in report["blocked"]
    with connect() as conn:
        assert conn.execute("SELECT count(*) FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id "
                            "WHERE s.file_id = %s", (a,)).fetchone()[0] == 0       # nothing passed or failed


@dataclass
class TwoPartStep(FakeStep):
    """Worker first; the tester is posted only once the worker's work is in (followups)."""
    def make_tasks(self, ctx):
        return [dict(kind="recipe", role_class="worker", input_slice_ids=[], prompt_id="recipe", prompt_version="v1",
                     schema_id="recipe", schema_version="v1", model_tier="judgment", priority=100)]

    def followups(self, ctx):
        if any(t["kind"] == "recipe_test" for t in ctx.tasks):
            return []
        return [dict(kind="recipe_test", role_class="tester", input_slice_ids=[], prompt_id="recipe_test",
                     prompt_version="v1", schema_id="test_findings", schema_version="v1", model_tier="standard",
                     priority=100, differ_session_from=[ctx.tasks[0]["id"]])]


def test_followup_work_is_posted_after_the_first_part() -> None:
    job = _new_job()
    with connect() as conn:
        engine.start_job(conn, job)
    defs = _defs(s2=TwoPartStep("2"))
    _run(job, defs)
    assert [t[1] for t in _tasks(job, 2)] == ["queued"]
    with connect() as conn:
        conn.execute("UPDATE tasks SET status = 'submitted' WHERE job_id = %s AND kind = 'recipe'", (job,))
    _run(job, defs)
    with connect() as conn:
        kinds = conn.execute("SELECT kind, status::text, differ_session_from::text[] FROM tasks WHERE job_id = %s "
                             "ORDER BY created_at", (job,)).fetchall()
    assert [k[0] for k in kinds] == ["recipe", "recipe_test"]
    assert kinds[1][2] == [_tasks(job, 2)[0][0]]
    assert _steps(job)["2"][0] == "waiting_ai"
    with connect() as conn:
        conn.execute("UPDATE tasks SET status = 'submitted' WHERE job_id = %s AND kind = 'recipe_test'", (job,))
    _run(job, defs)
    assert _steps(job)["2"][0] == "passed"


def test_a_job_that_disappears_mid_pass_never_stops_the_loop(monkeypatch) -> None:
    """The loop lists the active jobs, then ticks them one by one; a job deleted in between (another suite's clean-up)
    is skipped and the rest still tick. Found when one deleted job stopped the engine and `app.py live` with it."""
    from services.orchestrator import main

    job = _new_job()
    monkeypatch.setattr(main, "active_jobs", lambda conn: [str(uuid.uuid4()), job])
    assert main.tick_all() == 2
    assert _steps(job)["0"][0] != "locked"           # the real job behind the missing one still ticked


def test_w03_send_back_at_step_13_grants_one_more_try_on_the_shared_counter() -> None:
    """W-03 / 04 §2.4 (Task G): step 13's failures use step 12's two tries; at the limit a person's send-back grants
    one more try on that shared counter and the job goes back through step 12."""
    job = _new_job()
    with connect() as conn:
        engine.start_job(conn, job)
    defs = _defs(s13=FakeStep("13", ["fail:a", "fail:b", "pass"]))
    _run(job, defs)
    assert _steps(job)["13"][0] == "escalated" and _steps(job)["12"][1:] == (2, 2)
    with connect() as conn:
        esc = conn.execute("SELECT id FROM escalations WHERE job_id = %s AND closed_at IS NULL", (job,)).fetchone()[0]
        engine.decide_escalation(conn, str(esc), decided_by=mock.ANALYST_ID, kind="send_back", via="web")
    _run(job, defs)
    steps = _steps(job)
    assert steps["12"][1:] == (3, 3)                    # the extra try is on the step-12 row
    assert steps["13"][0] == "passed"
    with connect() as conn:
        assert conn.execute("SELECT kind FROM human_decisions WHERE job_id = %s", (job,)).fetchall() == [("send_back",)]
