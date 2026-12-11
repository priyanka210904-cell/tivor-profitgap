"""Sub-step 10c What's coming as a StepDef (04 §3 step 10c, 10c-2, 10c-3, gate G10c, P10c-1..6; 15-FORECAST-TEAM
§10; CLAUDE.md §9.2 items 128, 132; W1-W3).

10c-1 compute (code, pg.prescribe.forecast.compute, both engines): when this version has no `forecasts` rows yet,
the step runs it. A G-F9 difference (EnginesDiffer, a bug) fails the gate as a bug (GateResult.bug), so the job
escalates at once (04 §2.4, P10c-1). Until forecasts exist the gate waits "blocked" and names the compute part.
Worker `forecast_write` (judgment, forecast_write.v1, tool pg_submit_forecast_write #132), once step 10 passed: code
serves every impact candidate (registry/forecast_rules.yaml on the replays) with its action candidates and their
code effects (pg.prescribe.forecast_impacts.prepare_job); the AI chooses at most `forecast_max_impacts` (3) and at most
3 actions each and words them. Its submission passes C-F1..C-F10 in handle_forecast_write and is stored 'proposed'.
Tester `forecast_test` (standard, test_findings.v1, route ROUTES["10c"]: rendered_text, never records_of), posted by
`followups` once the work is accepted, in a session that is not the worker's: the rendered items as the client will
read them (code's figures), every candidate with its code figures, the problem sentence and the issue-tree labels;
never the worker's basis or its reasons for leaving out.
Gate G10c: C-F1..C-F10 ran and pass again on the accepted payload; the stored rows match; the tester answered every
checklist key ok / not applicable with no blocking finding; then items move proposed -> shown.
Skipped `forecast_off` when `forecast_on` is false (P10c-6), `skip_forecast` when a person chose that at an
escalation (15 §10.6), `no_impacts` when no rule fired (block 5b then shows the forecasts only). A person's
`show_forecasts_only` passes the step with no impacts shown. A real client waits (blocked) while
registry/forecast_rules.yaml is a draft.
"""

from __future__ import annotations

import json

from pg.core.errors import TivorError
from pg.prescribe import forecast_impacts as fi
from pg.prescribe.forecast_impacts import served_block  # noqa: F401  (re-exported for callers of the step)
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
COMPUTE = "the forecast compute part (10c-1, pg.prescribe.forecast.compute)"
CHECKLIST = ("labelled_forecast", "range_not_point", "track_record_shown", "when_likely_big", "proof_supports",
             "strongest_impacts", "actions_doable_now", "actions_order", "consistent_with_plan", "effects_from_code",
             "no_headline_leak", "no_selling", "plain_words", "rec_follows_evidence", "rec_strongest",
             "rec_counter_evidence", "rec_options_neutral")                         # forecast_test@v1 [6]


def _refusal(conn, job_id: str) -> str | None:
    try:
        fi.require_rules_allowed(fi._job(conn, job_id)["is_synthetic"])
    except TivorError as err:
        return f"{err.message} (registry/forecast_rules.yaml)"
    return None


def ensure_forecasts(conn, job_id: str, efm_version: int) -> tuple[str, str | None]:
    """('ok', None) when this version has forecasts; else runs compute once. ('bug', why) on a G-F9 difference;
    ('blocked', why) when compute is missing, refused, or wrote nothing. On a re-check job (jobs.recheck_of_job_id)
    'ok' also runs the last-forecast check (pg.prescribe.lastcheck, 15 §11.4), which writes only when its rows change."""
    if fi.has_forecasts(conn, job_id, efm_version):
        return _lastcheck(conn, job_id, efm_version)
    try:
        from pg.prescribe.forecast.compute import EnginesDiffer, compute
    except ImportError:
        return "blocked", f"{COMPUTE} is not built yet"
    try:
        result = compute(conn, job_id, efm_version)
    except EnginesDiffer as err:
        return "bug", f"{err.message} ({json.dumps(err.details, sort_keys=True)})"
    except TivorError as err:
        return "blocked", f"{COMPUTE} could not run: {err.message}"
    if fi.has_forecasts(conn, job_id, efm_version):
        return _lastcheck(conn, job_id, efm_version)
    why = "; ".join(sorted({f"{x.get('series_id')}: {x.get('reason')}" for x in result.not_attempted})[:4])
    return "blocked", f"{COMPUTE} wrote no forecasts for this version" + (f" ({why})" if why else "")


def _lastcheck(conn, job_id: str, efm_version: int) -> tuple[str, str | None]:
    from pg.prescribe import lastcheck

    try:
        lastcheck.compute(conn, job_id, efm_version)
    except TivorError as err:
        return "blocked", f"the last-forecast check (pg.prescribe.lastcheck) could not run: {err.message}"
    return "ok", None


def _decision(conn, step_id: str | None) -> str | None:
    if not step_id:
        return None
    row = conn.execute("""SELECT kind FROM human_decisions WHERE job_step_id = %s
                          AND kind IN ('skip_forecast', 'show_forecasts_only') ORDER BY decided_at DESC LIMIT 1""",
                       (step_id,)).fetchone()
    return row[0] if row else None


def _rendered_summary(conn, job_id: str, efm_version: int, block: dict) -> str:
    """The worker's rendered_text slice (15 §10.3): every series' status and track record, and every candidate's
    when / how likely / how big with its actions' code effects, as code renders them."""
    render = fi.Renderer(conn, job_id, efm_version, parties=False)
    lines = ["Forecasts code worked out (every one is a forecast, tag A):"]
    for f in render.fc.values():
        if f["status"] == "forecast":
            lines.append(f"- {f['series_id']} {f['subject_key']}: tested on the past, the range held "
                         f"{f['h1_held']} times out of {f['h1_tested']}; basis {fi.period_label(f['basis_from'])} to "
                         f"{fi.period_label(f['basis_to'])}")
        else:
            lines.append(f"- {f['series_id']} {f['subject_key']}: can't forecast this reliably ({f['cant_reason']})")
    lines += _candidate_lines(render, block)
    return "\n".join(lines)


def _candidate_lines(render: "fi.Renderer", block: dict) -> list[str]:
    lines = ["", "Every impact candidate code found, in code order:"]
    for c in block.get("candidates") or []:
        imp = render.fi.get(c["impact_id"])
        if imp is None:
            continue
        lines += [f"{c['code_rank']}. Impact {c['impact_id']}: rule {c['rule_id']} ({c['title']}); "
                  f"{c['severity_label']}{'; must show' if c['must_show'] else ''}; Forecast (A)",
                  f"   When: {render.fi_field(imp, 'when')}; how likely: {render.word(imp['word'])}, "
                  f"{imp['hits']} of {imp['replays']} tests; how big (middle): {render.fi_field(imp, 'short_mid')}"]
        for a in c["actions"]:
            lines.append(f"   Action {a['action_key']} ({a['code_rank']}): {render(a['text'])} "
                         f"Effect: {render.effect_line(a['action_key'])}")
    return lines


def tester_view(conn, job_id: str, efm_version: int, worker_task: str) -> str:
    """The forecast_test route (rendered_text, 15 §10.4): block 5b as the client will read it (code's figures; party
    names stay {{p:…}}), every candidate with its code figures, the problem sentence and the issue-tree labels. Never
    the worker's basis or its not-chosen notes."""
    block = fi.served_block(conn, worker_task) or {}
    render = fi.Renderer(conn, job_id, efm_version, parties=False)
    items = [i for i in fi.list_whats_coming(conn, job_id, include_proposed=True, efm_version=efm_version,
                                             parties=False) if i["created_by_task"] == worker_task]
    lines = [f"What's coming check for job {job_id}, locked numbers version {efm_version}.",
             f"At most {block.get('max_impacts', 3)} impacts and {block.get('max_actions_per_impact', 3)} actions "
             "each may be shown.", "", "The question the client asked:", problem_text(conn, job_id) or "(none)",
             "", "The issue tree (labels):"] + [f"- {x}" for x in block.get("tree_labels") or []]
    lines += ["", "Block 5b as the client will read it:", render.rules["copy"]["block_title"]]
    for i in items:
        lines += [f"{i['order']}. [{i['label']}] {i['severity_icon']} {i['severity_label']} (tag {i['tag']})",
                  f"   {i['headline']}", f"   When: {i['facts']['when']}", f"   How likely: {i['facts']['how_likely']}",
                  f"   How big: {i['facts']['how_big'] or ''}", f"   Why it matters: {i['why']}",
                  "   Proof: " + "; ".join(f"{p['display']} [{p['where']}]" for p in i["proof"])]
        lines += [f"   Assumption: {a}" for a in i["assumptions"]]
        for a in i["actions"]:
            lines += [f"   Action now: {a['text']} Who: {a['who']}. By {a['by']}. Strength: {a['strength']}.",
                      f"     {a['effect']}"]
        if i["all_done"]:
            lines.append(f"   {i['all_done']}")
    if not items:
        lines.append("(none chosen)")
    lines += ["", render.rules["copy"]["note"]]
    lines += _candidate_lines(render, block)
    return "\n".join(lines)


class ForecastStep:
    key = "10c"

    @staticmethod
    def _off(ctx: StepCtx) -> bool:
        return ctx.settings.get("forecast_on", True) is False

    def make_tasks(self, ctx: StepCtx) -> list[dict]:
        if self._off(ctx) or hooks.get("step10_findings") is None:
            return []
        conn, job_id = ctx.conn, ctx.job["id"]
        if _refusal(conn, job_id) or _decision(conn, ctx.step.get("id")):
            return []
        efm = current_efm(conn, job_id)
        if efm is None or ensure_forecasts(conn, job_id, efm)[0] != "ok":
            return []                                   # the gate says why
        try:
            block = fi.prepare_job(conn, job_id, efm)
        except TivorError:
            return []
        if not block["candidates"]:
            return []
        inputs = [add_slice(conn, job_id=job_id, kind="forecast_candidates", route="fact_sheet",
                            content=fi.candidates_slice(block)),
                  add_slice(conn, job_id=job_id, kind="forecast_rendered", route="rendered_text",
                            content=_rendered_summary(conn, job_id, efm, block)),
                  add_slice(conn, job_id=job_id, kind="problem", route="blind", content=problem_text(conn, job_id)),
                  add_slice(conn, job_id=job_id, kind="fact_sheet", route="fact_sheet",
                            content=_fact_excerpt(conn, ctx.job["client_id"]))]
        back = retry_feedback.text(conn, ctx.step, "forecast_write")
        if back:                                          # a retry is told what the last try's checks found
            inputs.append(add_slice(conn, job_id=job_id, kind="fact_sheet", route="fact_sheet", content=back))
        return [dict(kind="forecast_write", role_class="worker", input_slice_ids=inputs, prompt_id="forecast_write",
                     prompt_version="v1", schema_id="forecast_write", schema_version="v1",
                     priority=PRIORITY, independence_group=f"{job_id}/forecast", efm_version=efm)]

    def followups(self, ctx: StepCtx) -> list[dict]:
        workers = [t for t in ctx.tasks if t["kind"] == "forecast_write"]
        if not workers or any(t["kind"] == "forecast_test" for t in ctx.tasks):
            return []
        worker = workers[-1]
        if worker["status"] != "submitted" or accepted_payload(ctx.conn, worker["id"]) is None:
            return []
        conn, job_id = ctx.conn, ctx.job["id"]
        efm = _task_efm(conn, worker["id"])
        view = add_slice(conn, job_id=job_id, kind="forecast_rendered", route="rendered_text",
                         content=tester_view(conn, job_id, efm, worker["id"]))
        return [dict(kind="forecast_test", role_class="tester", input_slice_ids=[view], prompt_id="forecast_test",
                     prompt_version="v1", schema_id="test_findings", schema_version="v1",
                     priority=PRIORITY, independence_group=f"{job_id}/forecast", differ_session_from=[worker["id"]],
                     prefer_other_person_from=[worker["id"]], efm_version=efm, **tester_routes("10c"))]

    def gate(self, ctx: StepCtx) -> GateResult:
        if self._off(ctx):
            return GateResult.skipped("forecast_off")
        if hooks.get("step10_findings") is None:
            return GateResult.blocked(f"What's coming needs the step-10 analysis: {hooks.missing('step10_findings')}")
        conn, job_id = ctx.conn, ctx.job["id"]
        decided = _decision(conn, ctx.step.get("id"))
        if decided == "skip_forecast":
            return GateResult.skipped("skip_forecast")
        refused = _refusal(conn, job_id)
        if refused:
            return GateResult.blocked(refused)
        efm = current_efm(conn, job_id)
        if efm is None:
            return GateResult.blocked("the locked numbers are not ready yet")
        state, why = ensure_forecasts(conn, job_id, efm)
        if state == "bug":                              # G-F9: a bug, never retried (04 §2.4, P10c-1; D92)
            return GateResult.bug([{"check_id": "engines_agree", "pass": False, "note": f"bug, no retry: {why}"}])
        if state != "ok":
            return GateResult.blocked(why)
        if decided == "show_forecasts_only":
            return GateResult.passed([{"check_id": "show_forecasts_only", "pass": True,
                                       "note": "a person chose to show the forecasts with no impacts; listed for "
                                               "sign-off"}])
        workers = [t for t in ctx.tasks if t["kind"] == "forecast_write"]
        if not workers:
            try:
                block = fi.prepare_job(conn, job_id, efm)
            except TivorError as err:
                return GateResult.blocked(err.message)
            if not block["candidates"]:
                return GateResult.skipped("no_impacts")
            return GateResult.blocked("the What's coming candidates are ready; the work is posted on the next pass")
        worker = workers[-1]
        testers = [t for t in ctx.tasks if t["kind"] == "forecast_test"]
        if worker["status"] != "submitted" or not testers or testers[-1]["status"] != "submitted":
            return GateResult.blocked("waiting for the What's coming work and its separate check")
        return self._decide(conn, job_id, worker["id"], testers[-1]["id"])

    def _decide(self, conn, job_id: str, worker: str, tester: str) -> GateResult:
        payload = accepted_payload(conn, worker) or {}
        checked = accepted_payload(conn, tester) or {}
        efm = _task_efm(conn, worker)
        block = fi.served_block(conn, worker) or {}
        settings = conn.execute("SELECT settings_snapshot FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
        max_i, max_a = fi.caps(settings)
        max_i = min(max_i, int(block.get("max_impacts") or max_i))

        # 1. C-F1..C-F10 ran on the submission and pass again on the accepted payload; the stored rows match it
        problems = []
        if FLAG in _submission_flags(conn, worker):
            problems.append("the What's coming checks did not run on the submission")
        errors = fi.check_submission(payload, block, max_impacts=max_i, max_actions=max_a) if payload else \
            [{"message": "no accepted submission"}]
        problems += list(dict.fromkeys(e["message"] for e in errors))[:5]
        rank = {c["impact_id"]: c["code_rank"] for c in block.get("candidates") or []}
        wanted = sorted((x.get("impact_id") for x in payload.get("impacts") or []), key=lambda i: rank.get(i, 99))
        stored = conn.execute(
            """SELECT id::text, rec_id IS NOT NULL FROM forecast_impacts WHERE job_id = %s AND efm_version = %s
                 AND created_by_task = %s AND status = 'proposed' ORDER BY display_order""",
            (job_id, efm, worker)).fetchall()
        if [r[0] for r in stored] != wanted or not all(r[1] for r in stored):
            problems.append("the stored items do not match the accepted submission")
        checks = [{"check_id": "code_checks", "pass": not problems, "evidence_key": f"tasks/{worker}",
                   "note": "; ".join(problems) or "C-F1..C-F10 passed; every proof item confirmed; strength at "
                                                 "most moderate"}]

        # 2. the tester: every checklist key ok or not applicable, no blocking finding
        checklist = checked.get("checklist") or {}
        missing = [k for k in CHECKLIST if k not in checklist]
        bad = [k for k, v in checklist.items() if (v or {}).get("verdict") not in ("ok", "not_applicable")]
        blocking = [f for f in checked.get("findings") or [] if f.get("severity") == "blocking"]
        tester_ok = not missing and not bad and not blocking
        checks.append({"check_id": "tester", "pass": tester_ok, "evidence_key": f"tasks/{tester}",
                       "note": "no problem found" if tester_ok else "; ".join(filter(None, [
                           f"checklist not answered: {', '.join(missing)}" if missing else "",
                           f"problems: {', '.join(bad)}" if bad else "",
                           f"{len(blocking)} blocking finding(s)" if blocking else ""]))})
        stats = block.get("stats") or {}
        evidence = {"candidates": len(block.get("candidates") or []), "chosen": wanted,
                    "held_back": sorted(x.get("impact_id") for x in payload.get("not_chosen_impacts") or []),
                    "could_not_run": len(stats.get("could_not_run") or []),
                    "not_raised": len(stats.get("not_raised") or []),
                    "actions_not_served": len(stats.get("actions_not_served") or [])}
        checks.append({"check_id": "evidence", "pass": True, "note": json.dumps(evidence, sort_keys=True)})
        if not all(c["pass"] for c in checks):
            return GateResult.failed(checks)
        kinds = [f.get("kind") for f in checked.get("findings") or [] if isinstance(f.get("kind"), str)]
        fi.mark_shown(conn, job_id, efm, worker, tester, kinds)
        return GateResult.passed(checks)
