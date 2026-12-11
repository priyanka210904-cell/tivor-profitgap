"""Prescribe P0-A: the contracts of sub-steps 10a, 10b and 10c (04 §6.7, §6.7a; 02 §5.5, §5.5b; CLAUDE.md §9.2
items 97, 107, 118-122, 129, 132).

- The four AI submission schemas (`radar.v1`, `solution.v1`, `build_spec.v1`, `forecast_write.v1`): one realistic
  synthetic submission each validates; changed copies are refused (unknown key, a JSON number where prose is
  required, a missing field, a value outside a closed list, a count outside the spec, and the rules a schema can
  say). The general lint (no `number` type, integers only on the allow-list, unknown keys refused) runs over every
  file under schemas/ai/ in development-and-testing/tests/mcp/test_schemas.py.
- Typed numbers in prose: the schema refuses a digit where the spec says "no digit" (and a `pj` placeholder where
  it is not allowed); every other `*_tpl` field is reached by the numeral scan of the submit path (04 §14.3).
- The registry seeds are copied unchanged except for recorded owner changes, and stay `status: draft` until the
  owner approves them (item 129); the three the owner approved on 2026-11-27 say so, with who and when.
- The database: the forecast tables of 02 §5.5b and every column 02 §5.5 names for the Prescribe tables exist
  (column names read from the spec text itself, never from our own migration), every client table forces
  row-level security with its `<table>_client` policy, the API role only reads code-written tables, and the whole
  migration chain applies on a fresh database.

Synthetic data only; every figure is a placeholder.
"""

from __future__ import annotations

import copy
import json
import os
import re
import uuid
from pathlib import Path

import pytest
import yaml

from pg.schemas import bundled, validate

REPO = Path(__file__).resolve().parents[3]
COMMON = {"basis": "Served candidates FND-01 and the metric definitions only.", "model_self_report": "Claude Opus 5.5",
          "canaries_seen": []}
SOLUTION_ID = "6f1c2d3e-0000-4000-8000-000000000001"
IMPACT_ID = "7a2b3c4d-0000-4000-8000-000000000002"
IMPACT_2 = "7a2b3c4d-0000-4000-8000-000000000003"


def _rec(key: str, kinds=(("metric", "customer_collections@FY2025"),), strength: str = "moderate") -> dict:
    return {
        "recommended_option_key": key,
        "strength": strength,
        "reasoning_tpl": "Customer collections of {{m:customer_collections@FY2025}} trail invoiced revenue of "
                         "{{m:revenue_invoiced@FY2025}}.",
        "evidence": [{"kind": k, "ref": r} for k, r in kinds],
        "counter_evidence_tpl": "Some receipts may sit in a second bank account we did not receive.",
        "would_change_if_tpl": "A statement for the second account showing the missing receipts.",
    }


# --- radar.v1 (04 §6.7a.4) ------------------------------------------------------------------------------

RADAR = {
    "items": [{
        "candidate_id": "RC-01", "rule_id": "fc_top_customer_share",
        "headline_tpl": "Your largest customer brings in {{m:top_customer_share@FY2025}} of sales.",
        "figure_ref": "top_customer_share@FY2025", "tag": "DERIVED",
        "why_tpl": "Losing {{p:PK-0031}} would take a large part of the money coming in.",
        "proof": [{"kind": "metric", "ref": "top_customer_share@FY2025"},
                  {"kind": "file_locator", "ref": {"kind": "xlsx", "sheet": "Sales", "cell": "G50"}}],
        "next_step_tpl": "Agree a written contract with {{p:PK-0031}} for the coming year.",
        "owner_role_tpl": "the owner", "is_forecast": "no",
    }],
    "not_chosen": [{"candidate_id": "RC-02", "reason": "covered_by_question",
                    "note_tpl": "The question already asks about late payments."}],
    **COMMON,
}

# --- solution.v1 (04 §6.7a.2) ---------------------------------------------------------------------------


def _solution() -> dict:
    return {
        "solution_id": SOLUTION_ID, "problem_id": "FND-01",
        "options": [{"option_key": "A", "pattern_id": "collections_assistant", "label": "Collections assistant"},
                    {"option_key": "B", "pattern_id": "manual_only", "label": "The plan without software"}],
        "recommendation": _rec("A", (("metric", "days_receivable@FY2025"), ("pattern", "collections_assistant"))),
        "name_tpl": "Collections assistant",
        "tab_tpl": "Customers pay late",
        "kinds": ["software", "ai_assistant"],
        "story": {
            "why_it_keeps_happening": {
                "text_tpl": "Customers take {{m:days_receivable@FY2025}} to pay because reminders go out by hand.",
                "proof": [{"kind": "metric", "ref": "days_receivable@FY2025"}]},
            "cost_of_waiting": {"text_tpl": "Each year this stays the same costs about "
                                            "{{pj:" + SOLUTION_ID + ".cost_of_waiting}} in interest."},
            "without_software": [
                {"text_tpl": "Call the oldest unpaid customers every Monday.", "action_id": "ACT-01"},
                {"text_tpl": "Put the bank details and due date on every invoice.", "action_id": None}],
            "how_it_would_work": {
                "what_it_does_tpl": ["Puts a pay-online link on every invoice.",
                                     "Sends reminders before and after the due date.",
                                     "Gives the accounts lead a morning call list."],
                "before_tpl": "Reminders depend on someone remembering.",
                "after_tpl": "Every invoice gets the same reminders on time."},
            "projection": {
                "formula_set_id": "fs_cash_speed_days",
                "baseline": [{"input_id": "sales_year", "metric_ref": "revenue_invoiced@FY2025"},
                             {"input_id": "days_metric", "metric_ref": "days_receivable@FY2025"}],
                "levers": [{"lever_id": "effect", "range_id": "r_coll_days_smb",
                            "why_this_range_tpl": "Most late invoices are late for paperwork reasons."},
                           {"lever_id": "adoption", "range_id": "ad_25_100_s25_p50_75_100",
                            "why_this_range_tpl": "The owner chooses how many customers get reminders."}]},
            "fair_note_extra_tpl": None,
        },
        "hardware": {"needed": "no", "kinds": []},
        "claims": [{"claim_id": "C-1", "sentence_ref": "story.why_it_keeps_happening.text_tpl:1",
                    "cites": ["days_receivable@FY2025"], "tag": "VERIFIED"}],
    }


def _manual_only() -> dict:
    return {"solution_id": "6f1c2d3e-0000-4000-8000-000000000009", "problem_id": "FND-02",
            "options": [{"option_key": "A", "pattern_id": "manual_only", "label": "The plan without software"}],
            "recommendation": _rec("A"), "name_tpl": None, "kinds": None, "story": None, "hardware": None,
            "claims": []}


SOLUTION = {"solutions": [_solution(), _manual_only()], **COMMON}

# --- build_spec.v1 (04 §6.7a.3) -------------------------------------------------------------------------

BUILD_SPEC = {
    "solution_id": SOLUTION_ID,
    "problem_summary_tpl": "Customers pay late because reminders go out by hand. The business wants every invoice "
                           "followed up on time.",
    "scale_refs": ["revenue_invoiced@FY2025", "invoice_count@FY2025"],
    "what_it_does_tpl": ["Puts a pay-online link on every invoice.", "Sends reminders before and after the due date.",
                         "Gives the accounts lead a morning call list."],
    "users": [{"role_tpl": "Accounts lead", "use_tpl": "Works through the morning call list."}],
    "data_in": [{"system_id": "quickbooks_online", "what_tpl": "Open invoices and payments received."},
                {"system_id": None, "what_tpl": "The customer contact sheet."}],
    "data_out": [{"what_tpl": "Reminder emails", "to_tpl": "Customers with an open invoice"}],
    "integrations": [{"system_id": "quickbooks_online", "direction": "read", "method": "connection",
                      "note_tpl": "Read-only connection to invoices and payments."}],
    "hardware": [],
    "ai_parts": [{"what_tpl": "Drafts the wording of each reminder.",
                  "person_approves_tpl": "The accounts lead approves the wording once before it is used."}],
    "out_of_scope_tpl": ["Chasing customers through lawyers."],
    "builder_questions_tpl": ["Can the reminders run from the client's own email address?"],
    "reuse": {"past_builds": [{"ref": "8b3c4d5e-0000-4000-8000-000000000004",
                               "why_similar_tpl": "Same reminders for a services client."}],
              "components": [{"ref": "cmp_reminder_engine", "how_reused_tpl": "Sends and tracks the reminders."}],
              "none_found": "no"},
    "recommendation": _rec("yes", (("pattern", "collections_assistant"), ("component", "cmp_reminder_engine"),
                                   ("past_build", "8b3c4d5e-0000-4000-8000-000000000004"))),
    **COMMON,
}

# --- forecast_write.v1 (04 §6.7a.6) ---------------------------------------------------------------------

FORECAST = {
    "impacts": [{
        "impact_id": IMPACT_ID, "rule_id": "fi_customer_late_pay",
        "headline_tpl": "Forecast: {{p:PK-0031}} may pass the agreed payment terms by {{fi:" + IMPACT_ID + ".when}}.",
        "why_tpl": "Money tied up beyond the terms would reach {{fi:" + IMPACT_ID + ".size_mid}}.",
        "tag": "ASSUMPTION",
        "proof": [{"kind": "metric", "ref": "party_days_to_pay[pk_0031]@FY2025"}],
        "actions": [{"action_key": IMPACT_ID + ":call_before_due",
                     "text_tpl": "Call {{p:PK-0031}} before each invoice falls due.",
                     "owner_role_tpl": "the accounts team",
                     "recommendation": _rec("act_now", (("metric", "party_days_to_pay[pk_0031]@FY2025"),))}],
        "also_helps": [],
    }],
    "not_chosen_impacts": [{"impact_id": IMPACT_2, "reason": "not_material",
                            "note_tpl": "The amount is small next to the others."}],
    "not_chosen_actions": [{"action_key": IMPACT_ID + ":deposit_upfront", "reason": "conflicts_with_plan",
                            "note_tpl": "The plan keeps the current terms for this customer."}],
    "claims": [{"claim_id": "C-1", "sentence_ref": "impacts[0].why_tpl:1",
                "cites": ["fi:" + IMPACT_ID + ".size_mid"], "tag": "ASSUMPTION"}],
    **COMMON,
}

EXAMPLES = {"ai/radar.v1": RADAR, "ai/solution.v1": SOLUTION, "ai/build_spec.v1": BUILD_SPEC,
            "ai/forecast_write.v1": FORECAST}


# --- the schema files ------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", list(EXAMPLES))
def test_schema_file_exists_with_the_common_fields(name: str) -> None:
    assert (REPO / "schemas" / f"{name}.json").is_file(), name
    schema = bundled(name)
    for field in ("model_self_report", "canaries_seen", "basis", "notes"):
        assert field in schema["properties"], field
    for field in ("model_self_report", "canaries_seen", "basis"):
        assert field in schema["required"], field
    assert schema["properties"]["notes"]["properties"]["injection_suspect"]["enum"] == ["yes", "no"]
    assert schema["additionalProperties"] is False
    assert '"$ref": "urn:' not in json.dumps(schema)                     # self-contained, as the brief shows it


@pytest.mark.parametrize("name, fields", [
    ("ai/radar.v1", ["items", "not_chosen", "basis"]),
    ("ai/solution.v1", ["solutions", "basis"]),
    ("ai/build_spec.v1", ["solution_id", "problem_summary_tpl", "scale_refs", "what_it_does_tpl", "users", "data_in",
                          "data_out", "integrations", "hardware", "ai_parts", "out_of_scope_tpl",
                          "builder_questions_tpl", "reuse", "recommendation", "basis"]),
    ("ai/forecast_write.v1", ["impacts", "not_chosen_impacts", "not_chosen_actions", "claims", "basis"]),
])
def test_top_level_fields_are_exactly_the_contract(name: str, fields: list[str]) -> None:
    """04 §6.7 'Required top-level fields' plus the common fields; notes is the only optional one."""
    schema = bundled(name)
    assert set(schema["properties"]) == {*fields, "model_self_report", "canaries_seen", "notes"}
    assert set(schema["required"]) == {*fields, "model_self_report", "canaries_seen"}


def _item_fields(name: str, *path: str) -> set[str]:
    node = bundled(name)
    for key in path:
        node = node["properties"][key]
        node = node.get("items", node)
    return set(node["properties"])


@pytest.mark.parametrize("name, path, fields", [
    ("ai/radar.v1", ("items",), {"candidate_id", "rule_id", "headline_tpl", "figure_ref", "tag", "why_tpl", "proof",
                                 "next_step_tpl", "owner_role_tpl", "is_forecast"}),
    ("ai/radar.v1", ("not_chosen",), {"candidate_id", "reason", "note_tpl"}),
    ("ai/solution.v1", ("solutions",), {"solution_id", "problem_id", "options", "recommendation", "name_tpl", "tab_tpl", "kinds",
                                        "story", "hardware", "claims"}),
    ("ai/solution.v1", ("solutions", "story"), {"why_it_keeps_happening", "cost_of_waiting", "without_software",
                                                "how_it_would_work", "projection", "fair_note_extra_tpl"}),
    ("ai/solution.v1", ("solutions", "story", "projection"), {"formula_set_id", "baseline", "levers"}),
    ("ai/build_spec.v1", ("reuse",), {"past_builds", "components", "none_found"}),
    ("ai/build_spec.v1", ("integrations",), {"system_id", "direction", "method", "note_tpl"}),
    ("ai/forecast_write.v1", ("impacts",), {"impact_id", "rule_id", "headline_tpl", "why_tpl", "tag", "proof",
                                            "actions", "also_helps"}),
    ("ai/forecast_write.v1", ("impacts", "actions"), {"action_key", "text_tpl", "owner_role_tpl", "recommendation"}),
    ("ai/forecast_write.v1", ("claims",), {"claim_id", "sentence_ref", "cites", "tag"}),
])
def test_item_field_names_match_the_spec(name: str, path: tuple[str, ...], fields: set[str]) -> None:
    assert _item_fields(name, *path) == fields


@pytest.mark.parametrize("name", list(EXAMPLES))
def test_the_worked_example_validates(name: str) -> None:
    assert validate(name, EXAMPLES[name]) == []


def test_empty_radar_and_empty_forecast_are_allowed() -> None:
    """0 to max_items / max_impacts: nothing worth raising is a valid answer."""
    assert validate("ai/radar.v1", {**RADAR, "items": []}) == []
    assert validate("ai/forecast_write.v1", {**FORECAST, "impacts": [], "not_chosen_actions": [], "claims": []}) == []


def test_build_spec_with_nothing_to_reuse_validates() -> None:
    spec = copy.deepcopy(BUILD_SPEC)
    spec["reuse"] = {"past_builds": [], "components": [], "none_found": "yes"}
    spec["recommendation"] = _rec("not_now", (("pattern", "collections_assistant"),), "weak")
    assert validate("ai/build_spec.v1", spec) == []


# --- refused changes --------------------------------------------------------------------------------------

def _refused(name: str, change) -> list[str]:
    bad = copy.deepcopy(EXAMPLES[name])
    change(bad)
    return validate(name, bad)


R0 = lambda p: p["items"][0]  # noqa: E731
S0 = lambda p: p["solutions"][0]  # noqa: E731
I0 = lambda p: p["impacts"][0]  # noqa: E731

RADAR_BAD = {
    "unknown-key": lambda p: R0(p).update(score="7"),
    "json-number-in-prose": lambda p: R0(p).update(why_tpl=12),
    "json-number-figure": lambda p: R0(p).update(figure_ref=1500),
    "no-proof": lambda p: R0(p).update(proof=[]),
    "five-proofs": lambda p: R0(p).update(proof=R0(p)["proof"] * 3),
    "four-items": lambda p: p.update(items=p["items"] * 4),
    "proof-kind-pattern": lambda p: R0(p)["proof"].append({"kind": "pattern", "ref": "collections_assistant"}),
    "tag-letter": lambda p: R0(p).update(tag="D"),
    "is-forecast-bool": lambda p: R0(p).update(is_forecast=False),
    "forecast-not-labelled": lambda p: R0(p).update(is_forecast="yes"),
    "headline-without-placeholder": lambda p: R0(p).update(headline_tpl="Your largest customer matters a lot."),
    "not-chosen-reason": lambda p: p["not_chosen"][0].update(reason="boring"),
    "missing-next-step": lambda p: R0(p).pop("next_step_tpl"),
    "printed-value-typed": lambda p: R0(p)["proof"][0].update(printed_value="41%"),
    "basis-two-lines": lambda p: p.update(basis="one\ntwo"),
}

SOLUTION_BAD = {
    "unknown-key": lambda p: S0(p).update(price_tpl="Ask us"),
    "json-number-in-prose": lambda p: S0(p)["story"]["how_it_would_work"].update(before_tpl=12),
    "digit-in-how-it-works": lambda p: S0(p)["story"]["how_it_would_work"].update(
        after_tpl="Reminders go out within 2 days."),
    "digit-in-what-it-does": lambda p: S0(p)["story"]["how_it_would_work"]["what_it_does_tpl"].append(
        "Saves 40 hours a month."),
    "pj-in-how-it-works": lambda p: S0(p)["story"]["how_it_would_work"].update(
        after_tpl="Customers pay {{pj:" + SOLUTION_ID + ".gain}} sooner."),
    "pj-in-why": lambda p: S0(p)["story"]["why_it_keeps_happening"].update(
        text_tpl="It costs {{pj:" + SOLUTION_ID + ".cost_of_waiting}}."),
    "cost-of-waiting-without-pj": lambda p: S0(p)["story"]["cost_of_waiting"].update(text_tpl="Waiting costs money."),
    "cost-of-waiting-pj-twice": lambda p: S0(p)["story"]["cost_of_waiting"].update(
        text_tpl="{{pj:S.cost_of_waiting}} and again {{pj:S.cost_of_waiting}}."),
    "five-options": lambda p: S0(p).update(options=S0(p)["options"] * 3),
    "option-key-E": lambda p: S0(p)["options"][0].update(option_key="E"),
    "rec-key-not-an-option-letter": lambda p: S0(p)["recommendation"].update(recommended_option_key="yes"),
    "evidence-component": lambda p: S0(p)["recommendation"]["evidence"].append({"kind": "component", "ref": "cmp_x"}),
    "kind-unknown": lambda p: S0(p).update(kinds=["robot"]),
    "kinds-empty": lambda p: S0(p).update(kinds=[]),
    "one-without-software": lambda p: S0(p)["story"].update(without_software=S0(p)["story"]["without_software"][:1]),
    "two-what-it-does": lambda p: S0(p)["story"]["how_it_would_work"].update(
        what_it_does_tpl=S0(p)["story"]["how_it_would_work"]["what_it_does_tpl"][:2]),
    "no-why-proof": lambda p: S0(p)["story"]["why_it_keeps_happening"].update(proof=[]),
    "hardware-no-with-kinds": lambda p: S0(p)["hardware"].update(kinds=["gps"]),
    "hardware-kind-unknown": lambda p: S0(p)["hardware"].update(needed="yes", kinds=["drone"]),
    "tab-too-long": lambda p: S0(p).update(tab_tpl="x" * 41),
    "tab-with-a-digit": lambda p: S0(p).update(tab_tpl="Paid in 45 days"),
    "tab-with-markup": lambda p: S0(p).update(tab_tpl="*Customers* pay late"),
    "tab-with-a-placeholder": lambda p: S0(p).update(tab_tpl="{{p:x}} pays late"),
    "story-null-name-set": lambda p: p["solutions"][1].update(name_tpl="Something"),
    "story-set-hardware-null": lambda p: S0(p).update(hardware=None),
    "bad-metric-ref": lambda p: S0(p)["story"]["projection"]["baseline"][0].update(metric_ref="revenue invoiced"),
    "lever-value-typed": lambda p: S0(p)["story"]["projection"]["levers"][0].update(value="10"),
    "claim-tag-none": lambda p: S0(p)["claims"][0].update(tag="NONE"),
    "no-solutions": lambda p: p.update(solutions=[]),
    "v2-set-aside": lambda p: S0(p).update(set_aside=[]),                    # solution.v2 field, not v1
}

BUILD_BAD = {
    "unknown-key": lambda p: p.update(weeks="6"),
    "cost-field": lambda p: p.update(cost_low="12000"),
    "json-number-in-prose": lambda p: p["users"][0].update(use_tpl=3),
    "digit-in-problem-summary": lambda p: p.update(problem_summary_tpl="Customers pay 45 days late."),
    "two-what-it-does": lambda p: p.update(what_it_does_tpl=p["what_it_does_tpl"][:2]),
    "seven-what-it-does": lambda p: p.update(what_it_does_tpl=p["what_it_does_tpl"] * 3),
    "seven-scale-refs": lambda p: p.update(scale_refs=["revenue_invoiced@FY2025"] * 7),
    "no-users": lambda p: p.update(users=[]),
    "no-builder-question": lambda p: p.update(builder_questions_tpl=[]),
    "direction-both": lambda p: p["integrations"][0].update(direction="both"),
    "method-api": lambda p: p["integrations"][0].update(method="api"),
    "hardware-kind-unknown": lambda p: p.update(hardware=[{"kind": "drone", "what_tpl": "Flies."}]),
    "empty-person-approves": lambda p: p["ai_parts"][0].update(person_approves_tpl=""),
    "none-found-yes-with-reuse": lambda p: p["reuse"].update(none_found="yes"),
    "none-found-no-without-reuse": lambda p: p.update(reuse={"past_builds": [], "components": [], "none_found": "no"}),
    "rec-partner": lambda p: p["recommendation"].update(recommended_option_key="partner"),
    "evidence-file-locator": lambda p: p["recommendation"]["evidence"].append(
        {"kind": "file_locator", "ref": {"kind": "xlsx", "sheet": "Sales", "cell": "B2"}}),
    "missing-reuse": lambda p: p.pop("reuse"),
}

FORECAST_BAD = {
    "unknown-key": lambda p: I0(p).update(likelihood="likely"),
    "json-number-in-prose": lambda p: I0(p)["actions"][0].update(text_tpl=5),
    "tag-verified": lambda p: I0(p).update(tag="VERIFIED"),
    "headline-without-fi": lambda p: I0(p).update(headline_tpl="Forecast: a customer may pay later."),
    "no-forecast-word": lambda p: I0(p).update(
        headline_tpl="{{p:PK-0031}} may pass the terms by {{fi:" + IMPACT_ID + ".when}}."),
    "four-impacts": lambda p: p.update(impacts=p["impacts"] * 4),
    "four-actions": lambda p: I0(p).update(actions=I0(p)["actions"] * 4),
    "rec-key-not-act-now": lambda p: I0(p)["actions"][0]["recommendation"].update(recommended_option_key="A"),
    "evidence-pattern": lambda p: I0(p)["actions"][0]["recommendation"]["evidence"].append(
        {"kind": "pattern", "ref": "collections_assistant"}),
    "proof-kind-past-build": lambda p: I0(p)["proof"].append({"kind": "past_build", "ref": "x"}),
    "not-chosen-reason": lambda p: p["not_chosen_impacts"][0].update(reason="not_doable_now"),
    "action-reason": lambda p: p["not_chosen_actions"][0].update(reason="not_material"),
    "date-field": lambda p: I0(p)["actions"][0].update(by="2026-05-31"),
    "range-field": lambda p: I0(p).update(low="680000"),
    "missing-claims": lambda p: p.pop("claims"),
    "sentence-ref-no-number": lambda p: p["claims"][0].update(sentence_ref="impacts[0].why_tpl"),
}


@pytest.mark.parametrize("name, change", [
    *[pytest.param("ai/radar.v1", f, id=f"radar-{k}") for k, f in RADAR_BAD.items()],
    *[pytest.param("ai/solution.v1", f, id=f"solution-{k}") for k, f in SOLUTION_BAD.items()],
    *[pytest.param("ai/build_spec.v1", f, id=f"build_spec-{k}") for k, f in BUILD_BAD.items()],
    *[pytest.param("ai/forecast_write.v1", f, id=f"forecast-{k}") for k, f in FORECAST_BAD.items()],
])
def test_bad_submissions_are_refused(name: str, change) -> None:
    assert _refused(name, change)


def test_a_forecast_radar_item_labelled_in_the_why_line_validates() -> None:
    good = copy.deepcopy(RADAR)
    good["items"][0].update(is_forecast="yes", why_tpl="On this forecast the share keeps rising.")
    assert validate("ai/radar.v1", good) == []


def test_forecast_word_may_sit_in_the_why_line() -> None:
    good = copy.deepcopy(FORECAST)
    good["impacts"][0].update(headline_tpl="{{p:PK-0031}} may pass the terms by {{fi:" + IMPACT_ID + ".when}}.",
                              why_tpl="On our forecast the money tied up reaches {{fi:" + IMPACT_ID + ".size_mid}}.")
    assert validate("ai/forecast_write.v1", good) == []


# --- typed numbers in prose: the numeral scan reaches every *_tpl ----------------------------------------

def _tpl_paths(node, path=()):
    """Every (path, key) of a string written as prose: a *_tpl key, or an item of a *_tpl list."""
    if isinstance(node, dict):
        for k, v in node.items():
            if k.endswith("_tpl") and isinstance(v, str):
                yield (*path, k)
            elif k.endswith("_tpl") and isinstance(v, list):
                for i, item in enumerate(v):
                    if isinstance(item, str):
                        yield (*path, k, i)
            else:
                yield from _tpl_paths(v, (*path, k))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _tpl_paths(v, (*path, i))


def _set(node, path, value):
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value


@pytest.mark.parametrize("name", list(EXAMPLES))
def test_numeral_scan_finds_nothing_in_the_examples_and_a_typed_number_in_every_prose_field(name: str) -> None:
    from services.mcp.submit import scan_prose

    example = EXAMPLES[name]
    assert scan_prose(10, example, ("*",)) == []
    paths = list(_tpl_paths(example))
    assert len(paths) >= 5
    for path in paths:
        bad = copy.deepcopy(example)
        _set(bad, path, "It would save 45,000 a year.")
        assert scan_prose(10, bad, ("*",)), f"numeral scan missed {path}"


# --- registry seeds (item 129) -----------------------------------------------------------------------------

REGISTRIES = ["radar_rules", "solution_patterns", "projections", "forecast_rules"]


APPROVAL_KEYS = ("status", "approved_by", "approved_at", "owner_changes")
OWNER_ANSWERS = [REPO / "build" / "notes" / "registry-review-playbook-2026-11-27.md",
                 REPO / "build" / "notes" / "registry-review-labels-2026-11-27.md",
                 REPO / "build" / "notes" / "registry-review-solution-patterns-2026-12-01.md",   # owner, decision 1
                 REPO / "build" / "notes" / "registry-review-2026-12-02.md",                    # owner, lb-1202 / rr-1202
                 REPO / "build" / "notes" / "registry-review-lever-labels-2026-12-01.md"]       # owner, B1a / B2a


def _drop(doc, path: str) -> bool:
    """Remove one dotted path from a loaded registry; False when it is not there (a key added or removed by the
    change exists on one side only). A list step names an item by its `id`."""
    node, parts = doc, path.split(".")
    for i, part in enumerate(parts):
        last = i == len(parts) - 1
        if isinstance(node, list):
            idx = next((k for k, it in enumerate(node) if isinstance(it, dict) and it.get("id") == part), None)
            if idx is None:
                return False
            if last:
                node.pop(idx)
                return True
            node = node[idx]
        else:
            if not isinstance(node, dict) or part not in node:
                return False
            if last:
                node.pop(part)
                return True
            node = node[part]
    return False


def _seed_check(copied: Path, draft: Path) -> list[str]:
    """The registry equals its seed except the paths its `owner_changes` record (owner, 2026-11-27); an unrecorded
    change fails. Status: draft, or approved with approved_by and approved_at."""
    if copied.read_bytes() == draft.read_bytes():
        return []
    reg = yaml.safe_load(copied.read_text(encoding="utf-8"))
    seed = yaml.safe_load(draft.read_text(encoding="utf-8"))
    changes = reg.get("owner_changes") or []
    problems = [] if changes else ["differs from its seed with no owner_changes recorded"]
    answers = "".join(p.read_text(encoding="utf-8") for p in OWNER_ANSWERS if p.is_file())
    for ch in changes:
        if not {"date", "decision", "what", "paths"} <= set(ch) or not ch["paths"]:
            problems.append(f"owner change {ch!r} needs date, decision, what and paths")
            continue
        if f"| {ch['decision']} |" not in answers:
            problems.append(f"decision {ch['decision']!r} is not among the recorded owner answers")
        for path in ch["paths"]:
            if not (_drop(reg, path) | _drop(seed, path)):
                problems.append(f"owner change path {path!r} is in neither the file nor its seed")
    for key in APPROVAL_KEYS:
        reg.pop(key, None)
        seed.pop(key, None)
    if reg != seed:
        problems.append("differs from its seed outside the recorded owner_changes paths")
    return problems


@pytest.mark.parametrize("name", REGISTRIES)
def test_registry_seed_is_copied_unchanged_and_stays_draft(name: str) -> None:
    """Item 129: the registry starts as an exact copy of its seed. Changes the owner decided are allowed only where
    the file records them (owner, 2026-11-27); approval needs who and when."""
    copied = REPO / "registry" / f"{name}.yaml"
    draft = REPO / "build" / "registry-drafts" / f"{name}.yaml"
    assert copied.is_file(), copied
    assert _seed_check(copied, draft) == []
    reg = yaml.safe_load(copied.read_text(encoding="utf-8"))
    assert reg["status"] in ("draft", "approved")
    if reg["status"] == "approved":
        assert reg.get("approved_by") and reg.get("approved_at")


def test_an_unrecorded_registry_change_fails_the_seed_check(tmp_path: Path) -> None:
    draft = REPO / "build" / "registry-drafts" / "projections.yaml"
    seed = yaml.safe_load(draft.read_text(encoding="utf-8"))
    changed = json.loads(json.dumps(seed))
    changed["standard_tail"][0]["label"] = "Changed by nobody"
    (tmp_path / "a.yaml").write_text(yaml.safe_dump(changed), encoding="utf-8")
    assert _seed_check(tmp_path / "a.yaml", draft) == ["differs from its seed with no owner_changes recorded",
                                                       "differs from its seed outside the recorded owner_changes paths"]
    next(o for o in changed["standard_tail"] if o["id"] == "payback")["internal"] = True   # the recorded change
    changed["owner_changes"] = [{"date": "2026-11-27", "decision": "3c", "what": "x",
                                 "paths": ["standard_tail.payback.internal"]}]
    (tmp_path / "b.yaml").write_text(yaml.safe_dump(changed), encoding="utf-8")
    assert _seed_check(tmp_path / "b.yaml", draft) == ["differs from its seed outside the recorded owner_changes paths"]
    changed["owner_changes"][0]["decision"] = "9z"
    (tmp_path / "c.yaml").write_text(yaml.safe_dump(changed), encoding="utf-8")
    assert "decision '9z' is not among the recorded owner answers" in _seed_check(tmp_path / "c.yaml", draft)


# --- database (02 §5.5, §5.5b) ------------------------------------------------------------------------------

SPEC_02 = (REPO / "build" / "02-ARCHITECTURE.md").read_text(encoding="utf-8")
FORECAST_TABLES = ["forecasts", "forecast_backtests", "forecast_impacts", "forecast_actions", "forecast_checks"]
PRESCRIBE_TABLES = ["recommendations", "recommendation_evidence", "radar_items", "solutions", "projections",
                    "build_checks", "followups", "opportunities"]


def _split_top_level(body: str) -> list[str]:
    parts, depth, cur = [], 0, []
    for ch in body:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur))
    return parts


def spec_columns(table: str) -> list[str]:
    """Column names of `CREATE TABLE <table> (...)` in 02, comments removed, constraints skipped."""
    match = re.search(rf"CREATE TABLE {table} \((.*?)\n\);", SPEC_02, re.S)
    assert match, f"02 has no CREATE TABLE {table}"
    body = "\n".join(line.split("--", 1)[0] for line in match.group(1).splitlines())
    cols = []
    for part in _split_top_level(body):
        part = part.strip()
        if not part or re.match(r"(CHECK|UNIQUE|PRIMARY KEY|FOREIGN KEY|CONSTRAINT)\b", part):
            continue
        cols.append(part.split()[0])
    return cols


def test_the_spec_parser_reads_multi_column_lines() -> None:
    cols = spec_columns("forecasts")
    assert {"basis_from", "basis_to", "track_h1_held", "track_h1_tested", "typical_miss", "mase", "miss_share",
            "bias", "engine_a_sha", "engine_b_sha", "test_origins"} <= set(cols)
    assert "CHECK" not in cols


def _db_columns(conn, table: str) -> dict[str, str]:
    rows = conn.execute("""SELECT column_name, data_type FROM information_schema.columns
                            WHERE table_schema = 'public' AND table_name = %s""", (table,)).fetchall()
    return dict(rows)


@pytest.mark.parametrize("table", FORECAST_TABLES + PRESCRIBE_TABLES)
def test_every_spec_column_exists(table: str) -> None:
    from pg.db.connect import connect

    with connect() as conn:
        have = _db_columns(conn, table)
    missing = [c for c in spec_columns(table) if c not in have]
    assert have, f"table {table} does not exist"
    assert missing == [], f"{table}: columns in 02 but not in the database: {missing}"
    assert not {t for t in have.values() if t in ("real", "double precision")}, f"{table}: a float column"


@pytest.mark.parametrize("table", FORECAST_TABLES + PRESCRIBE_TABLES)
def test_every_prescribe_table_forces_rls_with_its_client_policy(table: str) -> None:
    from pg.db.connect import connect

    with connect() as conn:
        rls, forced = conn.execute("SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = %s "
                                   "AND relnamespace = 'public'::regnamespace", (table,)).fetchone()
        policy = conn.execute("SELECT qual, with_check FROM pg_policies WHERE tablename = %s AND policyname = %s",
                              (table, f"{table}_client")).fetchone()
    assert rls and forced, table
    assert policy and "can_see_client(client_id)" in policy[0] and "can_see_client(client_id)" in policy[1], table


@pytest.mark.parametrize("table", FORECAST_TABLES)
def test_api_role_only_reads_the_code_written_forecast_tables(table: str) -> None:
    from pg.db.connect import connect

    with connect() as conn:
        rights = {p: conn.execute("SELECT has_table_privilege('tivor_api', %s, %s)", (table, p)).fetchone()[0]
                  for p in ("SELECT", "INSERT", "UPDATE", "DELETE")}
    assert rights == {"SELECT": True, "INSERT": False, "UPDATE": False, "DELETE": False}


@pytest.mark.parametrize("table, column, values", [
    ("recommendations", "subject_type", ["forecast_impact", "forecast_action", "solution", "build_check", "question"]),
    ("tasks", "kind", ["forecast_write", "forecast_test", "radar", "analyse"]),
    ("slices", "kind", ["forecast_candidates", "forecast_rendered", "fact_sheet"]),
    ("human_decisions", "kind", ["skip_forecast", "show_forecasts_only", "release_for_analysis"]),
    ("client_facts", "kind", ["known_event", "planned_change", "business_change", "safety_floor", "credit_terms",
                              "facility", "owner_fact"]),
])
def test_closed_lists_gain_the_forecast_values(table: str, column: str, values: list[str]) -> None:
    """02 §5.5b 'Additive changes to existing tables and lists' (15 §14.6): each list keeps its old values."""
    from pg.db.connect import connect

    with connect() as conn:
        defs = [r[0] for r in conn.execute(
            """SELECT pg_get_constraintdef(c.oid) FROM pg_constraint c
                JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey)
               WHERE c.conrelid = %s::regclass AND c.contype = 'c' AND a.attname = %s""", (table, column))]
    listing = [d for d in defs if "ANY" in d or " IN " in d]
    assert listing, f"no closed list on {table}.{column}"
    for value in values:
        assert any(f"'{value}'" in d for d in listing), f"{table}.{column} lacks {value}"


def test_sub_step_c_is_allowed_only_on_step_10() -> None:
    """15 §14.6: job_steps.sub_step += 10c (10a, 10b, 12b unchanged)."""
    from pg.db.connect import connect

    with connect() as conn:
        defs = " ".join(r[0] for r in conn.execute(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid = 'job_steps'::regclass "
            "AND contype = 'c' AND pg_get_constraintdef(oid) LIKE '%%sub_step%%'"))
    assert defs.count("'c'") >= 2              # the column list and the step rule both name it
    assert re.search(r"step_no = 10\)? AND .*'c'", defs), defs


def test_forecast_rows_respect_the_spec_checks() -> None:
    """A forecast without the two engines agreeing, or a cant_forecast without its reason, is refused (G-F9, FP6)."""
    import psycopg

    from pg.db.connect import connect

    with connect() as conn:
        row = conn.execute("SELECT j.id, j.client_id FROM jobs j LIMIT 1").fetchone()
        if row is None:
            pytest.skip("no job row to hang a synthetic forecast on")
        base = dict(job_id=row[0], client_id=row[1], efm_version=1, registry_sha="sha", series_id="fc_test_series",
                    grain="month", basis_from="M2024-01", basis_to="M2025-12")
        sql = """INSERT INTO forecasts (job_id, client_id, efm_version, registry_sha, series_id, grain, status,
                                        basis_from, basis_to, cant_reason, fix_needed_enc, engine_a_sha, engine_b_sha)
                 VALUES (%(job_id)s, %(client_id)s, %(efm_version)s, %(registry_sha)s, %(series_id)s, %(grain)s,
                         %(status)s, %(basis_from)s, %(basis_to)s, %(cant_reason)s, %(fix)s, %(a)s, %(b)s)"""
        for extra in ({"status": "cant_forecast", "cant_reason": "short_history", "fix": b"x", "a": "1", "b": "2"},
                      {"status": "cant_forecast", "cant_reason": None, "fix": None, "a": "1", "b": "1"},
                      {"status": "forecast", "cant_reason": None, "fix": None, "a": "1", "b": "1"}):
            with pytest.raises(psycopg.errors.CheckViolation):
                with conn.transaction():
                    conn.execute(sql, {**base, **extra})
        conn.execute(sql, {**base, "status": "cant_forecast", "cant_reason": "short_history", "fix": b"x",
                           "a": "1", "b": "1"})
        assert conn.execute("SELECT count(*) FROM forecasts WHERE series_id = 'fc_test_series'").fetchone()[0] == 1
        conn.rollback()                                                       # nothing is kept


def test_the_migration_chain_applies_on_a_fresh_database(monkeypatch) -> None:
    """Scratch database: every migration from 0000 applies, the forecast tables exist, then it is dropped."""
    import psycopg

    from pg.db import migrate as migrate_mod

    url = os.environ["DATABASE_URL"]
    scratch = f"tivor_scratch_{uuid.uuid4().hex[:10]}"
    base, _, _ = url.rpartition("/")
    scratch_url = f"{base}/{scratch}"
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{scratch}"')
    try:
        monkeypatch.setenv("DATABASE_URL", scratch_url)
        applied = migrate_mod.migrate()
        assert applied[0].startswith("0000_") and "0023_prescribe.sql" in applied
        assert migrate_mod.migrate() == []                                    # once only
        with psycopg.connect(scratch_url) as conn:
            for table in FORECAST_TABLES:
                assert _db_columns(conn, table), table
    finally:
        monkeypatch.setenv("DATABASE_URL", url)
        with psycopg.connect(url, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{scratch}" WITH (FORCE)')


@pytest.mark.parametrize("change", [lambda i: i.pop("tab_tpl"), lambda i: i.update(tab_tpl=None)])
def test_the_tab_is_optional_for_a_recommended_solution(change) -> None:         # add-only contract; owner, 2026-11-25
    payload = copy.deepcopy(SOLUTION)
    change(payload["solutions"][0])
    assert validate("ai/solution.v1", payload) == []


def test_the_registries_the_owner_approved_on_2026_11_27_say_so_and_the_rest_stay_draft() -> None:
    """Owner answers 1a-1b, 3a-3c, 4a-4b (build/notes/registry-review-playbook-2026-11-27.md) approve these three in
    full; labels.yaml, which waited on 5d, was confirmed approved on 2026-12-02 (lb-1202). solution_patterns.yaml waited (2e in part, 2d bands)
    until the owner approved it on 2026-12-01 (decision 1, build/notes/registry-review-solution-patterns-2026-12-01.md:
    the file and the 15 patterns that can match today; the other patterns stay draft)."""
    def read(name):
        return yaml.safe_load((REPO / "registry" / f"{name}.yaml").read_text(encoding="utf-8"))
    for name in ("radar_rules", "projections", "forecast_rules"):
        reg = read(name)
        assert (reg["status"], reg["approved_by"], str(reg["approved_at"])) == ("approved", "owner", "2026-11-27"), name
    assert read("labels")["status"] == "approved"                 # owner, confirmed 2026-12-02 (lb-1202)
    sp = read("solution_patterns")
    assert (sp["status"], sp["approved_by"], str(sp["approved_at"])) == ("approved", "owner", "2026-12-01")
    states = [p.get("status") for p in sp["patterns"].values()] if isinstance(sp["patterns"], dict) else \
        [p.get("status") for p in sp["patterns"]]
    assert states.count("approved") == 15 and set(states) == {"approved", "draft"}
