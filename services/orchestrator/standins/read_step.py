"""Step 4 Two independent readers, per file (04 §3 step 4).

Reader A is code: the confirmed recipe A on the primary exact engine (route `code_engine_a`). Reader B is a fresh AI
session (`read_b`, standard) served the SECOND engine's view (`cells_engine_b`) and the reading-plan guide, never
recipe A; it writes recipe B, and code runs recipe B on the second engine. A separate session from every step-3
session of the file, another person first. With a saved template both readers are code and no AI reads.
Gate: both readers return output for the file (or the file cannot be read, with a reason). Outputs:
jobs/<job>/files/<file>/extract_A.json and extract_B.json.
"""

from __future__ import annotations

from pg.standins.compare_readers import extract
from pg.standins.views import cells_b_slices
from pg.recipes.grammar import recipe_guide
from pg.storage import put_bytes
from services.orchestrator.engine import GateResult, StepCtx
from services.orchestrator.queue.results import accepted_payload
from services.orchestrator.queue.slices import add_slice
from services.orchestrator.standins.reading import dump, plans, reading_a, reading_b
from services.orchestrator.routes import ROUTES


def extract_key(job_id: str, file_id: str, reader: str) -> str:
    return f"jobs/{job_id}/files/{file_id}/extract_{reader}.json"


class ReadStep:
    key = "4"
    per_file = True

    def make_tasks(self, ctx: StepCtx) -> list[dict]:
        p = plans(ctx.conn, ctx.job["id"], ctx.step["file_id"])
        if p is None or p["template_id"]:
            return []                                     # no plan yet (gate waits), or both readers are code
        view = cells_b_slices(ctx.conn, ctx.job["id"], ctx.step["file_id"])
        if not view:
            return []
        fmt = ctx.conn.execute("SELECT format::text FROM files WHERE id = %s", (ctx.step["file_id"],)).fetchone()[0]
        guide = add_slice(ctx.conn, job_id=ctx.job["id"], kind="fact_sheet", route="fact_sheet",
                          content=recipe_guide(fmt or "csv"))
        pair = ROUTES["4"]
        return [dict(kind="read_b", role_class="worker", input_slice_ids=[*view, guide], prompt_id="read_b",
                     prompt_version="v2", schema_id="recipe", schema_version="v1",
                     priority=170, independence_group=f"{ctx.job['id']}/{ctx.step['file_id']}/read",
                     differ_session_from=p["recipe_task_ids"], prefer_other_person_from=p["recipe_task_ids"],
                     route_required=list(pair.required), route_forbidden=list(pair.forbidden))]

    def gate(self, ctx: StepCtx) -> GateResult:
        conn, job_id, file_id = ctx.conn, ctx.job["id"], ctx.step["file_id"]
        p = plans(conn, job_id, file_id)
        if p is None:
            return GateResult.blocked("no confirmed reading plan for this file's format (step 3)")
        if p["template_id"]:
            recipe_b = p["recipe_b"]
        else:
            reader = next((t for t in ctx.tasks if t["kind"] == "read_b"), None)
            if reader is None:
                return GateResult.blocked("the second reading engine cannot read this format yet")
            recipe_b = accepted_payload(conn, reader["id"])["recipe"]
        inv_a, a = reading_a(conn, file_id, p["recipe_a"])
        inv_b, b = reading_b(conn, file_id, recipe_b)
        put_bytes(extract_key(job_id, file_id, "A"), dump(extract(a, "A", inv_a.sha256)))
        put_bytes(extract_key(job_id, file_id, "B"), dump({**extract(b, "B", inv_b.sha256), "recipe": recipe_b}))
        checks = [{"check_id": "reader_a", "pass": bool(a.records) and not a.problems,
                   "note": f"{len(a.records)} records" + (f"; {'; '.join(a.problems)}" if a.problems else ""),
                   "evidence_key": extract_key(job_id, file_id, "A")},
                  {"check_id": "reader_b", "pass": bool(b.records) and not b.problems,
                   "note": f"{len(b.records)} records" + (f"; {'; '.join(b.problems)}" if b.problems else ""),
                   "evidence_key": extract_key(job_id, file_id, "B")}]
        return GateResult.passed(checks) if all(c["pass"] for c in checks) else GateResult.failed(checks)
