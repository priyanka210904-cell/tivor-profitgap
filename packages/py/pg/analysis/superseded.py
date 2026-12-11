"""Step-10 analysis work left behind by a newer locked model version (04 §3 step 9: "steps 10 onward read only that
version"; W6 stage lock). Owner: Priyanka (Diagnose).

    cancel_superseded_work(conn, job_id)                    # -> (current version | None, [cancelled task ids])
    cancel_superseded_work(conn, job_id, skip_locked=False) # the caller holds the task rows itself (a claim)

A queued `analyse` / `analyse_blind` task of step 10 whose `efm_version` is not the job's current locked version can
never be claimed (the claim re-runs the analysis input gate, which fails VERSION_SUPERSEDED) and never counts. Left
queued, it keeps the job engine's step 10 waiting for ever (the engine asks the step for new work only when none of
the try is open). This moves such tasks to `cancelled` (task_status_t), which is neither open nor a refused try, so
the next tick posts the blind analysis of the current version.

Only queued tasks are touched: a task someone holds (claimed, with a lease) is the queue's and finishes or expires
there; its submission is refused by pg.analysis.submit (the gate does not pass an older version). Nothing is done
while the job names no current version. Called by the analysis input gate whenever it records a decision for the
job, and when a person releases a version for analysis (pg.analysis.input_gate).
"""

from __future__ import annotations

ANALYSIS_KINDS = ("analyse", "analyse_blind")

_CANCEL = """
    WITH cur AS (SELECT m.version FROM jobs j JOIN efm_versions m ON m.id = j.current_efm_id WHERE j.id = %(job)s),
         stale AS (SELECT t.id FROM tasks t, cur
                   WHERE t.job_id = %(job)s AND t.step_no = 10 AND t.kind = ANY(%(kinds)s) AND t.status = 'queued'
                     AND t.efm_version IS DISTINCT FROM cur.version
                   FOR UPDATE OF t {skip})
    UPDATE tasks SET status = 'cancelled' FROM stale WHERE tasks.id = stale.id RETURNING tasks.id::text
"""


def current_version(conn, job_id: str) -> int | None:
    row = conn.execute("""SELECT m.version FROM jobs j JOIN efm_versions m ON m.id = j.current_efm_id
                          WHERE j.id = %s""", (job_id,)).fetchone()
    return None if row is None else row[0]


def cancel_superseded_work(conn, job_id: str, *, skip_locked: bool = True) -> tuple[int | None, list[str]]:
    """Cancel the queued step-10 analysis tasks of any version other than the job's current one, in the caller's
    transaction. `skip_locked` (default) leaves rows another transaction holds (e.g. a claim deciding on that very
    task); the claim then cancels it in its own transaction (skip_locked=False). Returns (current version, ids)."""
    version = current_version(conn, job_id)
    if version is None:
        return None, []
    rows = conn.execute(_CANCEL.format(skip="SKIP LOCKED" if skip_locked else ""),
                        {"job": job_id, "kinds": list(ANALYSIS_KINDS)}).fetchall()
    return version, sorted(r[0] for r in rows)
