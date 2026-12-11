"""Step 4 Two independent readers, per file (04 §3 step 4), on the real readers.

Reader A is code: engine A (pg.parsers) + the confirmed recipe A + the interpreter (route `code_engine_a`).
Reader B is a fresh AI session (`read_b`, standard) served engine B's view of the file (pg.parsers_b; route
`cells_engine_b` or `text_engine_b`) and the reading-plan guide, never recipe A; it writes recipe B, and code runs
recipe B on engine B. A separate session from every step-3 session of the file, another person first. With a saved
template both readers are code and no AI reads (CLAUDE.md §9.2 items 10, 59).

Gate: both readers extract the file. A file that cannot be read fails with the reader's own reason (a scan is never
read by guessing). Outputs: jobs/<job>/files/<file>/inventory_a, inventory_b, extraction_a, extraction_b (.json),
which step 5 checks.
"""

from __future__ import annotations

from pg.recipes.grammar import recipe_guide
from services.orchestrator.engine import GateResult, StepCtx
from services.orchestrator.queue.results import accepted_payload
from services.orchestrator.queue.slices import add_slice
from services.orchestrator.reading import (key, mark_independent, part_done, plans, reading_a, reading_b, recipe_tasks,
                                          record_doc_runs, save_readings, send_back_feedback, source, store_inventories)
from services.orchestrator.routes import ROUTES
from services.orchestrator.views import engine_b_slices


def reader_b_task(ctx: StepCtx) -> dict | None:
    return next((t for t in ctx.tasks if t["kind"] == "read_b"), None)


def last_reader_b(conn, job_id: str, file_id: str) -> dict | None:
    """Reader B's newest accepted plan for this file, from any earlier run of part 2."""
    row = conn.execute(
        """SELECT t.id::text FROM tasks t JOIN job_steps s ON s.id = t.job_step_id
           WHERE t.job_id = %s AND s.file_id = %s AND s.step_no = 4 AND t.kind = 'read_b'
             AND t.status IN ('submitted', 'accepted') ORDER BY t.created_at DESC LIMIT 1""",
        (job_id, file_id)).fetchone()
    return {"id": row[0], "kind": "read_b"} if row else None


class ReadStep:
    key = "4"
    per_file = True

    def make_tasks(self, ctx: StepCtx) -> list[dict]:
        conn, job_id, file_id = ctx.conn, ctx.job["id"], ctx.step["file_id"]
        p = plans(conn, job_id, file_id)
        if p is not None and p["template_id"]:
            return []                                     # both readers are code
        if ctx.step.get("rerun_reason") == "plan_a_fault" and last_reader_b(conn, job_id, file_id):
            return []      # only plan A was sent back: reader B's accepted plan is run again by code, no new AI
        plan_a_tasks = recipe_tasks(conn, job_id, file_id)
        if p is None and not plan_a_tasks:
            return []      # part 1 has not decided yet (template, library or an AI plan): the gate waits, then posts
        view = engine_b_slices(ctx.conn, ctx.job["id"], ctx.step["file_id"])
        if not view:
            return []
        fmt = ctx.conn.execute("SELECT format::text FROM files WHERE id = %s", (ctx.step["file_id"],)).fetchone()[0]
        guide = add_slice(ctx.conn, job_id=ctx.job["id"], kind="fact_sheet", route="fact_sheet",
                          content=recipe_guide(fmt or "csv"))
        pair = ROUTES["4"]
        inputs = [*view, guide]
        back = send_back_feedback(job_id, file_id, "b") \
            if ctx.step.get("rerun_reason") == "plan_fault" and ctx.step["attempt"] == 1 else None
        if back:                                          # part 3 sent plan B back: what it found
            inputs.append(add_slice(conn, job_id=job_id, kind="fact_sheet", route="fact_sheet", content=back))
        return [dict(kind="read_b", role_class="worker", input_slice_ids=inputs, prompt_id="read_b",
                     prompt_version="v2", schema_id="recipe", schema_version="v1",
                     priority=170, independence_group=f"{ctx.job['id']}/{ctx.step['file_id']}/read",
                     differ_session_from=plan_a_tasks, prefer_other_person_from=plan_a_tasks,
                     route_required=list(pair.required), route_forbidden=list(pair.forbidden))]

    def posted(self, ctx: StepCtx, task_ids: list[str]) -> None:
        """Reader B runs beside reader A's plan writer (part 1): the plan writer's open tasks must not be done by
        B's session either, so both directions of the fresh-session rule hold."""
        mark_independent(ctx.conn, recipe_tasks(ctx.conn, ctx.job["id"], ctx.step["file_id"]), task_ids)

    def gate(self, ctx: StepCtx) -> GateResult:
        conn, job_id, file_id = ctx.conn, ctx.job["id"], ctx.step["file_id"]
        if not part_done(conn, job_id, file_id, 3):
            return GateResult.blocked("waiting for reading plan A (part 1 of reading this file)")
        p = plans(conn, job_id, file_id)
        if p is None:
            return GateResult.blocked("no reading plan for this file's format (part 1)")
        if p["template_id"]:
            recipe_b = p["recipe_b"]
        else:
            reader = reader_b_task(ctx)
            if reader is None and ctx.step.get("rerun_reason") == "plan_a_fault":
                reader = last_reader_b(conn, job_id, file_id)   # plan B was not at fault: the same plan, read again
            if reader is None:
                return GateResult.blocked("the second reading engine cannot read this format yet")
            payload = accepted_payload(conn, reader["id"])
            if payload is None:
                return GateResult.blocked("reader B's recipe is not accepted yet")
            recipe_b = payload["recipe"]
        src = source(conn, file_id)
        inv_a, ext_a = reading_a(src, p["recipe_a"])
        inv_b, ext_b = reading_b(src, recipe_b)
        save_readings(job_id, file_id, inventory_a=inv_a, inventory_b=inv_b, extraction_a=ext_a,
                      extraction_b=ext_b, recipe_b=recipe_b)
        store_inventories(conn, file_id, inv_a, inv_b)
        checks = []
        if src["format"] == "doc":                        # every character of the .doc accounted for, per engine
            record_doc_runs(conn, file_id, ctx.job["client_id"], src["sha256"])
            for inv, role in ((inv_a, "a"), (inv_b, "b")):
                bad = [f["detail"] for f in (inv or {}).get("flags", []) if f["code"] == "char_accounting_failed"]
                if bad:
                    checks.append({"check_id": f"char_accounting_{role}", "pass": False, "note": bad[0]})
        for role, ext in (("a", ext_a), ("b", ext_b)):
            ok = ext["status"] == "extracted" and bool(ext["records"] or ext["controls"])
            why = "" if ok else "; " + "; ".join(f["detail"] for f in ext["flags"][:3] if f.get("detail"))
            checks.append({"check_id": f"reader_{role}", "pass": ok,
                           "note": f"{ext['status']}, {len(ext['records'])} records" + why,
                           "evidence_key": key(job_id, file_id, f"extraction_{role}")})
        return GateResult.passed(checks) if all(c["pass"] for c in checks) else GateResult.failed(checks)
