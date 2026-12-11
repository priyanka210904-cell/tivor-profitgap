"""Outputs, explore, dashboard and follow-up tools (03 §8.6 #47, #48, #50-#53; §8.8 #72-#74; §8.1 #97, #98;
§8.9c #106-#110, #121-#123).

Two kinds of test:
- DB-free (run with `--noconftest`): every tool is registered with the pack text; the H tools are panel-only; the
  two new AI schemas; the dashboard checks V-02 ... V-18 and the editor (09 §5.5, §5.9) on made-up data; the
  follow-up due-date maths and plan checks (11 §7.4, 04 §6.7a.5); the next-step ranking (11 §6.3); and the honest
  states (steps 12, 12b, 13 and 15 are not built: a locked gate refuses, a missing output says "not built yet",
  nothing reports passed).
- DB tests (use the `mcp_url` fixture; need the local database, development-and-testing/tests/mcp/conftest.py).

All data is made up (S6).
"""

from __future__ import annotations

import copy
import json
import uuid
from datetime import date, datetime
from types import SimpleNamespace

import pytest

from pg.core.errors import TivorError
from pg.schemas import validate

BATCH = {
    "pg_render_link": "L", "pg_final_check_status": "R", "pg_signoff_send_back_prepare": "P",
    "pg_signoff_send_back": "H", "pg_ship_status": "R", "pg_client_email_link": "L", "pg_learn_status": "R",
    "pg_explore_ledger": "R", "pg_provenance": "R", "pg_recon": "R", "pg_publication_withdraw_prepare": "P",
    "pg_publication_withdraw": "H", "pg_job_cancel_prepare": "P", "pg_job_cancel": "H", "pg_next_steps": "R",
    "pg_modules_list": "R", "pg_dashboard_spec_get": "R", "pg_dashboard_edit_prepare": "P",
    "pg_dashboard_edit": "H", "pg_submit_dashboard_spec": "W", "pg_followups_list": "R",
    "pg_followup_done_prepare": "P", "pg_followup_done": "H", "pg_submit_followup_plan": "W",
}
COMMITS = {"pg_signoff_send_back": "pg_signoff_send_back_prepare",
           "pg_publication_withdraw": "pg_publication_withdraw_prepare", "pg_job_cancel": "pg_job_cancel_prepare",
           "pg_dashboard_edit": "pg_dashboard_edit_prepare", "pg_followup_done": "pg_followup_done_prepare"}


# =============================================================== registration (DB-free) ========================

def _server():
    import services.mcp.tools  # noqa: F401  (registers every tool)
    from services.mcp.server import mcp
    return mcp


def test_every_batch_tool_is_registered_with_the_pack_text() -> None:
    from services.mcp.pack import PACK

    mcp = _server()
    for name, cls in BATCH.items():
        tool = mcp._tool_manager.get_tool(name)
        assert tool is not None, f"{name} is not registered"
        entry = PACK.tools[name]
        assert entry["class"] == cls, name
        assert tool.description == entry["description"], f"{name}: description is not the pack text"


def test_commit_tools_are_panel_only_and_paired_with_their_prepare() -> None:
    from services.mcp import intents
    from services.mcp.pack import PACK

    _server()
    for commit, prepare in COMMITS.items():
        assert PACK.tools[commit]["_meta"]["ui"]["visibility"] == ["app"], commit
        assert intents.BY_COMMIT[commit].prepare_tool == prepare
        assert intents.ACTIONS[prepare].commit_tool == commit


def test_no_forbidden_tool_is_added() -> None:
    import re

    bad = re.compile(r"approve|send_email|fetch_url|delete|deploy")
    assert not [n for n in BATCH if bad.search(n)]


def test_submit_tools_advertise_their_contract() -> None:
    from pg.schemas import bundled

    mcp = _server()
    for name, schema in (("pg_submit_dashboard_spec", "ai/dashboard_spec.v1"),
                         ("pg_submit_dashboard_spec", "ai/dashboard_spec.v2"),
                         ("pg_submit_followup_plan", "ai/followup_plan.v1")):
        props = mcp._tool_manager.get_tool(name).parameters["properties"]
        assert {"task_id", "session_id"} <= set(props)
        assert set(bundled(schema)["properties"]) <= set(props), name


# =============================================================== the AI schemas (DB-free) =======================

SPEC = {
    "industry_pack_id": "generic",
    "kpis": [{"metric_ref": f"{m}@FY2025"} for m in ("revenue_invoiced", "margin_after_interest_pct",
                                                      "gross_margin_pct", "cash_buffer_days")],
    "branch_chips": [
        {"node_id": "b1", "label_tpl": "Costs rose faster than prices", "status": "proved", "finding_ids": ["F-1"],
         "missing_tpl": None},
        {"node_id": "b2", "label_tpl": "Customers paid later", "status": "cant_tell", "finding_ids": [],
         "missing_tpl": "customer ageing list"}],
    "modules": [
        {"module_id": "base.margin_ladder", "role": "hero", "node_id": "b1",
         "metric_refs": ["revenue_invoiced@FY2025"], "title_tpl": "From sales to profit",
         "subtitle_tpl": "Sales, then each kind of cost, down to profit",
         "finding_tpl": "Profit was {{m:pl_after_interest@FY2025}}.", "finding_ids": ["F-1"], "tag": "DERIVED",
         "proof": [{"kind": "metric", "ref": "revenue_invoiced@FY2025"}]},
        {"module_id": "base.monthly_revenue_spend", "role": "evidence", "node_id": "b1a",
         "metric_refs": ["revenue_invoiced@FY2025"], "title_tpl": "Sales and spending by month",
         "subtitle_tpl": "Sales billed and money spent, each month",
         "finding_tpl": "Spending rose in most months.", "finding_ids": ["F-1"], "tag": "VERIFIED",
         "proof": [{"kind": "metric", "ref": "revenue_invoiced@FY2025"}]}],
    "branch_gaps": [{"node_id": "b2", "reason": "not_measurable", "missing_tpl": "customer ageing list"}],
    "solution_order": [],
    "basis": "Hero is the margin ladder because b1 carries the finding.",
    "model_self_report": "test", "canaries_seen": [],
}


def test_dashboard_spec_schema_accepts_the_contract_and_refuses_numbers_and_extras() -> None:
    assert validate("ai/dashboard_spec.v1", SPEC) == []
    bad = copy.deepcopy(SPEC)
    bad["modules"][0]["metric_refs"] = [3]
    assert validate("ai/dashboard_spec.v1", bad)
    bad = copy.deepcopy(SPEC)
    bad["extra"] = "x"
    assert validate("ai/dashboard_spec.v1", bad)
    bad = copy.deepcopy(SPEC)
    bad["kpis"] = bad["kpis"][:3]
    assert validate("ai/dashboard_spec.v1", bad)


PLAN = {
    "followups": [
        {"followup_key": f"checkin_{d}", "kind": "checkin", "rule_id": f"fu_checkin_{d}", "source_ref": "job",
         "title_tpl": "Check in with the client", "what_to_check_tpl": "Ask which actions have started.",
         "metric_refs": ["revenue_invoiced@FY2025"], "data_needed_tpl": None,
         "next_step_tpl": "Call the client and note the answers.", "owner_role": "owner"} for d in (30, 60, 90)],
    "skipped": [], "basis": "Cadence check-ins only.", "model_self_report": "test", "canaries_seen": [],
}


def test_followup_plan_schema_has_no_date_field() -> None:
    from pg.schemas import bundled

    assert validate("ai/followup_plan.v1", PLAN) == []
    item = bundled("ai/followup_plan.v1")["properties"]["followups"]["items"]["properties"]
    assert not [k for k in item if "date" in k or k == "due_on"]
    bad = copy.deepcopy(PLAN)
    bad["followups"][0]["due_on"] = "2026-12-01"
    assert validate("ai/followup_plan.v1", bad)


# =============================================================== dashboard checks (DB-free) =====================

def _ctx(**over):
    from pg.prescribe import dashboard_spec as DS
    from pg.prescribe.radar import BANNED_WORDS

    reg = DS.Registry.load()
    pack, _w, _s = DS.load_pack("generic")
    metrics = [{"id": m, "period": "FY2025", "value": "100.00", "status": "verified", "tag": "V"}
               for m in ("revenue_invoiced", "contribution", "contribution_pct", "operating_margin",
                         "margin_before_interest_pct", "pl_after_interest", "margin_after_interest_pct", "units_sold",
                         "operating_spend", "gross_margin_pct", "cash_buffer_days")]
    metrics.append({"id": "opening_cash", "period": "FY2025", "value": None, "status": "not_measurable", "tag": None})
    figs = DS.Figures.from_doc({"periods": ["FY2025"], "metrics": metrics,
                                "tables": {"margin_ladder": {}, "month_wise": {}}}, 1)
    served = DS.allowed_modules(reg, pack, figs)
    allowed = {r["module_id"]: r for r in served["modules"] if r["offered"]}
    # the made-up job's two sections must be offered for the checks below to mean anything
    allowed.setdefault("base.monthly_revenue_spend", {
        "module_id": "base.monthly_revenue_spend", "type": "bars", "title_default": "Sales and spending by month",
        "description": "Sales billed and money spent, each month.", "metrics": [
            {"metric_id": "revenue_invoiced", "status": "proved"}], "offered": True})
    ctx = DS.Context(pack_id="generic", pack=pack, reg=reg, figs=figs, allowed=allowed,
                     max_modules=served["max_modules"], max_tables=served["max_tables"], top_nodes=["b1", "b2"],
                     node_top={"root": "root", "b1": "b1", "b1a": "b1", "b2": "b2"}, root_id="root",
                     finding_ids={"F-1"}, solution_ids=set(), banned=BANNED_WORDS,
                     confirm_proof=lambda items: [None if figs.ref_status(i["ref"]) == "proved" else "no"
                                                  for i in items])
    for k, v in over.items():
        setattr(ctx, k, v)
    return ctx


def _fails(spec, ctx, **kw) -> set[str]:
    from pg.prescribe import dashboard_spec as DS
    return {c["check_id"] for c in DS.validate(spec, ctx, **kw) if not c["pass"]}


def test_a_good_spec_passes_every_check() -> None:
    assert _fails(SPEC, _ctx()) == set()


def test_an_unregistered_module_or_unproved_figure_is_refused() -> None:      # P12b-1
    spec = copy.deepcopy(SPEC)
    spec["modules"][1]["module_id"] = "lib.made_up_chart"
    assert "V-06" in _fails(spec, _ctx())
    spec = copy.deepcopy(SPEC)
    spec["modules"][1]["metric_refs"] = ["opening_cash@FY2025"]
    assert "V-09" in _fails(spec, _ctx())


def test_hero_first_and_tree_order() -> None:                                 # P12b-2
    spec = copy.deepcopy(SPEC)
    spec["modules"].reverse()
    assert "V-07" in _fails(spec, _ctx())
    spec = copy.deepcopy(SPEC)
    spec["modules"].append(dict(copy.deepcopy(spec["modules"][1]), node_id="b2", module_id="base.margin_ladder",
                                role="evidence"))
    spec["modules"].append(dict(copy.deepcopy(spec["modules"][1]), node_id="b1"))
    spec["branch_gaps"] = []
    assert "V-08" in _fails(spec, _ctx())


def test_a_branch_with_neither_a_section_nor_a_gap_fails() -> None:          # P12b-3
    spec = copy.deepcopy(SPEC)
    spec["branch_gaps"] = []
    assert "V-12" in _fails(spec, _ctx())


def test_missing_issue_tree_never_passes() -> None:
    ctx = _ctx(top_nodes=None, node_top=None, finding_ids=None)
    assert {"V-04", "V-08", "V-12", "V-17"} <= _fails(SPEC, ctx)


def test_titles_words_numbers_and_selling() -> None:
    spec = copy.deepcopy(SPEC)
    spec["modules"][1]["title_tpl"] = "Top 5 customers"
    assert "V-11" in _fails(spec, _ctx())
    spec = copy.deepcopy(SPEC)
    spec["modules"][1]["title_tpl"] = "The radar view"
    assert "V-11" in _fails(spec, _ctx())
    spec = copy.deepcopy(SPEC)
    spec["modules"][1]["finding_tpl"] = "Spending rose by 12 percent."
    assert "V-14" in _fails(spec, _ctx())
    spec = copy.deepcopy(SPEC)
    spec["modules"][1]["subtitle_tpl"] = "Software would fix this"
    assert "V-16" in _fails(spec, _ctx())


def test_proof_and_solution_order() -> None:
    spec = copy.deepcopy(SPEC)
    spec["modules"][0]["proof"] = [{"kind": "metric", "ref": "opening_cash@FY2025"}]
    assert "V-15" in _fails(spec, _ctx())
    spec = copy.deepcopy(SPEC)
    spec["solution_order"] = ["sol-unknown"]
    assert "V-18" in _fails(spec, _ctx())


def test_editor_add_remove_retitle_pin_and_refusals() -> None:               # P12b-4, 09 §5.9
    from pg.prescribe import dashboard_spec as DS

    ctx = _ctx()
    row = {"module_id": "base.expense_categories", "title_default": "Where the money went",
           "description": "Spending by kind.", "metrics": [{"metric_id": "operating_spend", "status": "proved"}]}
    ctx.allowed["base.expense_categories"] = row
    new, done = DS.apply_edits(SPEC, [{"op": "add", "module_id": "base.expense_categories", "position": 1}], ctx)
    assert len(new["modules"]) == 3 and done[0]["op"] == "add" and done[0]["position"] == 2
    assert new["modules"][0]["module_id"] == "base.margin_ladder"                # the hero stays first
    added = new["modules"][2]
    assert added["metric_refs"] == ["operating_spend@FY2025"] and added["finding_ids"] == []
    assert added["proof"] == [{"kind": "metric", "ref": "operating_spend@FY2025"}]
    ctx.allowed["base.expense_categories"] = dict(row, metrics=[{"metric_id": "opening_cash",
                                                                 "status": "not_measurable"}])
    with pytest.raises(TivorError) as e:                                        # never estimated from other figures
        DS.apply_edits(SPEC, [{"op": "add", "module_id": "base.expense_categories", "position": 1}], ctx)
    assert e.value.reason == "INPUTS_NOT_READY"
    with pytest.raises(TivorError, match="not allowed"):
        DS.apply_edits(SPEC, [{"op": "add", "module_id": "lib.made_up", "position": 1}], ctx)
    with pytest.raises(TivorError, match="only section"):
        DS.apply_edits(dict(SPEC, modules=SPEC["modules"] + [dict(SPEC["modules"][1], module_id="x", node_id="b2")]),
                       [{"op": "remove", "module_id": "x"}], ctx)
    with pytest.raises(TivorError, match="main picture"):
        DS.apply_edits(SPEC, [{"op": "remove", "module_id": "base.margin_ladder"}], ctx)
    with pytest.raises(TivorError, match="digit"):
        DS.apply_edits(SPEC, [{"op": "retitle", "module_id": "base.monthly_revenue_spend", "title": "Top 5 months"}],
                       ctx)
    new, _ = DS.apply_edits(SPEC, [{"op": "retitle", "module_id": "base.monthly_revenue_spend",
                                    "title": "Money in and out by month"}], ctx)
    assert new["modules"][1]["title_tpl"] == "Money in and out by month" and SPEC["modules"][1]["title_tpl"] != \
        "Money in and out by month"                                             # the original is never changed
    assert DS.passed(DS.validate(new, ctx, edit=True))
    new, _ = DS.apply_edits(SPEC, [{"op": "pin_hero", "module_id": "base.monthly_revenue_spend"}], ctx)
    assert new["modules"][0]["role"] == "hero" and new["modules"][1]["role"] == "evidence"
    with pytest.raises(TivorError):
        DS.apply_edits(SPEC, [{"op": "explode", "module_id": "base.margin_ladder"}], ctx)


def test_a_second_table_is_refused_on_edit() -> None:                         # P12b-4
    from pg.prescribe import dashboard_spec as DS

    ctx = _ctx()
    reg_tables = [mid for mid, m in ctx.reg.modules.items() if m.get("type") == "table"][:2]
    if len(reg_tables) < 2:
        pytest.skip("the catalogue has fewer than two table sections")
    spec = copy.deepcopy(SPEC)
    for mid in reg_tables:
        ctx.allowed[mid] = {"module_id": mid}
        spec["modules"].append(dict(copy.deepcopy(SPEC["modules"][1]), module_id=mid))
    assert "V-10" in _fails(spec, ctx, edit=True)


def test_catalogue_falls_back_to_the_draft_seed_and_says_so() -> None:
    from pg.prescribe import dashboard_spec as DS

    reg = DS.Registry.load()
    assert reg.where in ("registry", "draft seed") and reg.status in ("draft", "approved")
    assert "generic" in DS.pack_ids() and DS.pack_for("no_such_group") == "generic"


# =============================================================== follow-ups (DB-free) ===========================

def _rules():
    from pg.prescribe import followups as F
    return F.rule_index(F.rules()[0])


def test_due_dates_are_computed_by_code() -> None:
    from pg.prescribe import followups as F

    r = _rules()
    d = date(2026, 3, 10)
    assert F.due_on(r["fu_checkin_30"], delivered_on=d) == date(2026, 4, 9)
    assert F.due_on(r["fu_action_due"], delivered_on=d, anchor=date(2026, 3, 31)) == date(2026, 4, 1)
    assert F.due_on(r["fu_action_due"], delivered_on=d, anchor=date(2026, 3, 1)) == date(2026, 3, 17)
    assert F.due_on(r["fu_radar_recheck"], delivered_on=d) == date(2026, 4, 9)        # severity unknown: soonest
    assert F.due_on(r["fu_radar_recheck"], delivered_on=d, severity="low") == date(2026, 6, 8)
    # quarter after a period ending 31 Mar 2026 (April fiscal start) ends 30 Jun; + 45 days; not before delivery + 60
    assert F.due_on(r["fu_recheck_data"], delivered_on=d, fy_start_month=4,
                    last_period_end=date(2026, 3, 31)) == date(2026, 8, 14)
    assert F.due_on(r["fu_forecast_near"], delivered_on=d) is None                    # inputs not served yet
    assert F.period_end_after(date(2026, 3, 10), "next_month_end", 1) == date(2026, 3, 31)
    assert F.period_end_after(date(2026, 3, 31), "next_month_end", 1) == date(2026, 4, 30)
    assert F.period_end_after(date(2026, 3, 10), "next_quarter_end", 4) == date(2026, 3, 31)
    assert F.period_end_after(date(2026, 3, 10), "next_year_end", 1) == date(2026, 12, 31)
    assert F.period_end_after(date(2026, 3, 10), "set_at_review", 1) is None


def _check(payload, **kw):
    from pg.prescribe import dashboard_spec as DS
    from pg.prescribe import followups as F
    from pg.prescribe.radar import BANNED_WORDS

    figs = DS.Figures.from_doc({"periods": ["FY2025"], "metrics": [
        {"id": "revenue_invoiced", "period": "FY2025", "value": "1.00", "status": "verified", "tag": "V"}]}, 1)
    args = dict(rules_by_id=_rules(), cadence=(30, 60, 90), actions={}, radar_ids=set(), forecast_refs=set(),
                figs=figs, banned=BANNED_WORDS) | kw
    return F.check_plan(payload, **args)


def test_followup_plan_checks() -> None:
    assert _check(PLAN) == []
    short = dict(PLAN, followups=PLAN["followups"][:2])
    assert any("fu_checkin_90" in p for p in _check(short))
    assert any("A1" in p for p in _check(PLAN, actions={"A1": "next_month_end"}))
    covered = dict(PLAN, skipped=[{"source_ref": "action:A1", "reason": "no_date", "note_tpl": "No date was set."}])
    assert _check(covered, actions={"A1": "next_month_end"}) == []
    bad = copy.deepcopy(PLAN)
    bad["followups"].append(dict(bad["followups"][0], followup_key="fc", kind="forecast_near",
                                 rule_id="fu_forecast_near", source_ref="forecast:fc_cash_runway"))
    assert any("not served" in p for p in _check(bad))
    bad = copy.deepcopy(PLAN)
    bad["followups"][0]["owner_role"] = "admin"
    assert _check(bad)
    bad = copy.deepcopy(PLAN)
    bad["followups"][0]["metric_refs"] = ["made_up@FY2025"]
    assert _check(bad)
    bad = copy.deepcopy(PLAN)
    bad["followups"][0]["title_tpl"] = "Sell them our software"
    assert _check(bad)


# =============================================================== next steps (DB-free) ===========================

def test_next_step_ranking_is_deterministic_with_plain_reasons() -> None:
    from pg.prescribe import next_steps as N

    w = N.ranking()
    today = date(2026, 10, 30)
    assert N.score("answer_questions", None, today, False, w) == (50, "holding_up_job")
    assert N.score("action_due", date(2026, 10, 1), today, False, w) == (50, "overdue")
    assert N.score("checkin", today, today, False, w) == (30, "due_today")
    assert N.score("review_signoff", None, today, True, w) == (55, "someone_waiting")
    assert N.score("checkin", date(2026, 12, 1), today, False, w)[1] == "waiting_on_you"


# =============================================================== honest states (DB-free, fake rows) ============

class _Rows:
    def __init__(self, one=None, many=None):
        self._one, self._many = one, many or []

    def fetchone(self):
        return self._one

    def fetchall(self):
        return self._many


class FakeConn:
    """Answers the few reads these functions make; `steps` maps a step key to its status."""

    def __init__(self, steps=None, fact_store=None):
        self.steps, self.fact_store = steps or {}, fact_store

    def execute(self, sql, params=()):
        if "FROM job_steps" in sql and "step_no = %s" in sql:
            key = f"{params[1]}{params[2] or ''}"
            st = self.steps.get(key)
            return _Rows(None if st is None else ("s-" + key, st, 1, None))
        if "FROM fact_store_versions" in sql:
            return _Rows(self.fact_store)
        if "FROM renders" in sql or "FROM gate_results" in sql or "FROM submissions" in sql:
            return _Rows(None)
        return _Rows(None, [])


JOB = {"id": "00000000-0000-4000-8000-00000000f001", "client_id": "c", "code": "T-1", "owner_id": "u-owner",
       "reviewer_id": "u-rev", "status": "in_review", "delivered_at": None, "current_efm_id": None}


def test_render_link_refuses_before_writing_and_final_checks() -> None:
    from pg.outputs import delivery as D

    with pytest.raises(TivorError) as e:
        D.render_link(FakeConn({"12": "locked"}), JOB, "dashboard")
    assert e.value.reason == "REFUSED_STAGE_LOCKED"
    with pytest.raises(TivorError) as e:
        D.render_link(FakeConn({"12": "passed", "13": "ready"}), JOB, "playbook_pdf")
    assert e.value.reason == "REFUSED_STAGE_LOCKED"
    with pytest.raises(TivorError) as e:                       # gates passed but nothing rendered: not built
        D.render_link(FakeConn({"12": "passed", "13": "passed"}), JOB, "playbook_pdf")
    assert e.value.reason == "INPUTS_NOT_READY"


def test_final_checks_never_report_passed_without_a_gate_row() -> None:
    from pg.outputs import delivery as D

    with pytest.raises(TivorError) as e:
        D.final_checks(FakeConn({"13": "locked"}), JOB)
    assert e.value.reason == "REFUSED_STAGE_LOCKED"
    out = D.final_checks(FakeConn({"13": "working"}), JOB)
    assert out["passed"] is False and "No final checks have run yet" in out["note"] and out["code_checks"] == []


def test_final_checks_read_step_13s_rows_and_never_count_a_not_run_as_passed() -> None:
    """Step 13 writes `pass` and, for a check that could not run, `pass: null, not_run: true` (no `status`); dev's rows
    carry `status`. Both are read the same way (Stage 5 gap; owner, 2026-11-25)."""
    from pg.outputs import delivery as D

    checks = [{"check_id": "O1", "pass": True, "note": "ok"},
              {"check_id": "final_visual_test (PDF pages)", "pass": None, "not_run": True, "note": "NOT RUN: no pages"},
              {"check_id": "O5", "pass": None, "note": "NOT RUN: no browser"},
              {"check_id": "O3.dashboard", "pass": None, "status": "not_run", "note": "not run: no dashboard"},
              {"check_id": "visual:F-1", "pass": None, "status": "for_reviewer", "note": "small"}]

    class Conn(FakeConn):
        def execute(self, sql, params=()):
            if "FROM gate_results" in sql:
                return _Rows(("1", True, checks, datetime(2026, 11, 25)))
            return super().execute(sql, params)

    out = D.final_checks(Conn({"13": "passed"}), JOB)
    assert [c["state"] for c in out["code_checks"]] == ["passed", "not_run", "not_run", "not_run", "for_reviewer"]
    assert [c["passed"] for c in out["code_checks"]] == [True, False, False, False, False]
    assert out["not_run"] == ["final_visual_test (PDF pages)", "O5", "O3.dashboard"]
    assert out["shown_to_reviewer"] == ["visual:F-1"] and "3 could not run here" in out["note"]


def test_ship_learn_and_email_wait_for_sign_off() -> None:
    from pg.outputs import delivery as D

    for fn in (D.ship_status, D.learn_status):
        with pytest.raises(TivorError) as e:
            fn(FakeConn(), JOB)
        assert e.value.reason == "REFUSED_STAGE_LOCKED"
    with pytest.raises(TivorError) as e:
        D.email_link(FakeConn(), JOB, "someone-else")
    assert e.value.reason == "REFUSED_ROLE"
    delivered = dict(JOB, status="delivered")
    out = D.ship_status(FakeConn(), delivered)
    assert out["publications"] == [] and out["email_draft"] == "not made yet" and "Nothing has been published yet" in out["note"]
    with pytest.raises(TivorError) as e:
        D.email_link(FakeConn(), delivered, "u-owner")
    assert e.value.reason == "INPUTS_NOT_READY"


def test_explore_waits_for_the_lock_and_unbuilt_comparisons_say_so() -> None:
    from pg.outputs import explore as E

    with pytest.raises(TivorError) as e:
        E.ledger(FakeConn({"6": "ready"}), JOB, None, 1)
    assert e.value.reason == "REFUSED_STAGE_LOCKED"
    locked = FakeConn({"6": "passed"}, fact_store=("fs", "c", 1, b"\x00", 0, b"", "p", True))
    for name in ("sales_vs_gst", "sales_vs_sales_tax", "payroll"):
        out = E.recon(locked, JOB, name)
        assert out["built"] is False and "not built" in out["note"] and not out["matched"]
    with pytest.raises(TivorError):
        E.recon(locked, JOB, "made_up")
    with pytest.raises(TivorError):
        E.provenance(locked, JOB, "revenue@FY2025", "rec-1")                 # one at a time


def test_job_actions_refuse_wrong_people_and_states() -> None:
    from pg.outputs import actions as A

    analyst = SimpleNamespace(user_id="u-x", roles=("analyst",))

    def load(conn, job_id, lock=False):
        return dict(JOB)
    import pg.outputs.jobs as J
    real, J.load_job = J.load_job, load
    try:
        with pytest.raises(TivorError) as e:
            A.cancel_check(FakeConn(), analyst, {"job_id": JOB["id"], "reason": "x"})
        assert e.value.reason == "REFUSED_ROLE"
        admin = SimpleNamespace(user_id="u-a", roles=("admin",))
        with pytest.raises(TivorError) as e:
            A.cancel_check(FakeConn(), admin, {"job_id": JOB["id"], "reason": " "})
        assert e.value.reason == "SCHEMA"
        assert "Cancel job T-1" in A.cancel_check(FakeConn(), admin, {"job_id": JOB["id"], "reason": "dup"})["summary"]
        with pytest.raises(TivorError) as e:
            A.withdraw_check(FakeConn(), analyst, {"job_id": JOB["id"], "reason": "x"})
        assert e.value.reason == "REFUSED_ROLE"
        reviewer = SimpleNamespace(user_id="u-rev", roles=("reviewer",))
        with pytest.raises(TivorError) as e:
            A.send_back_check(FakeConn(), reviewer, {"job_id": JOB["id"], "back_to_step": 7, "reason": "x"},
                              eligible=lambda c, u, j: None)
        assert e.value.reason == "SCHEMA"
        ok = A.send_back_check(FakeConn(), reviewer, {"job_id": JOB["id"], "back_to_step": "12", "reason": "fix"},
                               eligible=lambda c, u, j: None)
        assert ok["back_to_step"] == 12
    finally:
        J.load_job = real


# =============================================================== DB tests (local database) =====================

ADMIN, ANALYST, REVIEWER, BUILDER = ("admin@tivor.local", "analyst@tivor.local", "reviewer@tivor.local",
                                     "builder@tivor.local")


def _call(url, email, name, args=None, elicit=None):
    from services.mcp.dev_tokens import mint_dev_token
    from tests.conftest import session_call

    return session_call(url, lambda s: s.call_tool(name, args or {}), mint_dev_token(email, "claude-code-dev"),
                        elicitation_callback=elicit)


def _reason(result):
    return json.loads(result.content[0].text)["error"]["reason"] if result.is_error else None


def _accept():
    import mcp.types as types

    async def answer(context, params):
        return types.ElicitResult(action="accept", content={"confirm": True})
    return answer


@pytest.fixture()
def review_job():
    from pg.db.connect import connect
    from services.api import mock

    with connect() as conn:
        job = str(conn.execute(
            """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status,
                                 settings_snapshot) VALUES (%s, %s, %s, %s, 'synthetic', 'claude', 'in_review', '{}')
               RETURNING id""", (mock.CLIENT_ID, f"O-{uuid.uuid4().hex[:8]}", mock.ANALYST_ID,
                                 mock.REVIEWER_ID)).fetchone()[0])
    yield job
    with connect() as conn:
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE id = %s AND status <> 'cancelled'", (job,))


def test_every_commit_tool_refuses_the_model(mcp_url: str) -> None:
    for name in COMMITS:
        assert _reason(_call(mcp_url, ADMIN, name, {"intent_id": str(uuid.uuid4())})) == "NONCE_MISSING", name


def test_locked_steps_refuse_in_chat(mcp_url: str, review_job: str) -> None:
    for name, args in (("pg_render_link", {"kind": "dashboard"}), ("pg_final_check_status", {}),
                       ("pg_modules_list", {}), ("pg_dashboard_spec_get", {}), ("pg_explore_ledger", {}),
                       ("pg_ship_status", {}), ("pg_learn_status", {})):
        assert _reason(_call(mcp_url, ANALYST, name, {"job_id": review_job, **args})) == "REFUSED_STAGE_LOCKED", name


def test_owner_cannot_send_back_own_job(mcp_url: str, review_job: str) -> None:
    out = _call(mcp_url, ANALYST, "pg_signoff_send_back_prepare",
                {"job_id": review_job, "back_to_step": 12, "reason": "Please fix the wording."})
    assert _reason(out) in ("REFUSED_MAKER_CHECKER", "REFUSED_ROLE")


def test_admin_cancels_a_job_only_after_the_person_confirms(mcp_url: str, review_job: str) -> None:
    from pg.db.connect import connect

    assert _reason(_call(mcp_url, ANALYST, "pg_job_cancel_prepare", {"job_id": review_job, "reason": "dup"})) \
        == "REFUSED_ROLE"
    out = _call(mcp_url, ADMIN, "pg_job_cancel_prepare", {"job_id": review_job, "reason": "A duplicate job."},
                elicit=_accept())
    assert not out.is_error and out.structured_content["status"] == "confirmed"
    with connect() as conn:
        assert conn.execute("SELECT status::text FROM jobs WHERE id = %s", (review_job,)).fetchone()[0] == "cancelled"
    again = _call(mcp_url, ADMIN, "pg_job_cancel_prepare", {"job_id": review_job, "reason": "again"})
    assert _reason(again) == "REFUSED_STAGE_LOCKED"


def test_next_steps_and_followups_answer_honestly(mcp_url: str) -> None:
    out = _call(mcp_url, ANALYST, "pg_next_steps", {})
    assert not out.is_error
    body = out.structured_content
    assert "items" in body and "not_built_yet" in body and isinstance(body["page"], str)
    fus = _call(mcp_url, ANALYST, "pg_followups_list", {"filter": "mine"}).structured_content
    assert isinstance(fus["followups"], list)
    assert _reason(_call(mcp_url, ANALYST, "pg_followups_list", {"filter": "job"})) == "SCHEMA"


def test_builder_sees_next_steps_but_not_member_tools(mcp_url: str) -> None:
    from services.mcp.dev_tokens import mint_dev_token
    from tests.conftest import session_call

    names = {t.name for t in session_call(mcp_url, lambda s: s.list_tools(),
                                          mint_dev_token(BUILDER, "claude-code-dev")).tools}
    assert "pg_next_steps" in names and not names & {"pg_render_link", "pg_explore_ledger", "pg_modules_list"}
