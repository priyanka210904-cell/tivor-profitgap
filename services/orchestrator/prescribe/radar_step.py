"""Sub-step 10a Opportunity radar as a StepDef (04 §3 step 10a, gate G10a; 11-PROACTIVE §3; CLAUDE.md §9.2
items 122, 128).

Worker `radar` (judgment, radar.v1, tool pg_submit_radar #119): code runs registry/radar_rules.yaml over the
admitted locked model (pg.prescribe.radar) and serves every candidate the issue tree does not already cover, with
the cap `radar_max_items`; the AI chooses and words at most that many. Its submission passes the code checks
C-R1..C-R12 in pg.prescribe.radar.handle_radar and is stored as proposed.
Tester `radar_test` (standard, test_findings.v1, route ROUTES["10a"]: rendered_text, never records_of), posted by
`followups` once the radar work is accepted, in a session that is not the worker's: the rendered items with code's
figures and confirmed proof, plus every candidate; never the worker's basis or its reasons for leaving out.
Gate G10a: the submission's code checks ran and passed; the stored items match it; every tester checklist item is
ok or not applicable and no blocking finding; then the items become 'shown'. Skipped `radar_off` when
`radar_enabled` is false (P10a-6) and `no_candidates` when nothing fired (11 §3.2, PR-37). A real client waits
(blocked) while registry/radar_rules.yaml is a draft (CLAUDE.md §9.2 item 129).
"""

from __future__ import annotations

import json

from pg.core.errors import TivorError
from pg.prescribe import radar
from pg.prescribe.radar import served_candidates  # noqa: F401  (re-exported for callers of the step)
from services.orchestrator import hooks
from services.orchestrator import retry_feedback
from services.orchestrator.engine import GateResult, StepCtx
from services.orchestrator.queue.results import accepted_payload
from services.orchestrator.queue.slices import add_slice
from services.orchestrator.routes import tester_routes
from services.orchestrator.scope_step import problem_text

PRIORITY = 150
CHECKLIST = ("not_already_asked", "has_number", "proof_supports", "why_it_matters", "next_step_clear",
             "forecast_labelled", "cap_and_strongest", "plain_words", "no_selling")       # radar_test@v1 [5]


def current_efm(conn, job_id: str) -> int | None:
    row = conn.execute("""SELECT e.version FROM jobs j JOIN efm_versions e ON e.id = j.current_efm_id
                          WHERE j.id = %s""", (job_id,)).fetchone()
    return row[0] if row else None


def _fact_excerpt(conn, client_id: str) -> str:
    """The client's active facts by kind and subject (statements stay encrypted; P-00 NN-6 fences client text)."""
    rows = conn.execute(
        """SELECT fact_code, kind, subject FROM client_facts_current WHERE client_id = %s AND status = 'active'
           ORDER BY fact_code""", (client_id,)).fetchall()
    lines = ["<client_document kind=\"fact_file\">", "Client facts on file (code | kind | subject):"]
    lines += [f"{code} | {kind} | {subject}" for code, kind, subject in rows] or ["none recorded"]
    return "\n".join(lines + ["</client_document>"])


def _submission_flags(conn, task_id: str) -> list[str]:
    row = conn.execute("""SELECT reasons FROM submissions WHERE task_id = %s AND verdict = 'accepted'
                          ORDER BY attempt DESC LIMIT 1""", (task_id,)).fetchone()
    return [r.get("flag") for r in (row[0] if row else []) or [] if isinstance(r, dict) and r.get("flag")]


def _task_efm(conn, task_id: str) -> int | None:
    row = conn.execute("SELECT efm_version FROM tasks WHERE id = %s", (task_id,)).fetchone()
    return row[0] if row else None


def tester_view(conn, job_id: str, efm_version: int, worker_task: str) -> str:
    """The radar_test route (rendered_text): the items with numbers filled in by code and their confirmed proof
    values, every candidate code found, the problem sentence, the issue-tree labels and the cap. Party names stay as
    {{p:…}} placeholders (pseudonyms in AI work, CLAUDE.md §9.2 item 77). No basis, no not_chosen notes."""
    block = radar.served_block(conn, worker_task) or {}
    render = radar.Renderer(radar.locked_doc(conn, job_id, efm_version), parties=False)
    hook = hooks.get("step10_findings")
    labels = radar._tree_labels(hook(conn, job_id, efm_version) if hook else [])
    items = radar.list_items(conn, job_id, include_proposed=True, efm_version=efm_version)
    items = [i for i in items if i["created_by_task"] == worker_task]
    lines = [f"Radar check for job {job_id}, locked numbers version {efm_version}.",
             f"At most {block.get('max_items', radar.DEFAULT_MAX_ITEMS)} items may be raised.",
             "", "The question the client asked:", problem_text(conn, job_id) or "(none recorded)",
             "", "The issue tree (labels):"] + [f"- {x}" for x in labels] + ["", "Items raised, strongest first:"]
    for i in items:
        lines += [f"{i['order']}. Candidate {i['candidate_id']} (rule {i['rule_id']}; {i['severity']}"
                  f"{'; forecast' if i['forecast'] else ''})",
                  f"   Headline: {i['headline']}",
                  f"   Figure: {i['figure']['display']} ({i['figure']['tag']})",
                  f"   Why it matters: {i['why']}",
                  "   Proof: " + "; ".join(f"{p['display']} [{p['where']}]" for p in i["proof"]),
                  f"   Suggested next step: {i['next']} Who: {i['who']}"]
        lines += [f"   Assumption: {a}" for a in i["assumptions"]]
    if not items:
        lines.append("(none: raising nothing is a valid answer)")
    lines += ["", "Every candidate code found, in code order:"]
    for c in block.get("candidates") or []:
        lines += [f"- Candidate {c['candidate_id']}: rule {c['rule_id']} ({c['title']}), {c['severity']}"
                  f"{', must show' if c['must_show'] else ''}; figure {c['figure_display']} ({c['tag']}); "
                  f"forecast: {c['is_forecast']}",
                  f"  Fired because: {render(c['fired_because_tpl'])}"]
        lines += [f"  Assumption: {render(a)}" for a in (c.get("forecast") or {}).get("assumptions_tpl") or []]
    return "\n".join(lines)


class RadarStep:
    key = "10a"

    @staticmethod
    def _off(ctx: StepCtx) -> bool:
        return ctx.settings.get("radar_enabled", True) is False

    def make_tasks(self, ctx: StepCtx) -> list[dict]:
        if self._off(ctx) or hooks.get("step10_findings") is None:
            return []
        conn, job_id = ctx.conn, ctx.job["id"]
        efm = current_efm(conn, job_id)
        if efm is None:
            return []
        try:
            result, info = radar.scan_job(conn, job_id, efm)
        except TivorError:
            return []                                   # the gate says why (blocked) and the next try re-posts
        if not result.served:
            return []
        inputs = [add_slice(conn, job_id=job_id, kind="fact_sheet", route="fact_sheet",
                            content=radar.candidates_slice(result, info, job_id, efm)),
                  add_slice(conn, job_id=job_id, kind="problem", route="blind", content=problem_text(conn, job_id)),
                  add_slice(conn, job_id=job_id, kind="fact_sheet", route="fact_sheet",
                            content=_fact_excerpt(conn, ctx.job["client_id"]))]
        back = retry_feedback.text(conn, ctx.step, "radar")
        if back:                                          # a retry is told what the last try's checks found
            inputs.append(add_slice(conn, job_id=job_id, kind="fact_sheet", route="fact_sheet", content=back))
        return [dict(kind="radar", role_class="worker", input_slice_ids=inputs, prompt_id="radar", prompt_version="v1",
                     schema_id="radar", schema_version="v1", priority=PRIORITY,
                     independence_group=f"{job_id}/radar", efm_version=efm)]

    def followups(self, ctx: StepCtx) -> list[dict]:
        """The tester, once the radar work is in and accepted (a fresh session, a different person preferred)."""
        workers = [t for t in ctx.tasks if t["kind"] == "radar"]
        if not workers or any(t["kind"] == "radar_test" for t in ctx.tasks):
            return []
        worker = workers[-1]
        if worker["status"] != "submitted" or accepted_payload(ctx.conn, worker["id"]) is None:
            return []
        conn, job_id = ctx.conn, ctx.job["id"]
        efm = _task_efm(conn, worker["id"])
        view = add_slice(conn, job_id=job_id, kind="rendered_text", route="rendered_text",
                         content=tester_view(conn, job_id, efm, worker["id"]))
        return [dict(kind="radar_test", role_class="tester", input_slice_ids=[view], prompt_id="radar_test",
                     prompt_version="v1", schema_id="test_findings", schema_version="v1",
                     priority=PRIORITY, independence_group=f"{job_id}/radar", differ_session_from=[worker["id"]],
                     prefer_other_person_from=[worker["id"]], efm_version=efm, **tester_routes("10a"))]

    def gate(self, ctx: StepCtx) -> GateResult:
        if self._off(ctx):
            return GateResult.skipped("radar_off")
        if hooks.get("step10_findings") is None:
            return GateResult.blocked(f"the radar needs the step-10 analysis: {hooks.missing('step10_findings')}")
        conn, job_id = ctx.conn, ctx.job["id"]
        workers = [t for t in ctx.tasks if t["kind"] == "radar"]
        if not workers:
            efm = current_efm(conn, job_id)
            if efm is None:
                return GateResult.blocked("the locked numbers are not ready yet")
            try:
                result, _ = radar.scan_job(conn, job_id, efm)
            except TivorError as err:
                return GateResult.blocked(err.message)
            if not result.served:
                return GateResult.skipped("no_candidates")
            return GateResult.blocked("the radar candidates are ready; the work is posted on the next pass")
        worker = workers[-1]
        testers = [t for t in ctx.tasks if t["kind"] == "radar_test"]
        if worker["status"] != "submitted" or not testers or testers[-1]["status"] != "submitted":
            return GateResult.blocked("waiting for the radar work and its separate check")
        return self._decide(conn, job_id, worker["id"], testers[-1]["id"])

    def _decide(self, conn, job_id: str, worker: str, tester: str) -> GateResult:
        payload = accepted_payload(conn, worker) or {}
        checked = accepted_payload(conn, tester) or {}
        efm = _task_efm(conn, worker)
        block = radar.served_block(conn, worker) or {}
        cap = min(int(block.get("max_items") or radar.DEFAULT_MAX_ITEMS),
                  radar.max_items(conn.execute("SELECT settings_snapshot FROM jobs WHERE id = %s",
                                               (job_id,)).fetchone()[0]))
        items = payload.get("items") or []
        stored = conn.execute(
            """SELECT candidate_id, proof_confirmed FROM radar_items WHERE job_id = %s AND efm_version = %s
                 AND created_by_task = %s AND status = 'draft' ORDER BY rank""", (job_id, efm, worker)).fetchall()
        problems = []
        if "owner_checks_not_built" in _submission_flags(conn, worker):
            problems.append("the radar checks did not run on the submission")
        if [r[0] for r in stored] != [x.get("candidate_id") for x in items]:
            problems.append("the stored items do not match the accepted submission")
        if not all(r[1] for r in stored):
            problems.append("a stored item's proof is not confirmed")
        if len(items) > cap:
            problems.append(f"{len(items)} items is more than the cap of {cap}")
        checks = [{"check_id": "code_checks", "pass": not problems, "evidence_key": f"tasks/{worker}",
                   "note": "; ".join(problems) or "C-R1..C-R12 passed; every proof item confirmed"}]

        checklist = checked.get("checklist") or {}
        missing = [k for k in CHECKLIST if k not in checklist]
        bad = [k for k, v in checklist.items() if (v or {}).get("verdict") not in ("ok", "not_applicable")]
        blocking = [f for f in checked.get("findings") or [] if f.get("severity") == "blocking"]
        tester_ok = not missing and not bad and not blocking
        checks.append({"check_id": "tester", "pass": tester_ok, "evidence_key": f"tasks/{tester}",
                       "note": ("no problem found" if tester_ok else
                                "; ".join(filter(None, [f"checklist not answered: {', '.join(missing)}" if missing
                                                        else "", f"problems: {', '.join(bad)}" if bad else "",
                                                        f"{len(blocking)} blocking finding(s)" if blocking else ""])))})

        stats = block.get("stats") or {}
        chosen = [x.get("candidate_id") for x in items]
        held = {}
        for x in payload.get("not_chosen") or []:
            held[x.get("reason")] = held.get(x.get("reason"), 0) + 1
        evidence = {"rules_total": stats.get("rules_total"), "rules_applicable": stats.get("rules_applicable"),
                    "rules_evaluated": stats.get("rules_evaluated"), "could_not_run": stats.get("could_not_run"),
                    "candidates": len(block.get("candidates") or []),
                    "suppressed_by_reason": stats.get("suppressed_by_reason", {}),
                    "chosen": chosen, "held_back_by_reason": held}
        checks.append({"check_id": "evidence", "pass": True, "note": json.dumps(evidence, sort_keys=True)})
        if not all(c["pass"] for c in checks):
            return GateResult.failed(checks)
        conn.execute("""UPDATE radar_items SET status = 'shown', tester_task = %s
                        WHERE job_id = %s AND efm_version = %s AND created_by_task = %s AND status = 'draft'""",
                     (tester, job_id, efm, worker))
        return GateResult.passed(checks)
