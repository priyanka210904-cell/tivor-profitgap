"""Writer-gate code checks, 04-PIPELINE.md §14.4 and §17.1a: one test group per lint, each with a passing case and
the failure it exists to catch (CLAUDE.md §4.4). Tests U-RND-09, U-RND-10, U-RND-11, U-RND-12 (06-TESTING.md).
Synthetic job: tests/render/render_world.py."""

from __future__ import annotations

import copy

import pytest

from pg.render import lints, sentences
from pg.render.lints import CarriedRecommendation
from tests.render import render_world as rw

S1 = """## The bottom line

Sales invoiced rose from {{m:revenue_invoiced@FY2024}} to {{m:revenue_invoiced@FY2025}}, and contribution as a share of sales was {{m:contribution_pct@FY2025}}. If raw-material purchases (cash) stay at this level, the yearly cost is {{m:raw_material_spend@FY2025}}.

## The plan

- Owner: chase every invoice past its due date.
- {{block:target_and_date:A1}}
- Why: days to get paid stood at {{m:days_receivable@FY2025}}, which ties up cash.
- Proof: {{src:Sales!G50}} and days to get paid of {{m:days_receivable@FY2025}}.
- Strength: moderate.
- Against this: some customers may have agreed longer terms by phone.
- What would change this: a list of the agreed terms for each customer.
"""

CLAIMS = [
    {"claim_id": "c1", "sentence_ref": "markdown_with_placeholders:2",
     "cites": ["m:revenue_invoiced@FY2024", "m:revenue_invoiced@FY2025", "m:contribution_pct@FY2025"],
     "tag": "DERIVED"},
    {"claim_id": "c2", "sentence_ref": "markdown_with_placeholders:3", "cites": ["m:raw_material_spend@FY2025"],
     "tag": "ASSUMPTION"},
    {"claim_id": "c3", "sentence_ref": "markdown_with_placeholders:7", "cites": ["m:days_receivable@FY2025"],
     "tag": "DERIVED"},
    {"claim_id": "c4", "sentence_ref": "markdown_with_placeholders:8", "cites": ["m:days_receivable@FY2025"],
     "tag": "DERIVED"},
]
ACTION = {"action_id": "A1", "rec_id": "R-1", "sentence_ref": "markdown_with_placeholders:5",
          "why_sentence_ref": "markdown_with_placeholders:7", "proof_refs": ["days_receivable@FY2025"],
          "strength": "moderate", "counter_evidence_sentence_ref": "markdown_with_placeholders:10",
          "would_change_sentence_ref": "markdown_with_placeholders:11", "order": "1"}
CARRIED = {"R-1": CarriedRecommendation("R-1", "moderate", "Owner", ("days_receivable@FY2025",)),
           "R-2": CarriedRecommendation("R-2", "strong", "Accounts lead", ("revenue_invoiced@FY2025",))}


def sub(md=S1, section="s1", claims=None, actions=None):
    return {"section_id": section, "markdown_with_placeholders": md,
            "claims": copy.deepcopy(CLAIMS if claims is None else claims),
            "actions": copy.deepcopy([ACTION] if actions is None else actions), "basis": "synthetic",
            "model_self_report": "test", "canaries_seen": []}


def ctx(section="s1", **over):
    return rw.ctx(section, "ai", **over)


def run_all(s, **kw):
    kw.setdefault("carried", CARRIED)
    kw.setdefault("open_reading_cites", set())
    return lints.run_all(s, ctx(s["section_id"]), **kw)


def reasons(problems):
    return sorted({p.reason for p in problems})


def kinds(problems):
    return sorted({p.kind for p in problems})


def test_the_valid_section_passes_every_lint():
    problems = run_all(sub())
    assert problems == [], [p.as_dict() for p in problems]


# --- U-RND-12: sentence counting (04 §6.7) --------------------------------------------------------------------------

def test_u_rnd_12_sentence_counting():
    md = ("## Heading one\n\nFirst sentence. Second sentence, e.g. this one.\n\n- Item one.\n- Item two. Item three.\n\n"
          "| Col | Col |\n|---|---|\n| a | b. c. |\n\n{{t:top_customers@FY2025}}\n\n{{block:fair_note}}\n")
    got = [(s.n, s.kind) for s in sentences.split(md)]
    assert got == [(1, "heading"), (2, "paragraph"), (3, "paragraph"), (4, "item"), (5, "item"), (6, "item"),
                   (7, "row"), (8, "row"), (9, "row"), (10, "block"), (11, "block")]
    assert sentences.split(S1)[6].text.startswith("- Why: days to get paid")


# --- U-RND-09: headline lint --------------------------------------------------------------------------------------------

def test_u_rnd_09_assumption_opening_a_headline_sentence_is_refused():
    md = S1.replace("If raw-material purchases (cash) stay at this level, the yearly cost is {{m:raw_material_spend@FY2025}}.",
                    "{{m:raw_material_spend@FY2025}} is lost each year if the delivery-app fees stay at this level.")
    problems = lints.assumption_in_headline(sub(md), ctx())
    assert reasons(problems) == ["ASSUMPTION_IN_HEADLINE"] and problems[0].sentence == 3


def test_u_rnd_09_condition_first_is_accepted():
    assert lints.assumption_in_headline(sub(), ctx()) == []


def test_headline_positions_include_action_titles_and_what_went_wrong_leads():
    md = S1.replace("- Owner: chase every invoice past its due date.",
                    "- Owner: recover {{m:raw_material_spend@FY2025}} by chasing every invoice.")
    assert reasons(lints.assumption_in_headline(sub(md), ctx())) == ["ASSUMPTION_IN_HEADLINE"]
    wrong = ("## What went wrong\n\n- {{m:raw_material_spend@FY2025}} leaks out: the fees grew.\n"
             "- Revenue invoiced: {{m:revenue_invoiced@FY2025}}, for later.\n")
    assert [p.sentence for p in lints.assumption_in_headline(sub(wrong, "s2", [], []), ctx("s2"))] == [2]


def test_assumption_outside_a_headline_position_is_not_this_lint():
    md = S1 + "\nLater on, {{m:raw_material_spend@FY2025}} is what the fees cost.\n"
    assert lints.assumption_in_headline(sub(md), ctx()) == []


# --- U-RND-10: internal ids -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["As check X-06 showed, it ties.", "See question Q-7 for this.",
                                  "We picked option B there.", "Area M3 covers it.",
                                  "Task 2b3c4d5e-0000-4000-8000-00000000a101 did it.", "Gate G10b passed."])
def test_u_rnd_10_internal_ids_are_refused(text):
    problems = lints.internal_ids(sub(S1 + "\n" + text + "\n"), ctx())
    assert reasons(problems) == ["INTERNAL_ID_IN_TEXT"]


def test_u_rnd_10_ids_inside_placeholders_are_fine():
    assert lints.internal_ids(sub(S1 + "\nThe totals agree: {{x:X-06@FY2025}}\n"), ctx()) == []


# --- U-RND-11: tag lint ---------------------------------------------------------------------------------------------------------

def test_u_rnd_11_none_refused_on_a_sentence_with_a_placeholder():
    claims = copy.deepcopy(CLAIMS)
    claims[0]["tag"], claims[0]["cites"] = "NONE", []
    assert "tag_lint" in kinds(lints.tag_lint(sub(claims=claims), ctx()))


def test_u_rnd_11_none_refused_on_a_direction_word_or_cites():
    md = S1 + "\nSales rose sharply after the move.\n"
    claims = CLAIMS + [{"claim_id": "c9", "sentence_ref": "markdown_with_placeholders:12", "cites": [], "tag": "NONE"}]
    assert "tag_lint" in kinds(lints.tag_lint(sub(md, claims=claims), ctx()))
    md2 = S1 + "\nThis is the plan we suggest.\n"
    claims2 = CLAIMS + [{"claim_id": "c9", "sentence_ref": "markdown_with_placeholders:12",
                         "cites": ["m:revenue_invoiced@FY2025"], "tag": "NONE"}]
    assert "tag_lint" in kinds(lints.tag_lint(sub(md2, claims=claims2), ctx()))
    claims3 = CLAIMS + [{"claim_id": "c9", "sentence_ref": "markdown_with_placeholders:12", "cites": [], "tag": "NONE"}]
    assert lints.tag_lint(sub(md2, claims=claims3), ctx()) == []


def test_d181_none_allowed_on_a_code_block_line():
    """A line holding only {{block:target_and_date:…}} is code's text, not a figure: NONE is not refused there."""
    md = S1 + "\n{{block:target_and_date:A_X}}\n"
    claims = CLAIMS + [{"claim_id": "c9", "sentence_ref": "markdown_with_placeholders:12", "cites": [], "tag": "NONE"}]
    assert lints.tag_lint(sub(md, claims=claims), ctx()) == []


def test_u_rnd_11_all_derived_cites_must_be_tagged_derived():
    claims = copy.deepcopy(CLAIMS)
    claims[2]["tag"] = "VERIFIED"
    assert "tag_lint" in kinds(lints.tag_lint(sub(claims=claims), ctx()))


def test_tag_never_stronger_than_the_weakest_cite():
    claims = copy.deepcopy(CLAIMS)
    claims[1]["tag"] = "DERIVED"                         # cites an A figure
    assert "tag_lint" in kinds(lints.tag_lint(sub(claims=claims), ctx()))


def test_u_rnd_11_none_sentence_renders_with_no_label():
    from pg.render import placeholders as ph
    assert ph.fill("This is the plan we suggest.", rw.ctx("s1")).text == "This is the plan we suggest."


# --- open readings (§11.3) ----------------------------------------------------------------------------------------------------------

def test_open_reading_cited_by_an_action_is_refused():
    action = dict(ACTION, proof_refs=["raw_material_spend@FY2025"])
    carried = {"R-1": CarriedRecommendation("R-1", "moderate", "Owner", ("raw_material_spend@FY2025",))}
    problems = lints.open_reading_as_fact(sub(actions=[action]), ctx(), {"m:raw_material_spend@FY2025"})
    assert reasons(problems) == ["OPEN_READING_AS_FACT"]
    assert lints.open_reading_as_fact(sub(), ctx(), {"m:raw_material_spend@FY2025"}) == []    # as an assumption: fine
    assert carried


@pytest.mark.parametrize("sentence", [
    "The payments to {{p:PK-0031}} were {{m:raw_material_spend@FY2025}}.",
    "The tax due on the fees is {{m:raw_material_spend@FY2025}}.",
])
def test_open_reading_as_a_claim_about_a_person_or_a_tax_statement_is_refused(sentence):
    md = S1 + "\n" + sentence + "\n"
    claims = CLAIMS + [{"claim_id": "c9", "sentence_ref": "markdown_with_placeholders:12",
                        "cites": ["m:raw_material_spend@FY2025"], "tag": "ASSUMPTION"}]
    problems = lints.open_reading_as_fact(sub(md, claims=claims), ctx(), {"m:raw_material_spend@FY2025"})
    assert reasons(problems) == ["OPEN_READING_AS_FACT"]


def test_open_reading_in_the_never_break_rules_section_is_refused():
    md = "Never let the fees pass {{m:raw_material_spend@FY2025}}.\n"
    claims = [{"claim_id": "c1", "sentence_ref": "markdown_with_placeholders:1", "cites": ["m:raw_material_spend@FY2025"],
               "tag": "ASSUMPTION"}]
    problems = lints.open_reading_as_fact(sub(md, "s10", claims, []), ctx("s10"), {"m:raw_material_spend@FY2025"})
    assert reasons(problems) == ["OPEN_READING_AS_FACT"]


# --- no selling, no projection in sections 1-11 and the panel (NN-10, NN-11) -----------------------------------------------------------

@pytest.mark.parametrize("text", ["Software would fix this.", "Tivor can help here.", "An AI assistant could do it.",
                                  "Automation of the reminders.", "Request a quote today.", "We can build this.",
                                  "The projected saving is large.", "A sensor on the scale."])
def test_selling_in_sections_1_to_11_and_the_panel_is_refused(text):
    for section in ("s3", "panel"):
        problems = lints.no_selling(sub(S1 + "\n" + text + "\n", section), ctx(section))
        assert kinds(problems) == ["selling_out_of_place"], (section, text)


def test_client_own_prices_and_buying_are_not_selling():
    text = "Raise prices on the slowest lines and buy freight in bulk; the delivery-app fees are the client's own cost."
    assert lints.no_selling(sub(S1 + "\n" + text + "\n", "s3"), ctx("s3")) == []


def test_selling_lint_does_not_apply_to_section_12():
    assert lints.no_selling(sub("Software would fix this.\n", "s12_sol_cash", [], []), ctx("s12_sol_cash")) == []


# --- section 12 (§17.1a) ----------------------------------------------------------------------------------------------------------------

S12 = """### Why this keeps happening

Late invoices are noticed only at month end, so nobody chases them in time.

### What waiting costs

Waiting costs {{pj:sol_cash.cost_of_waiting}} over the next year.

### What you can do without any software

Send a reminder the day an invoice falls due, and call the largest late payer each week.

### How software and AI would handle it

A reminder tool would send each reminder on time and show the late payers every morning. Before: reminders depend on memory. After: every due invoice gets a reminder.

{{block:solution_recommendation:sol_cash}}

### See the difference for your business

{{t:projection_sol_cash@FY2025}}

{{block:projection_note}}

{{block:projection_link:sol_cash}}

### We can build this

{{block:build_confirmed:sol_cash}}

### A fair note

{{block:fair_note}}

### Next step

{{block:request_quote}}
"""


def s12(md=S12, actions=None):
    return sub(md, "s12_sol_cash", [{"claim_id": "c1", "sentence_ref": "markdown_with_placeholders:4",
                                     "cites": ["pj:sol_cash.cost_of_waiting"], "tag": "DERIVED"}],
               [] if actions is None else actions)


def test_valid_section_12_passes():
    problems = run_all(s12())
    assert problems == [], [p.as_dict() for p in problems]


def test_section_12_parts_must_be_in_order_and_complete():
    swapped = S12.replace("{{block:fair_note}}", "@@").replace("{{block:request_quote}}", "{{block:fair_note}}") \
        .replace("@@", "{{block:request_quote}}")
    assert kinds(lints.section12_story(s12(swapped), ctx("s12_sol_cash"))) == ["story_rule"]
    missing = S12.replace("{{block:fair_note}}", "")
    assert kinds(lints.section12_story(s12(missing), ctx("s12_sol_cash"))) == ["story_rule"]
    no_part3 = S12.replace("Send a reminder the day an invoice falls due, and call the largest late payer each week.",
                           "")
    no_part3 = no_part3.replace("### What you can do without any software\n", "")
    assert kinds(lints.section12_story(s12(no_part3), ctx("s12_sol_cash"))) == ["story_rule"]


def test_section_12_has_no_actions():
    assert kinds(lints.section12_story(s12(actions=[ACTION]), ctx("s12_sol_cash"))) == ["story_rule"]


@pytest.mark.parametrize("old,new,kind", [
    ("A reminder tool would send", "A reminder tool will send", "overclaim"),
    ("A reminder tool would send", "A reminder tool is guaranteed to send", "overclaim"),
    ("A reminder tool would send", "An agent would send", "wording"),
    ("show the late payers every morning", "let you cut staff in accounts", "staff_wording"),
    ("show the late payers every morning", "let you lay off a clerk", "staff_wording"),
])
def test_section_12_wording_rules(old, new, kind):
    problems = lints.section12_wording(s12(S12.replace(old, new)), ctx("s12_sol_cash"))
    assert kinds(problems) == [kind]


def test_section_12_fixed_blocks_are_not_linted_as_ai_text():
    assert lints.section12_wording(s12(), ctx("s12_sol_cash")) == []      # the fair note names Tivor: code's text


def test_s12_intro_has_no_figure_no_tivor_no_selling():
    ok = sub("The plan above works on its own. This part shows how software, AI and hardware could make the fixes "
             "stick and save staff time.\n", "s12_intro", [], [])
    assert run_all(ok) == []
    with_figure = sub("It would save {{m:raw_material_spend@FY2025}}.\n", "s12_intro", [], [])
    assert "story_rule" in kinds(lints.section12_story(with_figure, ctx("s12_intro")))
    with_tivor = sub("Tivor can make the fixes stick.\n", "s12_intro", [], [])
    assert "selling_out_of_place" in kinds(lints.section12_wording(with_tivor, ctx("s12_intro")))


# --- actions (§6.8, §14.4) --------------------------------------------------------------------------------------------------------------------

def test_strength_never_above_the_carried_recommendation():
    action = dict(ACTION, strength="strong")
    assert "strength_above_recommendation" in kinds(lints.actions(sub(actions=[action]), ctx(), CARRIED))


def test_actions_ordered_strongest_first():
    md = S1 + ("\n- Accounts lead: send statements to every customer.\n- {{block:target_and_date:A2}}\n"
               "- Why: sales invoiced was {{m:revenue_invoiced@FY2025}}.\n- Against this: none known.\n"
               "- What would change this: a list of disputes.\n")
    a2 = {"action_id": "A2", "rec_id": "R-2", "sentence_ref": "markdown_with_placeholders:12",
          "why_sentence_ref": "markdown_with_placeholders:14", "proof_refs": ["revenue_invoiced@FY2025"],
          "strength": "strong", "counter_evidence_sentence_ref": "markdown_with_placeholders:15",
          "would_change_sentence_ref": "markdown_with_placeholders:16", "order": "2"}
    assert "action_order" in kinds(lints.actions(sub(md, actions=[ACTION, a2]), ctx(), CARRIED))
    fixed = [dict(ACTION, order="2"), dict(a2, order="1")]
    assert lints.actions(sub(md, actions=fixed), ctx(), CARRIED) == []


def test_action_needs_target_block_owner_and_counter_evidence():
    no_target = S1.replace("- {{block:target_and_date:A1}}\n", "- Soon.\n")
    assert "missing_target_or_date" in kinds(lints.actions(sub(no_target), ctx(), CARRIED))
    no_owner = S1.replace("- Owner: chase", "- Please chase")
    assert "missing_owner" in kinds(lints.actions(sub(no_owner), ctx(), CARRIED))
    empty_counter = S1.replace("- Against this: some customers may have agreed longer terms by phone.", "- ")
    assert "counter_evidence_missing" in kinds(lints.actions(sub(empty_counter), ctx(), CARRIED))


def _owner_model(conflict: bool) -> dict:
    """The US model plus the owner's own P/L and the standard margin for FY2025 (synthetic values)."""
    m = rw.us_model()
    m["metrics"] += [rw._m("operating_margin", "FY2025", "61200.000000", "money", "derived", "D"),
                     rw._m("owner_formula_result", "FY2025", "48300.000000", "money", "derived", "D")]
    if conflict:
        m["caveats"].append({"kind": "owner_formula_differs", "period": "FY2025",
                             "owner_formula_result": "48300.000000", "operating_margin": "61200.000000",
                             "text": "The owner's own P/L differs from the standard margin before interest for this "
                                     "period; both are shown."})
    return m


PROFIT = "## Profit\n\nThe margin before interest was {{m:operating_margin@FY2025}}.\n"


def test_a_section_about_profit_shows_the_owners_own_formula():
    """Task E2 (R-103, owner's rule 2026-11-21): citing a profit metric for a period means citing the owner's own P/L
    for that period too, when it is measurable; refused with writer_rules `reasons.owner_formula`."""
    from pg.render.lints import writer_rules

    reason = writer_rules()["reasons"]["owner_formula"]
    got = lints.owner_formula(sub(PROFIT, actions=[]), ctx(model=_owner_model(False)))
    assert [(p.kind, p.reason) for p in got] == [("owner_formula_missing", reason)]
    shown = PROFIT + "\nBy the owner's own formula it was {{m:owner_formula_result@FY2025}}.\n"
    assert lints.owner_formula(sub(shown, actions=[]), ctx(model=_owner_model(False))) == []
    # no owner formula in the model (none on file, or not measurable): nothing to show
    assert lints.owner_formula(sub(PROFIT, actions=[]), ctx()) == []


def test_a_flagged_conflict_must_show_both_figures_in_one_sentence():
    from pg.render.lints import writer_rules

    reason = writer_rules()["reasons"]["owner_formula"]
    apart = PROFIT + "\nBy the owner's own formula it was {{m:owner_formula_result@FY2025}}.\n"
    got = lints.owner_formula(sub(apart, actions=[]), ctx(model=_owner_model(True)))
    assert [(p.kind, p.reason) for p in got] == [("owner_formula_conflict_unstated", reason)]
    together = ("## Profit\n\nThe margin before interest was {{m:operating_margin@FY2025}}, while the owner's own "
                "formula gives {{m:owner_formula_result@FY2025}}.\n")
    assert lints.owner_formula(sub(together, actions=[]), ctx(model=_owner_model(True))) == []


def test_an_action_shows_only_its_own_target():
    """Task E2: the target id inside an action's {{block:target_and_date:…}} or {{tg:…}} must belong to that action;
    refused with writer_rules `reasons.target_action`."""
    from pg.render.lints import writer_rules

    reason = writer_rules()["reasons"]["target_action"]
    swapped = S1.replace("- {{block:target_and_date:A1}}\n", "- {{block:target_and_date:A1}} {{block:target_and_date:A2}}\n")
    got = lints.actions(sub(swapped), ctx(), CARRIED)
    assert [(p.kind, p.reason) for p in got] == [("target_not_this_action", reason)]
    tg_model = rw.us_model()
    tg_model["targets"].append(dict(tg_model["targets"][0], id="T-09", action_id="A2"))
    tg_other = S1.replace("its due date.", "its due date by {{tg:T-09.by}}.")
    got = lints.actions(sub(tg_other), ctx(model=tg_model), CARRIED)
    assert [(p.kind, p.reason) for p in got] == [("target_not_this_action", reason)]
    own = S1.replace("its due date.", "its due date by {{tg:T-07.by}}.")
    assert lints.actions(sub(own), ctx(), CARRIED) == []


def test_action_proof_must_resolve_and_come_from_the_analyst():
    unknown = dict(ACTION, proof_refs=["no_such_metric@FY2025"])
    assert "EVIDENCE_UNCONFIRMED" in reasons(lints.actions(sub(actions=[unknown]), ctx(), CARRIED))
    other = dict(ACTION, proof_refs=["revenue_invoiced@FY2025"])
    assert "recommendation_unsupported" in kinds(lints.actions(sub(actions=[other]), ctx(), CARRIED))
    unknown_rec = dict(ACTION, rec_id="R-9")
    assert "recommendation_unsupported" in kinds(lints.actions(sub(actions=[unknown_rec]), ctx(), CARRIED))


def test_never_break_rule_needs_a_strong_recommendation_on_verified_figures():
    md = "Never send goods to a customer past the agreed terms, owner.\n\n- {{block:target_and_date:A1}}\n\n" \
         "Why: days to get paid was {{m:days_receivable@FY2025}}.\n\nAgainst this: none.\n\n" \
         "What would change this: a list of terms.\n"
    action = dict(ACTION, sentence_ref="markdown_with_placeholders:1", why_sentence_ref="markdown_with_placeholders:3",
                  counter_evidence_sentence_ref="markdown_with_placeholders:4",
                  would_change_sentence_ref="markdown_with_placeholders:5", proof_refs=["days_receivable@FY2025"])
    problems = lints.actions(sub(md, "s10", [], [action]), ctx("s10"), CARRIED)
    assert "recommendation_unsupported" in kinds(problems)


def test_bad_sentence_ref_is_a_schema_problem():
    action = dict(ACTION, why_sentence_ref="markdown_with_placeholders:99")
    assert "SCHEMA" in reasons(lints.actions(sub(actions=[action]), ctx(), CARRIED))


# --- vague nouns, labels, claims coverage ------------------------------------------------------------------------------------------------------

def test_vague_noun_without_a_named_item_is_refused():
    assert kinds(lints.vague_nouns(sub(S1 + "\nImprove operations and efficiency.\n"), ctx())) == ["vague_noun"]
    assert lints.vague_nouns(sub(S1 + "\nImprove operations at the {{p:PK-0007}} depot.\n"), ctx()) == []


def test_metric_label_must_be_the_registry_display_name():
    md = S1 + "\nSales were {{m:revenue_invoiced@FY2025}}.\n"
    claims = CLAIMS + [{"claim_id": "c9", "sentence_ref": "markdown_with_placeholders:12",
                        "cites": ["m:revenue_invoiced@FY2025"], "tag": "VERIFIED"}]
    assert kinds(lints.labels(sub(md, claims=claims), ctx())) == ["wrong_label"]


def test_asserting_sentence_must_be_in_claims():
    md = S1 + "\nSales invoiced was {{m:revenue_invoiced@FY2025}}.\n"
    assert kinds(lints.claims_cover_assertions(sub(md), ctx())) == ["unclaimed_sentence"]


def test_run_all_returns_reason_coded_problems_from_the_closed_list():
    bad = sub(S1 + "\nAs check X-06 showed, software would fix operations.\n")
    problems = run_all(bad)
    assert set(reasons(problems)) <= {"SCHEMA", "NUMERAL_SCAN", "EVIDENCE_UNCONFIRMED", "SOLUTION_NOT_TESTED",
                                      "ASSUMPTION_IN_HEADLINE", "INTERNAL_ID_IN_TEXT", "OPEN_READING_AS_FACT",
                                      "ABSENCE_CLAIM_FALSE"}
    assert {"INTERNAL_ID_IN_TEXT"} <= set(reasons(problems))
    assert {"selling_out_of_place", "vague_noun"} <= set(kinds(problems))


# ---- quarterly re-check (change request 2026-11-22 A4, H-9; add-on D-14 D14-4) -----------------------------------

RECHECK = {"title": "Since last time", "views": []}


def test_causal_wording_is_held_on_a_recheck_job():
    text = "Thanks to the new process, the margin moved to {{m:gross_margin_pct@FY2025}}.\n"
    found = lints.causal_wording(sub(text, "s3", [], []), ctx("s3", since_last=RECHECK))
    assert [p.kind for p in found] == ["causal_claim"]
    assert lints.causal_wording(sub(text, "s3", [], []), ctx("s3")) == [], "first jobs are not re-checks"


def test_a_change_stated_by_the_writer_is_held_on_a_recheck_job():
    found = lints.comparison_wording(sub("Sales rose this quarter.\n", "s1", [], []), ctx("s1", since_last=RECHECK))
    assert [p.kind for p in found] == ["comparison_in_ai_text"]
    quiet = "Set up a weekly follow-up on every open invoice.\n"
    assert lints.comparison_wording(sub(quiet, "s1", [], []), ctx("s1", since_last=RECHECK)) == []
