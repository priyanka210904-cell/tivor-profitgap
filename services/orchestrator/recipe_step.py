"""Step 3 Reading recipe as a per-file StepDef (04 §3 step 3, gate G3).

For each file: a saved template for its format skips the step. Otherwise the `recipe` worker (judgment) writes
recipe A from reader A's sample view; code runs it at once and ties it out (layer-(a) checks: a bad recipe must
fail, R-029). Only a recipe that ties out goes to the `recipe_test` tester (fresh session, another person first,
route page images, never the worker's view), who answers the fixed 7-item checklist. Then the job owner confirms
once per new format. Parts other owners build come through services/orchestrator/hooks.py; without them the file
waits and says which part is missing.

Also owned here, one copy for both doors (MCP #29-#31 in services/mcp/tools/recipe.py and the web routes
recipe.get / recipe.confirm / recipe.map in services/api/routes/steps.py): `recipe_view`, `confirm_check` /
`confirm_apply`, `map_check` / `map_apply`; and `save_template_after_full_pass`, the one function a step-5 gate calls
after a file passed every layer (04 §3 step 4, CLAUDE.md §9.2 item 59).
"""

from __future__ import annotations

import json
import re

from pg.core.errors import TivorError
from pg.recipes.grammar import recipe_guide
from pg.storage import get_bytes, put_bytes
from services.orchestrator import hooks
from services.orchestrator.engine import GateResult, StepCtx
from services.orchestrator.queue.results import accepted_payload
from services.orchestrator.queue.slices import add_slice
from services.orchestrator.reading import reader_b_tasks, send_back_feedback

CHECKLIST = ("date_format", "sign", "scale", "totals", "informational_tables", "not_records", "coverage")


def _fingerprint(ctx: StepCtx) -> str | None:
    fn = hooks.get("fingerprint")
    return fn(ctx.conn, ctx.step["file_id"]) if fn else None


def template_for(conn, fingerprint: str) -> str | None:
    """The active saved template (a recipe PAIR proved by a full step-5 pass, recipe_templates; §9.2 item 59)."""
    row = conn.execute("""SELECT id::text FROM recipe_templates WHERE format_fingerprint = %s AND status = 'active'
                          ORDER BY created_at DESC LIMIT 1""", (fingerprint,)).fetchone()
    return row[0] if row else None


def format_confirmed(conn, fingerprint: str) -> bool:
    """04 §3 step 3: the person confirms once per NEW format."""
    return conn.execute("""SELECT 1 FROM recipes WHERE format_fingerprint = %s
                             AND status IN ('confirmed', 'template')""", (fingerprint,)).fetchone() is not None


def _tie_key(ctx: StepCtx) -> str:
    return f"jobs/{ctx.job['id']}/files/{ctx.step['file_id']}/recipe_tie_out_try{ctx.step['attempt']}.json"


def _stored_tie(ctx: StepCtx) -> dict | None:
    try:
        return json.loads(get_bytes(_tie_key(ctx)))
    except (FileNotFoundError, OSError):
        return None


def hand_map(conn, step: dict) -> dict | None:
    """The person's column map for THIS try (04 §3 step 3: after 3 failed recipe tries), if they gave one."""
    import json as _json

    for (payload,) in conn.execute(
            """SELECT payload_enc FROM human_decisions WHERE job_step_id = %s AND kind = 'map_columns'
               ORDER BY decided_at DESC""", (step["id"],)):
        data = _json.loads(bytes(payload))
        if data.get("for_attempt") == step["attempt"]:
            return data
    return None


def source(ctx: StepCtx) -> dict | None:
    """Where this try's recipe comes from: the recipe AI's accepted submission, or the person's hand map."""
    worker = next((t for t in ctx.tasks if t["kind"] == "recipe"), None)
    if worker is not None:
        payload = accepted_payload(ctx.conn, worker["id"])
        if payload is None:
            return None
        row = recipe_row(ctx.conn, worker["id"])
        return {"recipe": payload["recipe"], "task_id": worker["id"], "recipe_id": row[0] if row else None}
    hand = hand_map(ctx.conn, ctx.step)
    if hand is None:
        return None
    body = ctx.conn.execute("SELECT body FROM recipes WHERE id = %s", (hand["recipe_id"],)).fetchone()[0]
    return {"recipe": body, "task_id": None, "recipe_id": hand["recipe_id"]}


def _structured(ctx: StepCtx) -> str | None:
    from pg.parsers.structured import STRUCTURED
    row = ctx.conn.execute("SELECT format::text FROM files WHERE id = %s", (ctx.step["file_id"],)).fetchone()
    return row[0] if row and row[0] in STRUCTURED else None


def recipe_row(conn, task_id: str) -> tuple | None:
    return conn.execute("SELECT id::text, status, format_fingerprint FROM recipes WHERE proposed_task_id = %s",
                        (task_id,)).fetchone()


def previous_try(ctx: StepCtx) -> tuple[dict | None, dict]:
    """The try before this one: code's tie-out of its plan, the plan, and its tester's answer (what exists)."""
    attempt = ctx.step["attempt"]
    try:
        tie = json.loads(get_bytes(
            f"jobs/{ctx.job['id']}/files/{ctx.step['file_id']}/recipe_tie_out_try{attempt - 1}.json"))
    except (FileNotFoundError, OSError):
        tie = None
    started = ctx.step.get("started_at")
    rows = ctx.conn.execute(
        """SELECT id::text, kind FROM tasks WHERE job_step_id = %s AND kind IN ('recipe', 'recipe_test')
             AND (%s::timestamptz IS NULL OR created_at < %s::timestamptz)
           ORDER BY created_at DESC""", (ctx.step["id"], started, started)).fetchall()
    last = {}
    for tid, kind in rows:
        last.setdefault(kind, tid)
    worker = accepted_payload(ctx.conn, last["recipe"]) if "recipe" in last else None
    tester = accepted_payload(ctx.conn, last["recipe_test"]) if "recipe_test" in last else None
    return tie, {"recipe": (worker or {}).get("recipe"), "tester": tester}


FAMILY = {"tsv": "csv", "txt": "csv", "xlsm": "xlsx", "xls": "xlsx", "doc": "docx"}


def library_draft(src: dict) -> tuple[str, dict] | None:
    """A saved reading plan from Tivor's library (pg/recipes/templates) that already reads THIS file and passes every
    layer-(a) code check on it: (name, plan A). Served to the first try's writer as a starting plan, so the AI
    checks and adapts a plan that works instead of writing one from nothing (accuracy work, 2026-11-27). The writer
    still submits its own plan; code ties it out, a separate tester checks it and the owner confirms, as always
    (W1). Layout only: a plan holds no value from any file. PDF is left out (owner, 2026-11-27)."""
    from pg.checks import layer_a
    from pg.recipes import templates
    from services.orchestrator.reading import reading_a

    family = FAMILY.get(src["format"], src["format"])
    if family == "pdf":
        return None
    for name, (plan, _b) in sorted(templates().items()):
        if plan.get("format") != family:
            continue
        try:
            inv, ext = reading_a(src, plan)
        except (KeyError, TypeError, ValueError, AttributeError, IndexError):
            continue                                  # a plan that does not fit this file is simply not offered
        if ext.get("status") != "extracted" or not ext.get("records"):
            continue
        if all(c["passed"] is not False for c in layer_a.run(ext, inv)["checks"]):
            return name, plan
    return None


def pair_problems(src: dict, plan_a: dict, plan_b: dict) -> list[str]:
    """What fails when a library pair reads this file: each reader with its own plan, every layer-(a) check
    (empty = both readings pass everything, as step 3 ties out recipe A)."""
    from pg.checks import layer_a
    from services.orchestrator.reading import reading_a, reading_b

    problems = []
    for role, read, plan in (("A", reading_a, plan_a), ("B", reading_b, plan_b)):
        try:
            inv, ext = read(src, plan)
        except (KeyError, TypeError, ValueError, AttributeError, IndexError) as err:
            problems.append(f"reader {role}: the plan could not be run ({err!r})")
            continue
        if ext.get("status") != "extracted" or not ext.get("records"):
            detail = ext["flags"][0]["detail"] if ext.get("flags") else "no records"
            problems.append(f"reader {role}: {detail}")
            continue
        problems += [f"reader {role}: {c['check_id']} {c['name']}" for c in layer_a.run(ext, inv)["checks"]
                     if c["passed"] is False]
    return problems


def library_pair(src: dict) -> tuple[str, dict, dict] | None:
    """The first library pair (pg/recipes/templates, by name) that both readers pass on THIS file with every
    layer-(a) check: (name, plan A, plan B). PDF never (owner, 2026-11-27). Layout only: a plan holds no value."""
    from pg.recipes import templates

    family = FAMILY.get(src["format"], src["format"])
    if family == "pdf":
        return None
    # a plan made for one exact layout is tried before a broad `generic_` one that finds its columns by their names
    for name, (plan_a, plan_b) in sorted(templates().items(), key=lambda kv: (kv[0].startswith("generic_"), kv[0])):
        if plan_a.get("format") == family and plan_b.get("format") == family and not pair_problems(src, plan_a, plan_b):
            return name, plan_a, plan_b
    return None


LIBRARY_NOTE = "Tivor library template"


def library_apply(conn, file_id: str, fingerprint: str) -> str | None:
    """Owner decision 2026-12-01: a library pair that reads this file and passes every layer-(a) check with both
    readers is saved as this format's template (the rows a full step-5 pass writes, proof single_source), so step 3
    asks no AI and step 4 reads with the pair; step 5 still proves the reading in full. Setting
    LIBRARY_TEMPLATES=draft_only (environment; default auto) keeps the old way: the pair is only offered to the AI
    writer as a draft. Not a Rules-screen setting: 02 §5.6 owns that list (PROGRESS D157 asks the owner).
    Returns the saved template's id, or None."""
    from pg.core.env import setting

    if setting("LIBRARY_TEMPLATES", "auto") != "auto":
        return None
    get_source = hooks.get("file_source")
    try:
        src = get_source(conn, file_id) if get_source else None
    except FileNotFoundError:
        src = None
    found = library_pair(src) if src else None
    if found is None:
        return None
    name, plan_a, plan_b = found
    client_id = conn.execute("SELECT client_id::text FROM files WHERE id = %s", (file_id,)).fetchone()[0]
    ids = []
    for plan in (plan_a, plan_b):
        version = conn.execute("SELECT coalesce(max(version), 0) + 1 FROM recipes WHERE format_fingerprint = %s",
                               (fingerprint,)).fetchone()[0]
        ids.append(conn.execute(
            """INSERT INTO recipes (client_id, format_fingerprint, version, body, status, proven_on_file_id)
               VALUES (%s, %s, %s, %s::jsonb, 'template', %s) RETURNING id::text""",
            (client_id, fingerprint, version, json.dumps(plan), file_id)).fetchone()[0])
    return conn.execute(
        """INSERT INTO recipe_templates (format_fingerprint, recipe_a_id, recipe_b_id, proof, proven_on_file_id,
                                         client_id, status)
           VALUES (%s, %s, %s, 'single_source', %s, %s, 'active') RETURNING id::text""",
        (fingerprint, ids[0], ids[1], file_id, client_id)).fetchone()[0]


def template_note(conn, template_id: str) -> str:
    """The gate's words for a skipped step 3: the saved template, and the library pair it came from (if any)."""
    from pg.recipes import templates

    row = conn.execute("""SELECT r.body FROM recipe_templates t JOIN recipes r ON r.id = t.recipe_a_id
                          WHERE t.id = %s""", (template_id,)).fetchone()
    name = next((n for n, (plan_a, _b) in sorted(templates().items()) if row and plan_a == row[0]), None)
    return (f"saved template {template_id} for this format"
            + (f" ({LIBRARY_NOTE} {name}, used automatically: both readers passed every code check on this file)"
               if name else ""))


def draft_note(name: str, plan: dict) -> str:
    return "\n".join([
        f"A saved reading plan from Tivor's library ({name}) reads this file and passes every code check on it.",
        "It was written for another file of a similar layout. Check every part of it against the sample: the header,",
        "each column, the sign, the scale, the totals and the rows it leaves out. Submit it if it fits this file, or",
        "correct what does not fit (recipe_id and format_fingerprint must describe this file). Code checks your plan",
        "again and a separate check compares it with the page images.",
        "", json.dumps(plan, sort_keys=True, indent=1)])


def _gate_id(check_id: str) -> str:
    return check_id if check_id.startswith("tie_out:") else f"tie_out:{check_id}"


def retry_feedback(attempt: int, tie: dict | None, previous: dict) -> str | None:
    """What went wrong with the previous try's reading plan, for the writer of this try (recipe rework batch 1,
    2026-11-13: a retry used to get the same inputs and repeat its mistake). Code's findings about the file and the
    old plan only, never the answer (W7)."""
    if attempt < 2:
        return None
    failed = [c for c in (tie or {}).get("checks", []) if not c.get("pass")]
    tester = previous.get("tester") or {}
    problems = [(k, v.get("note", "")) for k, v in (tester.get("checklist") or {}).items() if v.get("verdict") == "problem"]
    findings = [f for f in tester.get("findings") or [] if f.get("severity") == "blocking"]
    if not failed and not problems and not findings:
        return None
    lines = [f"What went wrong with your team's earlier try (try {attempt - 1}) at the reading plan for this file.",
             "These are facts code and the tester found about the file and that plan; they do not say how to fix it.",
             "Write a plan that handles every row below; you may start from the old plan.", ""]
    if failed:
        lines.append("Code's checks that failed (check: what code found):")
        lines += [f"- {_gate_id(c['check_id'])}: {c.get('note', '')}" for c in failed]     # the ids the gate records
    if (tie or {}).get("first_rows"):
        lines += ["", "The file's first rows, exactly as row patterns (header_row_regex, start_regex, ...) see them:",
                  "each row's cells joined by commas, empty cells included:"]
        lines += [f"- row {k}: {text}" for k, text in enumerate(tie["first_rows"], start=1)]
    if (tie or {}).get("problem_rows"):
        lines += ["", "The rows those checks point to, exactly as printed (record: where | cell: text):"]
        lines += [f"- {rid}: {text}" for rid, text in tie["problem_rows"].items()]
    causes = [f"- {d['check_id']} at {d['where']}: {c}" for d in (tie or {}).get("diagnosis", []) for c in d["causes"]]
    if causes:
        lines += ["", "Likely causes code found (from the differences and the file's cells):"] + causes
    if problems or findings:
        lines += ["", "The tester's problems (it compared the plan with the page images):"]
        lines += [f"- checklist {k}: {note}" for k, note in problems]
        lines += [f"- {f.get('kind')}: {f.get('text')}" for f in findings]
    if previous.get("recipe"):
        lines += ["", "The plan of that try:", json.dumps(previous["recipe"], sort_keys=True, indent=1)]
    return "\n".join(lines)

def _last_failures(conn, step_id: str) -> list[dict]:
    """The failed checks of this file's latest try; [] on the first try or after a pass."""
    row = conn.execute("""SELECT passed, checks FROM gate_results WHERE job_step_id = %s ORDER BY attempt DESC LIMIT 1""",
                       (step_id,)).fetchone()
    return [] if row is None or row[0] else [c for c in row[1] if not c.get("pass")]


def last_try_note(failed: list[dict]) -> str | None:
    """What a new try is told: what did not pass, as the gate recorded it. It states the problem, never an answer."""
    if not failed:
        return None
    return "\n".join(["The last try of this reading plan did not pass. What failed:",
                      *[f"- {c.get('check_id')}: {c.get('note')}" for c in failed],
                      "Write the whole plan again. Check these against the file; do not assume they are right."])


class RecipeStep:
    key = "3"
    per_file = True

    def make_tasks(self, ctx: StepCtx) -> list[dict]:
        if _structured(ctx):
            return []                                     # the file names its own fields: no reading plan
        fp = _fingerprint(ctx)
        if fp is None or template_for(ctx.conn, fp) or hand_map(ctx.conn, ctx.step):
            return []                                     # template, or the person mapped the columns by hand
        if ctx.step["attempt"] == 1 and library_apply(ctx.conn, ctx.step["file_id"], fp):
            return []                                     # a library pair reads this file: it is the template now
        sample = hooks.get("sample_slices")
        slices = sample(ctx.conn, ctx.job["id"], ctx.step["file_id"]) if sample else None
        if not slices:
            return []
        fmt = ctx.conn.execute("SELECT format::text FROM files WHERE id = %s", (ctx.step["file_id"],)).fetchone()[0]
        guide = add_slice(ctx.conn, job_id=ctx.job["id"], kind="fact_sheet", route="fact_sheet",
                          content=recipe_guide(fmt or "csv"))
        inputs = [*slices, guide]
        if ctx.step["attempt"] == 1:                      # a plan from the library that already reads this file
            from services.orchestrator.reading import source as file_source
            try:
                draft = library_draft(file_source(ctx.conn, ctx.step["file_id"]))
            except FileNotFoundError:
                draft = None
            if draft:
                inputs.append(add_slice(ctx.conn, job_id=ctx.job["id"], kind="fact_sheet", route="fact_sheet",
                                        content=draft_note(*draft)))
        back = send_back_feedback(ctx.job["id"], ctx.step["file_id"], "a") \
            if ctx.step.get("rerun_reason") in ("plan_a_fault", "plan_fault") and ctx.step["attempt"] == 1 else None
        if back:                                          # part 3 sent this plan back: what it found
            inputs.append(add_slice(ctx.conn, job_id=ctx.job["id"], kind="fact_sheet", route="fact_sheet", content=back))
        if ctx.step["attempt"] > 1:                       # a retry is told what went wrong with the last plan
            tie, previous = previous_try(ctx)
            feedback = retry_feedback(ctx.step["attempt"], tie, previous)
            if feedback:
                inputs.append(add_slice(ctx.conn, job_id=ctx.job["id"], kind="fact_sheet", route="fact_sheet",
                                        content=feedback))
        readers_b = reader_b_tasks(ctx.conn, ctx.job["id"], ctx.step["file_id"])   # part 2 runs beside this part
        return [dict(kind="recipe", role_class="worker", input_slice_ids=inputs, prompt_id="recipe",
                     prompt_version="v2", schema_id="recipe", schema_version="v1",
                     priority=180, independence_group=f"{ctx.job['id']}/{ctx.step['file_id']}/recipe",
                     differ_session_from=readers_b, prefer_other_person_from=readers_b)]

    def followups(self, ctx: StepCtx) -> list[dict]:
        src = source(ctx)
        if src is None or any(t["kind"] == "recipe_test" for t in ctx.tasks):
            return []
        payload = {"recipe": src["recipe"]}
        worker = {"id": src["task_id"]} if src["task_id"] else None
        if worker is not None and recipe_row(ctx.conn, worker["id"]) is None:
            fp = _fingerprint(ctx)
            version = ctx.conn.execute("SELECT coalesce(max(version), 0) + 1 FROM recipes WHERE format_fingerprint = %s",
                                       (fp,)).fetchone()[0]
            ctx.conn.execute(
                """INSERT INTO recipes (client_id, format_fingerprint, version, body, status, proposed_task_id)
                   VALUES (%s, %s, %s, %s::jsonb, 'proposed', %s)""",
                (ctx.job["client_id"], fp, version, json.dumps(payload["recipe"]), worker["id"]))
        tie = _stored_tie(ctx)
        if tie is None:
            run = hooks.get("tie_out")
            if run is None:
                return []                                 # the gate says the interpreter is missing
            tie = run(ctx.conn, ctx.step["file_id"], payload["recipe"])
            put_bytes(_tie_key(ctx), json.dumps(tie, sort_keys=True).encode())
        return []          # no plan tester here: part 3's one tester checks the reading against the pages (2026-12-08)

    def gate(self, ctx: StepCtx) -> GateResult:
        fmt = _structured(ctx)
        if fmt:
            return GateResult.skipped(f"a {fmt} file names its own fields: both readers are code, no reading plan")
        fp = _fingerprint(ctx)
        if fp is None:
            return GateResult.blocked(hooks.missing("fingerprint"))
        template = template_for(ctx.conn, fp)
        if template:
            return GateResult.skipped(template_note(ctx.conn, template))
        src = source(ctx)
        if src is None:
            if any(t["kind"] == "recipe" for t in ctx.tasks):
                return GateResult.blocked("the recipe submission is not stored")
            return GateResult.blocked(hooks.missing("sample_slices"))
        tie = _stored_tie(ctx)
        if tie is None:
            return GateResult.blocked(hooks.missing("tie_out"))
        if not tie["passed"]:
            return GateResult.failed([{**c, "check_id": f"tie_out:{c['check_id']}"} for c in tie["checks"]
                                      if not c.get("pass")] or [{"check_id": "tie_out", "pass": False}])
        recipe_id = src["recipe_id"] or recipe_row(ctx.conn, src["task_id"])[0]
        status = ctx.conn.execute("SELECT status FROM recipes WHERE id = %s", (recipe_id,)).fetchone()[0]
        if status == "proposed":
            ctx.conn.execute("UPDATE recipes SET status = 'tested' WHERE id = %s", (recipe_id,))
        # "Read the file" (owner, 2026-12-08): the page check and the owner's once-per-format confirmation come at
        # the end of part 3 (gate_step), on the reading itself, after both readings and every code check.
        return GateResult.passed([
            {"check_id": "tie_out", "pass": True, "evidence_key": _tie_key(ctx), "note": "layer (a) checks on the file"},
        ])


# --- the saved template (04 §3 steps 3-4; CLAUDE.md §9.2 items 10 and 59) ----------------------------------------

def save_template_after_full_pass(conn, *, file_id: str, client_id: str, fingerprint: str, recipe_a_id: str,
                                  recipe_b: dict | None, reader_b_task_id: str | None, trust: str,
                                  template_id: str | None = None) -> str:
    """Save the recipe pair as this format's template. Call it ONLY after the file passed every step-5 layer
    (a, b, c and d). Returns the one-line note for the gate's `template` check.

    template_id     the file was read with a saved template already: nothing new is saved
    recipe_b None   reader B submitted records with locators, not a recipe: no template (item 59), so the next file
                    of this format runs steps 3 and 4 again
    trust           'single' (one version: proof single_source) or 'full' (a twin agreed: proof full)
    """
    if template_id and template_id.startswith("code:"):
        return "a structured file: both readers are code, there is no reading plan to save"
    if template_id:
        return f"read with saved template {template_id}"
    if recipe_b is None or reader_b_task_id is None:
        return "no template: reader B submitted records, not a recipe (the next file of this format is read again)"
    proof = "single_source" if trust == "single" else "full"
    version = conn.execute("SELECT coalesce(max(version), 0) + 1 FROM recipes WHERE format_fingerprint = %s",
                           (fingerprint,)).fetchone()[0]
    recipe_b_id = conn.execute(
        """INSERT INTO recipes (client_id, format_fingerprint, version, body, status, proposed_task_id)
           VALUES (%s, %s, %s, %s::jsonb, 'template', %s) RETURNING id::text""",
        (client_id, fingerprint, version, json.dumps(recipe_b), reader_b_task_id)).fetchone()[0]
    conn.execute("UPDATE recipes SET status = 'template', proven_on_file_id = %s WHERE id = %s",
                 (file_id, recipe_a_id))
    tid = conn.execute(
        """INSERT INTO recipe_templates (format_fingerprint, recipe_a_id, recipe_b_id, proof, proven_on_file_id,
                                         client_id, status)
           VALUES (%s, %s, %s, %s, %s, %s, 'active') RETURNING id::text""",
        (fingerprint, recipe_a_id, recipe_b_id, proof, file_id, client_id)).fetchone()[0]
    return f"saved template {tid} (recipe pair, proof {proof})"


# --- the person's confirm and hand map (one copy for both doors) ---------------------------------------------------

def _not_found() -> TivorError:
    return TivorError("not_found", "NOT_FOUND", "That reading plan was not found.", "Check the file with pg_job_get.")


def recipe_view(conn, me, file_id: str, job_id: str | None = None) -> dict:
    """Where step 3 stands for one file. `me` is the caller (MCP Caller or web WebUser: `user_id` is read)."""
    from services.mcp.caller import require_client

    try:
        row = conn.execute(
            """SELECT j.client_id::text, s.id::text, s.status::text, s.attempt, s.escalation_note, s.started_at,
                      j.id::text, j.owner_id::text
               FROM job_steps s JOIN jobs j ON j.id = s.job_id
               WHERE s.step_no = 3 AND s.file_id = %s::uuid AND (%s::uuid IS NULL OR s.job_id = %s::uuid)""",
            (file_id, job_id, job_id)).fetchone()
    except Exception:
        row = None
    if row is None:
        raise _not_found()
    client_id, step_id, status, attempt, note, started, job_id, owner_id = row
    require_client(conn, me, client_id)
    corrected = _corrected_plan(conn, job_id, file_id)
    if status == "passed" and corrected is not None:      # step 5 corrected the confirmed plan: the owner confirms it
        return corrected | {"job_id": job_id, "file_id": file_id, "owner_id": owner_id}
    tasks = {k: t for t, k in conn.execute(
        "SELECT id::text, kind FROM tasks WHERE job_step_id = %s AND created_at >= %s", (step_id, started)).fetchall()} \
        if started else {}
    recipe = conn.execute("SELECT id::text, status, body FROM recipes WHERE proposed_task_id = %s",
                          (tasks.get("recipe"),)).fetchone() if "recipe" in tasks else None
    hand = hand_map(conn, {"id": step_id, "attempt": attempt})
    if recipe is None and hand is not None:
        recipe = conn.execute("SELECT id::text, status, body FROM recipes WHERE id = %s",
                              (hand["recipe_id"],)).fetchone()
    tester = accepted_payload(conn, tasks["recipe_test"]) if "recipe_test" in tasks else None
    esc = conn.execute("SELECT choices FROM escalations WHERE job_step_id = %s AND closed_at IS NULL",
                       (step_id,)).fetchone()
    try:
        tie = json.loads(get_bytes(f"jobs/{job_id}/files/{file_id}/recipe_tie_out_try{attempt}.json"))
    except (FileNotFoundError, OSError):
        tie = None
    if status == "passed" and recipe is not None and recipe[1] == "tested":     # confirmed at the end of part 3
        part3 = conn.execute("""SELECT status::text FROM job_steps WHERE job_id = %s AND file_id = %s
                                  AND step_no = 5 AND sub_step IS NULL""", (job_id, file_id)).fetchone()
        if part3 and part3[0] == "waiting_person":
            status = "waiting_person"
    waiting = note[len("blocked: "):] if note and note.startswith("blocked: ") else (
        "the job owner confirms this reading plan" if status == "waiting_person" else None)
    return {"job_id": job_id, "file_id": file_id, "owner_id": owner_id, "step_status": status,
            "waiting_for": waiting, "recipe_id": recipe[0] if recipe else None,
            "recipe_status": recipe[1] if recipe else None, "recipe": recipe[2] if recipe else None, "tie_out": tie,
            "tester_checklist": tester["checklist"] if tester else None,
            "can_map_columns": esc is not None and "map_columns" in (esc[0] or [])}


def _corrected_plan(conn, job_id: str, file_id: str) -> dict | None:
    """A reader-A plan a step-5 diagnosis changed and code re-proved on the whole file, waiting for the owner's
    confirmation (services/orchestrator/diagnose_step.py), in recipe_view's shape; None when there is none."""
    row = conn.execute(
        """SELECT r.id::text, r.status, r.body, s.status::text, s.attempt, s.run, t.id::text
           FROM job_steps s JOIN tasks t ON t.job_step_id = s.id AND t.kind = 'diagnose'
           JOIN recipes r ON r.proposed_task_id = t.id
           WHERE s.job_id = %s AND s.step_no = 5 AND s.file_id = %s AND r.status = 'tested'
             AND s.status = 'waiting_person'
           ORDER BY r.version DESC LIMIT 1""", (job_id, file_id)).fetchone()
    if row is None:
        return None
    from services.orchestrator.diagnose_step import outcome_key
    rid, rstatus, body, sstatus, attempt, run, task_id = row
    try:
        done = json.loads(get_bytes(f"jobs/{job_id}/files/{file_id}/{outcome_key(attempt, run)}.json"))
    except (FileNotFoundError, OSError):
        done = {}
    tie = {"passed": True, "checks": done.get("after_checks") or [], "preview": done.get("preview")}
    return {"step_status": sstatus, "waiting_for": "the job owner confirms the corrected reading plan",
            "recipe_id": rid, "recipe_status": rstatus, "recipe": body, "tie_out": tie, "tester_checklist": None,
            "can_map_columns": False, "corrected": True, "explanation": done.get("explanation")}


def recipe_job(conn, *, recipe_id: str | None = None, file_id: str | None = None) -> tuple[str, str] | None:
    """(job id, client id) of a reading plan or a file's step 3, for audit rows only (no access check, no data)."""
    try:
        if recipe_id is not None:
            row = conn.execute(
                """SELECT s.job_id::text, r.client_id::text FROM recipes r
                   LEFT JOIN tasks t ON t.id = r.proposed_task_id
                   LEFT JOIN human_decisions d ON r.proposed_task_id IS NULL AND d.kind = 'map_columns'
                        AND convert_from(d.payload_enc, 'UTF8')::jsonb ->> 'recipe_id' = r.id::text
                   JOIN job_steps s ON s.id = coalesce(t.job_step_id, d.job_step_id) WHERE r.id = %s::uuid""",
                (recipe_id,)).fetchone()
        else:
            row = conn.execute("SELECT job_id::text, client_id::text FROM files WHERE id = %s::uuid",
                               (file_id,)).fetchone()
    except Exception:
        return None
    return (row[0], row[1]) if row else None


def confirm_check(conn, me, args: dict) -> dict:
    from services.mcp.caller import require_client

    try:
        row = conn.execute(
            """SELECT r.id::text, r.status, r.format_fingerprint, j.id::text, j.client_id::text, j.owner_id::text,
                      j.code, s.id::text, s.status::text
               FROM recipes r
               LEFT JOIN tasks t ON t.id = r.proposed_task_id
               LEFT JOIN human_decisions d ON r.proposed_task_id IS NULL AND d.kind = 'map_columns'
                    AND convert_from(d.payload_enc, 'UTF8')::jsonb ->> 'recipe_id' = r.id::text
               JOIN job_steps s ON s.id = coalesce(t.job_step_id, d.job_step_id)
               JOIN jobs j ON j.id = s.job_id
               WHERE r.id = %s::uuid""", (args.get("recipe_id", ""),)).fetchone()
    except Exception:
        row = None
    if row is None:
        raise _not_found()
    recipe_id, status, fp, job_id, client_id, owner_id, code, step_id, step_status = row
    require_client(conn, me, client_id)
    if me.user_id != owner_id:
        raise TivorError("refused", "REFUSED_ROLE", "Only the job owner confirms a reading plan.",
                         "Ask the job owner to confirm it.")
    part3 = conn.execute("""SELECT s5.status::text FROM job_steps s3 JOIN job_steps s5 ON s5.job_id = s3.job_id
                              AND s5.file_id = s3.file_id AND s5.step_no = 5 AND s5.sub_step IS NULL
                            WHERE s3.id = %s""", (step_id,)).fetchone()
    step_status = part3[0] if part3 else None             # confirmed at the end of part 3 (2026-12-08)
    if status != "tested" or step_status != "waiting_person":
        raise TivorError("refused", "REFUSED_STAGE_LOCKED",
                         "This reading plan is not ready to confirm: the file must be read twice and pass every check first.",
                         "pg_recipe_get shows where it stands.")
    return {"client_id": client_id, "job_id": job_id, "step_id": step_id,
            "summary": f"Job {code}: the reading plan for this file format looks right (it tied out, a second separate "
                       f"reading agreed and the page check passed). Use it for this format."}


def confirm_apply(conn, me, args: dict, via: str) -> dict:
    info = confirm_check(conn, me, args)
    conn.execute("UPDATE recipes SET status = 'confirmed', confirmed_by = %s, confirmed_at = now() WHERE id = %s",
                 (me.user_id, args["recipe_id"]))
    conn.execute(
        """INSERT INTO human_decisions (job_id, job_step_id, kind, payload_enc, decided_by, via)
           VALUES (%s, %s, 'confirm_recipe', %s, %s, %s)""",
        (info["job_id"], info["step_id"], json.dumps({"recipe_id": args["recipe_id"]}).encode(), me.user_id, via))
    conn.execute("SELECT pg_notify('job_changed', %s)", (info["job_id"],))
    return {"recipe_id": args["recipe_id"], "status": "confirmed"}


_SETTINGS = ("format", "carry_down", "line", "from", "extract_regex", "output", "as", "currency", "join_wrapped",
             "control")


def _place(col: str, fixed: bool):
    """Where the person says a field is: a column number ("3"), an Excel column letter ("C"), or, in a fixed-width
    file, its characters ("13-41"). Anything else is refused."""
    text = str(col).strip().upper()
    if fixed:
        m = re.fullmatch(r"(\d{1,4})-(\d{1,4})", text)
        if m and 0 < int(m.group(1)) <= int(m.group(2)):
            return {"chars": f"{int(m.group(1))}-{int(m.group(2))}"}
    elif text.isdigit() and 0 < int(text) <= 16384:
        return int(text)
    elif re.fullmatch(r"[A-Z]{1,3}", text):
        return text
    raise ValueError(f"column {col!r} is not a column number, letter" + (" or character range" if fixed else ""))


def hand_mapped(base: dict, column_map: dict) -> dict:
    """The plan the person's column map makes (04 §3 step 3 after three failed tries): each mapped field keeps the
    failed plan's other settings for it (its date format, invoice line, ...), new fields are added, unmapped fields
    are dropped, and regions with their own columns get the same map (batch 5: the map lost every setting but the
    date format and never reached region columns)."""
    recipe = json.loads(json.dumps(base))
    fixed = recipe.get("format") == "txt_fixed"
    old = recipe.get("columns") or {}
    columns = {}
    for name, col in column_map.items():
        columns[name] = {"col": _place(col, fixed),
                         **{k: v for k, v in (old.get(name) or {}).items() if k in _SETTINGS}}
    recipe["columns"] = columns
    if isinstance(recipe.get("scale"), dict):   # the failed plan's line exceptions: the person's map starts clean
        recipe["scale"].pop("per_line_exceptions", None)
    for region in recipe.get("regions", []):
        if "columns" in region:
            region["columns"] = json.loads(json.dumps(columns))
    recipe["recipe_id"] = recipe["recipe_id"][:50] + "-hand"
    return recipe


def map_check(conn, me, args: dict) -> dict:
    from pg.recipes.grammar import check_recipe
    from pg.schemas import validate
    from services.mcp.caller import require_client

    try:
        row = conn.execute(
            """SELECT s.id::text, s.job_id::text, s.attempt, j.client_id::text, j.owner_id::text, j.code, e.id::text,
                      e.choices
               FROM job_steps s JOIN jobs j ON j.id = s.job_id
               LEFT JOIN escalations e ON e.job_step_id = s.id AND e.closed_at IS NULL
               WHERE s.step_no = 3 AND s.file_id = %s::uuid""", (args.get("file_id", ""),)).fetchone()
    except Exception:
        row = None
    if row is None:
        raise _not_found()
    step_id, job_id, attempt, client_id, owner_id, code, esc_id, choices = row
    require_client(conn, me, client_id)
    if me.user_id != owner_id:
        raise TivorError("refused", "REFUSED_ROLE", "Only the job owner maps the columns.", "Ask the job owner.")
    if esc_id is None or "map_columns" not in (choices or []):
        raise TivorError("refused", "REFUSED_STAGE_LOCKED",
                         "Columns are mapped by hand only after three failed tries to read the file.",
                         "pg_recipe_get shows where reading this file stands.")
    base = conn.execute(
        """SELECT r.body FROM recipes r JOIN tasks t ON t.id = r.proposed_task_id
           WHERE t.job_step_id = %s ORDER BY r.version DESC LIMIT 1""", (step_id,)).fetchone()
    if base is None:
        raise TivorError("refused", "INPUTS_NOT_READY", "There is no earlier reading plan to start from.",
                         "Send the file back for another try instead.")
    try:
        recipe = hand_mapped(base[0], args.get("column_map") or {})
    except ValueError as e:
        raise TivorError("invalid", "SCHEMA", "That column map does not make a valid reading plan.", str(e)) from e
    columns = recipe["columns"]
    from pg.recipes import split_extensions
    core, _ = split_extensions(recipe)      # the stored plan carries the AI's recipe_extensions merged in
    problems = validate("recipe.v1", core) or check_recipe(recipe)
    if problems:
        raise TivorError("invalid", "SCHEMA", "That column map does not make a valid reading plan.",
                         "; ".join(problems[:5]), details={"problems": problems})
    names = ", ".join(f"{k} = " + (f"characters {v['col']['chars']}" if isinstance(v['col'], dict) else f"column {v['col']}")
                      for k, v in columns.items())
    return {"client_id": client_id, "job_id": job_id, "step_id": step_id, "attempt": attempt, "escalation_id": esc_id,
            "recipe": recipe, "summary": f"Job {code}: read this file with your column map ({names}). It is checked "
                                         "the same way: tie-out, page check, then your confirm."}


def map_apply(conn, me, args: dict, via: str) -> dict:
    from pg.intake.fingerprint import format_fingerprint
    from services.orchestrator import engine

    info = map_check(conn, me, args)
    fp = format_fingerprint(conn, args["file_id"])
    version = conn.execute("SELECT coalesce(max(version), 0) + 1 FROM recipes WHERE format_fingerprint = %s",
                           (fp,)).fetchone()[0]
    recipe_id = conn.execute(
        """INSERT INTO recipes (client_id, format_fingerprint, version, body, status)
           VALUES (%s, %s, %s, %s::jsonb, 'proposed') RETURNING id::text""",
        (info["client_id"], fp, version, json.dumps(info["recipe"]))).fetchone()[0]
    engine.decide_escalation(conn, info["escalation_id"], decided_by=me.user_id, kind="map_columns", via=via,
                             note="columns mapped by hand",
                             extra={"recipe_id": recipe_id, "for_attempt": info["attempt"] + 1,
                                    "column_map": args.get("column_map")},
                             apply=via != "web")             # on the web the engine applies it (02 §5.3)
    return {"recipe_id": recipe_id, "next": "The file is read again with this map and checked the same way."}
