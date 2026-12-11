"""Placeholder grammar and resolution, 04-PIPELINE.md §14.2 and §14.5 (G6-2, U-FMT-30, U-RND-07, U-RND-10's
{{x:…}} half). Resolves against the CURRENT locked model only. Synthetic job: tests/render/render_world.py."""

from __future__ import annotations

from decimal import Decimal

import pytest

from pg.core.format import fmt
from pg.render import placeholders as ph
from tests.render import render_world as rw


def fill(text, section="s1", mode="client", **over):
    return ph.fill(text, rw.ctx(section, mode, **over))


def kinds(problems):
    return [p.kind for p in problems]


# --- parsing --------------------------------------------------------------------------------------------------

def test_parse_finds_every_placeholder_with_its_position():
    text = "A {{m:revenue_invoiced@FY2025|fmt=money_short}} and {{p:PK-0031}}."
    found, problems = ph.parse(text)
    assert problems == []
    assert [(p.kind, p.id, p.period, p.options) for p in found] == [
        ("m", "revenue_invoiced", "FY2025", {"fmt": "money_short"}), ("p", "PK-0031", None, {})]
    assert text[found[0].start:found[0].end] == found[0].raw


@pytest.mark.parametrize("bad", ["{{m:revenue_invoiced}}", "{{m:revenue_invoiced@FY2025|fmt}}", "{{m:Revenue@FY2025}}",
                                 "{{tg:T-07.amount}}", "{{pj:sol_cash}}", "{{q:anything}}", "{{m:revenue_invoiced@FY2025",
                                 "{{block:}}"])
def test_malformed_placeholders_are_refused(bad):
    _, problems = ph.parse(f"Text {bad} here.")
    assert problems and all(p.reason == "SCHEMA" for p in problems)


# --- m: metric values -----------------------------------------------------------------------------------------

def test_metric_uses_the_one_formatter_and_matches_it_exactly():
    out = fill("Sales invoiced was {{m:revenue_invoiced@FY2025}}.")   # the registry's display: money_short
    assert out.problems == []
    assert out.text == "Sales invoiced was " + fmt(Decimal("1843250.000000"), "money_short", currency="USD") + "."
    assert out.text == "Sales invoiced was $1.84M."


@pytest.mark.parametrize("opt,expected", [("money_short", "$1.84M"), ("money_full", "$1,843,250.00"),
                                          ("money_k", "$1,843.3K"), ("money_m", "$1.84M")])
def test_fmt_option_from_the_14_5_list(opt, expected):
    out = fill(f"{{{{m:revenue_invoiced@FY2025|fmt={opt}}}}}")
    assert (out.text, out.problems) == (expected, [])


@pytest.mark.parametrize("opt", ["points", "money_x", "pct1", "hours"])
def test_fmt_outside_the_14_5_list_is_refused(opt):
    out = fill(f"{{{{m:revenue_invoiced@FY2025|fmt={opt}}}}}")
    assert "bad_format" in kinds(out.problems)


def test_lakh_format_for_a_usd_client_is_refused_not_swapped():
    assert "bad_format" in kinds(fill("{{m:revenue_invoiced@FY2025|fmt=money_lakh}}").problems)


def test_indian_client_formats_and_period_form():
    job = dict(model=rw.in_model(), calendar=rw.IN)
    out = fill("{{m:revenue_invoiced@FY24-25|fmt=money}} and {{m:revenue_invoiced@FY25-26|fmt=money_lakh}}", **job)
    assert out.problems == []
    assert out.text == "₹2,81,73,645 and ₹234.5 L"
    assert fill("{{m:revenue_invoiced@FY24-25}}", **job).text == "₹281.7 L"     # the registry's money_short
    assert "wrong_period_form" in kinds(fill("{{m:revenue_invoiced@FY2025}}", **job).problems)


def test_us_client_refuses_indian_period_form_and_week_ids():
    assert "wrong_period_form" in kinds(fill("{{m:revenue_invoiced@FY24-25}}").problems)
    assert "wrong_period_form" in kinds(fill("{{m:revenue_invoiced@W2026-46}}").problems)


def test_unknown_metric_or_period_is_refused():
    assert "unknown_id" in kinds(fill("{{m:no_such_metric@FY2025}}").problems)
    assert "unknown_id" in kinds(fill("{{m:revenue_invoiced@FY2023}}").problems)


def test_resolves_only_from_the_current_model():
    old = rw.us_model()
    old["metrics"] = [m for m in old["metrics"] if m["period"] != "FY2025"]
    assert "unknown_id" in kinds(fill("{{m:revenue_invoiced@FY2025}}", model=old).problems)


def test_latestq_resolves_to_the_latest_quarter():
    assert fill("{{m:revenue_invoiced@LATESTQ}}").text.startswith("$512.3K")


def test_latestq_skips_a_quarter_the_listed_months_do_not_fully_cover():
    # J-2026-41D95A: records ending in the first month of a quarter; the model still holds that quarter's rows
    part = rw.us_model()
    part["periods"] += ["M2025-07", "M2025-08", "M2025-09", "M2025-10"]
    assert fill("{{m:revenue_invoiced@LATESTQ}}", model=part).text.startswith("$455.0K")
    part["periods"] += ["M2025-11", "M2025-12"]
    assert fill("{{m:revenue_invoiced@LATESTQ}}", model=part).text.startswith("$512.3K")


def test_alt_branch_and_unknown_alt():
    out = fill("If paid once, {{m:revenue_invoiced@FY2025|alt=dup}}.")
    assert out.problems == [] and "$1.80M (assumption)" in out.text
    assert "unknown_id" in kinds(fill("{{m:revenue_invoiced@FY2025|alt=nope}}").problems)


# --- tags and status notes (N11; §14.2 last bullet) ----------------------------------------------------------------

def test_status_note_only_where_the_figure_is_not_v():
    out = fill("{{m:contribution_pct@FY2025}}, {{m:raw_material_spend@FY2025}}, {{m:revenue_invoiced@FY2025}}.")
    assert out.text == "31.3% (calculated), $96.5K (assumption), $1.84M."
    assert [f.tag for f in out.figures] == ["D", "A", "V"]


def test_not_measurable_prints_the_reason_never_a_number():
    out = fill("{{m:rm_pct_of_sales@FY2025}}")                   # the reason is the registry's if_missing
    assert out.problems == [] and out.text == ("not measurable (Not measurable when raw-material purchases or sales "
                                               "invoiced is not measurable for this period.)")


NEGATIVE_COVER = "The business did not cover its interest: its margin before interest was negative."


def test_u_rnd_05_negative_cover_prints_the_models_fixed_sentence_never_the_general_reason():
    """06 U-RND-05 (E2E C3; 04 §10.2): the locked model carries the fixed sentence for a negative base (efm/build.py,
    registry `if_negative`); the playbook prints that, not the registry's no-interest reason, and never a ratio."""
    defs = {**rw.METRIC_DEFS, "interest_cover": ph.registry_metric_defs()["interest_cover"]}
    model = rw.us_model()
    model["metrics"] += [
        rw._m("interest_cover", "FY2025", None, "ratio", "not_measurable", None, reason="numerator_negative",
              if_missing=NEGATIVE_COVER),
        rw._m("interest_cover", "FY2024", None, "ratio", "not_measurable", None, reason="base_not_positive",
              if_missing=defs["interest_cover"]["if_missing"])]
    out = fill("{{m:interest_cover@FY2025}} {{m:interest_cover@FY2024}}", model=model, metric_defs=defs)
    assert out.problems == []
    assert out.text == (f"not measurable ({NEGATIVE_COVER}) "
                        "not measurable (No interest was paid in this period, so there is no interest cover to show.)")


# --- U-FMT-30: counts and minus ----------------------------------------------------------------------------------------

def test_u_fmt_30_counts_print_whole_and_are_never_rounded():
    assert fill("{{m:invoice_count@FY2025}}").text == "1,204"
    assert "count_not_whole" in kinds(fill("{{m:purchase_bill_count@FY2025}}").problems)


def test_u_fmt_30_minus_is_u2212_never_a_hyphen():
    out = fill("The net result in the P&L was {{m:pl_net_result@FY2025}}.")
    assert "−$98.7K" in out.text and "-$" not in out.text


# --- p: parties (§9.2 item 77) --------------------------------------------------------------------------------------------

def test_party_pseudonym_in_ai_mode_real_name_in_client_mode():
    assert fill("Paid by {{p:PK-0031}}.", mode="ai").text == "Paid by Customer BC."
    assert fill("Paid by {{p:PK-0031}}.", mode="client").text == "Paid by Northwind Mills."
    assert "unknown_id" in kinds(fill("{{p:PK-9999}}").problems)


def test_pseudonym_with_a_digit_is_refused():
    parties = {"PK-0031": {"pseudonym": "Customer 7", "real_name": "Northwind Mills"}}
    assert "pseudonym_digit" in kinds(fill("{{p:PK-0031}}", mode="ai", parties=parties).problems)


def test_mode_must_be_known():
    with pytest.raises(ValueError):
        rw.ctx("s1", "browser")


# --- other kinds ---------------------------------------------------------------------------------------------------------

def test_fact_delta_target_and_source():
    out = fill("{{f:F-0042}} / {{d:F3-p33}} / {{tg:T-07.by}} / {{tg:T-07.to}} / {{tg:T-07.owner}} / {{src:Sales!G50}}")
    assert out.problems == []
    assert out.text == ("12 (assumption) / $125 / 31 Mar 2027 / 35 days (assumption) / Owner / "
                        "[Sales!G50](#src-sales-g50)")
    assert "unknown_id" in kinds(fill("{{src:Sheet9!Z1}}").problems)      # a link to any other cell fails
    assert "unknown_id" in kinds(fill("{{f:F-0001}}").problems)


def test_u_rnd_10_xtest_renders_as_a_plain_sentence_never_its_id():
    out = fill("{{x:X-06@FY2025}}")
    assert out.problems == [] and out.text and "X-06" not in out.text and "check" not in out.text.lower()[:6]
    assert "unknown_id" in kinds(fill("{{x:X-99@FY2025}}").problems)


def test_u_rnd_07_table_rows_keep_tags_and_render_names_by_mode():
    client = fill("{{t:top_customers@FY2025}}")
    assert client.problems == []
    assert "| Northwind Mills | $420,000 |" in client.text
    assert "| Harbor Freight Lines | $96.5K (assumption) |" in client.text
    ai = fill("{{t:top_customers@FY2025}}", mode="ai")
    assert "Customer BC" in ai.text and "Northwind" not in ai.text
    assert "unknown_id" in kinds(fill("{{t:no_table@FY2025}}").problems)


def test_target_and_date_block_and_its_fixed_fallback():
    assert fill("{{block:target_and_date:A1}}").text == "Target: 35 days (assumption) by 31 Mar 2027 (Owner)."
    assert fill("{{block:target_and_date:A2}}").text == "Target and date set by Accounts lead at review"
    assert "unknown_id" in kinds(fill("{{block:target_and_date:A9}}").problems)


def test_turnaround_only_in_the_panel_with_its_fixed_line():
    out = fill("{{block:turnaround}}", section="panel")
    assert out.problems == [] and out.text
    assert "out_of_place" in kinds(fill("{{block:turnaround}}", section="s3").problems)


# --- placement: section 12 and projections (NN-10, NN-11) ------------------------------------------------------------------

@pytest.mark.parametrize("section", ["s1", "s5", "s11", "panel", "s12_intro"])
def test_projection_placeholders_refused_outside_s12_solution(section):
    for text in ("{{pj:sol_cash.cost_of_waiting}}", "{{t:projection_sol_cash@FY2025}}", "{{block:fair_note}}",
                 "{{block:request_quote}}", "{{block:build_confirmed:sol_cash}}", "{{block:projection_note}}"):
        problems = fill(text, section=section).problems
        assert problems and problems[0].kind in ("unregistered_projection", "out_of_place"), (section, text)


def test_s12_solution_sub_section_resolves_its_blocks():
    s = "s12_sol_cash"
    assert fill("{{pj:sol_cash.cost_of_waiting}}", section=s).text == "$96,500 (calculated)"
    assert fill("{{block:fair_note}}", section=s).text.startswith("Tivor builds this.")
    # Task E1c: one part-8 name (registry/writer_rules.yaml part8_block.use; request_quote since the owner's answer of
    # 2026-11-23, D152); the other is refused
    assert fill("{{block:talk_to_us}}", section=s).problems[0].kind == "part8_name"
    assert fill("{{block:request_quote}}", section=s).text == "or email info@tivor.us"
    assert fill("{{block:projection_note}}", section=s).text == (
        "Projection, not a promise. Worked out from your verified FY 2025 numbers and the assumptions listed.")
    built = fill("{{block:build_confirmed:sol_cash}}", section=s).text
    assert "Confirmed by Tivor engineering on 20 Oct 2026." in built and "$" not in built     # no build price (C7 #2)
    assert "Payment reminders" in built
    assert fill("{{block:projection_link:sol_cash}}", section=s).problems == []
    assert fill("{{block:solution_recommendation:sol_cash}}", section=s).text.startswith("**Our recommendation:**")


def test_s12_refuses_other_solutions_and_other_outputs():
    s = "s12_sol_cash"
    assert "unregistered_projection" in kinds(fill("{{pj:sol_other.cost_of_waiting}}", section=s).problems)
    assert "unregistered_projection" in kinds(fill("{{pj:sol_cash.gain}}", section=s).problems)
    assert fill("{{block:fair_note:sol_other}}", section=s).problems
    assert "unregistered_projection" in kinds(fill("{{block:build_confirmed:sol_other}}", section=s).problems)
    assert "unregistered_projection" in kinds(fill("{{t:projection_sol_other@FY2025}}", section=s).problems)


def test_s12_section_of_a_solution_that_is_not_served_is_refused():
    assert "SOLUTION_NOT_TESTED" in [p.reason for p in fill("Text.", section="s12_sol_ghost").problems]


def test_projection_table_has_three_scenarios_and_no_payback():
    out = fill("{{t:projection_sol_cash@FY2025}}", section="s12_sol_cash")
    assert out.problems == []
    assert "| Cautious | Expected | Ambitious |" in out.text
    assert "47 days → 38 days" in out.text and "Redeploy or reduce: your choice" in out.text
    assert "14.7" not in out.text and "pays for itself" not in out.text.lower()


# --- forecasts (FC-02) and Live-only kinds ------------------------------------------------------------------------------------

def test_forecast_placeholders_only_in_2a_and_registry_copy():
    assert "FC-02" in kinds(fill("{{fc:fc_cash.middle@M2026-05}}", section="s1").problems)
    assert fill("{{fc:fc_cash.middle@M2026-05}}", section="s2a").text == "$210,400"
    assert fill("{{fc:fc_cash.middle@M2026-05}}", section="copy").problems == []


def test_live_only_kinds_refused_in_the_team_edition():
    assert "out_of_place" in kinds(fill("{{rk:risk_1.window}}", section="s1").problems)


def test_step0_blocks_refused_in_the_playbook():
    assert "out_of_place" in kinds(fill("{{block:record_list}}", section="s3").problems)


def test_bad_section_id_is_refused():
    with pytest.raises(ValueError):
        rw.ctx("section_one")


# --- G6-2: same figure, same characters everywhere --------------------------------------------------------------------------

def test_g6_2_same_figure_prints_the_same_string_in_every_section_and_mode():
    texts = {fill("{{m:revenue_invoiced@FY2025|fmt=money_short}}", section=s, mode=m).text
             for s in ("s1", "s4", "panel", "s12_sol_cash") for m in ("ai", "client")}
    assert texts == {"$1.84M"}


def test_code_wrap_marks_figures_for_the_mono_font():
    out = ph.fill("{{m:revenue_invoiced@FY2025}}", rw.ctx("s1"), wrap="code")
    assert out.text == "`$1.84M`"


DETAIL = {"A1": {"strength": "strong", "why_tpl": "Customers took {{m:days_receivable@FY2025}} to pay.",
                 "against_tpl": "Sales also rose, so some of the wait is growth.",
                 "change_tpl": "A list of disputed invoices.", "proof": ["m:days_receivable@FY2025"]}}


def test_code_prints_the_action_detail_from_the_analysts_recommendation():
    text = fill("{{block:action_detail:A1}}", action_details=DETAIL).text
    assert text.splitlines()[0] == "How sure we are: moderate."           # client render: the confirmed row's strength
    assert "Why: Customers took 47 days (calculated) to pay." in text
    assert "Proof: 47 days (calculated)." in text
    assert "Against this: Sales also rose" in text and "What would change this: A list of disputed" in text
    assert fill("{{block:action_detail:A1}}", mode="ai", action_details=DETAIL).text.startswith(
        "How sure we are: strong.")


def test_an_action_detail_with_no_recommendation_or_a_missing_text_is_refused():
    assert "unknown_id" in kinds(fill("{{block:action_detail:A2}}", action_details=DETAIL).problems)
    broken = {"A1": dict(DETAIL["A1"], against_tpl=None)}
    assert "unknown_id" in kinds(fill("{{block:action_detail:A1}}", action_details=broken).problems)


def test_code_prints_the_caveat_a_person_required_in_the_renders_own_mode():
    tpl = {"F3": "Receivables are counted from {{m:days_receivable@FY2025}} of matched receipts only."}
    assert fill("{{block:caveat:F3}}", caveats=tpl).text == \
        "Receivables are counted from 47 days (calculated) of matched receipts only."
    assert "unknown_id" in kinds(fill("{{block:caveat:F9}}", caveats=tpl).problems)
    assert "out_of_place" in kinds(fill("{{block:caveat:F3}}", section="s12_intro", caveats=tpl).problems)


def test_a_caveat_judged_without_an_analyst_reply_uses_the_fixed_line_step_13_looks_for():
    """J-2026-41D95A: findings judged "keep with a caveat" with no caveat reply were refused in the panel
    ("no caveat was required"), while step 13 demands the fixed caveat line for them. Both now use one rule."""
    from pg.attack import ledger
    from pg.render import load

    issues = [
        {"claim_id": "F2", "decision": {"option": "uphold_with_caveat"}, "reply": {}},
        {"claim_id": "F3", "decision": {"option": "uphold_with_caveat"}, "reply": {}},
        {"claim_id": "F3", "decision": {"option": "uphold_with_caveat"}, "reply": {"caveat_tpl": "Own words."}},
        {"claim_id": "F4", "decision": {"option": "uphold"}, "reply": {"caveat_tpl": "Not judged with a caveat."}},
    ]
    orig = ledger.issues
    ledger.issues = lambda pj: issues
    try:
        tpl = load.caveat_templates(object())
    finally:
        ledger.issues = orig
    assert tpl == {"F2": ledger.FIXED_CAVEAT, "F3": "Own words."}
    assert fill("{{block:caveat:F2}}", caveats=tpl).text == ledger.FIXED_CAVEAT
