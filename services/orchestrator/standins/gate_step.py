"""Step 5 The extraction gate, per file (04 §3 step 5, §4). All four layers must pass, zero tolerance on money.

(a) code checks on reader A (pg.standins.interpret.layer_a); (b) reader A = reader B (pg.standins.compare_readers); (c) twin
formats (one version only: "– only one version sent", best label "Checked: one source"); (d) the different-route
tester `extraction_test` on page images with the 7-item checklist and the AI verification pass over the code-built
coverage set (pg.standins.verify_plan), in batches of 400 values. Code confirms every reported difference at its
source cell; an unconfirmed report does not block but goes to the sign-off list. A value the tester could not see
waits for a person (the third method's last resort).

On a full pass: files.trust is set, gate_report.json is stored, and when reader B wrote its own recipe the pair is
saved as a template (recipe_templates), so the next file of the format skips steps 3 and 4's AI work (§9.2 item 59).
"""

from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation

from pg.standins.verify_plan import plan
from pg.standins.compare_readers import compare_readings
from pg.standins.images import page_image_slices
from pg.standins.interpret import layer_a
from pg.storage import put_bytes
from services.orchestrator.engine import GateResult, StepCtx
from services.orchestrator.queue.results import accepted_payload
from services.orchestrator.queue.slices import add_slice, served_routes
from services.orchestrator.standins.read_step import extract_key
from services.orchestrator.recipe_step import save_template_after_full_pass
from services.orchestrator.rerun import late_file_passed_step5
from services.orchestrator.standins.reading import dump, plans, reading_a, reading_b
from services.orchestrator.routes import ROUTES

def _payload(conn, task_id: str) -> dict:
    """The accepted submission of a task this gate depends on. A missing one is a bug upstream: stop with a clear
    message (before, the same case failed later as a bare TypeError)."""
    payload = accepted_payload(conn, task_id)
    if payload is None:
        raise RuntimeError(f"task {task_id} has no accepted submission")
    return payload


CHECKLIST = ("dates", "scale", "direction", "fake_records", "missing_records", "swaps", "text", "values_verified")


def _readings(ctx: StepCtx):
    conn, job_id, file_id = ctx.conn, ctx.job["id"], ctx.step["file_id"]
    p = plans(conn, job_id, file_id)
    if p is None:
        return None
    if p["template_id"]:
        recipe_b = p["recipe_b"]
        reader_tasks = []
    else:
        row = conn.execute(
            """SELECT t.id::text FROM tasks t JOIN job_steps s ON s.id = t.job_step_id
               WHERE t.job_id = %s AND s.step_no = 4 AND s.file_id = %s AND t.kind = 'read_b'
                 AND t.status IN ('submitted', 'accepted') ORDER BY t.created_at DESC LIMIT 1""",
            (job_id, file_id)).fetchone()
        if row is None:
            return None
        recipe_b = _payload(conn, row[0])["recipe"]
        reader_tasks = [row[0]]
    inv_a, a = reading_a(conn, file_id, p["recipe_a"])
    inv_b, b = reading_b(conn, file_id, recipe_b)
    return {"plans": p, "recipe_b": recipe_b, "reader_tasks": reader_tasks, "inv_a": inv_a, "a": a, "b": b}


def _code_layers(ctx: StepCtx, r: dict) -> list[dict]:
    checks = [{**c, "check_id": f"a:{c['check_id']}"} for c in layer_a(r["plans"]["recipe_a"], r["inv_a"], r["a"])]
    diffs = compare_readings(r["a"], r["b"])
    checks.append({"check_id": "b:readers_agree", "pass": not diffs,
                   "note": "reader A = reader B on every record, amount, date and control" if not diffs else
                   f"{len(diffs)} difference(s) between the two readings: settled only against the source",
                   "evidence": diffs[:20]})
    twin = ctx.conn.execute("SELECT twin_group_id FROM files WHERE id = %s", (ctx.step["file_id"],)).fetchone()[0]
    checks.append({"check_id": "c:twins", "pass": True,
                   "note": "– only one version sent" if twin is None else "twin comparison runs with the twin's gate"})
    return checks


def _locator(cell) -> str:
    loc = cell.locator
    return f"{loc['sheet']}!{loc['cell']}" if loc.get("kind") == "xlsx" else f"line {loc['line']}, field {loc['field']}"


class GateStep:
    key = "5"
    per_file = True

    def make_tasks(self, ctx: StepCtx) -> list[dict]:
        return []                                         # code layers first; the tester follows (followups)

    def followups(self, ctx: StepCtx) -> list[dict]:
        if any(t["kind"] == "extraction_test" for t in ctx.tasks):
            return []
        r = _readings(ctx)
        if r is None or not all(c["pass"] for c in _code_layers(ctx, r)):
            return []                                     # the gate reports why; no tester for a failed reading
        conn, job_id, file_id = ctx.conn, ctx.job["id"], ctx.step["file_id"]
        every = conn.execute("SELECT check_every_number FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
        cover = plan(r["a"], job_id, r["inv_a"].sha256, every)
        put_bytes(f"jobs/{job_id}/files/{file_id}/verification_plan_try{ctx.step['attempt']}.json", dump(cover))
        pages = page_image_slices(conn, job_id, file_id)
        if not pages:
            return []
        cells = r["inv_a"].by_id()
        reader_routes = set()
        for t in r["reader_tasks"]:
            reader_routes |= served_routes(conn, t)
        pair = ROUTES["5"]
        independent = r["reader_tasks"] + r["plans"]["recipe_task_ids"]
        specs = []
        for i, batch in enumerate(cover["batches"], 1):
            lines = [f"Values to check against the page images (batch {i} of {len(cover['batches'])}).",
                     "For each: find the cell, copy what is printed there exactly, say whether it agrees with the "
                     "extracted value (yes | no | cannot_see).",
                     "inventory_id | record_id | field | where | extracted value"]
            lines += [f"{v['inventory_id']} | {v['record_id']} | {v['field']} | {_locator(cells[v['inventory_id']])} | "
                      f"{v['extracted']}" for v in batch]
            plan_slice = add_slice(conn, job_id=job_id, kind="gate_evidence", route="records_of", file_id=file_id,
                                   content="\n".join(lines))
            specs.append(dict(kind="extraction_test", role_class="tester", input_slice_ids=[*pages, plan_slice],
                              prompt_id="extraction_test", prompt_version="v1", schema_id="test_findings",
                              schema_version="v1", priority=160,
                              independence_group=f"{job_id}/{file_id}/read",
                              differ_session_from=independent, prefer_other_person_from=r["reader_tasks"],
                              route_required=list(pair.required),
                              route_forbidden=sorted(set(pair.forbidden) | (reader_routes - {"fact_sheet"}))))
        return specs

    def gate(self, ctx: StepCtx) -> GateResult:
        r = _readings(ctx)
        if r is None:
            return GateResult.blocked("the two readings of step 4 are not available")
        checks = _code_layers(ctx, r)
        if not all(c["pass"] for c in checks):
            return GateResult.failed([c for c in checks if not c["pass"]])
        testers = [t for t in ctx.tasks if t["kind"] == "extraction_test"]
        if not testers:
            return GateResult.blocked("page images for the tester are not available for this format")
        conn, job_id, file_id = ctx.conn, ctx.job["id"], ctx.step["file_id"]
        cover = json.loads(_read(f"jobs/{job_id}/files/{file_id}/verification_plan_try{ctx.step['attempt']}.json"))
        served = {v["inventory_id"]: v for batch in cover["batches"] for v in batch}
        cells = r["inv_a"].by_id()
        answers, problems, unconfirmed, cannot_see = {}, [], [], []
        for t in testers:
            payload = _payload(conn, t["id"])
            for key in CHECKLIST:
                if payload["checklist"][key]["verdict"] == "problem":
                    unconfirmed.append({"check_id": f"d:checklist:{key}", "note": payload["checklist"][key]["note"]})
            for v in payload["verifications"]:
                answers[v["inventory_id"]] = v
            for f in payload["findings"]:
                if f["severity"] == "blocking":
                    unconfirmed.append({"check_id": f"d:finding:{f['kind']}", "note": f["text"]})
        missing = [i for i in served if i not in answers]
        if missing:
            problems.append({"check_id": "d:values_verified", "pass": False,
                             "note": f"{len(missing)} served value(s) have no answer", "evidence": missing[:20]})
        for inv_id, v in answers.items():
            if inv_id not in served:
                continue
            if v["agrees"] == "cannot_see":
                cannot_see.append(inv_id)
            elif v["agrees"] == "no":
                cell = cells.get(inv_id)
                if cell is not None and _confirmed(cell.printed, v["printed_value_seen"], served[inv_id]["extracted"]):
                    problems.append({"check_id": f"d:mismatch:{inv_id}", "pass": False,
                                     "note": f"confirmed at {_locator(cell)}: printed {cell.printed!r}, extracted "
                                             f"{served[inv_id]['extracted']}"})
                else:
                    unconfirmed.append({"check_id": f"d:unconfirmed:{inv_id}",
                                        "note": f"tester saw {v['printed_value_seen']!r}; the source cell says "
                                                f"{cell.printed if cell else '?'!r}"})
        if problems:
            return GateResult.failed(problems)
        if cannot_see:
            return GateResult.waiting_person(f"{len(cannot_see)} value(s) the tester could not see: a person reads the spot")
        trust = "single" if ctx.conn.execute("SELECT twin_group_id FROM files WHERE id = %s",
                                             (file_id,)).fetchone()[0] is None else "full"
        report = {"file_id": file_id, "attempt": ctx.step["attempt"], "result": "PASSED",
                  "layers": {"a": "pass", "b": "pass", "c": "n/a_single_format" if trust == "single" else "pass",
                             "d": "pass"},
                  "checks": checks, "findings": {"blocking_confirmed_open": 0, "unconfirmed": len(unconfirmed),
                                                 "listed_for_sign_off": unconfirmed},
                  "ai_verification": {k: cover[k] for k in ("mode", "values_total", "values_checked", "subsets")},
                  "confidence": "CHECKED_ONE_SOURCE" if trust == "single" else "FULLY_CHECKED"}
        put_bytes(f"jobs/{job_id}/files/{file_id}/gate_report.json", dump(report))
        conn.execute("UPDATE files SET trust = %s, status = 'checked' WHERE id = %s", (trust, file_id))
        saved = _save_template(conn, ctx, r, trust)
        late_file_passed_step5(conn, job_id, file_id)     # a late file: re-freeze, later steps re-run (items 35, 39)
        return GateResult.passed(checks + [
            {"check_id": "d:tester", "pass": True,
             "note": f"AI checked {cover['values_checked']} of {cover['values_total']} numbers against the original "
                     f"pages; {len(unconfirmed)} unconfirmed report(s) listed for sign-off",
             "evidence_key": f"jobs/{job_id}/files/{file_id}/gate_report.json"},
            {"check_id": "template", "pass": True, "note": saved}])


def _read(key: str) -> str:
    from pg.storage import get_bytes
    return get_bytes(key).decode()


def _confirmed(printed: str, seen: str, extracted: str) -> bool:
    """Code re-reads the source cell: a mismatch is confirmed when what is printed there is not the extracted value
    (the tester's own reading only points to the spot; it never supplies a value)."""
    if seen.strip() != printed.strip():
        return False                                       # the tester read something else than the source cell
    digits = "".join(ch for ch in printed if ch.isdigit() or ch in ".-")
    try:
        return Decimal(digits) != Decimal(extracted)
    except (InvalidOperation, ValueError):
        return printed.strip() != extracted.strip()


def _save_template(conn, ctx: StepCtx, r: dict, trust: str) -> str:
    """Step 3 owns the template save (services.orchestrator.recipe_step.save_template_after_full_pass); this stand-in
    gate calls it after a full pass, as Praveen's step-5 gate will (build/reports/handover-praveen.md)."""
    p = r["plans"]
    return save_template_after_full_pass(
        conn, file_id=ctx.step["file_id"], client_id=ctx.job["client_id"], fingerprint=p["fingerprint"],
        recipe_a_id=p["recipe_a_id"], recipe_b=r["recipe_b"] if r["reader_tasks"] else None,
        reader_b_task_id=r["reader_tasks"][0] if r["reader_tasks"] else None, trust=trust,
        template_id=p["template_id"])
