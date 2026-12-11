"""Re-running after changes: stale steps (CLAUDE.md §9.2 items 35, 39, 93, 110; 02 §9.2; 04 §10.4 rule 4, steps
10b and 10c).

A row that already ran on inputs that have since changed turns `stale` with a `rerun_reason`. The engine's tick
returns it to `ready` with attempt 0 (and a new `run` number) once every step before it is done again, and it
re-runs through its own StepDef and gate like any other try. Nothing here passes anything.

    from services.orchestrator import rerun
    rerun.mark_stale(conn, job_id, from_step="10", reason="efm_changed")   # the one primitive
    rerun.late_file_passed_step5(conn, job_id, file_id)    # step-5 gate, on a pass: re-freeze, then 6+ re-run
    rerun.efm_changed(conn, job_id, old_efm, new_efm)       # a new EFM version: 10+ only where a cited value changed
    rerun.check_every_number_on(conn, job_id)               # the switch went on: re-plan step 5 for unfinished files
    rerun.known_event_changed(conn, job_id)                 # #133 known event added or changed: 10c re-runs
    rerun.findings_changed(conn, job_id, finding_ids)       # step 11 changed findings: 10b re-runs if a solution cites one

The engine calls these itself: a late file (a readable file added after the clock started) is found on every tick
and its rows for steps 1-5 re-open; a person's send-back on a step-5 row re-freezes when that row passes again
(later steps stale, reason `refreeze`); the "check every number" switch turned on (audit row of
jobs.checkEveryNumber) re-plans step 5 for the files not yet passed.

Which reason: the cause. `late_file` for a late file's rows 1-5 and, once it passes step 5, for 6 onward ("re-run
for a late file"); `refreeze` for 6 onward after a send-back to step 5 passes again; `efm_changed`, `known_event`,
`finding_changed`, `check_every_number`, `send_back` as named.
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterable

from pg.audit import append
from services.orchestrator.engine import DONE, ORDER, PREREQS, default_files, split_key

REASONS = ("late_file", "send_back", "efm_changed", "refreeze", "check_every_number",   # 0001 (item 93, item 110)
           "known_event", "finding_changed", "answers_applied",
           "person_rerun",                                                                # 0030: app.py rerun
           "plan_a_fault", "plan_fault")      # 0042: "Read the file" part 3 sends a faulty reading plan back
RAN = ("working", "waiting_ai", "waiting_person", "testing", "gating", "passed", "passed_marked", "failed",
       "retrying")
# Not in RAN, so never marked: locked / ready (never ran), stale (already marked), skipped (not needed, with a reason),
# escalated (a person's open decision card stands), excluded / excluded_unproven (a person's decision on a file).
PER_FILE = ("1", "3", "4", "5")                  # CLAUDE.md §9.2 item 86
EVERYTHING = "*"                                  # changed_since's answer when it cannot tell what changed
CHECK_EVERY_NUMBER_ACTIONS = ("jobs.checkEveryNumber", "pg_job_check_every_number")


def _ancestors(key: str) -> set[str]:
    seen: set[str] = set()
    todo = list(PREREQS[key])
    while todo:
        k = todo.pop()
        if k not in seen:
            seen.add(k)
            todo.extend(PREREQS[k])
    return seen


ANCESTORS = {k: _ancestors(k) for k in ORDER}


def _client(conn, job_id: str) -> str:
    return str(conn.execute("SELECT client_id FROM jobs WHERE id = %s", (job_id,)).fetchone()[0])


# --- the hooks (safe defaults) --------------------------------------------------------------------------------

METRIC_REF = re.compile(r"m:[a-z0-9_]+@[A-Za-z0-9\-]+")
CITING_STEPS = ("10", "11", "12")                  # rows whose output is AI text that cites metric ids
FINDING_REF = re.compile(r"\bFND-\d+\b")


def _model(conn, job_id: str, version: int) -> dict | None:
    """One locked model version, opened as the analysis reads it; None when it is not on record or does not open."""
    from pg.analysis.input_gate import contract
    from pg.analysis.input_gate.evidence import _read

    row = conn.execute("""SELECT r2_key, client_id::text FROM efm_versions WHERE job_id = %s AND version = %s
                          ORDER BY built_at DESC LIMIT 1""", (job_id, version)).fetchone()
    if row is None:
        return None
    try:
        raw, _ = _read(row[0], conn, row[1])
        doc = contract.parse_strict(raw) if raw is not None else None
    except Exception:                                  # noqa: BLE001 - unreadable = "cannot tell what changed"
        return None
    return doc if isinstance(doc, dict) else None


def changed_since(conn, job_id: str, old_efm: int, new_efm: int) -> set[str]:
    """The metric ids (`m:<id>@<period>`) whose entry differs between two EFM versions (04 §10.4 rule 4: "code diff
    of the cited ids"; built 2026-11-27). Any difference in a metric's entry counts (value, status, tag, provenance),
    so a row is never kept on a value that moved. Answers {EVERYTHING} when either version cannot be read or any
    table differs (a table feeds findings that cite no metric id)."""
    old, new = _model(conn, job_id, old_efm), _model(conn, job_id, new_efm)
    if old is None or new is None:
        return {EVERYTHING}
    if json.dumps(old.get("tables"), sort_keys=True, default=str) != \
            json.dumps(new.get("tables"), sort_keys=True, default=str):
        return {EVERYTHING}
    a = {f"m:{m['id']}@{m['period']}": json.dumps(m, sort_keys=True, default=str) for m in old.get("metrics", [])}
    b = {f"m:{m['id']}@{m['period']}": json.dumps(m, sort_keys=True, default=str) for m in new.get("metrics", [])}
    return {k for k in set(a) | set(b) if a.get(k) != b.get(k)}


def cited_ids(conn, job_id: str, row: dict) -> set[str] | None:
    """Steps 10, 11 and 12 only: the metric ids a row's accepted AI work cites (`{{m:<id>@<period>}}` placeholders and metric evidence refs).
    None (= cites everything, so it goes stale on any change) when the row has no accepted work to read, or when the
    work cites a finding id: a finding can move without any metric id it names changing."""
    from services.orchestrator.queue.results import accepted_payload

    if row.get("key") not in CITING_STEPS:             # code there reads the whole model (radar candidates,
        return None                                    # forecasts, solutions, charts, checks): always re-run
    tasks = conn.execute("SELECT id::text FROM tasks WHERE job_step_id = %s", (row["id"],)).fetchall()
    cited: set[str] = set()
    read_any = False
    for (tid,) in tasks:
        payload = accepted_payload(conn, tid)
        if payload is None:
            continue
        read_any = True
        text = json.dumps(payload, default=str)
        if FINDING_REF.search(text):
            return None
        cited |= set(METRIC_REF.findall(text))
    return cited if read_any and cited else None


# --- the primitive ------------------------------------------------------------------------------------------

def mark_stale(conn, job_id: str, *, from_step: str, reason: str, file_id: str | None = None,
               only_if_changed: Iterable[str] | None = None, through_step: str | None = None) -> list[str]:
    """Mark every row of steps `from_step` .. `through_step` (default: the last step) that already ran as `stale`
    with `rerun_reason`. With `file_id` only the per-file steps 1, 3, 4, 5 count: that file's rows plus the job rows
    of those steps (which then re-open for the file); other files' rows are left alone. With `only_if_changed` (a
    set of changed ids) a row is marked only when `cited_ids` is unknown or meets the set. Rows that never ran,
    are already stale, were skipped, are escalated or were excluded by a person are left alone. Open work of a
    marked row is cancelled; each row gets an audit row; one NOTIFY job_changed. Returns the marked row ids."""
    if reason not in REASONS:
        raise ValueError(f"unknown rerun reason {reason!r}; one of {', '.join(REASONS)}")
    start = ORDER.index(from_step)
    end = ORDER.index(through_step) + 1 if through_step else len(ORDER)
    keys = set(ORDER[start:end])
    if file_id is not None:
        keys &= set(PER_FILE)
    changed = None if only_if_changed is None else set(only_if_changed)
    client_id = _client(conn, job_id)
    rows = conn.execute(
        """SELECT id::text, step_no, sub_step, file_id::text, area_key, status::text, attempt FROM job_steps
           WHERE job_id = %s AND status = ANY(%s::step_status_t[]) ORDER BY step_no, sub_step NULLS FIRST, id
           FOR UPDATE""", (job_id, list(RAN))).fetchall()
    marked: list[str] = []
    for r in rows:
        row = {"id": r[0], "key": f"{r[1]}{r[2] or ''}", "file_id": r[3], "area_key": r[4], "status": r[5],
               "attempt": r[6]}
        if row["key"] not in keys:
            continue
        if file_id is not None and row["file_id"] not in (None, file_id):
            continue
        if changed is not None and EVERYTHING not in changed:
            cited = cited_ids(conn, job_id, row)
            if cited is not None and not (set(cited) & changed):
                continue
        conn.execute("UPDATE job_steps SET status = 'stale', rerun_reason = %s, escalation_note = NULL WHERE id = %s",
                     (reason, row["id"]))
        conn.execute("UPDATE tasks SET status = 'cancelled' WHERE job_step_id = %s AND status = 'queued'", (row["id"],))
        where = f" file {row['file_id']}" if row["file_id"] else f" area {row['area_key']}" if row["area_key"] else ""
        append(conn, actor_kind="code", channel="code", action="step.stale", outcome="ok", job_id=job_id,
               client_id=client_id, attempt=row["attempt"],
               reason=f"step {row['key']}{where}: was {row['status']}, re-runs ({reason})")
        marked.append(row["id"])
    if marked:
        conn.execute("SELECT pg_notify('job_changed', %s)", (job_id,))
    return marked


def rerun_from(conn, job_id: str, from_step: str, through_step: str | None = None) -> list[str]:
    """A person re-runs a job from `from_step` (`python app.py rerun`). Escalated rows in the range have their open
    decision card closed and are marked stale too, then `mark_stale` marks every row that ran; the engine re-opens
    them in order with fresh tries. Earlier steps are untouched. Returns the marked row ids."""
    if from_step not in ORDER or (through_step is not None and through_step not in ORDER):
        raise ValueError(f"unknown step; one of {', '.join(ORDER)}")
    start = ORDER.index(from_step)
    end = ORDER.index(through_step) + 1 if through_step else len(ORDER)
    keys = set(ORDER[start:end])
    client_id = _client(conn, job_id)
    esc = [r for r in conn.execute(
        """SELECT id::text, step_no, sub_step, attempt FROM job_steps WHERE job_id = %s AND status = 'escalated'
           FOR UPDATE""", (job_id,)).fetchall() if f"{r[1]}{r[2] or ''}" in keys]
    for step_id, step_no, sub, attempt in esc:
        conn.execute("UPDATE escalations SET closed_at = now() WHERE job_step_id = %s AND closed_at IS NULL",
                     (step_id,))
        conn.execute("UPDATE job_steps SET status = 'stale', rerun_reason = 'person_rerun', escalation_note = NULL "
                     "WHERE id = %s", (step_id,))
        conn.execute("UPDATE tasks SET status = 'cancelled' WHERE job_step_id = %s AND status = 'queued'", (step_id,))
        append(conn, actor_kind="code", channel="code", action="step.stale", outcome="ok", job_id=job_id,
               client_id=client_id, attempt=attempt, reason=f"step {step_no}{sub or ''}: was escalated, re-runs (person_rerun)")
    marked = mark_stale(conn, job_id, from_step=from_step, through_step=through_step, reason="person_rerun")
    if esc and not marked:
        conn.execute("SELECT pg_notify('job_changed', %s)", (job_id,))
    return [r[0] for r in esc] + marked


# --- triggers ---------------------------------------------------------------------------------------------------

def late_file_passed_step5(conn, job_id: str, file_id: str) -> list[str]:
    """For the step-5 owner: call when a file's step-5 gate passes. If the file came in late (its rows for steps
    1-5 carry rerun_reason late_file), the freeze runs again automatically (item 39) and every later step that
    already ran re-runs through its gate (item 35). A file that was not late: nothing happens. Returns marked ids."""
    late = conn.execute(
        """SELECT 1 FROM job_steps WHERE job_id = %s AND file_id = %s AND step_no <= 5 AND rerun_reason = 'late_file'
           LIMIT 1""", (job_id, file_id)).fetchone()
    if late is None:
        return []
    return mark_stale(conn, job_id, from_step="6", reason="late_file")


def refreeze_after_send_back(conn, job_id: str) -> list[str]:
    """A send-back to step 5 passed again: re-freeze automatically (item 39) and re-run every later step (item 93)."""
    return mark_stale(conn, job_id, from_step="6", reason="refreeze")


def efm_changed(conn, job_id: str, old_efm: int, new_efm: int) -> list[str]:
    """A new EFM version (an answer, a re-label, a repair; 04 §10.4 rule 4): step 10 onward goes stale only where a
    cited metric or finding changed value; every other row that ran is reused and records the version it was
    checked against. Uses `changed_since` (safe default: everything changed)."""
    changed = changed_since(conn, job_id, old_efm, new_efm)
    marked = mark_stale(conn, job_id, from_step="10", reason="efm_changed", only_if_changed=changed)
    conn.execute(
        """UPDATE job_steps SET efm_version = %s WHERE job_id = %s AND step_no >= 10 AND status = ANY(%s::step_status_t[])
           AND NOT (id::text = ANY(%s))""", (new_efm, job_id, list(RAN), marked))
    return marked


def check_every_number_on(conn, job_id: str, since: Any = None) -> list[str]:
    """The switch went on mid-job (item 110; 04 §4.5a): step-5 rows of files not yet passed are re-planned (stale,
    reason check_every_number). With `since` only rows whose try started before that moment."""
    rows = conn.execute(
        """SELECT DISTINCT file_id::text FROM job_steps WHERE job_id = %s AND step_no = 5 AND file_id IS NOT NULL
           AND status = ANY(%s::step_status_t[]) AND (%s::timestamptz IS NULL OR started_at < %s::timestamptz)""",
        (job_id, [s for s in RAN if s not in DONE], since, since)).fetchall()
    marked: list[str] = []
    for (file_id,) in rows:
        marked += mark_stale(conn, job_id, from_step="5", through_step="5", reason="check_every_number",
                             file_id=file_id)
    return marked


def known_event_changed(conn, job_id: str) -> list[str]:
    """A known event was added or changed (#133; 04 step 10c): 10c re-runs (10c-1 recomputes; 10c-2/3 re-run)."""
    return mark_stale(conn, job_id, from_step="10c", through_step="10c", reason="known_event")


def findings_changed(conn, job_id: str, finding_ids: Iterable[str]) -> list[str]:
    """Step 11 changed findings (04 step 10b): if a solution of the current EFM version cites one (its problem
    finding), 10b turns stale and re-runs. Returns marked ids ([] when no solution cites them)."""
    ids = set(finding_ids)
    cited = {r[0] for r in conn.execute(
        """SELECT s.problem_id FROM solutions s JOIN jobs j ON j.id = s.job_id
           JOIN efm_versions e ON e.id = j.current_efm_id AND e.version = s.efm_version
           WHERE s.job_id = %s AND s.status <> 'superseded'""", (job_id,)).fetchall()}
    if not cited & ids:
        return []
    return mark_stale(conn, job_id, from_step="10b", through_step="10b", reason="finding_changed")


# --- what the engine calls on every tick ----------------------------------------------------------------------

def watch(conn, job: dict, steps: dict, defs: dict) -> bool:
    """Triggers the engine finds itself: late files and the check-every-number switch. True when rows changed."""
    return bool(_late_files(conn, job, steps, defs) | _switch(conn, job))


def _late_files(conn, job: dict, steps: dict, defs: dict) -> set[str]:
    if job["clock_started_at"] is None:
        return set()
    opened = next((k for k in PER_FILE if k in defs and getattr(defs[k], "per_file", False) and k in steps
                   and steps[k]["status"] not in ("locked", "ready", "stale")), None)
    if opened is None:
        return set()
    step_no, _ = split_key(opened)
    have = {r[0] for r in conn.execute(
        "SELECT file_id::text FROM job_steps WHERE job_id = %s AND step_no = %s AND file_id IS NOT NULL",
        (job["id"], step_no)).fetchall()}
    marked: set[str] = set()
    for file_id in default_files(conn, job["id"]):
        if file_id not in have:
            marked |= set(mark_stale(conn, job["id"], from_step=opened, through_step="5", reason="late_file",
                                     file_id=file_id))
    return marked


def _switch(conn, job: dict) -> set[str]:
    on = conn.execute("SELECT check_every_number FROM jobs WHERE id = %s", (job["id"],)).fetchone()[0]
    if not on:
        return set()
    since = conn.execute(
        """SELECT max(at) FROM audit_events WHERE job_id = %s AND action = ANY(%s) AND outcome = 'ok'
           AND reason = 'on'""", (job["id"], list(CHECK_EVERY_NUMBER_ACTIONS))).fetchone()[0]
    return set(check_every_number_on(conn, job["id"], since)) if since is not None else set()


def revive(conn, job: dict, steps: dict) -> bool:
    """Job rows: a stale row returns to ready (attempt 0, next run) once every step before it is done again."""
    from services.orchestrator.engine import _set

    changed = False
    for key in ORDER:
        step = steps.get(key)
        if step is None or step["status"] != "stale":
            continue
        if all(steps[p]["status"] in DONE for p in ANCESTORS[key] if p in steps):
            ready(conn, job, step, _set)
            changed = True
    return changed


def ready(conn, job: dict, step: dict, setter) -> None:
    setter(conn, job, step, "ready", f"re-run ({step.get('rerun_reason')})", attempt=0, run=step.get("run", 0) + 1,
           started_at=None, finished_at=None, escalation_note=None)
    step["note"] = None
