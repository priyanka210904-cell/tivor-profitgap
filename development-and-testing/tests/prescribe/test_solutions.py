"""Prescribe P3-a: sub-step 10b Solutions, the AI part (04 step 10b, P10b-1..8, gate G10b, §6.7a.2-3;
10-TIVOR-SOLUTIONS §2-§6, ST-16..51 where they concern this part; CLAUDE.md §0 items 3-6, 16, §9.2 items 107,
114, 118-121, 128, 129).

Four parts:
1. code matches patterns to problems (`candidate_patterns`): problem types from the finding's cited metrics, the
   industry filter, approved-only for real clients, at most 3 plus "manual only";
2. the submit checks of design_solution (`check_solution_submission`, `handle_solution`) and build_spec
   (`handle_build_spec`): registered patterns, formula sets and ranges by id only, no typed numbers, no selling
   outside the allowed parts, the fixed story order, no client or party name for builders;
3. the StepDef 10b: design_solution (worker, judgment) -> solution_test (tester, rendered_text, fresh session) ->
   build_spec (standard) per tested pattern solution; gate G10b covers the AI part and then opens the build checks;
   the build check never blocks the gate;
4. the display shape: client views never carry build price, payback or the curve; parts 6-8 and the client view
   only after a builder answered yes.

Synthetic data only (CLAUDE.md S6): made-up figures, made-up names.
"""

from __future__ import annotations

import copy
import hashlib
import json
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

import tests.mcp.conftest  # noqa: F401  (loads .env the same way as the MCP tests)
from pg.core.errors import TivorError
from pg.db.connect import connect
from services.orchestrator import engine, hooks
from services.orchestrator.engine import StepCtx
from tests.analysis import model_builder as mb
from tests.analysis.conftest import build_world, remove_world
from tests.registry_copy import require_registered

CLIENT_NAME = "Gate test client (synthetic)"          # the name build_world gives the client
PARTY = "Northwind Cartage (synthetic)"
CHECKLIST = ("story_order", "not_abrupt", "proof_per_claim", "registered_formulas", "sourced_assumptions",
             "fair_note", "no_hype", "staff_wording", "honest_without_software", "rec_follows_evidence",
             "rec_strongest", "rec_counter_evidence", "rec_options_neutral")
TESTER_OK = {"checklist": {k: {"verdict": "ok", "note": "Read every solution in full."} for k in CHECKLIST},
             "findings": [], "verifications": [], "verdict": "pass", "basis": "Every story checked.",
             "model_self_report": "synthetic-test-model", "canaries_seen": []}
FORBIDDEN_CLIENT_KEYS = {"payback", "curve", "build", "cost_low", "cost_high", "running_monthly", "build_price",
                         "band", "risks", "team"}


# --- 1. matching patterns to problems (pure) -----------------------------------------------------------------

UNITS = {"money", "pct", "days", "count"}         # the model offers a proved metric of every unit


def test_a_finding_matches_patterns_by_its_cited_metrics() -> None:
    from pg.prescribe.solutions import candidate_patterns

    got = candidate_patterns({"days_receivable"}, pack="wholesale", units=UNITS, is_synthetic=True)
    assert [c["pattern_id"] for c in got] == ["collections_assistant", "pod_same_day_billing"]
    assert all(c["problem_types"] and c["formula_sets"] for c in got)
    assert candidate_patterns({"revenue_invoiced"}, pack="wholesale", units=UNITS, is_synthetic=True) == []


def test_a_pack_kpi_alias_in_metrics_any_matches_the_metric_it_names() -> None:
    """registry/metrics.yaml aliases days_in_ar -> days_sales_outstanding and food_cost_pct -> cogs_pct_of_revenue
    (owner 2026-11-24): a finding citing the live metric matches a problem type that lists the pack's name."""
    from pg.prescribe.solutions import candidate_patterns

    healthcare = candidate_patterns({"days_sales_outstanding"}, pack="healthcare", units=UNITS, is_synthetic=True)
    assert "claim_checker" in [c["pattern_id"] for c in healthcare]
    kitchen = candidate_patterns({"cogs_pct_of_revenue"}, pack="restaurants", units=UNITS, is_synthetic=True)
    assert "kitchen_cost_tracker" in [c["pattern_id"] for c in kitchen]


def test_st44_industry_filter() -> None:
    """ST-44: a restaurant job is never served a pattern listed only for other packs."""
    from pg.prescribe.solutions import candidate_patterns

    textiles = candidate_patterns({"fabric_per_unit"}, pack="textiles", units=UNITS, is_synthetic=True)
    assert "fabric_tracker" in [c["pattern_id"] for c in textiles]
    restaurant = candidate_patterns({"fabric_per_unit"}, pack="restaurants", units=UNITS, is_synthetic=True)
    assert "fabric_tracker" not in [c["pattern_id"] for c in restaurant]


def test_at_most_three_candidates_and_only_bindable_sets() -> None:
    from pg.prescribe.solutions import candidate_patterns

    got = candidate_patterns({"days_receivable", "gross_margin_pct", "stock_days", "stock_turns"},
                             pack="wholesale", units=UNITS, is_synthetic=True)
    assert len(got) <= 3
    assert candidate_patterns({"days_receivable"}, pack="wholesale", units={"money"}, is_synthetic=True) == []


@pytest.fixture
def all_draft(monkeypatch):
    """The solution registry as it was before the owner's approval of 2026-12-01 (`7766d01c`): the file and every
    pattern `draft`. The real file now holds 15 approved patterns and 13 drafts, so the draft rule is tested on this
    copy (and, below, on the real file's own drafts)."""
    from pg.prescribe import projection

    real = projection.load_patterns()
    doc = copy.deepcopy(real)
    doc["status"] = "draft"
    for pat in doc["patterns"]:
        pat["status"] = "draft"
    monkeypatch.setattr(projection, "load_patterns", lambda: copy.deepcopy(doc))
    return real


def test_st32_real_clients_are_never_served_a_draft_pattern(all_draft) -> None:
    """ST-32: a real client is served approved patterns only; a draft one only ever reaches a synthetic client."""
    from pg.prescribe import projection
    from pg.prescribe.solutions import candidate_patterns

    assert candidate_patterns({"days_receivable"}, pack="wholesale", units=UNITS, is_synthetic=False) == []
    assert candidate_patterns({"days_receivable"}, pack="wholesale", units=UNITS, is_synthetic=True) != []
    status = {p["id"]: p["status"] for p in all_draft["patterns"]}
    projection.load_patterns = lambda: copy.deepcopy(all_draft)          # the real file (fixture undoes it)
    real = candidate_patterns({"days_receivable"}, pack="wholesale", units=UNITS, is_synthetic=False)
    assert real and all(status[p["pattern_id"]] == "approved" for p in real)
    assert "draft" in set(status.values())                              # the rule still has drafts to keep out


# --- synthetic world ------------------------------------------------------------------------------------------

SOL_METRICS = mb.METRIC_IDS | {"days_receivable", "borrowing_rate", "late_payment_cost", "bad_debts"}


def _solutions_doc() -> dict:
    extra = (mb.derived("days_receivable", "FY2023", "61", ["revenue_invoiced"], "count"),
             mb.derived("borrowing_rate", "FY2023", "0.1100000000", ["interest_cost"], "ratio"),
             mb.proven("interest_cost", "FY2023", "300.000000"),
             mb.derived("late_payment_cost", "FY2023", "180.000000", ["revenue_invoiced"], "money"),
             mb.proven("bad_debts", "FY2023", "40.000000"))
    doc = mb.base_doc(extra_metrics=extra)
    doc["tables"] = {"top_customers": {"rows": [{"party_key": "PK-0031", "display_name": PARTY}]}}
    return doc


@pytest.fixture()
def storage_dir(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv("FILES_DIR", str(tmp_path / "files"))
    return tmp_path / "files"


@pytest.fixture()
def metrics_registry(tmp_path: Path, monkeypatch) -> Path:
    from tests.registry_copy import use_real_registry

    path = use_real_registry(tmp_path, monkeypatch)   # the real registry (Task G3)
    return path


def _analysis(findings: list[dict]) -> list[dict]:
    return [{"task_id": str(uuid.uuid4()), "area_key": "M1", "payload": {
        "tree": [{"node_id": "root", "parent": None, "text": "Why is cash short?", "leaf_ref": None,
                  "metric_gap": "no"},
                 {"node_id": "n0", "parent": "root", "text": "Customers pay late", "leaf_ref": "m:days_receivable",
                  "metric_gap": "no"}],
        "findings": findings,
        "actions": [{"action_id": "ACT-01", "owner_role": "the accounts lead", "target_metric": "days_receivable",
                     "by": "next_quarter_end"}],
        "levers": []}}]


LATE = {"finding_id": "f1", "tag": "DERIVED", "cites": ["m:days_receivable@FY2023", "m:late_payment_cost@FY2023"],
        "claim_template_with_placeholders": "Customers take {{m:days_receivable@FY2023}} to pay."}
SALES = {"finding_id": "f2", "tag": "VERIFIED", "cites": ["m:revenue_invoiced@FY2023"],
         "claim_template_with_placeholders": "Sales were {{m:revenue_invoiced@FY2023}}."}


@pytest.fixture()
def step10(monkeypatch):
    state = {"findings": [LATE, SALES]}
    monkeypatch.setitem(hooks.OVERRIDES, "step10_findings", lambda conn, job_id, v: _analysis(state["findings"]))
    return state


@pytest.fixture()
def world(storage_dir, metrics_registry):
    # borrowing_rate, late_payment_cost and bad_debts feed the projection inputs rate_on_cash and loss_year
    # (registry/projections.yaml); registry/metrics.yaml defines none of them: a registry gap (D137), never faked.
    require_registered(*SOL_METRICS)
    with connect() as conn:
        w = build_world(conn, _solutions_doc())
        conn.execute("UPDATE clients SET dashboard_pack = 'wholesale' WHERE id = %s", (w.client_id,))  # a wholesale client's confirmed style (09 §4.5)
        conn.execute("UPDATE jobs SET clock_started_at = now(), files_complete_at = now() WHERE id = %s",
                     (w.job_id,))
    yield w
    with connect() as conn:
        j = (w.job_id,)
        conn.execute("DELETE FROM opportunities WHERE job_id = %s", j)
        conn.execute("DELETE FROM projections WHERE job_id = %s", j)
        conn.execute("DELETE FROM build_checks WHERE job_id = %s", j)
        conn.execute("DELETE FROM solutions WHERE job_id = %s", j)
        conn.execute("""DELETE FROM recommendation_evidence WHERE rec_id IN
                        (SELECT id FROM recommendations WHERE job_id = %s)""", j)
        conn.execute("DELETE FROM recommendations WHERE job_id = %s", j)
        conn.execute("DELETE FROM submissions WHERE task_id IN (SELECT id FROM tasks WHERE job_id = %s)", j)
        conn.execute("""DELETE FROM slice_serves WHERE lease_id IN
                        (SELECT l.id FROM leases l JOIN tasks t ON t.id = l.task_id WHERE t.job_id = %s)""", j)
        sessions = [r[0] for r in conn.execute(
            "SELECT DISTINCT l.work_session_id FROM leases l JOIN tasks t ON t.id = l.task_id WHERE t.job_id = %s",
            j).fetchall()]
        conn.execute("DELETE FROM leases WHERE task_id IN (SELECT id FROM tasks WHERE job_id = %s)", j)
        if sessions:
            conn.execute("DELETE FROM work_sessions WHERE id = ANY(%s)", (sessions,))
        conn.execute("DELETE FROM tasks WHERE job_id = %s", j)
        conn.execute("DELETE FROM slices WHERE job_id = %s", j)
        remove_world(conn, w)


def _ctx_for(conn, job_id: str) -> StepCtx:
    with connect() as setup:
        engine.start_job(setup, job_id)
        step = engine._steps(setup, job_id)["10b"]
        if step["started_at"] is None:
            setup.execute("UPDATE job_steps SET started_at = now() - interval '1 second', attempt = 1 WHERE id = %s",
                          (step["id"],))
    job = engine._job(conn, job_id)
    step = engine._steps(conn, job_id)["10b"]
    return StepCtx(conn, job, step, engine._attempt_tasks(conn, step), job["settings"])


def _post_design(job_id: str) -> tuple[str, dict]:
    from services.orchestrator.prescribe.solutions_step import SolutionsStep, served_block

    with connect() as conn:
        ctx = _ctx_for(conn, job_id)
        specs = SolutionsStep().make_tasks(ctx)
        assert [s["kind"] for s in specs] == ["design_solution"]
        (task_id,) = engine._post(conn, ctx.job, ctx.step, specs)
        return task_id, served_block(conn, task_id)


def _accept(conn, task_id: str, payload: dict, flags: tuple[str, ...] = ()) -> None:
    """Record an accepted submission the way the submit pipeline leaves it (lease, served slices, payload)."""
    from pg.storage import put_bytes

    uid = conn.execute("SELECT owner_id FROM jobs j JOIN tasks t ON t.job_id = j.id WHERE t.id = %s",
                       (task_id,)).fetchone()[0]
    ws = conn.execute(
        """INSERT INTO work_sessions (user_id, oauth_client_id, vendor, surface, canary, expires_at)
           VALUES (%s, (SELECT client_id FROM oauth_clients LIMIT 1), 'claude', 'claude_code', %s,
                   now() + interval '1 hour') RETURNING id""", (uid, f"canary-{uuid.uuid4().hex[:6]}")).fetchone()[0]
    lease = conn.execute(
        """INSERT INTO leases (task_id, user_id, vendor, oauth_client_id, work_session_id, work_token_hash, expires_at,
                               ended_at, end_reason)
           VALUES (%s, %s, 'claude', (SELECT client_id FROM oauth_clients LIMIT 1), %s, %s, now() + interval '15 min',
                   now(), 'submitted') RETURNING id""", (task_id, uid, ws, b"x")).fetchone()[0]
    for n, sid in enumerate(conn.execute("SELECT unnest(input_slice_ids) FROM tasks WHERE id = %s",
                                         (task_id,)).fetchall()):
        conn.execute("INSERT INTO slice_serves (lease_id, slice_id, page) VALUES (%s, %s, %s)", (lease, sid[0], n))
    body = json.dumps(payload, sort_keys=True).encode()
    key = f"submissions/{hashlib.sha256(body).hexdigest()}"
    put_bytes(key, body)
    conn.execute(
        """INSERT INTO submissions (task_id, lease_id, attempt, user_id, vendor, payload_r2_key, payload_sha256,
                                    verdict, reasons)
           VALUES (%s, %s, 1, %s, 'claude', %s, %s, 'accepted', %s::jsonb)""",
        (task_id, lease, uid, key, hashlib.sha256(body).digest(), json.dumps([{"flag": f} for f in flags])))
    conn.execute("UPDATE tasks SET status = 'submitted' WHERE id = %s", (task_id,))


def _rec(key: str, evidence: list[tuple[str, str]], strength: str = "moderate") -> dict:
    return {"recommended_option_key": key, "strength": strength,
            "reasoning_tpl": "Customers take {{m:days_receivable@FY2023}} to pay and reminders go out by hand.",
            "evidence": [{"kind": k, "ref": r} for k, r in evidence],
            "counter_evidence_tpl": "Some customers may pay late for reasons a reminder does not change.",
            "would_change_if_tpl": "Records showing that late payers dispute their invoices."}


def _key_of(problem: dict, pattern_id: str) -> str:
    return next(o["option_key"] for o in problem["options"] if o["pattern_id"] == pattern_id)


def _pattern_item(problem: dict) -> dict:
    sid = problem["solution_id"]
    return {
        "solution_id": sid, "problem_id": problem["problem_id"],
        "options": [{k: o[k] for k in ("option_key", "pattern_id", "label")} for o in problem["options"]],
        "recommendation": _rec(_key_of(problem, "collections_assistant"),
                               [("metric", "days_receivable@FY2023"), ("pattern", "collections_assistant")]),
        "name_tpl": "Collections helper",
        "tab_tpl": "Customers pay late",
        "kinds": ["software", "ai_assistant"],
        "story": {
            "why_it_keeps_happening": {
                "text_tpl": "Nobody sees which invoices are overdue until the month closes, so customers take "
                            "{{m:days_receivable@FY2023}} to pay.",
                "proof": [{"kind": "metric", "ref": "days_receivable@FY2023"}]},
            "cost_of_waiting": {"text_tpl": "Leaving this as it is would cost about {{pj:" + sid
                                            + ".cost_of_waiting}} over the next year."},
            "without_software": [
                {"text_tpl": "Call the customers with the oldest unpaid invoices every Monday.", "action_id": "ACT-01"},
                {"text_tpl": "Put the due date and the bank details on every invoice.", "action_id": None}],
            "how_it_would_work": {
                "what_it_does_tpl": ["Puts a pay-online link on every invoice.",
                                     "Sends reminders before and after the due date.",
                                     "Gives the accounts lead a morning call list."],
                "before_tpl": "Reminders depend on someone remembering to send them.",
                "after_tpl": "Every invoice would get the same reminders on time."},
            "projection": {
                "formula_set_id": "fs_cash_speed_days",
                "baseline": [{"input_id": "sales_year", "metric_ref": "revenue_invoiced@FY2023"},
                             {"input_id": "days_metric", "metric_ref": "days_receivable@FY2023"},
                             {"input_id": "rate_on_cash", "metric_ref": "borrowing_rate@FY2023"}],
                "levers": [{"lever_id": "effect", "range_id": "r_coll_days_smb",
                            "why_this_range_tpl": "Most late invoices here are late for paperwork reasons."},
                           {"lever_id": "adoption", "range_id": "ad_25_100_s25_p50_75_100",
                            "why_this_range_tpl": "The owner chooses how many customers get reminders."},
                           {"lever_id": "hours_saved_share", "range_id": "hs_50_est",
                            "why_this_range_tpl": "Much of the chasing is routine."}]},
            "fair_note_extra_tpl": None,
        },
        "hardware": {"needed": "no", "kinds": []},
        "claims": [{"claim_id": "C-1", "sentence_ref": "story.why_it_keeps_happening.text_tpl:1",
                    "cites": ["days_receivable@FY2023"], "tag": "DERIVED"}],
    }


def _manual_item(problem: dict) -> dict:
    return {"solution_id": problem["solution_id"], "problem_id": problem["problem_id"],
            "options": [{k: o[k] for k in ("option_key", "pattern_id", "label")} for o in problem["options"]],
            "recommendation": _rec(_key_of(problem, "manual_only"), [("metric", "revenue_invoiced@FY2023")]),
            "name_tpl": None, "kinds": None, "story": None, "hardware": None, "claims": []}


def _payload(block: dict) -> dict:
    items = []
    for p in block["problems"]:
        has_pattern = any(o["pattern_id"] == "collections_assistant" for o in p["options"])
        items.append(_pattern_item(p) if has_pattern else _manual_item(p))
    return {"solutions": items, "basis": "Chose by fit with the problem only.",
            "model_self_report": "synthetic-test-model", "canaries_seen": []}


def _handle(task_id: str, payload: dict) -> dict:
    from pg.prescribe.solutions import handle_solution

    with connect() as conn:
        return handle_solution(conn, {"id": task_id}, payload)


def _pattern_problem(block: dict) -> dict:
    return next(p for p in block["problems"] if any(o["pattern_id"] == "collections_assistant" for o in p["options"]))


# --- 2. the step posts design_solution with code's candidates -------------------------------------------------

def test_make_tasks_creates_one_solution_row_per_problem_and_posts_design_solution(world, step10) -> None:
    task_id, block = _post_design(world.job_id)
    with connect() as conn:
        row = conn.execute(
            """SELECT kind, role_class, model_tier::text, schema_id, schema_version, prompt_id, sub_step, t.efm_version
               FROM tasks t JOIN job_steps s ON s.id = t.job_step_id WHERE t.id = %s""", (task_id,)).fetchone()
        sols = conn.execute("""SELECT id::text, problem_id, status, options, pattern_id FROM solutions
                               WHERE job_id = %s ORDER BY ordinal""", (world.job_id,)).fetchall()
    assert row == ("design_solution", "worker", "judgment", "solution", "v1", "design_solution", "b", 1)
    assert [s[1] for s in sols] == ["f1", "f2"] and {s[2] for s in sols} == {"draft"}
    late, sales = block["problems"]
    assert [o["pattern_id"] for o in late["options"]] == ["collections_assistant", "pod_same_day_billing",
                                                          "manual_only"]
    assert [o["option_key"] for o in late["options"]] == ["A", "B", "C"]
    assert [o["pattern_id"] for o in sales["options"]] == ["manual_only"]          # P10b-8: nothing fits
    assert late["solution_id"] == sols[0][0] and sols[0][3] == [{"option_key": o["option_key"],
                                                                   "pattern_id": o["pattern_id"]}
                                                                  for o in late["options"]]
    cand = late["candidates"][0]
    assert cand["pattern_id"] == "collections_assistant"
    assert {"effect", "adoption"} <= set(cand["levers"]) and cand["formula_sets"]["fs_cash_speed_days"]["inputs"]
    assert all(r["sources"] for r in cand["levers"]["effect"])                         # ranges carry their sources
    assert "build_effort_bands" not in json.dumps(block)                               # builders only
    assert late["problem_cost_year"]["status"] == "measured"


def test_the_handler_stores_solutions_recommendations_and_projections_as_draft(world, step10) -> None:
    task_id, block = _post_design(world.job_id)
    got = _handle(task_id, _payload(block))
    assert got["solutions"]["stored"] == 2
    with connect() as conn:
        rows = conn.execute(
            """SELECT s.problem_id, s.status, s.pattern_id, s.kinds, s.left_out_reason, s.proof_confirmed,
                      r.subject_type, r.status, r.strength, s.created_by_task::text
               FROM solutions s JOIN recommendations r ON r.id = s.rec_id WHERE s.job_id = %s ORDER BY s.ordinal""",
            (world.job_id,)).fetchall()
        proj = conn.execute("""SELECT formula_set_id, baseline, levers, outputs_enc IS NOT NULL FROM projections
                               WHERE job_id = %s""", (world.job_id,)).fetchall()
    assert rows[0][:6] == ("f1", "draft", "collections_assistant", ["software", "ai_assistant"], None, True)
    assert rows[0][6:9] == ("solution", "shown", "moderate") and rows[0][9] == task_id
    assert rows[1][:5] == ("f2", "draft", None, [], "manual_only")
    (fs, baseline, levers, computed), = proj
    assert fs == "fs_cash_speed_days" and computed
    # the AI binds the three metric inputs; code adds the finding's own measured yearly cost (cost of waiting)
    assert {b["input_id"] for b in baseline} == {"sales_year", "days_metric", "rate_on_cash", "problem_cost_year"}
    assert {"input_id": "problem_cost_year", "metric_ref": "late_payment_cost@FY2023"} in baseline
    assert {lv["range_id"] for lv in levers} == {"r_coll_days_smb", "ad_25_100_s25_p50_75_100", "hs_50_est"}


def test_st29_a_pattern_recommendation_is_capped_at_moderate(world, step10) -> None:
    task_id, block = _post_design(world.job_id)
    payload = _payload(block)
    payload["solutions"][0]["recommendation"]["strength"] = "strong"
    _handle(task_id, payload)
    with connect() as conn:
        strength = conn.execute("""SELECT r.strength FROM solutions s JOIN recommendations r ON r.id = s.rec_id
                                   WHERE s.job_id = %s AND s.problem_id = 'f1'""", (world.job_id,)).fetchone()[0]
    assert strength == "moderate"


def _refused(world, change, reason: str | None = None) -> TivorError:
    task_id, block = _post_design(world.job_id)
    payload = _payload(block)
    change(payload, block)
    with pytest.raises(TivorError) as err:
        _handle(task_id, payload)
    with connect() as conn:
        stored = conn.execute("SELECT count(*) FROM projections WHERE job_id = %s", (world.job_id,)).fetchone()[0]
        drafts = conn.execute("SELECT count(*) FROM solutions WHERE job_id = %s AND created_by_task IS NOT NULL",
                              (world.job_id,)).fetchone()[0]
    assert stored == 0 and drafts == 0                     # nothing stored on a refusal
    if reason:
        assert err.value.reason == reason, err.value.message
    return err.value


def _kinds(err: TivorError) -> set[str]:
    return {e["kind"] for e in (err.details or {}).get("field_errors", [])}


def _story(p: dict) -> dict:
    return p["solutions"][0]["story"]


def test_p10b_1_a_typed_digit_fails_the_numeral_scan(world, step10) -> None:
    def change(p, b):
        _story(p)["why_it_keeps_happening"]["text_tpl"] = "Customers take 61 days to pay."
    _refused(world, change, "NUMERAL_SCAN")


def test_p10b_1_a_typed_projected_figure_fails(world, step10) -> None:
    def change(p, b):
        _story(p)["how_it_would_work"]["after_tpl"] = "Customers would pay ten days sooner."
    _refused(world, change, "NUMERAL_SCAN")


def test_st20_a_projection_placeholder_other_than_cost_of_waiting_is_refused(world, step10) -> None:
    def change(p, b):
        sid = p["solutions"][0]["solution_id"]
        _story(p)["how_it_would_work"]["after_tpl"] = "Profit would rise by {{pj:" + sid + ".gain}}."
    assert "unregistered_projection" in _kinds(_refused(world, change, "SCHEMA"))


def test_p10b_2_a_range_not_registered_for_the_lever_is_refused(world, step10) -> None:
    def change(p, b):
        _story(p)["projection"]["levers"][0]["range_id"] = "r_pod_days"           # another pattern's range
    assert "unregistered_projection" in _kinds(_refused(world, change, "SCHEMA"))


def test_st26_an_unknown_formula_set_is_refused(world, step10) -> None:
    def change(p, b):
        _story(p)["projection"]["formula_set_id"] = "fs_cost_cut_pct"
    assert "unregistered_projection" in _kinds(_refused(world, change, "SCHEMA"))


def test_st26_a_baseline_bound_to_an_unproved_metric_is_refused(world, step10) -> None:
    def change(p, b):
        _story(p)["projection"]["baseline"][1]["metric_ref"] = "days_receivable@FY2019"
    assert "unregistered_projection" in _kinds(_refused(world, change, "SCHEMA"))


def test_st14_a_fact_bound_by_the_ai_is_refused(world, step10) -> None:
    def change(p, b):
        _story(p)["projection"]["baseline"].append({"input_id": "work_hours_month",
                                                     "metric_ref": "revenue_invoiced@FY2023"})
    assert "unregistered_projection" in _kinds(_refused(world, change, "SCHEMA"))


def test_an_unserved_pattern_is_refused(world, step10) -> None:
    """The AI picks patterns by id from what code served; it never invents one."""
    def change(p, b):
        p["solutions"][0]["options"][0]["pattern_id"] = "kitchen_cost_tracker"
    _refused(world, change, "SCHEMA")


def test_p10b_3_text_naming_tivor_or_a_price_fails(world, step10) -> None:
    def change(p, b):
        _story(p)["how_it_would_work"]["after_tpl"] = "Tivor would set this up for a low price."
    assert "selling_out_of_place" in _kinds(_refused(world, change, "SCHEMA"))


@pytest.mark.parametrize("text, kind", [
    ("Customers will pay on time.", "overclaim"),
    ("This is the best way to guarantee payment.", "overclaim"),
    ("You could cut staff in the accounts team.", "staff_wording"),
    ("An agent would chase each customer.", "wording"),
])
def test_st23_st24_hype_staff_and_agent_wording(world, step10, text: str, kind: str) -> None:
    def change(p, b):
        _story(p)["how_it_would_work"]["after_tpl"] = text
    assert kind in _kinds(_refused(world, change, "SCHEMA"))


def test_st25_naming_the_solution_before_part_4_breaks_the_story(world, step10) -> None:
    def change(p, b):
        _story(p)["why_it_keeps_happening"]["text_tpl"] = ("Without collections software, customers take "
                                                           "{{m:days_receivable@FY2023}} to pay.")
    assert "story_rule" in _kinds(_refused(world, change, "SCHEMA"))


def test_st50_lint_exemptions(world, step10) -> None:
    """ST-50: "without any software" in part 3 and a purchase price in part 1 pass; "buy this software" in part
    4 fails."""
    task_id, block = _post_design(world.job_id)
    payload = _payload(block)
    _story(payload)["why_it_keeps_happening"]["text_tpl"] = (
        "The purchase price of late credit rose and nobody sees overdue invoices, so customers take "
        "{{m:days_receivable@FY2023}} to pay.")
    _story(payload)["without_software"][1]["text_tpl"] = "What you can do without any software: check the list weekly."
    assert _handle(task_id, payload)["solutions"]["stored"] == 2

    def change(p, b):
        _story(p)["how_it_would_work"]["after_tpl"] = "You could buy this software and stop chasing."
    with connect() as conn:
        conn.execute("DELETE FROM projections WHERE job_id = %s", (world.job_id,))
        conn.execute("""UPDATE solutions SET created_by_task = NULL, pattern_id = NULL, story_enc = NULL,
                        name_enc = NULL, kinds = '{}' WHERE job_id = %s""", (world.job_id,))
    assert "selling_out_of_place" in _kinds(_refused(world, change, "SCHEMA"))


def test_manual_only_needs_null_story_parts(world, step10) -> None:
    def change(p, b):
        p["solutions"][1]["name_tpl"] = "Something"
    _refused(world, change, "SCHEMA")


@pytest.mark.parametrize("tab", ["", "   ", "Collections helper", "Our new software", "Talk to us about late payers",
                                 "{{m:days_receivable@FY2023}} to pay", "Late by three weeks"])
def test_the_tab_names_the_problem_never_the_solution(world, step10, tab) -> None:     # owner, 2026-11-25; 10 §2.2, §3
    def change(p, b):
        p["solutions"][0]["tab_tpl"] = tab
    _refused(world, change)


def test_the_tab_reaches_the_solution_view(world, step10) -> None:
    from pg.prescribe.solutions import get_solution

    task_id, block = _post_design(world.job_id)
    payload = _payload(block)
    _handle(task_id, payload)
    sid = payload["solutions"][0]["solution_id"]
    with connect() as conn:
        view = get_solution(conn, sid, viewer_roles=("admin",))
    assert view["tab"] == "Customers pay late"


@pytest.mark.parametrize("drop", ["missing", "null"])
def test_a_recommended_solution_without_a_tab_is_accepted(world, step10, drop) -> None:   # add-only; owner, 2026-11-25
    from pg.prescribe.solutions import get_solution

    task_id, block = _post_design(world.job_id)
    payload = _payload(block)
    if drop == "missing":
        del payload["solutions"][0]["tab_tpl"]
    else:
        payload["solutions"][0]["tab_tpl"] = None
    _handle(task_id, payload)
    with connect() as conn:
        view = get_solution(conn, payload["solutions"][0]["solution_id"], viewer_roles=("admin",))
    assert view["tab"] is None and view["name"]


def test_manual_only_has_no_tab(world, step10) -> None:
    def change(p, b):
        p["solutions"][1]["tab_tpl"] = "Customers pay late"
    _refused(world, change, "SCHEMA")


def test_one_entry_per_problem_served(world, step10) -> None:
    def change(p, b):
        p["solutions"].pop()
    _refused(world, change, "SCHEMA")


def test_proof_code_cannot_confirm_is_refused(world, step10) -> None:
    def change(p, b):
        p["solutions"][0]["recommendation"]["evidence"].append({"kind": "metric", "ref": "days_receivable@FY2019"})
    _refused(world, change, "EVIDENCE_UNCONFIRMED")


def test_the_handler_also_takes_the_submit_pipelines_context(world, step10) -> None:
    from pg.prescribe.solutions import handle_solution

    task_id, block = _post_design(world.job_id)
    with connect() as conn:
        got = handle_solution(conn, SimpleNamespace(task={"id": task_id}, payload=_payload(block)))
    assert got["solutions"]["stored"] == 2


# --- 3. tester, build_spec, gate G10b -------------------------------------------------------------------------

def _to_tester(world) -> tuple[str, str, dict]:
    from services.orchestrator.prescribe.solutions_step import SolutionsStep

    task_id, block = _post_design(world.job_id)
    payload = _payload(block)
    _handle(task_id, payload)
    with connect() as conn:
        _accept(conn, task_id, payload)
        ctx = _ctx_for(conn, world.job_id)
        specs = SolutionsStep().followups(ctx)
        assert [s["kind"] for s in specs] == ["solution_test"]
        (tester,) = engine._post(conn, ctx.job, ctx.step, specs)
    return task_id, tester, block


def test_the_tester_reads_the_rendered_story_on_a_different_route_in_a_fresh_session(world, step10) -> None:
    from services.orchestrator.queue.slices import read_slice

    worker, tester, block = _to_tester(world)
    with connect() as conn:
        row = conn.execute(
            """SELECT role_class, model_tier::text, schema_id, route_required::text[], route_forbidden::text[],
                      differ_session_from::text[], input_slice_ids::text[] FROM tasks WHERE id = %s""",
            (tester,)).fetchone()
        texts = [read_slice(conn, s) for s in row[6]]
    assert row[:6] == ("tester", "standard", "test_findings", ["rendered_text"], ["records_of"], [worker])
    assert {meta["route"] for meta, _ in texts} == {"rendered_text"}
    body = " ".join(text for _, text in texts)
    assert "Chose by fit with the problem only." not in body             # never the designer's basis
    assert "{{m:" not in body and "{{pj:" not in body                    # code's figures filled in
    assert "Projection, not a promise" in body and "Redeploy or reduce: your choice" in body
    for part in ("1. Why this keeps happening", "4. How software and AI would handle it",
                 "8. Next step"):
        assert part in body
    assert "SRC-ATRADIUS-US-2024" in body or "Atradius" in body          # ranges with their sources
    assert "payback" not in body.lower() and "Pays for itself" not in body   # internal only (C7 #2)


def _to_build_spec(world) -> tuple[str, str, list[str], dict]:
    from services.orchestrator.prescribe.solutions_step import SolutionsStep

    worker, tester, block = _to_tester(world)
    with connect() as conn:
        _accept(conn, tester, TESTER_OK)
        ctx = _ctx_for(conn, world.job_id)
        specs = SolutionsStep().followups(ctx)
        assert [s["kind"] for s in specs] == ["build_spec"]               # one per tested pattern solution
        spec_tasks = engine._post(conn, ctx.job, ctx.step, specs)
    return worker, tester, spec_tasks, block


def _build_spec_payload(solution_id: str) -> dict:
    return {
        "solution_id": solution_id,
        "problem_summary_tpl": "Customers pay late because reminders go out by hand. The business wants every "
                               "invoice followed up on time.",
        "scale_refs": ["revenue_invoiced@FY2023"],
        "what_it_does_tpl": ["Puts a pay-online link on every invoice.", "Sends reminders before and after the due "
                             "date.", "Gives the accounts lead a morning call list."],
        "users": [{"role_tpl": "Accounts lead", "use_tpl": "Works through the morning call list."}],
        "data_in": [{"system_id": None, "what_tpl": "Open invoices and payments received."}],
        "data_out": [{"what_tpl": "Reminder emails", "to_tpl": "Customers with an open invoice"}],
        "integrations": [],
        "hardware": [],
        "ai_parts": [{"what_tpl": "Drafts the wording of each reminder.",
                      "person_approves_tpl": "The accounts lead approves the wording once before it is used."}],
        "out_of_scope_tpl": ["Chasing customers through lawyers."],
        "builder_questions_tpl": ["Can the reminders go out from the business's own email address?"],
        "reuse": {"past_builds": [], "components": [], "none_found": "yes"},
        "recommendation": {"recommended_option_key": "yes", "strength": "moderate",
                           "reasoning_tpl": "The pattern needs only a connection to the books and a reminder sender.",
                           "evidence": [{"kind": "pattern", "ref": "collections_assistant"},
                                        {"kind": "metric", "ref": "revenue_invoiced@FY2023"}],
                           "counter_evidence_tpl": "We found no similar past build to reuse.",
                           "would_change_if_tpl": "A past build of the same reminders for another business."},
        "basis": "Taken from the tested solution only.", "model_self_report": "synthetic-test-model",
        "canaries_seen": []}


def _pattern_solution(conn, job_id: str) -> str:
    return conn.execute("SELECT id::text FROM solutions WHERE job_id = %s AND problem_id = 'f1'",
                        (job_id,)).fetchone()[0]


def test_a_clean_tester_marks_solutions_tested_and_posts_one_build_spec_per_pattern_solution(world, step10) -> None:
    from services.orchestrator.queue.slices import read_slice

    worker, tester, spec_tasks, block = _to_build_spec(world)
    with connect() as conn:
        statuses = dict(conn.execute("SELECT problem_id, status FROM solutions WHERE job_id = %s",
                                     (world.job_id,)).fetchall())
        row = conn.execute("""SELECT kind, role_class, model_tier::text, schema_id, prompt_id, input_slice_ids::text[]
                              FROM tasks WHERE id = %s""", (spec_tasks[0],)).fetchone()
        body = " ".join(str(read_slice(conn, s)[1]) for s in row[5])
    assert statuses == {"f1": "tested", "f2": "tested"}                    # manual_only stops at tested
    assert row[:5] == ("build_spec", "worker", "standard", "build_spec", "build_spec")
    assert CLIENT_NAME not in body and PARTY not in body                    # least client detail (P10b-4)
    assert "wholesale" in body.lower()


def _handle_spec(task_id: str, payload: dict) -> dict:
    from pg.prescribe.solutions import handle_build_spec

    with connect() as conn:
        return handle_build_spec(conn, {"id": task_id}, payload)


@pytest.mark.parametrize("field, text", [
    ("problem_summary_tpl", f"{CLIENT_NAME} has customers who pay late."),
    ("problem_summary_tpl", f"Customers such as {PARTY} pay late."),
])
def test_p10b_4_a_build_spec_with_the_client_or_a_party_name_is_refused(world, step10, field: str, text: str) -> None:
    worker, tester, spec_tasks, block = _to_build_spec(world)
    with connect() as conn:
        sid = _pattern_solution(conn, world.job_id)
    payload = _build_spec_payload(sid)
    payload[field] = text
    with pytest.raises(TivorError) as err:
        _handle_spec(spec_tasks[0], payload)
    assert err.value.reason == "SCHEMA" and "name" in err.value.message.lower()


@pytest.mark.parametrize("text, reason", [
    ("It would take six weeks to build.", "NUMERAL_SCAN"),
    ("Engineering has confirmed this can be built.", "SCHEMA"),
])
def test_a_build_spec_never_carries_an_estimate_or_a_confirmation(world, step10, text: str, reason: str) -> None:
    worker, tester, spec_tasks, block = _to_build_spec(world)
    with connect() as conn:
        sid = _pattern_solution(conn, world.job_id)
    payload = _build_spec_payload(sid)
    payload["out_of_scope_tpl"] = [text]
    with pytest.raises(TivorError) as err:
        _handle_spec(spec_tasks[0], payload)
    assert err.value.reason == reason


def test_a_build_spec_for_another_solution_is_refused(world, step10) -> None:
    worker, tester, spec_tasks, block = _to_build_spec(world)
    with pytest.raises(TivorError) as err:
        _handle_spec(spec_tasks[0], _build_spec_payload(str(uuid.uuid4())))
    assert err.value.reason == "SCHEMA"


def _through_gate(world, *, spec_payload=None) -> tuple:
    from services.orchestrator.prescribe.solutions_step import SolutionsStep

    worker, tester, spec_tasks, block = _to_build_spec(world)
    with connect() as conn:
        sid = _pattern_solution(conn, world.job_id)
    payload = spec_payload(sid) if spec_payload else _build_spec_payload(sid)
    _handle_spec(spec_tasks[0], payload)
    with connect() as conn:
        _accept(conn, spec_tasks[0], payload)
        ctx = _ctx_for(conn, world.job_id)
        assert SolutionsStep().followups(ctx) == []
        result = SolutionsStep().gate(ctx)
    return result, sid, spec_tasks[0]


def test_g10b_passes_on_the_ai_part_and_opens_the_build_check(world, step10) -> None:
    from pg.prescribe.solutions import build_checks_open, solution_client_visible

    result, sid, spec_task = _through_gate(world)
    assert result.outcome == "passed", result.checks
    assert {"code_checks", "tester", "build_specs", "evidence"} <= {c["check_id"] for c in result.checks}
    with connect() as conn:
        sol = conn.execute("SELECT status, client_visible FROM solutions WHERE id = %s", (sid,)).fetchone()
        bc = conn.execute(
            """SELECT b.status, b.answer, b.client_code, b.industry_pack_id, b.country::text,
                      b.wait_until - b.opened_at, r.subject_type, r.option_id, r.strength, b.created_by_task::text,
                      b.spec_enc, b.scale_enc
               FROM build_checks b JOIN recommendations r ON r.id = b.rec_id WHERE b.solution_id = %s""",
            (sid,)).fetchone()
        assert solution_client_visible(conn, sid) is False
        open_ = build_checks_open(conn, world.job_id)
    assert sol == ("waiting_build_check", False)                       # G10b never waits for the builder
    assert bc[:5] == ("waiting", None, bc[2], "wholesale", "US") and bc[2].startswith("C-")
    assert str(bc[5]) == "1 day, 0:00:00"                               # build_check_wait_hours default 24
    assert bc[6:9] == ("build_check", "yes", "weak")                   # no past build, no component: weak
    assert bc[9] == spec_task
    spec_text = bytes(bc[10]).decode() + bytes(bc[11]).decode()
    assert CLIENT_NAME not in spec_text and PARTY not in spec_text
    assert [b["solution_id"] for b in open_] == [sid] and open_[0]["wait_until"]


def test_g10b_fails_on_a_blocking_tester_finding_and_posts_no_build_spec(world, step10) -> None:
    from services.orchestrator.prescribe.solutions_step import SolutionsStep

    worker, tester, block = _to_tester(world)
    found = copy.deepcopy(TESTER_OK)
    found["checklist"]["not_abrupt"] = {"verdict": "problem", "note": "Part 1 hints at the solution."}
    found["findings"] = [{"finding_id": "t1", "severity": "blocking", "kind": "story_rule", "locator": None,
                          "printed_value": None, "extracted_value": None, "record_ids": [], "rule": "not_abrupt",
                          "text": "Part 1 names the helper before part 4."}]
    with connect() as conn:
        _accept(conn, tester, found)
        ctx = _ctx_for(conn, world.job_id)
        assert SolutionsStep().followups(ctx) == []                      # E2E A1: no build_spec
        result = SolutionsStep().gate(ctx)
        assert result.outcome == "failed"
        assert {s for (s,) in conn.execute("SELECT status FROM solutions WHERE job_id = %s",
                                           (world.job_id,)).fetchall()} == {"draft"}
        assert conn.execute("SELECT count(*) FROM build_checks WHERE job_id = %s", (world.job_id,)).fetchone()[0] == 0


def test_g10b_fails_when_the_owner_checks_did_not_run(world, step10) -> None:
    from services.orchestrator.prescribe.solutions_step import SolutionsStep

    result, sid, spec_task = None, None, None
    worker, tester, spec_tasks, block = _to_build_spec(world)
    with connect() as conn:
        sid = _pattern_solution(conn, world.job_id)
        _accept(conn, spec_tasks[0], _build_spec_payload(sid), flags=("owner_checks_not_built",))
        result = SolutionsStep().gate(_ctx_for(conn, world.job_id))
        assert conn.execute("SELECT count(*) FROM build_checks WHERE job_id = %s", (world.job_id,)).fetchone()[0] == 0
    assert result.outcome == "failed"


def test_p10b_8_with_no_matching_pattern_manual_only_and_no_build_check(world, step10) -> None:
    from services.orchestrator.prescribe.solutions_step import SolutionsStep

    step10["findings"] = [SALES]
    task_id, block = _post_design(world.job_id)
    assert [o["pattern_id"] for o in block["problems"][0]["options"]] == ["manual_only"]
    payload = _payload(block)
    _handle(task_id, payload)
    with connect() as conn:
        _accept(conn, task_id, payload)
        ctx = _ctx_for(conn, world.job_id)
        (tester,) = engine._post(conn, ctx.job, ctx.step, SolutionsStep().followups(ctx))
        _accept(conn, tester, TESTER_OK)
        ctx = _ctx_for(conn, world.job_id)
        assert SolutionsStep().followups(ctx) == []                       # no build_spec for manual only
        result = SolutionsStep().gate(ctx)
        assert result.outcome == "passed", result.checks
        assert conn.execute("SELECT count(*) FROM build_checks WHERE job_id = %s", (world.job_id,)).fetchone()[0] == 0
        assert conn.execute("SELECT status, left_out_reason FROM solutions WHERE job_id = %s",
                            (world.job_id,)).fetchone() == ("tested", "manual_only")


def test_a_real_client_waits_while_the_solution_registries_are_a_draft(world, step10, all_draft) -> None:
    from services.orchestrator.prescribe.solutions_step import SolutionsStep

    with connect() as conn:
        conn.execute("UPDATE clients SET is_synthetic = false WHERE id = %s", (world.client_id,))
    with connect() as conn:
        ctx = _ctx_for(conn, world.job_id)
        assert SolutionsStep().make_tasks(ctx) == []
        result = SolutionsStep().gate(ctx)
    assert result.outcome == "blocked" and "draft" in result.note


def test_the_handler_refuses_a_real_client_while_the_registries_are_a_draft(world, step10, all_draft) -> None:
    task_id, block = _post_design(world.job_id)
    with connect() as conn:
        conn.execute("UPDATE clients SET is_synthetic = false WHERE id = %s", (world.client_id,))
    with pytest.raises(TivorError) as err:
        _handle(task_id, _payload(block))
    assert err.value.reason == "REFUSED_PREFLIGHT"


def test_without_the_step10_part_the_step_waits_and_names_it(monkeypatch) -> None:
    from services.orchestrator.prescribe.solutions_step import SolutionsStep

    monkeypatch.setitem(hooks.HOOKS, "step10_findings",
                        ("pg.analysis._not_built_step10", "step10_findings", hooks.HOOKS["step10_findings"][2]))
    monkeypatch.delitem(hooks.OVERRIDES, "step10_findings", raising=False)
    ctx = StepCtx(conn=None, job={"id": "job", "settings": {}}, step={"key": "10b"}, tasks=[], settings={})
    assert SolutionsStep().make_tasks(ctx) == []
    result = SolutionsStep().gate(ctx)
    assert result.outcome == "blocked" and hooks.missing("step10_findings") in result.note


def test_steps_11_and_12_never_wait_for_the_builder() -> None:
    """item 128: 11 runs alongside 10b; 12 waits on 10b's gate (the AI part), never on the build check."""
    assert engine.PREREQS["11"] == ["10"]
    assert "10b" in engine.PREREQS["12"]


# --- 4. the display shape and the builder's yes ------------------------------------------------------------------

def _keys(node, out: set | None = None) -> set:
    out = set() if out is None else out
    if isinstance(node, dict):
        for k, v in node.items():
            out.add(k)
            _keys(v, out)
    elif isinstance(node, list):
        for v in node:
            _keys(v, out)
    return out


def _answer(conn, bc_id: str, user_id: str, answer: str) -> None:
    """What part b's answer flow writes (tool #118 / action buildCheck.answer)."""
    if answer == "yes":
        conn.execute(
            """UPDATE build_checks SET answer = 'yes', status = 'answered', weeks_low = 6, weeks_high = 10,
                      currency = 'USD', cost_low = 24000, cost_high = 36000, running_monthly = 450,
                      team_enc = %s, risks_enc = %s, reuse_enc = %s, answered_by = %s, answered_via = 'web',
                      answered_at = now() WHERE id = %s""",
            (b"One developer", b"Email limits", b"None", user_id, bc_id))
    else:
        conn.execute("""UPDATE build_checks SET answer = 'not_now', status = 'answered', reason_enc = %s,
                        answered_by = %s, answered_via = 'web', answered_at = now() WHERE id = %s""",
                     (b"The team is full this quarter.", user_id, bc_id))


def test_client_views_show_nothing_before_a_builders_yes(world, step10) -> None:
    from pg.prescribe.solutions import get_solution, list_solutions

    result, sid, _ = _through_gate(world)
    with connect() as conn:
        assert list_solutions(conn, world.job_id, viewer_roles=("client",), include_unconfirmed=True) == []
        with pytest.raises(TivorError) as err:
            get_solution(conn, sid, viewer_roles=("client",))
        assert err.value.reason == "NOT_FOUND"
        team = list_solutions(conn, world.job_id, viewer_roles=("analyst",), include_unconfirmed=True)
        assert [s["status"] for s in team] == ["waiting_build_check", "tested"]
        assert list_solutions(conn, world.job_id, viewer_roles=("analyst",), include_unconfirmed=False) == []
        view = get_solution(conn, sid, viewer_roles=("analyst",))
    assert [p["key"] for p in view["story"]] == ["why_it_keeps_happening", "cost_of_waiting", "without_software",
                                                 "how_it_would_work", "projection", "build_confirmed", "fair_note",
                                                 "next_step"]
    assert [p["shown"] for p in view["story"][5:]] == [False, False, False]      # parts 6-8 wait for a yes
    assert view["build_check"]["status"] == "waiting"
    assert "{{" not in json.dumps(view["story"][:4])                              # code filled every figure
    payback = next(o for o in view["projection"]["expected"]["outputs"] if o["id"] == "payback")
    assert payback["state"] == "waits_for_estimate"


def test_p10b_7_a_yes_makes_it_client_visible_with_the_builders_estimate(world, step10) -> None:
    from pg.prescribe.solutions import apply_build_check_answer, get_solution, list_solutions, solution_client_visible

    result, sid, _ = _through_gate(world)
    with connect() as conn:
        bc_id = conn.execute("SELECT id::text FROM build_checks WHERE solution_id = %s", (sid,)).fetchone()[0]
        view_before = get_solution(conn, sid, viewer_roles=("analyst",))
        _answer(conn, bc_id, world.reviewer_id, "yes")
        got = apply_build_check_answer(conn, bc_id)
        assert got["status"] == "confirmed" and got["client_visible"] is True
        assert solution_client_visible(conn, sid) is True
        opp = conn.execute("SELECT stage, build_check_id::text FROM opportunities WHERE solution_id = %s",
                           (sid,)).fetchone()
        assert opp == ("proposed", bc_id)
        assert conn.execute("SELECT build_check_id::text FROM projections WHERE solution_id = %s",
                            (sid,)).fetchone()[0] == bc_id
        client = get_solution(conn, sid, viewer_roles=("client",))
        team = get_solution(conn, sid, viewer_roles=("analyst",))
        listed = list_solutions(conn, world.job_id, viewer_roles=("client",), include_unconfirmed=False)
    assert [s["solution_id"] for s in listed] == [sid]
    assert [p["shown"] for p in client["story"][5:]] == [True, True, True]
    assert client["story"][7]["button"] == "Request a quote" and "info@tivor.us" in client["story"][7]["fallback"]
    assert not FORBIDDEN_CLIENT_KEYS & _keys(client), FORBIDDEN_CLIENT_KEYS & _keys(client)
    assert "payback" not in json.dumps(client) and "24000" not in json.dumps(client)
    assert client["projection"]["note"].startswith("Projection, not a promise.")
    # the team sees the internal outputs, worked out with the builder's estimate (P10b-7)
    spec = team["projection"]["spec"]
    assert spec["build"] == {"cost_low": "24000", "cost_high": "36000", "running_monthly": "450"}
    assert spec["levers"]["months"]["presets"] == {"cautious": "4", "expected": "3", "ambitious": "2"}
    payback = next(o for o in team["projection"]["expected"]["outputs"] if o["id"] == "payback")
    # worked out from the estimate (no longer waiting for it); the made-up sales are too small to pay back, so code
    # says it cannot (copy key payback_none) rather than inventing a month
    assert payback["internal"] is True and payback["state"] in ("ok", "cannot_compute")
    waiting = next(o for o in view_before["projection"]["expected"]["outputs"] if o["id"] == "payback")
    assert waiting["state"] == "waits_for_estimate"


def test_p10b_5_not_now_is_never_shown_to_a_client(world, step10) -> None:
    from pg.prescribe.solutions import apply_build_check_answer, list_solutions, solution_client_visible

    result, sid, _ = _through_gate(world)
    with connect() as conn:
        bc_id = conn.execute("SELECT id::text FROM build_checks WHERE solution_id = %s", (sid,)).fetchone()[0]
        _answer(conn, bc_id, world.reviewer_id, "not_now")
        got = apply_build_check_answer(conn, bc_id)
        assert got["status"] == "not_now" and got["client_visible"] is False
        assert solution_client_visible(conn, sid) is False
        assert list_solutions(conn, world.job_id, viewer_roles=("client",), include_unconfirmed=False) == []
        assert conn.execute("SELECT left_out_reason FROM solutions WHERE id = %s", (sid,)).fetchone()[0] == "not_now"
        assert conn.execute("SELECT count(*) FROM opportunities WHERE solution_id = %s", (sid,)).fetchone()[0] == 0


def test_p10b_5_an_expired_check_is_not_open_and_never_shown(world, step10) -> None:
    from pg.prescribe.solutions import build_checks_open, list_solutions

    result, sid, _ = _through_gate(world)
    with connect() as conn:
        conn.execute("UPDATE build_checks SET status = 'expired' WHERE solution_id = %s", (sid,))
        assert build_checks_open(conn, world.job_id) == []
        assert list_solutions(conn, world.job_id, viewer_roles=("client",), include_unconfirmed=False) == []


def test_open_build_check_is_idempotent(world, step10) -> None:
    from pg.prescribe.solutions import open_build_check

    result, sid, _ = _through_gate(world)
    with connect() as conn:
        first = conn.execute("SELECT id::text FROM build_checks WHERE solution_id = %s", (sid,)).fetchone()[0]
        assert open_build_check(conn, sid) == first


def test_a_builder_only_person_sees_no_solution(world, step10) -> None:
    """10 §6.8: builders see build checks, never solutions."""
    from pg.prescribe.solutions import get_solution, list_solutions

    result, sid, _ = _through_gate(world)
    with connect() as conn:
        for call in (lambda: list_solutions(conn, world.job_id, viewer_roles=("builder",), include_unconfirmed=True),
                     lambda: get_solution(conn, sid, viewer_roles=("builder",))):
            with pytest.raises(TivorError) as err:
                call()
            assert err.value.reason == "REFUSED_ROLE"


# --- coordinator follow-ups (P3-a review) ---------------------------------------------------------------------

def test_a_yes_without_a_stored_projection_is_recorded_not_crashed(world, step10) -> None:
    from pg.prescribe.solutions import apply_build_check_answer, get_solution

    result, sid, _ = _through_gate(world)
    with connect() as conn:
        conn.execute("DELETE FROM projections WHERE solution_id = %s", (sid,))
        bc_id = conn.execute("SELECT id::text FROM build_checks WHERE solution_id = %s", (sid,)).fetchone()[0]
        _answer(conn, bc_id, world.reviewer_id, "yes")
        got = apply_build_check_answer(conn, bc_id)
        assert got["status"] == "confirmed" and got["client_visible"] is True
        projected = json.loads(bytes(conn.execute("SELECT projected_enc FROM opportunities WHERE build_check_id = %s",
                                                  (bc_id,)).fetchone()[0]))
        assert projected["display"] is None and projected["state"] == "not_available"
        assert get_solution(conn, sid, viewer_roles=("analyst",))["projection"] is None


def test_the_build_check_card_is_stored_with_code_rendered_text(world, step10) -> None:
    def spec(sid: str) -> dict:
        p = _build_spec_payload(sid)
        p["problem_summary_tpl"] = "Customers pay late on sales of {{m:revenue_invoiced@FY2023}} a year."
        return p

    result, sid, _ = _through_gate(world, spec_payload=spec)
    assert result.outcome == "passed", result.checks
    with connect() as conn:
        card = json.loads(bytes(conn.execute("SELECT spec_enc FROM build_checks WHERE solution_id = %s",
                                             (sid,)).fetchone()[0]))
    assert card["problem_summary_tpl"].endswith("{{m:revenue_invoiced@FY2023}} a year.")      # raw kept
    assert card["problem_summary"] == "Customers pay late on sales of $1,000 a year."

    def shown(node) -> list[str]:
        if isinstance(node, dict):
            return [s for k, v in node.items() if not k.endswith("_tpl") for s in shown(v)]
        if isinstance(node, list):
            return [s for v in node for s in shown(v)]
        return [node] if isinstance(node, str) else []
    assert not [s for s in shown(card) if "{{" in s]
    assert card["what_it_does"] and card["users"][0]["role"] == "Accounts lead"
    assert card["recommendation"]["reasoning"]


def test_recommendation_views_use_no_banned_word(world, step10) -> None:
    """05 §3.2: the recommendation block a person reads (sources, why, labels) uses plain words only."""
    import re

    from pg.prescribe.radar import BANNED_WORDS
    from pg.prescribe.solutions import get_solution

    result, sid, _ = _through_gate(world)
    with connect() as conn:
        rec = get_solution(conn, sid, viewer_roles=("analyst",))["recommendation"]
    texts = [rec["why"], rec["recommendation"]["title"], *rec["what_would_change_our_mind"].values()]
    texts += [p["source"] for p in rec["proof"]] + [o["label"] for o in rec["options"]]
    found = {w for t in texts for w in BANNED_WORDS
             if re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", (t or "").lower())}
    assert not found, (found, texts)
    assert any("in the locked figures" in p["source"] for p in rec["proof"])
    assert any(p["source"].startswith("solution pattern ") for p in rec["proof"])
