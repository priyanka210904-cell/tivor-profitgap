"""Step 8's owner checks on the compute tester's submission (`pg_submit_recompute`, recompute.v1; 03 §8.7 #92).

    handle_recompute(conn, ctx) -> dict | None      raises TivorError to refuse

Called by the MCP submit pipeline (services/mcp/submit.py) after its own checks (schema, session, canaries, route,
model deny list). The same checks as step 8's tester (pg.efm.step8.check_recomputations): every headline metric of
the latest fiscal year is recomputed; every cited query was asked by this task through `pg_verify` and gives the same
result when code re-runs it; it recomputes exactly that metric and period. A SQL value that differs from the locked
model is the tester's finding, not a refusal: step 8's gate G8 fails on it (04 §3 step 8).
"""

from __future__ import annotations

from typing import Any

from pg.core.errors import TivorError


def refuse(problems: list[str], *, coverage: tuple[str, ...] = (), evidence: tuple[str, ...] = ()) -> TivorError:
    """One refusal listing every problem, under the 02 §19.4 reason of the first kind found."""
    if any(any(c in p for c in coverage) for p in problems):
        reason, message = "COVERAGE_INCOMPLETE", "Something the task asked for is missing."
    elif any(any(e in p for e in evidence) for p in problems):
        reason, message = "EVIDENCE_UNCONFIRMED", "Code could not confirm what the submission cites."
    else:
        reason, message = "SCHEMA", "The submission does not fit what this task served."
    return TivorError("invalid", reason, message, "Fix every problem listed in details, then submit again.",
                      details={"problems": problems})


def handle_recompute(conn, ctx) -> dict[str, Any] | None:
    from pg.efm.step8 import check_recomputations
    from pg.efm.verify import JobModel, job_dir_of, stored_log

    task = ctx.task
    if task["kind"] != "compute_test":
        raise TivorError("invalid", "SCHEMA", "Only the step-8 check is submitted with this tool.",
                         "Use the submit tool your brief names.")
    model = JobModel(job_dir_of(conn, task["job_id"]))
    verify = model.verifier(task["id"], blind=True)
    verify.log = stored_log(conn, task["id"])
    needed = [{"metric_id": m, "period_id": model.latest_fy} for m in model.headline]
    problems, _mismatches, _flags = check_recomputations(ctx.payload, verify, model.efm, needed)
    if problems:
        raise refuse(problems, coverage=("no recomputation for",),
                     evidence=("was not asked by this task", "different result on re-run", "does not recompute",
                               "no cited query recomputes"))
    return None
