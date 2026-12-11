"""The job engine (02 §9, 04 §2.1, §2.4): a strict foreman in plain code. It never calls an AI and never
decides by opinion.

    from services.orchestrator import engine
    engine.start_job(conn, job_id)              # one job_steps row per step and sub-step (safe to repeat)
    engine.tick(conn, job_id)                   # one pass: unlock, post work, gate, retry or escalate
    engine.decide_escalation(conn, esc_id, decided_by=..., kind="send_back", via="web")

Each step is a StepDef (02 §9.3): `make_tasks(ctx)` returns the AI work for one attempt (post_task arguments)
and `gate(ctx)` is a pure function of stored evidence that returns passed / failed / waiting_person. A step
with no definition yet stays `ready` and `status()` lists it as "not built yet"; nothing is passed by default.

Rules (04 §2.4, the only retry rule): 3 tries per step; steps 12 and 13 share one counter of 2 on the step-12
row (a step-13 failure sends the job back to step 12); steps 6 and 8 have 1 (a failure is a bug); the same
failing set twice in a row escalates at once; a rejected submission is a failed try; a person's send-back
grants one more try. Every transition is one transaction with an audit row and NOTIFY job_changed.

Re-runs (CLAUDE.md §9.2 item 93; services/orchestrator/rerun.py): a `stale` row returns to `ready` with attempt 0
and the next `run` once every step before it is done; tries count per EFM version (steps 9+ reset their tries when
the job's locked-numbers version changed); gate results are kept per run.
"""

from __future__ import annotations

import functools
import json
import logging
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from pg.audit import append
from pg.core.errors import TivorError
from services.orchestrator.models import tier_for
from services.orchestrator.queue import post_task

REPO = Path(__file__).resolve().parents[2]
log = logging.getLogger(__name__)
CRASH_LIMIT = 3          # crashes in a row on one step before it is escalated instead of retried every tick
_CRASHES: dict[str, int] = {}

ORDER = ["0", "1", "2", "3", "4", "5", "6", "7", "8", "8a", "9", "10", "10a", "10b", "10c", "11", "12", "12b", "13",
         "14", "15"]     # 8a: sub-step "Match review" (owner decision 18; spec C7 #29 §3; harshan, 8a.7)
PREREQS: dict[str, list[str]] = {
    # 3, 4 and 5 are the three parts of one step, "Read the file" (owner, 2026-12-08): they open together and each
    # file's row waits only for the part before it OF THE SAME FILE (read_step / gate_step gates), never for other files
    # 0, 1 and 2 are the three parts of one step, "Start the job" (owner, 2026-12-09): scope opens beside intake and
    # starts once every file received so far is identified (scope_step.files_ready); one person click then says
    # "all the files are in" and confirms the scope together (scope_step.confirm_apply)
    "0": [], "1": ["0"], "2": ["0"], "3": ["1", "2"], "4": ["1", "2"], "5": ["1", "2"], "6": ["3", "4", "5"],
    "7": ["6"], "8": ["7"],
    # 9 (questions) is an add-on beside 10, not before it (owner, 2026-10-29)
    "8a": ["8"], "9": ["8", "8a"], "10": ["8", "8a"], "10a": ["10"], "10b": ["10"], "10c": ["10"], "11": ["10"],
    "12": ["11", "10a", "10b", "10c"],                 # 10c feeds dashboard block 5b and playbook section 2a
    # 13, 14 and 15 are the three parts of one step, "Deliver" (owner, 2026-12-09): 15 opens with sign-off so the
    # client email is drafted while the reviewer looks; it publishes only once a valid approval exists (ship_step)
    "12b": ["12"], "13": ["12b"], "14": ["13"], "15": ["13"],
}
BEFORE_CLOCK = {"0", "1", "2"}                  # CLAUDE.md §9.2 item 94; 2: scope runs before the clock (2026-12-09)
ONE_TRY = {"6", "8"}
DONE = {"passed", "passed_marked", "skipped"}
FILE_DONE = DONE | {"excluded", "excluded_unproven"}      # a per-file step's job row passes when every file is here
STAGE = {**{k: 0 for k in ("0", "1", "2")},                                  # 01 Intake and scope
         **{k: 1 for k in ("3", "4", "5", "6")},                             # 02 Read, verify and lock (gate 1)
         **{k: 2 for k in ("7", "8", "8a")},                                 # 03 Build financial model (gate 2)
         **{k: 3 for k in ("9", "10", "10a", "10b", "10c", "11", "12", "12b")},   # 04 Diagnose and produce (gate 3)
         **{k: 4 for k in ("13", "14", "15")}}                               # 05 Review and publish (gate 4)
ACTIVE_JOB = ("waiting_files", "running", "waiting_ai", "waiting_human", "escalated", "in_review",
              "approved", "shipping")


# --- the step contract (02 §9.3) ------------------------------------------------------------------------

@dataclass
class GateResult:
    outcome: str                                  # passed | failed | waiting_person | blocked | skipped
    checks: list[dict] = field(default_factory=list)
    note: str = ""
    is_bug: bool = False                          # a failure that is a bug: escalated at once, never retried
    # The step itself judged that another try can help (step 7 compares its whole failing set, including which names
    # are wrong, and writes the card when it stops): the engine does not call the same check names "stagnation".
    step_retries: bool = False

    @classmethod
    def passed(cls, checks: list[dict]) -> "GateResult":
        return cls("passed", checks)

    @classmethod
    def failed(cls, checks: list[dict]) -> "GateResult":
        return cls("failed", checks)

    @classmethod
    def bug(cls, checks: list[dict]) -> "GateResult":
        """A failure that is a bug, not a bad try (04 §2.4; e.g. G-F9 engines differ): on any step or sub-step the
        engine escalates at once (stop_failure, as steps 6 and 8 always do) and grants no retry (D92)."""
        return cls("failed", checks, is_bug=True)

    @classmethod
    def needs_person(cls, checks: list[dict]) -> "GateResult":
        """A failure no other try can fix, because the file itself is the cause (e.g. totals per month, not one
        transaction per row): escalated at once like a bug, so the person's card (leave the file out, mark it
        couldn't verify) comes up now instead of after every retry fails the same way."""
        return cls("failed", checks, is_bug=True)

    @classmethod
    def waiting_person(cls, note: str) -> "GateResult":
        return cls("waiting_person", [], note)

    @classmethod
    def sent_back(cls, checks: list[dict], note: str) -> "GateResult":
        """The step already marked an earlier part stale (rerun.mark_stale) to fix the cause of its failure: the
        gate is recorded as failed, the row stays stale and re-runs after that part. Not a try of this row."""
        return cls("sent_back", checks, note)

    @classmethod
    def blocked(cls, note: str) -> "GateResult":
        """A part this step needs is not built or not ready: the row waits and says why. Never a pass."""
        return cls("blocked", [], note)

    @classmethod
    def skipped(cls, note: str) -> "GateResult":
        """Only where 04 §2.1 allows it (e.g. step 3 for a format with a saved template)."""
        return cls("skipped", [], note)


@dataclass
class StepCtx:
    conn: Any
    job: dict
    step: dict
    tasks: list[dict]                             # the AI work of this attempt
    settings: dict


class StepDef(Protocol):
    """Required: key, make_tasks, gate. Optional: `per_file = True` (one row per file, steps 1, 3, 4, 5) with
    `files(ctx)`; `followups(ctx)` returns more AI work once this try's work is in (e.g. a tester posted only
    after the worker's output passed code's checks), or [] to go to the gate; `before_tick(conn, job, steps)` runs
    once per tick before the unlock pass and returns True when it changed rows (step 14 applies a web send-back)."""
    key: str

    def make_tasks(self, ctx: StepCtx) -> list[dict]: ...

    def gate(self, ctx: StepCtx) -> GateResult: ...


def default_files(conn, job_id: str) -> list[str]:
    """Files a per-file step reads: every file of the job except excluded ones, scans (stored, not read) and files a
    person left out at an earlier step (its row there is excluded or marked couldn't verify)."""
    left_out = left_out_files(conn, job_id)
    return [r[0] for r in conn.execute(
        """SELECT id::text FROM files WHERE job_id = %s AND status NOT IN ('excluded', 'accepted_not_read')
           ORDER BY uploaded_at, id""", (job_id,)).fetchall() if r[0] not in left_out]


def left_out_files(conn, job_id: str) -> set[str]:
    """Files a person's decision took out of the job at some per-file step (04 §3.18 exclude_file, mark_unproven)."""
    return {r[0] for r in conn.execute(
        """SELECT DISTINCT file_id::text FROM job_steps WHERE job_id = %s AND file_id IS NOT NULL
             AND status IN ('excluded', 'excluded_unproven')""", (job_id,)).fetchall()}


def default_defs() -> dict[str, StepDef]:
    """The step definitions built so far (each owner adds theirs in services/orchestrator/steps/)."""
    from services.orchestrator.steps_registry import STEP_DEFS
    return STEP_DEFS


@functools.lru_cache(maxsize=1)
def code_version() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True,
                             timeout=10)
        return out.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def split_key(key: str) -> tuple[int, str | None]:
    return (int(key[:-1]), key[-1]) if key[-1].isalpha() else (int(key), None)


# --- loading ----------------------------------------------------------------------------------------------

def _job(conn, job_id: str) -> dict:
    row = conn.execute(
        """SELECT id::text, client_id::text, owner_id::text, status::text, clock_started_at, settings_snapshot
           FROM jobs WHERE id = %s""", (job_id,)).fetchone()
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That job was not found.", "Check the job code.")
    keys = ("id", "client_id", "owner_id", "status", "clock_started_at", "settings")
    job = dict(zip(keys, row))
    job["settings"] = job["settings"] or {}
    return job


_ROW = """SELECT id::text, step_no, sub_step, status::text, attempt, max_attempts, started_at, file_id::text,
                 escalation_note, run, rerun_reason, efm_version FROM job_steps"""


def _row(r) -> dict:
    return {"id": r[0], "key": f"{r[1]}{r[2] or ''}", "status": r[3], "attempt": r[4], "max_attempts": r[5],
            "started_at": r[6], "file_id": r[7], "note": r[8], "run": r[9], "rerun_reason": r[10],
            "efm_version": r[11]}


def _steps(conn, job_id: str) -> dict[str, dict]:
    rows = conn.execute(_ROW + " WHERE job_id = %s AND file_id IS NULL AND area_key IS NULL", (job_id,)).fetchall()
    return {_row(r)["key"]: _row(r) for r in rows}


def _file_rows(conn, job_id: str, step_no: int) -> list[dict]:
    rows = conn.execute(_ROW + " WHERE job_id = %s AND step_no = %s AND file_id IS NOT NULL ORDER BY id",
                        (job_id, step_no)).fetchall()
    return [_row(r) for r in rows]


def _attempt_tasks(conn, step: dict) -> list[dict]:
    if step["started_at"] is None:
        return []
    rows = conn.execute(
        """SELECT id::text, kind, role_class, status::text FROM tasks
           WHERE job_step_id = %s AND created_at >= %s ORDER BY created_at, id""",
        (step["id"], step["started_at"])).fetchall()
    return [{"id": r[0], "kind": r[1], "role_class": r[2], "status": r[3]} for r in rows]


# --- transitions ------------------------------------------------------------------------------------------

def _set(conn, job: dict, step: dict, status: str, reason: str = "", **cols: Any) -> None:
    sets = ["status = %s"] + [f"{c} = %s" for c in cols]
    conn.execute(f"UPDATE job_steps SET {', '.join(sets)} WHERE id = %s", (status, *cols.values(), step["id"]))
    step["status"] = status
    step.update(cols)
    append(conn, actor_kind="code", channel="code", action=f"step.{status}", outcome="ok", job_id=job["id"],
           client_id=job["client_id"], attempt=step["attempt"], reason=f"step {step['key']}" + (f": {reason}" if reason else ""))
    conn.execute("SELECT pg_notify('job_changed', %s)", (job["id"],))


def start_job(conn, job_id: str) -> None:
    job = _job(conn, job_id)
    limits = job["settings"].get("retry_limit", {})
    default, write = int(limits.get("default", 3)), int(limits.get("write", 2))
    for key in ORDER:
        step_no, sub = split_key(key)
        max_attempts = 1 if key in ONE_TRY else write if key == "12" else default
        conn.execute(
            """INSERT INTO job_steps (job_id, client_id, step_no, sub_step, status, max_attempts)
               VALUES (%s, %s, %s, %s, 'locked', %s)
               ON CONFLICT (job_id, step_no, sub_step, file_id, area_key) DO NOTHING""",
            (job_id, job["client_id"], step_no, sub, max_attempts))
    # The job's own record of the metric registry it runs with, worked out from the registry files when it starts
    # (owner, 2026-11-12). Recorded once and never overwritten; never copied from a model. The analysis input gate
    # compares it with the registry each model records (pg.analysis.input_gate, REGISTRY_UNKNOWN / REGISTRY_MISMATCH).
    from pg.core.registry import metric_registry_sha
    conn.execute("UPDATE jobs SET registry_sha = %s WHERE id = %s AND registry_sha IS NULL",
                 (metric_registry_sha(), job_id))


def tick(conn, job_id: str, defs: dict[str, StepDef] | None = None) -> bool:
    """One pass over one job. Returns True when anything changed (call again until it returns False).

    The pass's audit rows are written at its end, just before the caller commits (pg.audit.deferred), so the
    chain lock every audit write needs is not held while the pass does slow work (2026-12-01)."""
    from pg.audit import deferred
    with deferred(conn):
        return _tick(conn, job_id, defs)


def _tick(conn, job_id: str, defs: dict[str, StepDef] | None) -> bool:
    defs = default_defs() if defs is None else defs
    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"job:{job_id}",))
    job = _job(conn, job_id)
    if job["status"] not in ACTIVE_JOB:
        return False
    steps = _steps(conn, job_id)
    if not steps:
        return False
    changed = False
    from services.orchestrator.reruns import after_changes   # decision 9: late or changed answers (steps 7, 8, 8a)
    changed |= after_changes(conn, job, steps)
    from services.orchestrator.answers import reopen_for_late_answers   # a matching answer after step 10 opened
    if reopen_for_late_answers(conn, job, steps):
        steps = _steps(conn, job_id)
        changed = True

    from services.orchestrator import rerun                   # 0. re-runs (item 93): late files, the switch, stale
    if rerun.watch(conn, job, steps, defs):
        steps = _steps(conn, job_id)
        changed = True
    changed |= rerun.revive(conn, job, steps)
    if apply_decided(conn, job_id):                           # a person's decision recorded on the web (02 §5.3)
        steps = _steps(conn, job_id)
        changed = True
    for defn in defs.values():                                # a step's own pre-pass (step 14: a web send-back)
        if hasattr(defn, "before_tick") and defn.before_tick(conn, job, steps):
            steps = _steps(conn, job_id)
            changed = True

    for key in ORDER:                                         # 1. unlock (W6, item 94)
        step = steps.get(key)
        if step is None or step["status"] != "locked":
            continue
        if key not in BEFORE_CLOCK and job["clock_started_at"] is None:
            continue
        if _prereqs_done(steps, key):
            if _before_open(conn, job, steps, key):        # code work that must finish first; the step stays locked
                changed = True
                continue
            _set(conn, job, step, "ready")
            changed = True

    for key in ORDER:                                         # 2. start work, then 3. evaluate
        step = steps.get(key)
        if step is None or key not in defs:
            continue
        try:                                                  # each step in its own savepoint: a crash undoes only
            with conn.transaction():                          # this step's work, never the whole pass
                if getattr(defs[key], "per_file", False):
                    changed |= _per_file(conn, job, steps, step, defs[key])
                else:
                    changed |= _run_row(conn, job, steps, step, defs[key])
            _CRASHES.pop(step["id"], None)
        except Exception as exc:                              # noqa: BLE001 - counted, then escalated with the error
            steps = _steps(conn, job_id)
            changed |= _crashed(conn, job, steps.get(key, step), exc)

    changed |= _job_status(conn, job, steps)
    return changed


def _crashed(conn, job: dict, step: dict, exc: Exception) -> bool:
    """A step's code raised. Retried on the next pass; after CRASH_LIMIT in a row the step is escalated with the
    error, so a job never loops on the same crash every tick. True = the step was escalated."""
    n = _CRASHES.get(step["id"], 0) + 1
    _CRASHES[step["id"]] = n
    log.exception("job %s step %s crashed (%d/%d)", job["id"], step["key"], n, CRASH_LIMIT)
    if n < CRASH_LIMIT or step["status"] == "escalated":
        return False
    _CRASHES.pop(step["id"], None)
    with conn.transaction():
        _escalate(conn, job, step, "stop_failure")
        conn.execute("UPDATE job_steps SET escalation_note = %s WHERE id = %s",
                     (f"code error: {type(exc).__name__}: {exc}"[:500], step["id"]))
    return True


def _before_open(conn, job: dict, steps: dict, key: str) -> bool:
    """Code work that must finish before a step opens. Step 10: a person's step-9 answers are applied and the model
    built again from them (02 §9.2; owner choice 2026-10-22: step 8 re-runs). True = something moved."""
    if key == "10":
        from services.orchestrator.answers import before_step10
        return before_step10(conn, job, steps)
    return False


def rerun(conn, job: dict, step: dict, reason: str) -> None:
    """CLAUDE.md §9.2 item 93: a step runs again for a reason (`answers_applied`, …) and its tries count afresh for
    the new model version. Try numbers keep counting (each try's gate result keeps its own number, as a person's
    send-back does); the row gets its full allowance again from where it stands."""
    limits = job["settings"].get("retry_limit", {})
    allowance = 1 if step["key"] in ONE_TRY else int(limits.get("write", 2)) if step["key"] == "12"         else int(limits.get("default", 3))
    conn.execute("""UPDATE job_steps SET max_attempts = attempt + %s, rerun_reason = %s, finished_at = NULL
                    WHERE id = %s""", (allowance, reason, step["id"]))
    step["max_attempts"] = step["attempt"] + allowance
    _set(conn, job, step, "ready", f"runs again: {reason.replace('_', ' ')}")


def _prereqs_done(steps: dict, key: str) -> bool:
    """Every step before `key` has passed (or is otherwise done): the same rule the unlock pass uses (W6)."""
    return all(steps[p]["status"] in DONE for p in PREREQS.get(key, ()) if p in steps)


def _run_row(conn, job: dict, steps: dict, step: dict, defn: StepDef) -> bool:
    changed = False
    # W6, stages lock in order: a try never starts while a step before it is not done. A person's "Try again"
    # (`retrying`) used to start at once even with earlier steps stale after a late file, so the try ran on inputs
    # that were still changing and failed (job J-2026-AFD31D, 2026-11-12). It now waits for them.
    if step["status"] in ("ready", "retrying") and _prereqs_done(steps, step["key"]):
        _start_attempt(conn, job, step, defn)
        changed = True
    if step["status"] in ("working", "waiting_ai", "waiting_person"):
        changed |= _evaluate(conn, job, steps, step, defn)
    return changed


def _per_file(conn, job: dict, steps: dict, step: dict, defn: StepDef) -> bool:
    """The job row of a per-file step opens one row per file, then passes when every file row is done."""
    step_no, _ = split_key(step["key"])
    changed = False
    if step["status"] == "ready":
        ctx = StepCtx(conn, job, step, [], job["settings"])
        files = defn.files(ctx) if hasattr(defn, "files") else default_files(conn, job["id"])
        late = "late_file" if step.get("rerun_reason") == "late_file" else None    # rows opened for a late file
        for file_id in files:
            conn.execute(
                """INSERT INTO job_steps (job_id, client_id, step_no, file_id, status, max_attempts, rerun_reason)
                   VALUES (%s, %s, %s, %s, 'ready', %s, %s)
                   ON CONFLICT (job_id, step_no, sub_step, file_id, area_key) DO NOTHING""",
                (job["id"], job["client_id"], step_no, file_id, step["max_attempts"], late))
        step["attempt"] = 1
        conn.execute("UPDATE job_steps SET attempt = 1, started_at = now() WHERE id = %s", (step["id"],))
        _set(conn, job, step, "working", f"{len(files)} file(s)")
        changed = True
    if step["status"] != "working":
        return changed
    if getattr(defn, "open_new_files", False):                # step 1 runs as files arrive (item 94): a file that
        ctx = StepCtx(conn, job, step, [], job["settings"])   # came after the step opened gets its own row too
        files = defn.files(ctx) if hasattr(defn, "files") else default_files(conn, job["id"])
        for file_id in files:
            changed |= conn.execute(
                """INSERT INTO job_steps (job_id, client_id, step_no, file_id, status, max_attempts)
                   VALUES (%s, %s, %s, %s, 'ready', %s)
                   ON CONFLICT (job_id, step_no, sub_step, file_id, area_key) DO NOTHING""",
                (job["id"], job["client_id"], step_no, file_id, step["max_attempts"])).rowcount > 0
    rows = _file_rows(conn, job["id"], step_no)
    removed = {r[0] for r in conn.execute(                    # the job owner removed the file before the clock
        "SELECT id::text FROM files WHERE job_id = %s AND status = 'excluded'", (job["id"],)).fetchall()}
    left_out = left_out_files(conn, job["id"])
    for row in rows:
        if row["file_id"] in removed and row["status"] not in FILE_DONE:   # (pg_file_remove): its row is closed
            _set(conn, job, row, "excluded", "the file was removed from the job")
            changed = True
            continue
        if row["file_id"] in left_out and row["status"] not in FILE_DONE:   # left out at an earlier step: this row
            conn.execute("UPDATE tasks SET status = 'cancelled' WHERE job_step_id = %s AND status = 'queued'",
                         (row["id"],))                        # closes too, and its queued AI work is not done
            _set(conn, job, row, "excluded", "left out by a person at an earlier step")
            changed = True
            continue
        if row["status"] == "stale":                          # the job row is open, so the steps before are done
            from services.orchestrator.rerun import ready
            ready(conn, job, row, _set)
            changed = True
        changed |= _run_row(conn, job, steps, row, defn)
    if all(r["status"] in FILE_DONE for r in rows):
        summary = [{"check_id": f"file:{r['file_id']}", "pass": r["status"] in DONE, "note": r["status"]}
                   for r in rows]
        if hasattr(defn, "job_gate"):                         # checks across all the files (step 1: twins, gaps)
            result = defn.job_gate(StepCtx(conn, job, step, [], job["settings"]))
            if result.outcome != "passed":                    # the row stays open and says why; never a pass
                note = ("blocked: " if result.outcome == "blocked" else "") + (
                    result.note or "; ".join(c["note"] for c in result.checks if not c["pass"]))
                if step.get("note") != note:
                    _set(conn, job, step, "working", note, escalation_note=note)
                    step["note"] = note
                    changed = True
                return changed
            summary += result.checks
        _record_gate(conn, step, True, summary or [{"check_id": "no_files", "pass": True,
                                                   "note": "no readable file in this job"}])
        _set(conn, job, step, "passed", f"{len(rows)} file(s) done", escalation_note=None)
        changed = True
    return changed


def _efm_now(conn, job_id: str) -> int | None:
    row = conn.execute("""SELECT e.version FROM jobs j JOIN efm_versions e ON e.id = j.current_efm_id
                          WHERE j.id = %s""", (job_id,)).fetchone()
    return row[0] if row else None


def _start_attempt(conn, job: dict, step: dict, defn: StepDef) -> None:
    if split_key(step["key"])[0] >= 9:                        # steps 9+ read the locked model: tries per EFM version
        efm = _efm_now(conn, job["id"])
        if efm is not None and step.get("efm_version") not in (None, efm) and step["attempt"] > 0:
            append(conn, actor_kind="code", channel="code", action="step.tries_reset", outcome="ok", job_id=job["id"],
                   client_id=job["client_id"], attempt=step["attempt"],
                   reason=f"step {step['key']}: locked numbers v{efm} (was v{step['efm_version']}), tries start again")
            step["attempt"], step["run"] = 0, step.get("run", 0) + 1
        if efm is not None:
            step["efm_version"] = efm
    step["attempt"] += 1
    conn.execute("""UPDATE job_steps SET attempt = %s, run = %s, efm_version = %s, started_at = now(),
                           finished_at = NULL WHERE id = %s""",
                 (step["attempt"], step.get("run", 0), step.get("efm_version"), step["id"]))
    step["started_at"] = conn.execute("SELECT now()").fetchone()[0]
    ctx = StepCtx(conn, job, step, [], job["settings"])
    _posted_hook(ctx, defn, _post(conn, job, step, defn.make_tasks(ctx)))
    _set(conn, job, step, "working", f"try {step['attempt']}", escalation_note=None)
    step["note"] = None


def _posted_hook(ctx: StepCtx, defn: StepDef, task_ids: list[str]) -> None:
    """A step told which tasks its make_tasks just posted (read_step: reader B and part 1's plan writer run side by
    side, so each must differ from the other's session)."""
    if task_ids and hasattr(defn, "posted"):
        defn.posted(ctx, task_ids)


def _post(conn, job: dict, step: dict, specs: list[dict]) -> list[str]:
    step_no, sub = split_key(step["key"])
    posted: list[str] = []
    for spec in specs:
        for ref in ("differ_session_from", "prefer_other_person_from"):    # "@0" = the first task of this batch
            spec[ref] = [posted[int(r[1:])] if str(r).startswith("@") else r for r in spec.get(ref, ())]
        tier = tier_for(spec["kind"])                  # 03 §10.3: the tier is configuration (registry/models.yaml)
        if spec.setdefault("model_tier", tier) != tier:
            raise ValueError(f"task kind {spec['kind']!r} is {tier!r} in registry/models.yaml, "
                             f"not {spec['model_tier']!r}")
        posted.append(post_task(conn, job_id=job["id"], step_no=step_no, sub_step=sub,
                                file_id=step.get("file_id"), **spec))
    return posted


def _evaluate(conn, job: dict, steps: dict, step: dict, defn: StepDef) -> bool:
    tasks = _attempt_tasks(conn, step)
    rejected = [t for t in tasks if t["status"] == "rejected"]
    if rejected:
        checks = [{"check_id": "submission_rejected", "pass": False, "evidence_key": f"tasks/{t['id']}",
                   "note": f"{t['kind']} submission refused by the server checks"} for t in rejected]
        _record_gate(conn, step, False, checks)
        _fail(conn, job, steps, step, checks)
        return True
    open_tasks = [t for t in tasks if t["status"] in ("queued", "claimed")]
    if open_tasks:
        if hasattr(defn, "while_open"):                   # a step watching its open work; it never changes the row
            defn.while_open(StepCtx(conn, job, step, tasks, job["settings"]))   # (step 12: chain owner gone)
        wanted = "waiting_ai" if all(t["status"] == "queued" for t in open_tasks) else "working"
        if step["status"] != wanted:
            _set(conn, job, step, wanted)
            return True
        return False

    ctx = StepCtx(conn, job, step, tasks, job["settings"])
    if not tasks and (step.get("note") or "").startswith("blocked: "):
        late = defn.make_tasks(ctx)                       # the missing part may exist now: post this try's work
        if late:
            _posted_hook(ctx, defn, _post(conn, job, step, late))
            _set(conn, job, step, "waiting_ai", "the missing part is now available", escalation_note=None)
            step["note"] = None
            return True
    if hasattr(defn, "followups"):
        more = defn.followups(ctx)
        if more:
            _post(conn, job, step, more)
            _set(conn, job, step, "waiting_ai", "next part of this try")
            return True
    result = defn.gate(ctx)
    if result.outcome == "blocked":
        note = f"blocked: {result.note}"
        if step.get("note") != note or step["status"] != "working":
            _set(conn, job, step, "working", result.note, escalation_note=note)
            step["note"] = note
            return True
        return False
    if result.outcome == "skipped":          # a block it had before is over: it no longer reports as blocked
        _set(conn, job, step, "skipped", result.note, skip_reason=result.note, escalation_note=None)
        return True
    if result.outcome == "waiting_person":
        if step["status"] != "waiting_person":
            _set(conn, job, step, "waiting_person", result.note)
            return True
        return False
    _record_gate(conn, step, result.outcome == "passed", result.checks)
    if result.outcome == "sent_back":                   # the row is already stale: the part at fault re-runs first
        step["status"] = "stale"
        return True
    if result.outcome == "passed":
        _set(conn, job, step, "passed", f"try {step['attempt']}", escalation_note=None)
        conn.execute("UPDATE job_steps SET finished_at = now() WHERE id = %s", (step["id"],))
        if step["key"] == "5" and step.get("file_id") and step.get("rerun_reason") == "send_back":
            from services.orchestrator.rerun import refreeze_after_send_back
            refreeze_after_send_back(conn, job["id"])          # items 39, 93: re-freeze, later steps re-run
    else:
        _fail(conn, job, steps, step, result.checks, bug=result.is_bug, step_retries=result.step_retries)
    return True


def _record_gate(conn, step: dict, passed: bool, checks: list[dict]) -> None:
    conn.execute(
        """INSERT INTO gate_results (job_step_id, run, attempt, passed, checks, code_version)
           VALUES (%s, %s, %s, %s, %s::jsonb, %s)""",
        (step["id"], step.get("run", 0), step["attempt"], passed, json.dumps(checks, sort_keys=True), code_version()))


def _failing_set(conn, step_id: str, attempt: int, run: int = 0) -> list[str] | None:
    row = conn.execute("""SELECT passed, checks FROM gate_results
                          WHERE job_step_id = %s AND attempt = %s AND run = %s AND gate_key IS NULL""",
                       (step_id, attempt, run)).fetchone()
    if row is None or row[0]:
        return None
    return sorted(c["check_id"] for c in row[1] if not c.get("pass", False))


def _fail(conn, job: dict, steps: dict, step: dict, checks: list[dict], bug: bool = False,
          step_retries: bool = False) -> None:
    key = step["key"]
    if key in ONE_TRY or bug:
        return _escalate(conn, job, step, "stop_failure")
    now_set = sorted(c["check_id"] for c in checks if not c.get("pass", False))
    # J-2026-AFE04F (2026-11-07): step 7's try 2 had the same three failing checks as try 1 but fewer wrong names
    # (9 -> 6), so step 7 said "retrying"; this check name comparison called it stagnation and opened a card with no
    # names on it. A step that judges its own progress (step_retries) is not second-guessed here.
    if step["attempt"] >= 2 and not step_retries and \
            _failing_set(conn, step["id"], step["attempt"] - 1, step.get("run", 0)) == now_set:
        return _escalate(conn, job, step, "stagnation")
    failing = [c for c in checks if c.get("pass") is False]      # not-run checks (pass None) do not count
    if key == "13" and "12b" in steps and failing and all(c.get("send_to") == "12b" for c in failing):
        s12b = steps["12b"]                                   # caused by the dashboard spec: back to 12b, one of
        if s12b["attempt"] < s12b["max_attempts"]:            # its own tries (04 step 12b "Retries")
            _set(conn, job, step, "locked", "sent back to step 12b")
            _set(conn, job, s12b, "retrying", "final checks failed on the dashboard")
            return None
        return _escalate(conn, job, step, "retry_limit")
    if key == "13":                                           # shared counter on the step-12 row
        s12 = steps["12"]
        if s12["attempt"] < s12["max_attempts"]:
            _set(conn, job, step, "locked", "sent back to step 12")
            if "12b" in steps:
                _set(conn, job, steps["12b"], "locked", "sent back to step 12")
            _set(conn, job, s12, "retrying", "final checks failed")
            return None
        return _escalate(conn, job, step, "retry_limit")
    if step["attempt"] < step["max_attempts"]:
        _set(conn, job, step, "retrying", ", ".join(now_set))
        return None
    return _escalate(conn, job, step, "retry_limit")


WRITING_SEND_BACK_CAP = 2   # reshape R12-3 (owner 2026-12-08): "Try again" at steps 12/13 at most twice per job


def writing_send_backs(conn, job_id: str) -> int:
    """How many times a person chose "Try again" (send_back) on a step-12 or step-13 card of this job."""
    return conn.execute(
        """SELECT count(*) FROM escalations e JOIN human_decisions d ON d.id = e.decision_id
           JOIN job_steps s ON s.id = e.job_step_id
           WHERE e.job_id = %s AND s.step_no IN (12, 13) AND d.kind = 'send_back'""", (job_id,)).fetchone()[0]


def _escalate(conn, job: dict, step: dict, reason: str) -> None:
    file_row = conn.execute("SELECT file_id IS NOT NULL FROM job_steps WHERE id = %s", (step["id"],)).fetchone()[0]
    choices = ["send_back", "exclude_file", "mark_unproven"] if file_row else ["send_back"]
    if file_row and step["key"] == "3" and reason in ("retry_limit", "stagnation"):
        choices.insert(1, "map_columns")             # 04 §3 step 3: after 3 recipe tries, a person maps the columns
    if step["key"] == "8a":                          # spec C7 #29 §3.4 (approved 2026-10-22): the 04 §3.18 row for 8a
        choices = ["send_back", "leave_unmatched"]
    if step["key"] == "7":                           # 04 §3.18: step 7 offers the person's label queue or one more try
        choices = ["label_by_hand", "send_back"]
    if step["key"] in ("12", "13"):                  # 04 §3.18: the person edits the text (Task H, owner 2026-11-22)
        choices = ["edit_text", "send_back"]         # or one more try; reassign_writer goes through pg_task_reassign
        if writing_send_backs(conn, job["id"]) >= WRITING_SEND_BACK_CAP:
            choices = ["edit_text"]                  # reshape R12-3: after the cap the person finishes the text
    if step["key"] == "12b":                         # 04 §3.18 row 12b: the person takes the dashboard over and fixes
        choices = ["edit_dashboard", "send_back"]    # it in the editor (code re-checks every edit), or one more try
    if step["key"] == "1":                           # 04 §3.18: send back, the person's label, or leave the file out
        choices = ["send_back", "label_by_hand", "exclude_file"]
    if step["key"] == "6":                           # 04 §3.18: a failed freeze is a bug; the admin is told and the job
        choices = ["report_bug", "refreeze"]         # holds, or the numbers are locked again (freeze.redo)
        if refused_files(conn, step["id"]):          # the freeze refused files' readings: step 5 can read them again
            choices.append("send_back")
    conn.execute(
        """INSERT INTO escalations (job_id, client_id, job_step_id, reason, evidence_key, choices)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        (job["id"], job["client_id"], step["id"], reason, f"gate_results/{step['id']}/{step['attempt']}", choices))
    _set(conn, job, step, "escalated", reason, escalation_note=reason)


def _job_status(conn, job: dict, steps: dict) -> bool:
    statuses = {k: s["status"] for k, s in steps.items()}
    every = [r[0] for r in conn.execute("SELECT status::text FROM job_steps WHERE job_id = %s", (job["id"],))]
    if "escalated" in every:
        new = "escalated"
    elif statuses.get("15") in DONE:
        new = "delivered"
    elif statuses.get("13") in DONE and statuses.get("14") not in DONE:
        new = "in_review"
    elif job["clock_started_at"] is None:
        new = "waiting_files"
    elif "waiting_person" in every:
        new = "waiting_human"
    elif any(s in ("working", "testing", "gating") for s in every):
        new = "running"
    elif "waiting_ai" in every:
        new = "waiting_ai"
    else:
        new = "running"
    first_open = next((k for k in ORDER if k in statuses and statuses[k] not in DONE), None)
    stage = STAGE[first_open] if first_open else 4
    row = conn.execute("SELECT status::text, stage FROM jobs WHERE id = %s", (job["id"],)).fetchone()
    _ai_wait_clock(conn, job["id"], new)
    if row == (new, stage):
        return False
    conn.execute(
        """UPDATE jobs SET status = %s, stage = %s,
                  delivered_at = CASE WHEN %s = 'delivered' THEN coalesce(delivered_at, now()) END,
                  clock_stopped_at = CASE WHEN %s = 'delivered' THEN coalesce(clock_stopped_at, now())
                                          ELSE clock_stopped_at END
           WHERE id = %s""", (new, stage, new, new, job["id"]))
    if row[0] != new:
        append(conn, actor_kind="code", channel="code", action=f"job.{new}", outcome="ok", job_id=job["id"],
               client_id=job["client_id"])
    job["status"] = new
    return row[0] != new


def _ai_wait_clock(conn, job_id: str, new: str) -> None:
    """AI-wait minutes on the job clock (02 §9.3): a wait opens when the job enters `waiting_ai` and closes when
    it leaves, at the moment the first waiting piece of work was claimed (a live lease claimed since the wait began),
    else now. The exact total is kept in seconds; `ai_wait_minutes` follows it."""
    since = conn.execute("SELECT waiting_ai_since FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
    if new == "waiting_ai":
        if since is None:
            conn.execute("UPDATE jobs SET waiting_ai_since = now() WHERE id = %s", (job_id,))
        return
    if since is None:
        return
    conn.execute(
        """UPDATE jobs j SET ai_wait_seconds = j.ai_wait_seconds + w.secs,
                             ai_wait_minutes = (j.ai_wait_seconds + w.secs) / 60,
                             waiting_ai_since = NULL
           FROM (SELECT greatest(0, floor(extract(epoch FROM coalesce(
                          (SELECT min(l.claimed_at) FROM leases l JOIN tasks t ON t.id = l.task_id
                            WHERE t.job_id = %(job)s AND l.ended_at IS NULL AND l.claimed_at >= %(since)s),
                          now()) - %(since)s)))::int AS secs) w
           WHERE j.id = %(job)s""", {"job": job_id, "since": since})


# --- a person's decision on an escalation (04 §3.18) ----------------------------------------------------

def decide_escalation(conn, escalation_id: str, *, decided_by: str, kind: str, via: str, note: str = "",
                      extra: dict | None = None, audit: bool = True, apply: bool = True) -> str:
    """`audit`: False when the caller writes the action's audit row itself (the web route's run_action).
    `apply`: False on a web connection. The web role may record the decision and close the card, but only the engine
    writes job_steps (0006, 02 §5.3): the next tick applies it (`apply_decided`), exactly as `apply` would now."""
    row = conn.execute(
        """SELECT e.job_id::text, e.job_step_id::text, e.choices, e.closed_at, s.step_no, s.sub_step
           FROM escalations e JOIN job_steps s ON s.id = e.job_step_id WHERE e.id = %s FOR UPDATE OF e""",
        (escalation_id,)).fetchone()
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That decision card was not found.", "Open the job again.")
    job_id, step_id, choices, closed_at, step_no, sub = row
    if closed_at is not None:
        raise TivorError("changed", "CHANGED", "Someone already decided this.", "Open the job again to see the result.")
    if kind not in choices:
        raise TivorError("invalid", "SCHEMA", "That choice is not offered for this step.",
                         f"Choose one of: {', '.join(choices)}.")
    job = _job(conn, job_id)
    roles = conn.execute("SELECT roles::text[] FROM users WHERE id = %s", (decided_by,)).fetchone()
    if roles is None or (decided_by != job["owner_id"] and "admin" not in roles[0]):
        raise TivorError("refused", "REFUSED_ROLE", "Only the job owner or an admin can decide this.",
                         "Ask the job owner or an admin.")
    if step_no == 7 and not sub:                     # 04 §3.18a, item 107: a choice against our recommendation needs
        rec = step7_card(conn, job_id).get("recommendation") or {}   # the person's reason (listed for sign-off)
        if rec.get("option") and kind != rec["option"] and not note.strip():
            raise TivorError("invalid", "SCHEMA", "Tell us why you chose differently.",
                             "Add a short reason, or choose our recommendation.")
        extra = dict(extra or {}, recommended=rec.get("option"),
                     followed=None if not rec.get("option") else kind == rec["option"])
    if kind == "label_by_hand" and step_no == 7:     # 04 §3.18 step 7 (owner 2026-10-27): the card's names go to the
        extra = dict(extra or {}, names=step7_card_names(conn, job_id))   # person on the next try
    payload = json.dumps({"escalation_id": escalation_id, "kind": kind, "note": note, **(extra or {})},
                         sort_keys=True).encode()
    decision_id = conn.execute(
        """INSERT INTO human_decisions (job_id, job_step_id, kind, payload_enc, decided_by, via)
           VALUES (%s, %s, %s, %s, %s, %s) RETURNING id""",
        (job_id, step_id, kind, payload, decided_by, via)).fetchone()[0]
    conn.execute("UPDATE escalations SET decision_id = %s, closed_at = now() WHERE id = %s",
                 (decision_id, escalation_id))
    if apply:
        apply_decision(conn, job, step_id, kind, note)
    else:
        conn.execute("SELECT pg_notify('job_changed', %s)", (job_id,))
    if audit:
        append(conn, actor_kind="person", channel=via if via in ("web", "mcp") else "web", action="escalation.decide",
               outcome="ok", user_id=decided_by, job_id=job_id, client_id=job["client_id"], reason=kind)
    return str(decision_id)


APPLIED_KINDS = ("send_back", "map_columns", "label_by_hand", "exclude_file", "mark_unproven", "refreeze",
                 "leave_unmatched", "edit_text", "edit_dashboard")   # the choices that change a step; report_bug holds
                                                                     # the job as it is


def refused_files(conn, step_id: str) -> list[str]:
    """The files whose readings step 6's latest try refused (freeze_step: the `freeze` check's evidence)."""
    row = conn.execute("""SELECT checks FROM gate_results WHERE job_step_id = %s ORDER BY decided_at DESC LIMIT 1""",
                       (step_id,)).fetchone()
    for c in (row[0] if row else None) or []:
        if c.get("check_id") == "freeze":
            return list((c.get("evidence") or {}).get("files") or [])
    return []


def apply_decision(conn, job: dict, step_id: str, kind: str, note: str = "") -> None:
    """What a person's decision does to the escalated step (04 §3.18). Engine connections only (it writes job_steps)."""
    steps = _steps(conn, job["id"])
    step = _row(conn.execute(_ROW + " WHERE id = %s", (step_id,)).fetchone())
    if kind == "send_back" and step["key"] == "6":   # the files the freeze refused go back to step 5 and are read
        from services.orchestrator.rerun import mark_stale   # again; when they pass, step 6 freezes again (items 39, 93)
        for file_id in refused_files(conn, step_id):
            mark_stale(conn, job["id"], from_step="5", through_step="5", file_id=file_id, reason="send_back")
        conn.execute("""UPDATE job_steps SET status = 'stale', rerun_reason = 'send_back', escalation_note = NULL
                        WHERE id = %s""", (step_id,))
        conn.execute("SELECT pg_notify('job_changed', %s)", (job["id"],))
    elif kind in ("send_back", "map_columns", "label_by_hand", "edit_text"):   # one more try: with the person's map,
        # the card's names in the person's label queue, or (edit_text, steps 12/13) the person's own text: step 12 then
        # waits for the person's sections instead of the writer's, and the try is granted, so it uses none of the 2
        if step["key"] == "13":                                # one more try on the shared counter
            s12 = steps["12"]
            conn.execute("UPDATE job_steps SET max_attempts = max_attempts + 1 WHERE id = %s", (s12["id"],))
            _set(conn, job, step, "locked", "send back granted")
            if "12b" in steps:
                _set(conn, job, steps["12b"], "locked", "send back granted")
            _set(conn, job, s12, "retrying", "send back granted")
        else:
            conn.execute("UPDATE job_steps SET max_attempts = max_attempts + 1 WHERE id = %s", (step_id,))
            if step["key"] == "5" and step["file_id"]:         # when it passes again: re-freeze (items 39, 93)
                _set(conn, job, step, "retrying", "send back granted", rerun_reason="send_back")
            else:
                _set(conn, job, step, "retrying", "send back granted")
    elif kind == "edit_dashboard":                   # 04 §3.18 row 12b, §2.1 "a person decides it": no new AI try;
        # the gate runs again on the latest page, every code check included, with the person's decision in place of
        # the separate check's open points (listed for sign-off); the editor then opens for the person's fixes
        conn.execute("UPDATE job_steps SET max_attempts = max_attempts + 1 WHERE id = %s", (step_id,))
        _set(conn, job, step, "retrying", "a person took the dashboard over")
    elif kind == "exclude_file":
        _set(conn, job, step, "excluded", note or "left out by a person")
    elif kind == "mark_unproven":
        _set(conn, job, step, "excluded_unproven", note or "marked couldn't verify by a person")
    elif kind == "refreeze":                         # 04 §3.18 step 6 / item 39: the person's decision locks the numbers
        rerun(conn, job, step, "refreeze")           # again: step 6 runs once more through its own gate (freeze.redo)
    elif kind == "leave_unmatched":                  # sub-step 8a (spec §3.4): every payment without an accepted
        _set(conn, job, step, "passed", note or "payments left unmatched by a person")   # proposal stays unmatched


def apply_decided(conn, job_id: str) -> list[str]:
    """Decisions recorded on the web (decide_escalation(apply=False), refreeze after report_bug) that the escalated
    step has not taken yet: the newest decision on each escalated row, made since its card opened, is applied now.
    Returns the decision kinds applied."""
    rows = conn.execute(
        """SELECT DISTINCT ON (s.id) s.id::text, d.kind, d.payload_enc
           FROM job_steps s
           JOIN human_decisions d ON d.job_step_id = s.id
           WHERE s.job_id = %s AND s.status = 'escalated'
             AND d.decided_at >= (SELECT max(e.opened_at) FROM escalations e WHERE e.job_step_id = s.id)
             AND NOT EXISTS (SELECT 1 FROM escalations e WHERE e.job_step_id = s.id AND e.closed_at IS NULL)
           ORDER BY s.id, d.decided_at DESC""", (job_id,)).fetchall()
    done = []
    for step_id, kind, payload in rows:
        if kind not in APPLIED_KINDS:
            continue
        try:
            note = json.loads(bytes(payload)).get("note") or ""
        except (ValueError, TypeError):
            note = ""
        apply_decision(conn, _job(conn, job_id), step_id, kind, note)
        done.append(kind)
    return done


def step7_card(conn, job_id: str) -> dict:
    """The step-7 escalation card (04 §3.18a) of the latest try, from its gate record in the job's files; {} if none."""
    from pg.core import canonical
    from pg.efm.verify import job_dir_of
    path = job_dir_of(conn, job_id) / "step7" / "gate.json"
    return (canonical.read(path).get("escalation") or {}) if path.exists() else {}


def step7_card_names(conn, job_id: str) -> list[str]:
    """The names a step-7 escalation card lists (owner 2026-10-27): split votes above the money threshold and the names
    the separate check found wrong."""
    subjects = step7_card(conn, job_id).get("subjects") or {}
    names = sorted(set(subjects.get("split_votes_above_threshold") or []) | set(subjects.get("wrong_label_names") or [])
                   | set(subjects.get("other_over_share_names") or []))   # the names behind too much `other`
    if not names:
        raise TivorError("invalid", "SCHEMA", "There are no names on this card to label by hand.",
                         "Choose send back instead.")
    return names


# --- what the job is waiting for ------------------------------------------------------------------------

def status(conn, job_id: str, defs: dict[str, StepDef] | None = None) -> dict:
    defs = default_defs() if defs is None else defs
    job = _job(conn, job_id)
    steps = _steps(conn, job_id)
    blocked = [{"step": k, "why": "not built yet"} for k in ORDER
               if k in steps and steps[k]["status"] == "ready" and k not in defs]
    for r in conn.execute(_ROW + " WHERE job_id = %s AND escalation_note LIKE 'blocked:%%' ORDER BY step_no, id",
                          (job_id,)).fetchall():
        row = _row(r)
        blocked.append({"step": row["key"], "file_id": row["file_id"], "why": row["note"][len("blocked: "):]})
    stale = [{"step": row["key"], "file_id": row["file_id"], "reason": row["rerun_reason"]}
             for row in map(_row, conn.execute(_ROW + """ WHERE job_id = %s AND status = 'stale'
                                                      ORDER BY step_no, sub_step NULLS FIRST, id""", (job_id,)))]
    return {"job": job["status"],
            "steps": [{"step": k, "status": steps[k]["status"], "attempt": steps[k]["attempt"],
                       "max_attempts": steps[k]["max_attempts"], "rerun_reason": steps[k]["rerun_reason"]}
                      for k in ORDER if k in steps],
            "blocked": blocked, "stale": stale}
