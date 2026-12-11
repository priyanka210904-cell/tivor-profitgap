"""Step 12b, the code half: dashspec.build and the code self-test (04 step 12b, §19.2b, §19.4; 09 §3.7, §5.6).
DB-free, made-up data only (CLAUDE.md S6). The layout checks V-02 ... V-18 themselves are covered in
tests/mcp/test_output_tools.py (P12b-1 to P12b-3 at the check level); here: the frame, figures made by code,
P12b-5 (two questions, two evidence areas, one frame), the self-test rules and the honest "not run" record.
"""

from __future__ import annotations

import copy

from pg.prescribe import dashboard_spec as DS
from pg.prescribe import dashspec
from tests.mcp.test_output_tools import SPEC, _ctx


def _inputs(**over) -> dashspec.BuildInputs:
    base = dict(job_ref="J-2026-0001", efm_sha256="ab" * 32, registry_sha="abc1234", currency="USD",
                question="Why is profit thin?", client_name="Sample Company (synthetic)",
                panel={"filled": "## Bottom line\n\nCosts rose faster than prices.", "quiet_link": None},
                handoff={"block1_actions": [], "block1_quiet_link": "How to make these fixes stick ↓",
                         "block6_radar": {"include": False, "reason": "no_items", "items": []},
                         "block7_solutions": {"none_line": "The plan above works on its own."},
                         "block5b": {"include": False}, "data_notes": []},
                visible_solutions=[], tree_labels={"b1": "Costs", "b2": "Customers"}, radar_cap=3)
    base.update(over)
    return dashspec.BuildInputs(**base)


def _built(spec=SPEC, ctx=None, **over):
    ctx = ctx or _ctx()
    return dashspec.build(spec, ctx, _inputs(**over), version=1), ctx


def _failed(built, ctx) -> set[str]:
    return {r["rule_id"] for r in dashspec.self_test(built, ctx)["ran"] if not r["pass"]}


def test_the_built_page_has_the_fixed_frame_and_figures_made_by_code() -> None:
    built, ctx = _built()
    assert built["frame"] == list(dashspec.FRAME) and built["frame"][1] == "solutions_panel"
    assert built["schema"] == "dashboard.spec.v1" and built["footer"]["fingerprint"] == built["efm_sha256"]
    hero = built["evidence"]["modules"][0]
    assert hero["role"] == "hero" and hero["type"] == "ladder" and hero["position"] == 0
    fig = [r for r in hero["finding"] if "figure" in r][0]["figure"]
    assert fig["id"] == "pl_after_interest" and fig["amount"] == "100.00" and fig["tag"] == "V"
    assert fig["display"] and "{{" not in dashspec.plain(hero["finding"])           # the AI typed no number
    assert hero["data"]["state"] == "not_built"                                      # honest: no chart data yet
    assert built["evidence"]["gaps"][0]["line"] == "Not measurable from these files: customer ageing list"
    assert [t["metric_id"] for t in built["key_numbers"]["tiles"]] == [k["metric_ref"].split("@")[0]
                                                                       for k in SPEC["kpis"]]
    assert built["money_basics"]["state"] == "not_measurable"                        # opening_cash not measurable
    assert built["fixes"] == {"state": "none", "tabs": [], "none_line": "The plan above works on its own."}
    assert built["solutions_panel"]["fixes_link"] is None                            # no tab: no quiet link
    assert dashspec.dumps(built) == dashspec.dumps(_built()[0])                      # same inputs, same bytes


def test_the_code_self_test_passes_and_lists_what_did_not_run() -> None:
    built, ctx = _built()
    result = dashspec.self_test(built, ctx)
    assert result["passed"], [r for r in result["ran"] if not r["pass"]]
    ran = {r["rule_id"] for r in result["ran"]}
    assert {"SELF-01", "SELF-02", "SELF-04", "SELF-05", "SELF-07", "SELF-09", "SELF-10", "SELF-40", "SELF-42",
            "SELF-43"} <= ran
    not_run = {r["rule_id"] for r in result["not_run"]}
    assert {"PAGE", "SELF-20..SELF-37"} <= not_run and not (ran & not_run)
    checks = dashspec.as_checks(result)
    skipped = [c for c in checks if c.get("not_run")]
    assert skipped and all(c["pass"] is None and c["note"].startswith("NOT RUN") for c in skipped)
    assert DS.passed(checks) and not DS.failures(checks)                            # never counted as passed
    assert not DS.passed(checks + [{"check_id": "V-06", "pass": False, "note": ""}])


def test_two_questions_give_two_evidence_areas_inside_the_same_frame() -> None:      # P12b-5
    first, ctx1 = _built()
    ctx2 = _ctx(top_nodes=["c1", "c2"], node_top={"root": "root", "c1": "c1", "c2": "c2"})
    other = copy.deepcopy(SPEC)
    other["branch_chips"] = [
        {"node_id": "c1", "label_tpl": "Sales fell in the slow months", "status": "proved", "finding_ids": ["F-1"],
         "missing_tpl": None},
        {"node_id": "c2", "label_tpl": "Stock sat too long", "status": "cant_tell", "finding_ids": [],
         "missing_tpl": "stock counts"}]
    other["modules"] = [dict(copy.deepcopy(SPEC["modules"][1]), role="hero", node_id="c1")]
    other["branch_gaps"] = [{"node_id": "c2", "reason": "not_measurable", "missing_tpl": "stock counts"}]
    assert DS.passed(DS.validate(other, ctx2))
    second = dashspec.build(other, ctx2, _inputs(question="Why did sales fall?"), version=1)
    assert second["frame"] == first["frame"] == list(dashspec.FRAME)
    assert [m["module_id"] for m in first["evidence"]["modules"]] != [m["module_id"] for m in
                                                                      second["evidence"]["modules"]]
    assert [c["node_id"] for c in first["question"]["chips"]] != [c["node_id"] for c in second["question"]["chips"]]
    assert first["key_numbers"] == second["key_numbers"] and first["pack"] == second["pack"]
    assert dashspec.self_test(second, ctx2)["passed"]


def test_the_self_test_catches_a_broken_page() -> None:
    built, ctx = _built()
    b = copy.deepcopy(built)
    b["evidence"]["modules"].reverse()
    for i, m in enumerate(b["evidence"]["modules"]):
        m["position"] = i
    assert "SELF-40" in _failed(b, ctx)
    b = copy.deepcopy(built)
    b["frame"] = ["header", "question"] + [x for x in dashspec.FRAME if x not in ("header", "question")]
    assert {"SELF-01", "SELF-02"} <= _failed(b, ctx)
    b = copy.deepcopy(built)
    b["evidence"]["modules"][1]["finding"].append({"text": "{{pj:sol1.cost_of_waiting}}"})
    assert "SELF-05" in _failed(b, ctx)
    b = copy.deepcopy(built)
    b["fixes"]["tabs"] = [{"solution_id": "s1", "problem_id": "P1", "build": {"status": "not_now"}}]
    assert {"SELF-09", "SELF-04"} <= _failed(b, ctx)
    b = copy.deepcopy(built)
    b["key_numbers"]["tiles"] = b["key_numbers"]["tiles"][:3]
    assert "SELF-10" in _failed(b, ctx)
    b = copy.deepcopy(built)
    b["footer"]["fingerprint"] = "cd" * 32
    assert "SELF-08" in _failed(b, ctx)
    b = copy.deepcopy(built)
    b["evidence"]["modules"][1]["title"] = "Top 5 months"
    assert "SELF-45" in _failed(b, ctx)
    b = copy.deepcopy(built)
    b["evidence"]["gaps"] = []
    assert "SELF-42" in _failed(b, ctx)


def test_money_basics_must_tie_exactly_and_a_zero_with_records_fails() -> None:
    ctx = _ctx()
    for mid, v in (("opening_cash", "100.00"), ("money_in", "50.00"), ("money_out", "30.00"),
                   ("closing_cash", "120.00")):
        ctx.figs.by_ref[(mid, "FY2025")] = {"id": mid, "period": "FY2025", "value": v, "status": "verified",
                                            "tag": "V", "type": "money"}
    built, _ = _built(ctx=ctx)
    assert built["money_basics"]["state"] == "ok" and "SELF-12" not in _failed(built, ctx)
    ctx.figs.by_ref[("closing_cash", "FY2025")]["value"] = "121.00"
    built, _ = _built(ctx=ctx)
    assert "SELF-12" in _failed(built, ctx)
    ctx.figs.by_ref[("revenue_invoiced", "FY2025")] = {"id": "revenue_invoiced", "period": "FY2025", "value": "0",
                                                       "status": "verified", "tag": "V", "type": "money",
                                                       "provenance": {"record_count": 12}}
    built, _ = _built(ctx=ctx)
    assert "SELF-11" in _failed(built, ctx)


def test_an_unknown_placeholder_or_figure_fails_the_self_test() -> None:
    spec = copy.deepcopy(SPEC)
    spec["modules"][1]["finding_tpl"] = "Paid to {{p:party_1}} most months."
    built, ctx = _built(spec)
    assert "SELF-07" in _failed(built, ctx)
    spec = copy.deepcopy(SPEC)
    spec["modules"][1]["finding_tpl"] = "Sales were {{m:no_such_metric@FY2025}}."
    built, ctx = _built(spec)
    assert "SELF-07" in _failed(built, ctx)


def test_block_7_shows_only_confirmed_solutions_in_the_composers_order() -> None:
    spec = copy.deepcopy(SPEC)
    spec["solution_order"] = ["sol-b", "sol-x"]
    vis = [{"solution_id": "sol-a", "problem_id": "P1"}, {"solution_id": "sol-b", "problem_id": "P2"}]
    built, ctx = _built(spec, visible_solutions=vis)
    assert [t["solution_id"] for t in built["fixes"]["tabs"]] == ["sol-b", "sol-a"]   # sol-x is not confirmed
    assert built["solutions_panel"]["fixes_link"] == "How to make these fixes stick ↓"
    assert "SELF-09" not in _failed(built, ctx) and "SELF-04" not in _failed(built, ctx)


def test_the_block_7_tab_names_the_problem_and_a_missing_one_is_listed() -> None:     # owner, 2026-11-25
    vis = [{"solution_id": "sol-a", "problem_id": "P1"}, {"solution_id": "sol-b", "problem_id": "P2"}]
    hand = {**_inputs().handoff, "block7_solutions": {"solutions": [
        {"solution_id": "sol-a", "name": "Collections helper", "tab": "Customers pay late"},
        {"solution_id": "sol-b", "name": "Stock helper", "tab": None}]}}
    built, _ctx_ = _built(visible_solutions=vis, handoff=hand)
    assert {t["solution_id"]: t["label"] for t in built["fixes"]["tabs"]} == {"sol-a": "Customers pay late",
                                                                              "sol-b": None}
    assert "block 7 tab label of sol-b" in built["not_built"]
    assert "block 7 tab label of sol-a" not in built["not_built"]


# ---- sections whose data is not defined, or not in the locked model, are not offered (D148; owner, 2026-11-25)

def test_a_section_code_cannot_fill_is_not_offered() -> None:
    from pg.prescribe import dashboard_spec as DS

    reg = DS.Registry.load()
    mods = {m: reg.modules[m] for m in ("base.money_purpose", "base.payments_to_individuals", "base.revenue_vs_cash",
                                        "lib.monthly_in_out", "lib.metric_trend", "lib.period_bars",
                                        "base.monthly_revenue_spend")}
    wanted = {m for mod in mods.values() for m in DS.module_metrics(mod, {})}
    doc = {"periods": ["FY2025"],
           "metrics": [{"id": m, "period": "FY2025", "value": "1.00", "status": "verified", "tag": "V"}
                       for m in sorted(wanted)],
           "tables": {"month_wise": {"FY2025": [{"key": "M2025-01", "revenue_invoiced": "1", "operating_spend": "1",
                                                 "operating_net": "0"}]}, "payments_to_individuals": {"FY2025": []}}}
    pack = {"module_pool": [], "also_allowed": sorted(mods)}

    def rows(d):
        return {r["module_id"]: r for r in DS.allowed_modules(reg, pack, DS.Figures.from_doc(d, 1))["modules"]}

    got = rows(doc)
    assert {m for m, r in got.items() if r["offered"]} == {"base.monthly_revenue_spend"}
    assert "customer_collections" in got["base.revenue_vs_cash"]["reason"]
    assert "not defined yet" in got["base.money_purpose"]["reason"]
    doc["tables"]["month_wise"]["FY2025"][0].update(customer_collections="1", money_in="1", money_out="1")
    assert {m for m, r in rows(doc).items() if r["offered"]} == {"base.monthly_revenue_spend", "base.revenue_vs_cash",
                                                                 "lib.monthly_in_out"}


# ---- a pack with fewer than four proved key numbers falls back on the generic ones (owner, 2026-11-24)

def test_a_short_pack_falls_back_on_the_generic_key_numbers_and_a_full_one_does_not() -> None:
    ctx = _ctx()
    hotel = DS.load_pack("hospitality")[0]
    own = [k["metric"] for k in hotel["kpis"]]
    got = [k["metric"] for k in DS.key_number_set(hotel, ctx.figs)]
    gen = DS.load_pack("generic")[0]
    generic = [k["metric"] for k in gen["kpis"]]
    bank = [k["metric"] for k in gen.get("fallback_kpis") or []]       # owner, 2026-12-03: bank-only key numbers last
    rest = [m for m in generic if m not in own]
    assert got[:len(own)] == own and got[len(own):] == rest + [m for m in bank if m not in own + rest]
    assert len(set(got)) == len(got)                            # one figure, one tile
    for m in own[:4]:
        ctx.figs.by_ref[(m, ctx.figs.main_period)] = {"id": m, "period": ctx.figs.main_period, "value": "1.00",
                                                      "status": "verified", "tag": "V", "type": "money"}
    assert [k["metric"] for k in DS.key_number_set(hotel, ctx.figs)] == own


def test_fallback_key_numbers_pass_v03_and_unproved_ones_still_do_not() -> None:
    ctx = _ctx(pack_id="hospitality", pack=DS.load_pack("hospitality")[0])
    spec = copy.deepcopy(SPEC)
    spec["industry_pack_id"] = "hospitality"

    def v03(s):
        return [c for c in DS.validate(s, ctx) if c["check_id"] == "V-03"][0]["pass"]

    assert v03(spec)
    spec["kpis"][0] = {"metric_ref": "days_payable@FY2025"}     # in the fallback set, but not proved here
    assert not v03(spec)
    built = dashspec.build(SPEC, ctx, _inputs(), version=1)
    assert all(t["definition"] for t in built["key_numbers"]["tiles"])      # the generic pack's own label and text


def test_every_pack_can_fill_four_key_numbers_the_registry_computes() -> None:
    """Item 8 of the owner's list (2026-12-01): for each of the 13 industry designs, the key numbers a job may show
    (its own, then the generic pack's when fewer than four are proved; owner, 2026-11-24) hold at least four metrics
    that registry/metrics.yaml defines and step 8 computes (by id or a registered alias). The pack's own metrics that
    cannot be computed from the records are listed, with the reason, in build/registry-drafts/key_numbers.yaml."""
    import yaml

    from pg.compute.registry import load_metrics
    from pg.core.registry import ROOT
    from pg.prescribe.dashboard_spec import Figures

    live = set(load_metrics().metrics)
    aliases = yaml.safe_load((ROOT / "registry" / "metrics.yaml").read_text(encoding="utf-8")).get("aliases") or {}
    packs = DS.pack_ids()
    assert len(packs) == 13, packs
    for pid in packs:
        pack = DS.load_pack(pid)[0]
        offered = [k["metric"] for k in DS.key_number_set(pack, Figures.from_doc(None))]
        computed = [m for m in offered if m in live or aliases.get(m) in live]
        assert len(computed) >= DS.MIN_KEY_NUMBERS, (pid, offered)


def test_a_dashboard_figure_prints_with_the_product_registry_display_settings() -> None:
    """12b's figure objects take their display settings (decimal places, sign) from registry/metrics.yaml, the one metric
    registry (owner, 2026-12-02): `gross_margin_pct` prints with its + sign there (display_sign: true)."""
    ctx = _ctx()
    ctx.figs.by_ref[("gross_margin_pct", "FY2025")] = {"id": "gross_margin_pct", "period": "FY2025",
                                                       "value": "0.1240000000", "status": "verified", "tag": "V",
                                                       "type": "pct"}
    fig = dashspec.figure(ctx, "gross_margin_pct", "FY2025", "USD")
    assert fig["display"] == "+12.4%"

# --- RD-12: block 1b "Since last time" and its self-test rules SELF-RD1..RD4 (change request 2026-11-22) -----------

def _since_view(**rows_over) -> dict:
    row = {"metric_id": "revenue_invoiced", "name": "Sales", "view": "quarter", "period_before": "FY2026Q1",
           "period_after": "FY2026Q2", "display_before": "$12.0K", "display_after": "$13.8K", "tag_before": "V",
           "tag_after": "V", "comparable": True, "reason": None, "change_text": "+15.0%", "direction": "improved",
           "wording": "improved", "sentence": "Sales: $12.0K in FY2026Q1, $13.8K in FY2026Q2 (+15.0%): improved."}
    row.update(rows_over)
    return {"title": "Since last time", "what_not_why": "This shows what changed in your records, not why it changed.",
            "projection_line": "A projection is not a promise; this is a record, not a fee.",
            "headline_title": "The main change for each figure", "headline": [dict(row, headline_view="quarter",
                                                                                   headline_note=None)],
            "views": [{"view": "quarter", "title": "Quarter on quarter", "rows": [row]}],
            "restatements": [], "new_problems": [], "industry": [], "forecast_check": None,
            "fingerprints": {"before": "aa" * 32, "after": "bb" * 32},
            "fixes": [{"action_id": "A1", "owner_role": "Owner", "metric": "revenue_invoiced", "done_on": "2026-08-01",
                       "projected": {"from": "$12.0K", "to": "$14.0K", "tag": "A", "label": "assumption"},
                       "measured": None, "measured_text": "Not measured yet"}]}


def _rd_failed(view) -> set[str]:
    built, ctx = _built(since_last=view)
    return {r for r in _failed(built, ctx) if r.startswith("SELF-RD")}, built, ctx


def test_block_1b_sits_under_the_panel_and_its_self_test_passes() -> None:
    failed, built, ctx = _rd_failed(_since_view())
    assert built["frame"][2] == "since_last_time" and failed == set()
    ran = {r["rule_id"] for r in dashspec.self_test(built, ctx)["ran"]}
    assert {"SELF-RD1", "SELF-RD2", "SELF-RD3", "SELF-RD4"} <= ran


def test_each_self_test_rule_of_block_1b_catches_its_fault() -> None:
    assert _rd_failed(_since_view(display_after="$12.0K"))[0] == {"SELF-RD1"}        # "improved" next to equal look
    assert _rd_failed(_since_view(comparable=False, reason="Sep missing"))[0] == {"SELF-RD2"}   # direction kept
    no_tag = _since_view()
    no_tag["fixes"][0]["projected"]["tag"] = "V"                                      # a projection shown as history
    assert _rd_failed(no_tag)[0] == {"SELF-RD3"}
    failed, built, ctx = _rd_failed(_since_view())
    moved = copy.deepcopy(built)
    moved["frame"].remove("since_last_time")
    moved["frame"].append("since_last_time")                                          # block 1b not under block 1
    assert {r for r in _failed(moved, ctx) if r.startswith("SELF-RD")} == {"SELF-RD4"}


def test_a_first_job_has_no_block_1b_and_no_rd_rules() -> None:
    built, ctx = _built()
    assert "since_last_time" not in built["frame"]
    assert not {r["rule_id"] for r in dashspec.self_test(built, ctx)["ran"]} & {"SELF-RD1", "SELF-RD4"}
