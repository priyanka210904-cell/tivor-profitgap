"""Step 5 The extraction gate, per file (04 §3 step 5, §4), on the real checks (pg.checks). Zero tolerance on money.

  (a) pg.checks.layer_a on reader A's AND reader B's reading (both must pass); on a fail, the delta diagnosis
  (b) pg.checks.layer_b: reader A = reader B; every difference carries the third method's read of its spot
      (layer_b.third_method) and is never settled by picking a side
  (c) pg.checks.layer_b.twins against the twin file's reading A when step 1 paired one; one version only = n/a
      ("Checked: one source")
  (d) pg.checks.layer_d: the different-route tester `extraction_test` on page images, the 7-item checklist and the
      AI verification pass over code's coverage set (item 109; every value with "Check every number"), in batches
      of 400. The tester only points at a spot: code re-reads the cell and confirms or rejects each report. A
      value the tester could not see, or a report code cannot confirm, waits for a person.

Tries and escalation are the engine's (3 per step, then a person chooses; item 55). On a full pass: files.trust and
status are set, gate_report.json is stored, the recipe pair is saved as a template when reader B wrote a recipe
(item 59), and a late file re-freezes (items 35, 39).
"""

from __future__ import annotations

import json
from decimal import Decimal

from pg.checks import layer_a, layer_b, layer_d
from pg.core import date_reading as dates, money
from pg.recipes.reader_interpret import DATE_FIELDS
from services.orchestrator import diagnose_step
from services.orchestrator.engine import GateResult, StepCtx
from services.orchestrator.queue.results import accepted_payload
from services.orchestrator.queue.slices import add_slice, served_routes
from services.orchestrator.read_step import reader_b_task
from services.orchestrator.reading import (load, part_done, plans, reading_a, reading_b, save_readings, sendbacks,
                                          sendbacks_key, source, store_inventories)
from services.orchestrator.recipe_step import save_template_after_full_pass
from services.orchestrator.rerun import late_file_passed_step5
from services.orchestrator.routes import ROUTES
from pg.storage import put_bytes
from services.orchestrator.views import page_image_slices

# the MCP checklist keys (services/mcp/tools/submit.py) -> layer_d's 7 items
CHECKLIST = {"dates": "dates", "scale": "scale", "direction": "direction", "fake_records": "fake_records",
             "missing_records": "missing_records", "swaps": "swaps_and_moves", "text": "text"}


def _reread_once(ctx: StepCtx) -> None:
    """A try granted by "Try once more" (send_back) reads the file again with the same two recipes, once per try: a
    fix to the readers then shows in the new try instead of step 4's old reading being checked again."""
    job_id, file_id = ctx.job["id"], ctx.step["file_id"]
    mark = f"reread_run{ctx.step.get('run') or 0}_try{ctx.step['attempt']}"   # a re-run's tries count from 1 again
    if load(job_id, file_id, mark) is not None:
        return
    p, recipe_b = plans(ctx.conn, job_id, file_id), load(job_id, file_id, "recipe_b")
    if p is None or recipe_b is None:
        return                                            # nothing read yet: step 4's gate has not passed
    src = source(ctx.conn, file_id)
    inv_a, ext_a = reading_a(src, p["recipe_a"])
    inv_b, ext_b = reading_b(src, recipe_b)
    save_readings(job_id, file_id, inventory_a=inv_a, inventory_b=inv_b, extraction_a=ext_a, extraction_b=ext_b,
                  **{mark: {"attempt": ctx.step["attempt"], "reason": "send_back"}})
    store_inventories(ctx.conn, file_id, inv_a, inv_b)


def _readings(ctx: StepCtx) -> dict | None:
    job_id, file_id = ctx.job["id"], ctx.step["file_id"]
    if ctx.step.get("rerun_reason") == "send_back":
        _reread_once(ctx)
    r = {n: load(job_id, file_id, n) for n in ("inventory_a", "inventory_b", "extraction_a", "extraction_b",
                                                "recipe_b")}
    return None if r["extraction_a"] is None or r["extraction_b"] is None else r


def _twin(ctx: StepCtx) -> tuple[str | None, dict | None, dict | None]:
    row = ctx.conn.execute(
        """SELECT t.id::text FROM files f JOIN files t ON t.twin_group_id = f.twin_group_id AND t.id <> f.id
           WHERE f.id = %s AND f.twin_group_id IS NOT NULL ORDER BY t.uploaded_at LIMIT 1""",
        (ctx.step["file_id"],)).fetchone()
    if row is None:
        return None, None, None
    return row[0], load(ctx.job["id"], row[0], "extraction_a"), load(ctx.job["id"], row[0], "inventory_a")


DEAD = {"cancelled", "expired"}   # a tester task that will never be answered: post a new one instead of waiting


def _live_testers(ctx: StepCtx) -> list[dict]:
    return [t for t in ctx.tasks if t["kind"] == "extraction_test" and t["status"] not in DEAD]


def _fails(checks: list[dict]) -> list[dict]:
    return [c for c in checks if not c["pass"]]


def _code_layers(ctx: StepCtx, r: dict) -> tuple[list[dict], dict]:
    """Layers (a), (b) and (c). Returns (checks, details for the report)."""
    ext_a, ext_b, inv_a, inv_b = r["extraction_a"], r["extraction_b"], r["inventory_a"], r["inventory_b"]
    a, b = layer_a.run(ext_a, inv_a), layer_a.run(ext_b, inv_b)
    checks = []
    for role, res, ext, inv in (("A", a, ext_a, inv_a), ("B", b, ext_b, inv_b)):
        failed = [c for c in res["checks"] if c["passed"] is False]
        checks.append({"check_id": f"a:reader_{role.lower()}", "pass": res["result"] == "pass",
                       "note": "every code check passed" if res["result"] == "pass" else
                       res.get("reason") or "; ".join(f"{c['check_id']} {c['name']}" for c in failed),
                       "evidence": {"failed": failed[:10],
                                    "diagnosis": layer_a.diagnose(res, ext, inv) if failed else []}})
    b_layer = layer_b.run(ext_a, ext_b, inv_a, inv_b)
    diffs = b_layer.get("differences", [])
    if diffs:
        data, fmt = None, None
        try:
            src = source(ctx.conn, ctx.step["file_id"])
            data, fmt = src["data"], src["format"]
        except FileNotFoundError:
            pass
        for d in diffs:
            if d.get("source") and data is not None:
                d["third_method"] = layer_b.third_method(d, data, fmt)
    checks.append({"check_id": "b:readers_agree", "pass": b_layer["result"] == "pass",
                   "note": "reader A = reader B on every record, amount, date and control"
                   if b_layer["result"] == "pass" else b_layer.get("reason") or
                   f"{len(diffs)} difference(s) between the two readings: settled only against the source",
                   "evidence": diffs[:20]})
    twin_id, ext_t, inv_t = _twin(ctx)
    if twin_id is None:
        c_layer = layer_b.twins(ext_a, None, inv_a, None)
    elif ext_t is None:
        c_layer = {"result": "waiting", "reason": "the other version of these records has not been read yet",
                   "differences": []}
    else:
        c_layer = {**layer_b.twins(ext_a, ext_t, inv_a, inv_t), "twin_file_id": twin_id}
    checks.append({"check_id": "c:twins", "pass": c_layer["result"] in ("pass", "n/a_single_format", "waiting"),
                   "note": "– only one version sent" if c_layer["result"] == "n/a_single_format" else
                   c_layer.get("reason") or (f"{len(c_layer['differences'])} difference(s) with the other version"
                                             if c_layer["result"] == "fail" else "both versions agree"),
                   "evidence": c_layer.get("differences", [])[:20]})
    return checks, {"a": {"reader_a": a, "reader_b": b}, "b": b_layer, "c": c_layer}


def _every_value(ext: dict) -> list[str]:
    """Every number of the file: its printed control figures and every record value (the "of Y" in "AI checked X
    of Y numbers", item 108; the same ids the coverage set draws from, so X never exceeds Y)."""
    return layer_d.every_value(ext)


def _where(inv: dict, cid: str | None) -> str:
    if cid is None:
        return "-"
    loc = inv["cells"][cid]["locator"]
    if "cell" in loc:
        return f"{loc.get('sheet', '')}!{loc['cell']}"
    if "page" in loc:
        return f"page {loc['page']}, line {loc['line']}"
    return f"line {loc['line']}, field {loc.get('field', 1)}"


def task_key(ctx: StepCtx) -> str:
    return f"verify_task_try{ctx.step['attempt']}"


class GateStep:
    key = "5"
    per_file = True

    def make_tasks(self, ctx: StepCtx) -> list[dict]:
        return []                                         # code layers first; the tester follows (followups)

    def followups(self, ctx: StepCtx) -> list[dict]:
        if _live_testers(ctx) or not part_done(ctx.conn, ctx.job["id"], ctx.step["file_id"], 4):
            return []                                     # nothing is checked before part 2 read this file again
        r = _readings(ctx)
        if r is None:
            return []
        checks, layers = _code_layers(ctx, r)
        if _fails(checks):                                # 04 §3 step 5 "Diagnosis on failure": a rule patch, re-proved
            diag = diagnose_step.diagnose_task(ctx)       # by code on the whole file (services/orchestrator/diagnose_step)
            if diag is None:
                spec = diagnose_step.spec(ctx, checks, r["recipe_b"], _independent(ctx),
                                          page_image_slices(ctx.conn, ctx.job["id"], ctx.step["file_id"]))
                return [spec] if spec else []
            outcome = diagnose_step.apply_once(ctx, diag, checks, layers, _code_layers)
            if not (outcome or {}).get("accepted"):
                return []                                 # the gate reports why; no tester for a failed reading
            r = _readings(ctx)                            # the re-made readings of the accepted change
        conn, job_id, file_id = ctx.conn, ctx.job["id"], ctx.step["file_id"]
        ext_a, inv_a = r["extraction_a"], r["inventory_a"]
        every = conn.execute("SELECT check_every_number FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
        ids = layer_d.coverage_set(ext_a, seed=f"{job_id}/{file_id}/{ctx.step['attempt']}")
        if every:
            ids = list(dict.fromkeys(ids + _every_value(ext_a)))
        pages = page_image_slices(conn, job_id, file_id)
        if not pages:
            return []
        batches = [ids[i:i + layer_d.BATCH] for i in range(0, len(ids), layer_d.BATCH)] or [[]]
        reader = reader_b_task(_Tasks(conn, job_id, file_id))
        reader_routes = (served_routes(conn, reader["id"]) - {"fact_sheet"}) if reader else set()
        task = {"served_routes": ["page_image", "records_of"],
                "reader_routes": sorted(reader_routes | {"code_engine_a"}), "checklist": layer_d.CHECKLIST,
                "verify": batches, "values_total": len(_every_value(ext_a)), "every_number": bool(every)}
        save_readings(job_id, file_id, **{task_key(ctx): task})
        pair = ROUTES["5"]
        independent = ([reader["id"]] if reader else []) + plans_tasks(conn, job_id, file_id)
        specs = []
        for i, batch in enumerate(batches, 1):
            lines = [f"Values to check against the page images (batch {i} of {len(batches)}).",
                     "For each value: find it on the page, copy what is printed there exactly, and say whether it "
                     "agrees with the extracted value (yes | no | cannot_see). In your answer, record_id is the part "
                     "of the value id before the last dot, field the part after it written in lower case, and "
                     "inventory_id the cell id.",
                     "value id | cell id | where | extracted value"]
            for vid in batch:
                value, cid, _, _ = layer_d._value(ext_a, inv_a, vid)
                lines.append(f"{vid} | {cid or '-'} | {_where(inv_a, cid)} | {value}")
            plan_slice = add_slice(conn, job_id=job_id, kind="gate_evidence", route="records_of", file_id=file_id,
                                   content="\n".join(lines))
            specs.append(dict(kind="extraction_test", role_class="tester", input_slice_ids=[*pages, plan_slice],
                              prompt_id="extraction_test", prompt_version="v2", schema_id="test_findings",
                              schema_version="v1", priority=160,
                              independence_group=f"{job_id}/{file_id}/read",
                              differ_session_from=independent, prefer_other_person_from=independent,
                              route_required=list(pair.required),
                              route_forbidden=sorted(set(pair.forbidden) | reader_routes)))
        return specs

    def gate(self, ctx: StepCtx) -> GateResult:
        conn, job_id, file_id = ctx.conn, ctx.job["id"], ctx.step["file_id"]
        if not part_done(conn, job_id, file_id, 4):
            return GateResult.blocked("waiting for the two readings (part 2 of reading this file)")
        r = _readings(ctx)
        if r is None:
            return GateResult.blocked("the two readings of step 4 are not available")
        checks, layers = _code_layers(ctx, r)
        if _fails(checks):
            diag = diagnose_step.diagnose_task(ctx)
            if diag is None:                              # no plan to change (structured file or template)
                return fail_or_send_back(ctx, _fails(checks), layers)
            outcome = diagnose_step.apply_once(ctx, diag, checks, layers, _code_layers)
            if outcome is None:
                return GateResult.blocked("waiting for the diagnosis of the failing checks")
            if not outcome["accepted"]:                    # the diagnosis could not fix it: the plan at fault goes back
                return fail_or_send_back(ctx, _fails(checks) + [
                    {"check_id": "diagnosis", "pass": False, "evidence_key": f"tasks/{diag['id']}",
                     "note": f"the proposed rule change was not kept: {outcome['reason']}"}], layers)
            r = _readings(ctx)                            # the accepted change's readings (apply_once saved them)
            checks, layers = _code_layers(ctx, r)
            if _fails(checks):                            # cannot happen after an accepted change; never pass on it
                return fail_or_send_back(ctx, _fails(checks), layers)
        waiting = diagnose_step.waiting_confirmation(ctx)
        if waiting:
            return GateResult.waiting_person(f"the job owner confirms the corrected reading plan {waiting}")
        if layers["c"]["result"] == "waiting":
            return GateResult.blocked(layers["c"]["reason"])
        testers = _live_testers(ctx)
        task = load(job_id, file_id, task_key(ctx))
        if not testers or task is None:
            return GateResult.blocked("page images for the tester are not available for this format")
        payloads = [accepted_payload(conn, t["id"]) for t in testers]
        if any(p is None for p in payloads):
            return GateResult.blocked("waiting for the tester's checks")
        ext_a, inv_a = r["extraction_a"], r["inventory_a"]
        served = [v for b in task["verify"] for v in b]
        submission, cannot_see = _submission(payloads, ext_a, inv_a, served)
        answered = {v["value_id"] for v in submission["verified"]} | set(cannot_see)
        cannot_see += [v for v in dict.fromkeys(served) if v not in answered]   # skipped by the tester: read a third
        # way like cannot_see, instead of spending a whole try on an omission (only exact matches settle)
        if cannot_see:                                  # the third method reads each spot in the file (04 §4.6, §4.7)
            try:
                src = source(conn, file_id)
                data, fmt = src["data"], src["format"]
            except FileNotFoundError:
                data, fmt = None, None
            settled, cannot_see = settle_unseen(cannot_see, ext_a, inv_a, data, fmt)
            submission["verified"] += settled
        if cannot_see:                                  # counts as a try; after the last one the decision card opens
            failed = [{"check_id": "d:cannot_see", "pass": False, "evidence": cannot_see[:20],
                       "note": f"{len(cannot_see)} value(s) neither the tester nor a third read could "
                               f"settle ({', '.join(cannot_see[:5])})"}]
            label_causes(failed, layers)
            return GateResult.failed(failed)
        d = layer_d.run(task, submission, ext_a, inv_a)
        layers["d"] = d
        if d["result"] == "fail":
            confirmed = [f for f in d["findings"] if f["status"] == "confirmed"]
            return fail_or_send_back(ctx,
                [{"check_id": "d:tester", "pass": False, "note": p} for p in d["problems"]] +
                [{"check_id": f"d:{f.get('kind')}:{f.get('value_id') or f.get('record_id') or ''}", "pass": False,
                  "note": f["why"], "evidence": f} for f in confirmed], layers)
        # A blocking report code cannot confirm (no value differs) does not stop the file: it is shown "! Needs a look"
        # and listed for the reviewer at sign-off (04 §4.6 "findings.unconfirmed", §7.2 NEEDS_A_LOOK, §16). There was
        # no screen to answer it here, so J-2026-AFE04F waited for a person who could not act.
        p = plans(conn, job_id, file_id)                 # the owner confirms a plan that is not confirmed yet (a new
        if p is not None and not p["template_id"] and conn.execute(          # format, or a plan rewritten after a
                "SELECT status FROM recipes WHERE id = %s", (p["recipe_a_id"],)).fetchone()[0] == "tested":  # send-back)
            return GateResult.waiting_person(                # here at the end, on the reading itself (2026-12-08)
                f"the job owner confirms reading plan {p['recipe_a_id']} for this format")
        open_ = [f for f in d["findings"] if f["status"] == "unconfirmed" and f.get("severity") == "blocking"]
        trust, why = file_trust(layers["c"]["result"], ext_a)
        twin = "full" if layers["c"]["result"] == "pass" else "single"     # the template's proof: a twin agreed
        checked, total = d["values_checked"], task["values_total"]
        report = {"file_id": file_id, "attempt": ctx.step["attempt"], "result": "PASSED",
                  "layers": {"a": "pass", "b": "pass", "c": layers["c"]["result"], "d": "pass"},
                  "details": layers, "checks": checks,
                  "findings": {"blocking_confirmed_open": 0, "unconfirmed": len(open_), "listed_for_sign_off": open_},
                  "ai_verification": {"values_checked": checked, "values_total": total,
                                      "every_number": task["every_number"]},
                  "confidence": "FULLY_CHECKED" if trust == "full" else "CHECKED_ONE_SOURCE",   # the level step 6 locks
                  "confidence_why": why}
        save_readings(job_id, file_id, gate_report=report)
        conn.execute("UPDATE files SET trust = %s, status = 'checked' WHERE id = %s",
                     ("look" if open_ else trust, file_id))
        saved = _save_template(ctx, r, twin)
        late_file_passed_step5(conn, job_id, file_id)     # a late file: re-freeze, later steps re-run (items 35, 39)
        return GateResult.passed(checks + [
            {"check_id": "d:tester", "pass": True,
             "note": f"AI checked {checked} of {total} numbers against the original pages; no difference code could "
                     "confirm", "evidence_key": f"jobs/{job_id}/files/{file_id}/gate_report.json"},
            *([{"check_id": "d:unconfirmed", "pass": True,
                "note": f"{len(open_)} report(s) code could not check, listed for the reviewer at sign-off: "
                        + "; ".join(f["text"][:160] for f in open_[:3])}] if open_ else []),
            {"check_id": "template", "pass": True, "note": saved}])


# --- "Read the file": the cause of a part-3 failure, and sending the faulty plan back (owner, 2026-12-08) ---------

CAUSE_WORDS = {"plan_a": "plan A", "plan_b": "plan B", "both_plans": "both plans", "file": "the file",
               "unclear": "unclear"}
SEND_BACKS = 2                     # per file: after this, a failure takes this part's own tries and decision card
_THIRD = {"reading_1": "plan_b", "reading_2": "plan_a", "neither": "both_plans"}   # the third read sides with one


def label_causes(failed: list[dict], layers: dict | None) -> set[str]:
    """Add a `cause` (and the words to the note) to each failed check: plan_a | plan_b | both_plans | file | unclear.
    Each reading's own checks name their plan; A and B differing is settled by the third read of the spot; a value the
    tester proved wrong is in both readings (A = B already); the other version disagreeing, or both readings failing
    the same totals while agreeing with each other, points at the file."""
    ids = {c["check_id"] for c in failed}
    for c in failed:
        cid = c["check_id"]
        if cid in ("a:reader_a", "a:reader_b"):
            other = "a:reader_b" if cid == "a:reader_a" else "a:reader_a"
            if other not in ids:
                c["cause"] = "plan_a" if cid == "a:reader_a" else "plan_b"
            else:
                c["cause"] = "both_plans" if "b:readers_agree" in ids else "file"
        elif cid == "b:readers_agree":
            sides = {_THIRD.get((d.get("third_method") or {}).get("agrees_with"), "unclear")
                     for d in ((layers or {}).get("b") or {}).get("differences", [])}
            sides = sides or {"unclear"}
            c["cause"] = "both_plans" if {"plan_a", "plan_b"} <= sides else \
                next(iter(sides)) if len(sides) == 1 else sorted(sides - {"unclear"})[0]
        elif cid == "c:twins":
            c["cause"] = "file"
        elif cid.startswith("d:") and cid not in ("d:tester", "d:cannot_see"):
            c["cause"] = "both_plans"               # a value code confirmed wrong, and reading B equals reading A
        else:
            c["cause"] = "unclear"
        c["note"] = f"{c.get('note', '')} (cause: {CAUSE_WORDS[c['cause']]})".strip()
    return {c["cause"] for c in failed}


def fail_or_send_back(ctx: StepCtx, failed: list[dict], layers: dict | None) -> GateResult:
    """A failure caused by a reading plan goes back to the part that wrote it, with what failed; everything after it
    is read and checked again from the corrected plan (rerun.mark_stale). A template's plans, a cause in the file, an
    unclear cause, or more than SEND_BACKS send-backs: this part's own tries, then the person's decision card."""
    from services.orchestrator.rerun import mark_stale

    causes = label_causes(failed, layers)
    plan = causes & {"plan_a", "plan_b", "both_plans"}
    job_id, file_id = ctx.job["id"], ctx.step["file_id"]
    p = plans(ctx.conn, job_id, file_id)
    past = sendbacks(job_id, file_id)
    if not plan or p is None or p["template_id"] or len(past) >= SEND_BACKS:
        return GateResult.failed(failed)
    redo_a = bool(plan & {"plan_a", "both_plans"})
    redo_b = bool(plan & {"plan_b", "both_plans"})
    from_step, reason = ("3", "plan_fault" if redo_b else "plan_a_fault") if redo_a else ("4", "plan_fault")
    past.append({"attempt": ctx.step["attempt"], "causes": sorted(plan), "redo_a": redo_a, "redo_b": redo_b,
                 "failed": [{k: c.get(k) for k in ("check_id", "note", "cause")} for c in failed][:20]})
    put_bytes(sendbacks_key(job_id, file_id), json.dumps(past, sort_keys=True).encode())
    mark_stale(ctx.conn, job_id, from_step=from_step, through_step="5", file_id=file_id, reason=reason)
    who = " and ".join(w for w, on in (("plan A", redo_a), ("plan B", redo_b)) if on)
    return GateResult.sent_back(failed, f"sent back: {who} rewritten, then the file is read and checked again")


def file_trust(layer_c: str | None, ext_a: dict) -> tuple[str, str]:
    """A passed file's label (04 §7.2; 06 U-CONF-03; R-030, X-29, N14) and why: "full" (Fully checked) only when a
    second version agreed (layer c) and the file prints a total or another control figure; otherwise "single" (Checked:
    one source). The same rule as the file-based gate (`pg.checks.extraction_gate._confidence`)."""
    controls = ext_a.get("controls") or {}
    totals = bool(controls.get("printed_totals")) or any(
        k in controls for k in ("closing_balance", "new_balance", "accounts", "total_debit"))
    if layer_c == "pass" and totals:
        return "full", "read twice, both versions match, totals add up"
    return "single", ("only one version was sent, so we couldn't compare" if totals
                      else "the file prints no totals to tie to")


class _Tasks:
    """The step-4 tasks of a file, shaped like a StepCtx for read_step.reader_b_task."""

    def __init__(self, conn, job_id: str, file_id: str):
        self.tasks = [{"id": i, "kind": k} for i, k in conn.execute(
            """SELECT t.id::text, t.kind FROM tasks t JOIN job_steps s ON s.id = t.job_step_id
               WHERE t.job_id = %s AND s.step_no = 4 AND s.file_id = %s AND t.status IN ('submitted', 'accepted')
               ORDER BY t.created_at DESC""", (job_id, file_id))]


def _independent(ctx: StepCtx) -> list[str]:
    """The reader-B task and the step-3 plan tasks: a later AI task of this file runs in a different session."""
    reader = reader_b_task(_Tasks(ctx.conn, ctx.job["id"], ctx.step["file_id"]))
    return ([reader["id"]] if reader else []) + plans_tasks(ctx.conn, ctx.job["id"], ctx.step["file_id"])


def plans_tasks(conn, job_id: str, file_id: str) -> list[str]:
    from services.orchestrator.reading import recipe_tasks

    return recipe_tasks(conn, job_id, file_id)


def _expected(ext: dict, inv: dict, vid: str, value) -> str | None:
    """What the source cell itself means, re-read by code: the tester's answer only points to the spot."""
    _, cid, _, _ = layer_d._value(ext, inv, vid)
    if cid is None:
        return None
    cell, field = inv["cells"][cid], vid.rpartition(".")[2]
    if field in DATE_FIELDS:
        possible = sorted(d.isoformat() for d in dates.possible(cell["printed_text"]))
        return str(value) if str(value) in possible else (possible[0] if possible else None)
    if cell.get("value") is None:
        return None
    try:
        size = abs(money.scaled(Decimal(str(cell["value"])), ext.get("scale_printed", "units")))
    except Exception:                                     # a text cell: nothing for code to compare, never a crash
        return None
    return str(-size if value is not None and Decimal(str(value)) < 0 else size)


def _submission(payloads: list[dict], ext: dict, inv: dict,
                served: list[str] | None = None) -> tuple[dict, list[str]]:
    """The MCP test_findings submissions of every batch, in layer_d's form. `served` are the value ids the testers
    were given: test_findings.v1 allows only a lower-case field, so an answer names a served id like
    `controls.printed_grand_total.EUR` as `...printed_grand_total` + `eur`; it is matched back to the served id."""
    as_served = {v.lower(): v for v in served or []}
    checklist, verified, findings, cannot_see = {}, [], [], []
    for p in payloads:
        for mcp_key, item in CHECKLIST.items():
            verdict = p["checklist"].get(mcp_key, {}).get("verdict")
            if verdict is None:
                continue
            if verdict == "problem":
                checklist[item] = "fail"
                findings.append({"severity": "blocking", "kind": f"checklist_{item}", "item": item,
                                 "text": p["checklist"][mcp_key].get("note", "")})
            else:
                checklist.setdefault(item, "pass")
        for v in p["verifications"]:
            vid = f"{v['record_id']}.{v['field']}"
            vid = as_served.get(vid.lower(), vid)
            if v["agrees"] == "cannot_see":
                cannot_see.append(vid)
                continue
            entry = {"value_id": vid, "result": "match" if v["agrees"] == "yes" else "differs",
                     "page_shows": v["printed_value_seen"]}
            if v["agrees"] == "no":
                value, _, _, _ = layer_d._value(ext, inv, vid)
                entry["expected"] = _expected(ext, inv, vid, value)
            verified.append(entry)
        for f in p["findings"]:
            if f["severity"] != "blocking":
                continue
            if f["kind"] == "fake_record":
                findings += [{"severity": "blocking", "kind": "fake_record", "record_id": rid, "text": f["text"]}
                             for rid in f["record_ids"] or [None]]
            elif f["kind"] == "missing_record" and f.get("locator"):
                findings.append({"severity": "blocking", "kind": "missing_record", "locator": f["locator"],
                                 "text": f["text"]})
            else:
                findings.append({"severity": "blocking", "kind": f["kind"], "record_ids": f["record_ids"],
                                 "text": f["text"], "rule": f.get("rule")})
    return {"checklist": checklist, "verified": verified, "findings": findings}, cannot_see


def settle_unseen(value_ids: list[str], ext: dict, inv: dict, data: bytes | None, fmt: str | None) -> tuple[list[dict], list[str]]:
    """Reads each `cannot_see` value's spot a third way (04 §4.7). Settled only when the file holds at that spot exactly
    the characters the reading stored; anything else stays open for a person. A settled value is resolved, as 04 §4.6
    counts it, and never taken from the tester. Returns (entries for the verified list, value ids still open)."""
    settled, still_open = [], []
    for vid in value_ids:
        _, cid, _, _ = layer_d._value(ext, inv, vid)
        cell = inv["cells"].get(cid) if cid else None
        method, text = layer_b._read(cell["locator"], data, fmt) if cell and data is not None else (None, None)
        if text is not None and str(text).strip() == cell["printed_text"].strip():
            settled.append({"value_id": vid, "result": "match", "page_shows": str(text), "third_method": method})
        else:
            still_open.append(vid)
    return settled, still_open


def _save_template(ctx: StepCtx, r: dict, trust: str) -> str:
    p = plans(ctx.conn, ctx.job["id"], ctx.step["file_id"])
    if p is None:
        return "no template: the reading plan is no longer confirmed"
    reader = reader_b_task(_Tasks(ctx.conn, ctx.job["id"], ctx.step["file_id"]))
    return save_template_after_full_pass(
        ctx.conn, file_id=ctx.step["file_id"], client_id=ctx.job["client_id"], fingerprint=p["fingerprint"],
        recipe_a_id=p["recipe_a_id"], recipe_b=r["recipe_b"] if reader else None,
        reader_b_task_id=reader["id"] if reader else None, trust=trust, template_id=p["template_id"])
