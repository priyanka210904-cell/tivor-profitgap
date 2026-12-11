"""Sub-step 10b Solutions as a StepDef: "Making the fixes stick", the AI part (04 §3 step 10b, P10b-1..8, gate
G10b; 10-TIVOR-SOLUTIONS §2-§6; CLAUDE.md §0 items 3-6 and 16, §9.2 items 107, 114, 118-121, 128, 129).

Worker `design_solution` (judgment, solution.v1, tool pg_submit_solution #114): code makes one `solutions` row per
main problem and serves the registered candidate patterns for it (pg.prescribe.solutions.prepare_job: at most
three, then "manual only"); the AI chooses and words. Its submission passes the owner checks in
pg.prescribe.solutions.handle_solution and is stored as draft with its recommendation and projection.
Tester `solution_test` (standard, test_findings.v1, route ROUTES["10b"]: rendered_text, never records_of), posted by
`followups` once the design work is accepted, in a session that is not the worker's: the rendered 8-part stories
with code's figures, the projection outputs for the three scenarios (never payback or the curve, C7 #2), the
registered ranges with their sources, the findings and the analyst's actions, and each recommendation with its
confirmed proof; never the designer's basis.
`build_spec` (standard, build_spec.v1, tool #115), one per tested solution that recommends a pattern, posted once
the tester passed with no blocking finding (the solutions then become `tested`).
Gate G10b covers the AI part only: the owner checks ran on every submission (no `owner_checks_not_built` flag)
and pass again on the accepted payloads (registered pattern, formula set and range ids; no typed number; no selling
or Tivor outside the allowed parts; the fixed story order; no client or party name for builders); the stored rows
match; the tester has no blocking finding; every tested pattern solution has an accepted build question. Then it
opens each human build check (`open_build_check`) and passes: the build check runs alongside steps 11-12 and never
blocks them. A real client waits (blocked) while registry/solution_patterns.yaml or projections.yaml is a draft.
There is no setting that skips 10b; a job whose analysis has no finding skips with `no_main_problems`.
"""

from __future__ import annotations

import json

from pg.core.errors import TivorError
from pg.prescribe import projection as proj
from pg.prescribe import solutions as sol
from pg.prescribe.solutions import served_block  # noqa: F401  (re-exported for callers of the step)
from services.orchestrator import hooks
from services.orchestrator import retry_feedback
from services.orchestrator.engine import GateResult, StepCtx
from services.orchestrator.prescribe.radar_step import _fact_excerpt, _submission_flags, _task_efm, current_efm
from services.orchestrator.queue.results import accepted_payload
from services.orchestrator.queue.slices import add_slice
from services.orchestrator.routes import tester_routes
from services.orchestrator.scope_step import problem_text

PRIORITY = 150
FLAG = "owner_checks_not_built"


def wording_rules_text() -> str:
    """The word lists pg.prescribe.solutions checks, served to design_solution so it does not learn them from a
    refusal (J-2026-41D95A, 2026-12-02: the first try was refused for a selling word in would_change_if_tpl)."""
    exempt = sorted(sol.PROBLEM_WORDS_EXEMPT)
    return "\n".join([
        "Wording rules the server checks on every text field (each breach refuses the whole submission):",
        f"- Selling words, never in any field (the recommendation's text included): {', '.join(sol.SELLING)}. "
        f"Only the tab and parts 1 and 3 may use {', '.join(exempt)} to describe the problem. Naming a record is "
        "fine anywhere (purchase register, purchase ledger, purchase invoices, price list).",
        f"- Promise words, never outside the recommendation: {', '.join(sol.HYPE)} (write 'would' or 'could').",
        f"- Staff words, never: {', '.join(sol.STAFF)} (say hours freed).",
        f"- Never the words: {', '.join(sol.AGENT)}.",
        f"- The tab and parts 1 to 3 never name the solution: none of {', '.join(sol.SOLUTION_WORDS)}, nor the "
        "solution's own name; the tab has no placeholder.",
        "- No digits or number words in any text; figures only through placeholders.",
    ])


def _refusal(conn, job_id: str) -> str | None:
    """Why a real client gets no solutions now (draft registries), or None."""
    try:
        sol.require_registries_allowed(sol._job_row(conn, job_id)["is_synthetic"])
    except TivorError as err:
        return err.message
    return None


# --- the tester's route (rendered_text) ----------------------------------------------------------------------

def _output_labels() -> dict[str, str]:
    reg = proj.load_projections()
    out = {o["id"]: o.get("label") for o in reg.get("standard_tail") or [] if o.get("label")}
    for fs in (reg.get("formula_sets") or {}).values():
        out.update({o["id"]: o["label"] for o in fs.get("outputs") or [] if o.get("label")})
    return out


def _outputs_lines(results: dict) -> list[str]:
    labels = _output_labels()
    lines = []
    for sc in proj.SCENARIOS:
        lines.append(f"   {sc.capitalize()}:")
        for o in results[sc]["outputs"]:
            if o.get("internal"):
                continue                                    # payback and the curve are internal only (C7 #2)
            label = labels.get(o["id"], o["id"])
            shown = o.get("display") or sol.COPY.get(o.get("copy_key") or "", "") or sol.COPY["cannot_compute"]
            before = f"{o['before_display']} -> " if o.get("before_display") else ""
            lines.append(f"     - {label}: {before}{shown} ({o.get('tag')})")
            if o.get("note_key") == "redeploy_or_reduce":
                lines.append(f"       {sol.COPY['redeploy_or_reduce']}")
    return lines


def _rec_lines(conn, s: dict, render) -> list[str]:
    from pg.prescribe.recommend import view

    labels = []
    for o in s["options"]:
        name = sol.MANUAL_LABEL if o["pattern_id"] == sol.MANUAL else \
            (sol._patterns().get(o["pattern_id"]) or {}).get("name")
        labels.append({"key": o["option_key"], "label": name, "effect_none_reason": "no_figure_yet"})
    try:
        v = view(conn, s["rec_id"], options=labels)
    except TivorError as err:
        return [f"   Recommendation: not shown ({err.message})"]
    lines = ["   Options, in the fixed order:"] + [f"     {o['key']}. {o['label']}" for o in v.get("options") or []]
    if v.get("status") != "shown":
        return lines + [f"   Recommendation blocked: {v.get('reason')}"]
    r = v["recommendation"]
    lines += [f"   Our recommendation: option {r['option_key']} ({r['strength']})",
              f"   Why: {render(v['why'] or '')}",
              "   Proof (confirmed by code): " + "; ".join(
                  f"{p['printed_value']} [{p['link']}]" for p in v.get("proof") or []),
              f"   Counter-evidence: {render(v['what_would_change_our_mind']['counter_evidence'] or '')}",
              f"   What would change our mind: {render(v['what_would_change_our_mind']['would_change_if'] or '')}"]
    return lines


def tester_view(conn, job_id: str, efm_version: int, worker_task: str) -> str:
    """The solution_test route (rendered_text, brief solution_test@v1 [3]): every solution of this work rendered
    with code's figures (party names stay {{p:…}}, pseudonyms in AI work, item 77), parts 6-8 as code will show
    them before a builder answers, the projection outputs for the three scenarios without payback or the curve,
    each pattern's registered ranges with their sources and formula, the findings and the analyst's actions, and
    each recommendation with its confirmed proof. Never the designer's basis."""
    from pg.prescribe.radar import Renderer, locked_doc

    block = sol.served_block(conn, worker_task) or {}
    problems = {p["problem_id"]: p for p in block.get("problems") or []}
    doc = locked_doc(conn, job_id, efm_version)
    render = Renderer(doc, parties=False)
    rows = conn.execute(
        """SELECT id::text FROM solutions WHERE job_id = %s AND efm_version = %s AND created_by_task = %s
           ORDER BY ordinal""", (job_id, efm_version, worker_task)).fetchall()
    lines = [f"Solutions check for job {job_id}, locked numbers version {efm_version}.",
             "", "The question the client asked:", problem_text(conn, job_id) or "(none recorded)"]
    for (sid,) in rows:
        s = sol._solution_row(conn, sid)
        p = problems.get(s["problem_id"]) or {}
        lines += ["", f"=== Solution {sid} for problem {s['problem_id']} ===",
                  f"Finding: {render((p.get('finding') or {}).get('claim_template') or '')}",
                  "Analyst's actions: " + ("; ".join(
                      f"{a['action_id']} ({a['owner_role']}, target {a['target_metric']}, by {a['by']})"
                      for a in p.get("actions") or []) or "none")]
        lines += _rec_lines(conn, s, render)
        if s["pattern_id"] is None:
            lines.append(f"   {sol.LEFT_OUT_LABEL['manual_only']}: the plan without software is recommended.")
            continue
        spec = sol.projection_spec(conn, sid, doc=doc)
        results = sol._compute_all(spec)
        cow = next((o for o in results["expected"]["outputs"] if o["id"] == "cost_of_waiting"), {})
        cow_text = cow.get("display") or sol.COPY["cost_of_waiting_not_measurable"]

        def fill(text: str | None, _sid=sid, _cow=cow_text) -> str:
            return render((text or "").replace("{{pj:" + _sid + ".cost_of_waiting}}", _cow))

        story = (s["story"] or {}).get("story") or {}
        how = story.get("how_it_would_work") or {}
        hardware = (s["story"] or {}).get("hardware") or {}
        t = sol.STORY_TITLES
        lines += [f"Tab (the problem, above part 1): {(s['story'] or {}).get('tab') or ''}"]
        lines += [f"1. {t['why_it_keeps_happening']}", f"   {fill(story['why_it_keeps_happening']['text_tpl'])}",
                  "   Proof: " + "; ".join(f"{x['printed_value']} [{x['ref']}]" for x in s["proof"] or []),
                  f"2. {t['cost_of_waiting']}", f"   {fill(story['cost_of_waiting']['text_tpl'])}",
                  f"3. {t['without_software']}"]
        lines += [f"   - {fill(x['text_tpl'])}" + (f" (action {x['action_id']})" if x.get("action_id") else "")
                  for x in story.get("without_software") or []]
        lines += [f"4. {t['how_it_would_work']}", f"   Name: {render(s['name'] or '')}",
                  "   Kinds: " + ", ".join(s["kinds"] or []),
                  f"   Hardware needed: {hardware.get('needed')}"
                  + (f" ({', '.join(hardware.get('kinds') or [])})" if hardware.get("kinds") else "")]
        lines += [f"   - {fill(x)}" for x in how.get("what_it_does_tpl") or []]
        lines += [f"   Before: {fill(how.get('before_tpl'))}", f"   After: {fill(how.get('after_tpl'))}",
                  f"5. {t['projection']}",
                  "   " + sol.COPY["projection_note"].format(period=sol._period_of(spec, sol._projection_row(conn, sid))),
                  f"   Formula set {spec['formula_set_id']}: "
                  + "; ".join(f"{o['id']} = {o.get('formula') or o.get('after') or ''}"
                              for o in sol._set_decl(spec["formula_set_id"])["outputs"])]
        pattern = sol._patterns().get(s["pattern_id"]) or {}
        why = (sol._projection_row(conn, sid) or {}).get("why") or {}
        for a in sol._assumptions(spec, pattern, why):
            if a["lever_id"] == "months":
                lines.append("   - Months to go live: from Tivor engineering's estimate once the build check is "
                             "answered")
                continue
            srcs = "; ".join(f"{x.get('source_id')}: {x.get('title')} ({x.get('publisher')}; {x.get('label')})"
                             for x in a["sources"]) or "no source"
            lines.append(f"   - {a['label']} [{a['lever_id']}]: range {a['min']} to {a['max']}, presets "
                         f"{a['presets']} (A). Sources: {srcs}. Why this range: {render(a.get('why') or '')}")
        lines += _outputs_lines(results)
        lines += [f"6. {t['build_confirmed']}", f"   {sol.COPY['waiting_build_check']}",
                  f"7. {t['fair_note']}", f"   {sol.COPY['fair_note']}"]
        if story.get("fair_note_extra_tpl"):
            lines.append(f"   {fill(story['fair_note_extra_tpl'])}")
        lines += [f"8. {t['next_step']}", f"   [{sol.COPY['request_quote_button']}] "
                  + sol.COPY["request_quote_fallback"].format(email=sol._quote_to(conn))]
    return "\n".join(lines)


# --- the step ------------------------------------------------------------------------------------------------

class SolutionsStep:
    key = "10b"

    def make_tasks(self, ctx: StepCtx) -> list[dict]:
        if hooks.get("step10_findings") is None:
            return []
        conn, job_id = ctx.conn, ctx.job["id"]
        if _refusal(conn, job_id):
            return []                                   # the gate says why (blocked)
        efm = current_efm(conn, job_id)
        if efm is None:
            return []
        try:
            block = sol.prepare_job(conn, job_id, efm)
        except TivorError:
            return []                                   # the gate says why and the next try re-posts
        if not block["problems"]:
            return []
        sol.ensure_solution_rows(conn, job_id, efm, block)
        inputs = [add_slice(conn, job_id=job_id, kind="fact_sheet", route="fact_sheet",
                            content=sol.candidates_slice(block)),
                  add_slice(conn, job_id=job_id, kind="problem", route="blind", content=problem_text(conn, job_id)),
                  add_slice(conn, job_id=job_id, kind="fact_sheet", route="fact_sheet",
                            content=_fact_excerpt(conn, ctx.job["client_id"])),
                  add_slice(conn, job_id=job_id, kind="fact_sheet", route="fact_sheet", content=wording_rules_text())]
        back = retry_feedback.text(conn, ctx.step, "design_solution")
        if back:                                          # a retry is told what the last try's checks found
            inputs.append(add_slice(conn, job_id=job_id, kind="fact_sheet", route="fact_sheet", content=back))
        return [dict(kind="design_solution", role_class="worker", input_slice_ids=inputs,
                     prompt_id="design_solution", prompt_version="v3", schema_id="solution", schema_version="v1",
                     priority=PRIORITY, independence_group=f"{job_id}/solutions",
                     efm_version=efm)]

    def followups(self, ctx: StepCtx) -> list[dict]:
        """The tester once the design work is accepted; then, once the tester passed with no blocking finding,
        one build_spec per tested solution that recommends a pattern."""
        conn, job_id = ctx.conn, ctx.job["id"]
        workers = [t for t in ctx.tasks if t["kind"] == "design_solution"]
        if not workers:
            return []
        worker = workers[-1]
        if worker["status"] != "submitted" or accepted_payload(conn, worker["id"]) is None:
            return []
        efm = _task_efm(conn, worker["id"])
        testers = [t for t in ctx.tasks if t["kind"] == "solution_test"]
        if not testers:
            view = add_slice(conn, job_id=job_id, kind="rendered_text", route="rendered_text",
                             content=tester_view(conn, job_id, efm, worker["id"]))
            return [dict(kind="solution_test", role_class="tester", input_slice_ids=[view],
                         prompt_id="solution_test", prompt_version="v1", schema_id="test_findings",
                         schema_version="v1", priority=PRIORITY,
                         independence_group=f"{job_id}/solutions", differ_session_from=[worker["id"]],
                         prefer_other_person_from=[worker["id"]], efm_version=efm, **tester_routes("10b"))]
        tester = testers[-1]
        if tester["status"] != "submitted" or any(t["kind"] == "build_spec" for t in ctx.tasks):
            return []
        checked = accepted_payload(conn, tester["id"])
        if checked is None or FLAG in _submission_flags(conn, worker["id"]) or not sol.tester_clean(checked)[0]:
            return []                                   # E2E A1: no build question after a blocking finding
        out = []
        for sid in sol.mark_tested(conn, job_id, efm, worker["id"], tester["id"]):
            spec = add_slice(conn, job_id=job_id, kind="fact_sheet", route="fact_sheet",
                             content=sol.build_spec_slice(sol.build_spec_inputs(conn, sid)))
            out.append(dict(kind="build_spec", role_class="worker", input_slice_ids=[spec], prompt_id="build_spec",
                            prompt_version="v1", schema_id="build_spec", schema_version="v1",
                            priority=PRIORITY, independence_group=f"{job_id}/build_spec/{sid}",
                            efm_version=efm))
        return out

    def gate(self, ctx: StepCtx) -> GateResult:
        if hooks.get("step10_findings") is None:
            return GateResult.blocked(f"solutions need the step-10 analysis: {hooks.missing('step10_findings')}")
        conn, job_id = ctx.conn, ctx.job["id"]
        refused = _refusal(conn, job_id)
        if refused:
            return GateResult.blocked(refused)
        workers = [t for t in ctx.tasks if t["kind"] == "design_solution"]
        if not workers:
            efm = current_efm(conn, job_id)
            if efm is None:
                return GateResult.blocked("the locked numbers are not ready yet")
            try:
                block = sol.prepare_job(conn, job_id, efm)
            except TivorError as err:
                return GateResult.blocked(err.message)
            if not block["problems"]:
                return GateResult.skipped("no_main_problems")
            return GateResult.blocked("the solution candidates are ready; the work is posted on the next pass")
        worker = workers[-1]
        testers = [t for t in ctx.tasks if t["kind"] == "solution_test"]
        if worker["status"] != "submitted" or not testers or testers[-1]["status"] != "submitted":
            return GateResult.blocked("waiting for the solutions work and its separate check")
        return self._decide(ctx, worker["id"], testers[-1]["id"])

    def _decide(self, ctx: StepCtx, worker: str, tester: str) -> GateResult:
        from pg.prescribe.radar import locked_doc

        conn, job_id = ctx.conn, ctx.job["id"]
        efm = _task_efm(conn, worker)
        payload = accepted_payload(conn, worker) or {}
        block = sol.served_block(conn, worker) or {}
        doc = locked_doc(conn, job_id, efm)

        # 1. the owner checks of design_solution ran and pass again on the accepted payload (P10b-1..3, -8)
        problems = []
        if FLAG in _submission_flags(conn, worker):
            problems.append("the solution checks did not run on the submission")
        errors = sol.check_solution_submission(payload, block, doc=doc) if payload else \
            [sol._err("schema", "no accepted submission")]
        problems += list(dict.fromkeys(e["message"] for e in errors))[:5]
        rows = {r[0]: r[1:] for r in conn.execute(
            """SELECT s.id::text, s.created_by_task::text, s.rec_id IS NOT NULL, s.proof_confirmed, s.pattern_id,
                      (SELECT count(*) FROM projections p WHERE p.solution_id = s.id AND p.efm_version = s.efm_version)
               FROM solutions s WHERE s.job_id = %s AND s.efm_version = %s""", (job_id, efm)).fetchall()}
        for item in payload.get("solutions") or []:
            r = rows.get(item.get("solution_id"))
            if r is None or r[0] != worker or not r[1] or not r[2] or (r[3] is not None) != (r[4] == 1):
                problems.append(f"solution {item.get('solution_id')} is not stored as it was submitted")
        checks = [{"check_id": "code_checks", "pass": not problems, "evidence_key": f"tasks/{worker}",
                   "note": "; ".join(problems) or "registered ids only, no typed number, no selling, story order "
                                                 "kept; every proof item confirmed"}]

        # 2. the tester: every checklist item ok or not applicable, no blocking finding
        tester_ok, why = sol.tester_clean(accepted_payload(conn, tester))
        checks.append({"check_id": "tester", "pass": tester_ok, "evidence_key": f"tasks/{tester}",
                       "note": "no problem found" if tester_ok else "; ".join(why)})
        if not all(c["pass"] for c in checks):
            return GateResult.failed(checks)
        sol.mark_tested(conn, job_id, efm, worker, tester)       # idempotent; followups normally did it already

        # 3. one accepted build question per tested pattern solution (P10b-4), checked again
        wanted = [sid for sid, r in rows.items() if r[0] == worker and r[3] is not None]
        statuses = dict(conn.execute("SELECT id::text, status FROM solutions WHERE id = ANY(%s::uuid[])",
                                     (wanted,)).fetchall()) if wanted else {}
        specs = [t for t in ctx.tasks if t["kind"] == "build_spec"]
        if any(t["status"] != "submitted" for t in specs) or (wanted and not specs):
            return GateResult.blocked("waiting for the build questions for Tivor engineering")
        by_solution, spec_problems = {}, []
        job = sol._job_row(conn, job_id)
        names = sol._names(conn, job, doc)
        for t in specs:
            got = accepted_payload(conn, t["id"])
            if got is None:
                spec_problems.append(f"build question {t['id']} has no accepted submission")
                continue
            if FLAG in _submission_flags(conn, t["id"]):
                spec_problems.append(f"the build question checks did not run on {t['id']}")
                continue
            sid = got.get("solution_id")
            served = sol.served_build_block(conn, t["id"]) or {}
            if sid not in statuses or served.get("solution_id") != sid:
                spec_problems.append(f"build question {t['id']} is for a solution that was not served to it")
                continue
            errs = sol.check_build_spec(got, served, sol._solution_row(conn, sid), doc=doc, names=names)
            spec_problems += [f"{sid}: {e['message']}" for e in errs[:3]]
            rec = conn.execute(
                """SELECT 1 FROM recommendations WHERE subject_type = 'build_check' AND subject_id = %s
                     AND status = 'shown' AND created_by_task = %s""", (sol.build_check_id_for(sid), t["id"])).fetchone()
            if rec is None:
                spec_problems.append(f"{sid}: the build question's recommendation is not stored")
            by_solution[sid] = t["id"]
        missing = [sid for sid in wanted if sid not in by_solution]
        if missing:
            spec_problems.append(f"no build question for {', '.join(missing)}")
        checks.append({"check_id": "build_specs", "pass": not spec_problems,
                       "evidence_key": ",".join(f"tasks/{t}" for t in by_solution.values()) or None,
                       "note": "; ".join(spec_problems) or
                               f"{len(by_solution)} build question(s) accepted; no client or party name, no estimate"})
        items = payload.get("solutions") or []
        evidence = {"problems": len(items),
                    "patterns": sorted(r[3] for r in rows.values() if r[0] == worker and r[3] is not None),
                    "manual_only": sum(1 for r in rows.values() if r[0] == worker and r[3] is None),
                    "build_checks_to_open": len(wanted)}
        checks.append({"check_id": "evidence", "pass": True, "note": json.dumps(evidence, sort_keys=True)})
        if not all(c["pass"] for c in checks):
            return GateResult.failed(checks)

        # 4. pass: open each human build check; it runs alongside steps 11-12 and never blocks them
        for sid in wanted:
            sol.open_build_check(conn, sid)
        return GateResult.passed(checks)
