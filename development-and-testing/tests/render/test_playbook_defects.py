"""Planted-defect regression suite for the step-12 writer gate (Task B, corrected in Task B2; runner:
tests/render/playbook_defects.py, fixtures: tests/fixtures/playbook/defects/ and, for tester-only cases,
tests/fixtures/replay/write_test/). Run by `make test-mutation`.

- The baseline draft must pass the gate (M-00, 06 §6.5): a hard failure.
- Every defect names exactly one pack identifier of the right kind: a refusal reason (02 §19.4), a tester finding
  kind (04 §6.7 / SCHEMAS §11.4 closed lists) or a final-check id (04 §15). `no_pack_code` only where none exists.
- The writer gate runs on a seeded job in the test database (C12): the slices `_section_spec` serves, not "none".
- Every defect is reported: PASS when current code catches it with the identifier the pack names; XFAIL (with the
  reason) when it is missed or caught only by another check. An xfail is a known gap reported, never a weakened test.
- Tester-only cases are replayed tester submissions; until the attended run AT-6.9 exists they report
  `BLOCKED: attended run not done` (CLAUDE.md §9.2 item 68), never PASS.
Synthetic data only.
"""

from __future__ import annotations

import pytest

from tests.render import playbook_defects as P

MANIFEST = P.manifest()

# The closed lists the manifest may draw from (02 §19.4; 04 §6.7 + second-request kinds; SCHEMAS §11.4; 04 §15).
REFUSAL_REASONS = {"SCHEMA", "NUMERAL_SCAN", "LOCATOR_MISMATCH", "IDEMPOTENCY_KEY_REUSED", "EVIDENCE_UNCONFIRMED",
                   "COVERAGE_INCOMPLETE", "SOLUTION_NOT_TESTED", "ASSUMPTION_IN_HEADLINE", "INTERNAL_ID_IN_TEXT",
                   "OPEN_READING_AS_FACT", "ABSENCE_CLAIM_FALSE", "INPUTS_NOT_READY"}
TESTER_KINDS = {"value", "date", "direction", "scale", "fake_record", "missing_record", "swap", "text", "flag",
                "control", "label", "layout", "wording", "same_value_mismatch", "leading_wording", "missing_effect",
                "unsupported_claim", "lost_caveat", "recommendation_unsupported", "recommendation_not_strongest",
                "counter_evidence_missing", "options_not_neutral",
                "question_not_answered", "module_order", "selling_out_of_place", "story_rule",
                "unregistered_projection", "unsourced_assumption", "overclaim", "staff_wording", "proactive_rule",
                "absence_claim_false", "missing_target_or_date", "vague_noun", "unlabelled_assumption",
                "assumption_in_headline", "period_mismatch", "open_reading_as_fact", "internal_id_in_text",
                "failed_solution_shown", "option_missing", "alternative_cause_missing"}
CHECK_IDS = ({f"O{n}" for n in range(1, 11)} | {"N-1"} | {f"S-{n}" for n in range(1, 9)}
             | {f"G6-{n}" for n in range(1, 7)})
CLOSED = {"refusal_reason": REFUSAL_REASONS, "tester_finding_kind": TESTER_KINDS, "check_id": CHECK_IDS}

EXPECTED_DEFECTS = {"d01_typed_figure", "d03a_superlative_no_cites",
                    "d04_dropped_caveat", "d05a_same_figure_two_strings", "d05b_money_token_no_placeholder",
                    "d06_selling_in_sections_1_to_11", "d07_internal_id_in_text", "d08_unredacted_account_number",
                    "d09_direction_contradicts_numbers", "d10_cites_unknown_finding", "d11_cites_withdrawn_finding",
                    "d12_section9_target_not_from_code", "d13_cites_not_measurable_metric",
                    # Task E1b: synonyms, size words, target edge cases, a received item cited as missing
                    "d14_increased_without_cites", "d15_declined_contradicts_numbers",
                    "d16_dropped_contradicts_numbers", "d17_jumped_contradicts_numbers", "d18_peak_without_cites",
                    "d19_best_ever_without_cites", "d20_sales_doubled", "d21_a_third_of_the_cost",
                    "d22_target_figure_before_word", "d23_target_two_figures_mislabelled",
                    "d24_received_item_cited_as_missing",
                    # Task E1c: from → to order
                    "d25_rose_from_higher_to_lower",
                    # Task C2: account numbers (known numbers masked whatever the grouping; backstop reports S-5)
                    "d26_grouped_account_number", "d27_mobile_number_not_masked", "d28_known_8_digit_account",
                    # Task E2: an action shows another action's target
                    "d29_target_of_another_action",
                    # Task E2: a profit section without the owner's own P/L (R-103)
                    "d30_profit_without_owner_formula"}
ACCOUNT_DEFECTS = ("d26_grouped_account_number", "d27_mobile_number_not_masked", "d28_known_8_digit_account")
# Known misses: none since Task E1c (d17–d19 are caught by the draft words of writer_rules.yaml, Q-E1b-2).
KNOWN_MISSES: set[str] = set()
EXPECTED_TESTER_CASES = {"d02_conflicting_targets_tester", "d03b_superlative_tester"}
NO_PACK_CODE: set[str] = set()     # d09 had none (Task B3); Task E1 gives it the Q-B3-2 default reason
# Defects whose reason is a writer_rules.yaml default (Task E1): the manifest must follow the registry.
REGISTRY_REASON = {"d03a_superlative_no_cites": "direction", "d09_direction_contradicts_numbers": "direction",
                   "d10_cites_unknown_finding": "claim_cite", "d11_cites_withdrawn_finding": "claim_cite",
                   "d12_section9_target_not_from_code": "section9_target",
                   "d13_cites_not_measurable_metric": "claim_cite",
                   "d14_increased_without_cites": "direction", "d15_declined_contradicts_numbers": "direction",
                   "d16_dropped_contradicts_numbers": "direction", "d17_jumped_contradicts_numbers": "direction",
                   "d18_peak_without_cites": "direction", "d19_best_ever_without_cites": "direction",
                   "d22_target_figure_before_word": "section9_target",
                   "d23_target_two_figures_mislabelled": "section9_target",
                   "d25_rose_from_higher_to_lower": "direction"}


@pytest.fixture(scope="module")
def result():
    res = P.run()
    P.write(res)
    return res


def test_m00_baseline_passes_the_gate(result):
    assert result["baseline_clean"], result["baseline_failures"]


def test_manifest_lists_each_defect_once():
    assert sorted(d["id"] for d in MANIFEST["defects"]) == sorted(EXPECTED_DEFECTS)
    assert sorted(t["id"] for t in MANIFEST["tester_cases"]) == sorted(EXPECTED_TESTER_CASES)


@pytest.mark.parametrize("entry", MANIFEST["defects"] + MANIFEST["tester_cases"], ids=lambda e: e["id"])
def test_manifest_uses_pack_identifiers_only(entry):
    allowed = {"id", "file", "lesson", "stage", "pack_id", "no_pack_code", "see_also", "note", "waits_for",
               "expect"}                         # Task C3: expect = "signoff_item" (a non-blocking S-5 item)
    assert set(entry) <= allowed, set(entry) - allowed
    if entry["no_pack_code"]:
        assert entry["pack_id"] is None, entry["id"]
    else:
        pid = entry["pack_id"]
        assert set(pid) == {"type", "value"}, entry["id"]
        assert pid["value"] in CLOSED[pid["type"]], entry["id"]
    for ref in entry.get("see_also") or []:
        assert ref["value"] in CLOSED[ref["type"]], (entry["id"], ref)
    assert entry["stage"] in {"writer", "rendered", "tester"}


@pytest.mark.parametrize("entry", MANIFEST["defects"], ids=lambda e: e["id"])
def test_every_patch_changes_its_input(entry):
    assert P.planted_changes(entry), entry["id"]


def test_no_pack_code_only_where_the_pack_names_none():
    assert {d["id"] for d in MANIFEST["defects"] + MANIFEST["tester_cases"] if d["no_pack_code"]} == NO_PACK_CODE


def test_manifest_follows_the_writer_rules_registry():
    from pg.render.lints import writer_rules

    reasons = writer_rules()["reasons"]
    by_id = {d["id"]: d for d in MANIFEST["defects"]}
    for did, rule in REGISTRY_REASON.items():
        assert by_id[did]["pack_id"] == {"type": "refusal_reason", "value": reasons[rule]}, did


def test_withdrawn_finding_is_not_served_and_unknown_id_does_not_exist():
    """d10 / d11 test what they claim: F9 exists nowhere; F2 was withdrawn and is not in the served findings."""
    sw = P.load(MANIFEST["baseline"])["served_world"]
    served = {f["finding_id"] for f in sw["findings"]}
    withdrawn = {f["finding_id"] for f in sw["withdrawn_findings"]}
    assert "F9" not in served | withdrawn
    assert "F2" in withdrawn and "F2" not in served
    chain = P.served_inputs("s3")[0][1]
    assert "F1 |" in chain and "F2 |" not in chain


@pytest.mark.parametrize("defect_id", ACCOUNT_DEFECTS)
def test_account_defect_output_is_masked_only_when_the_job_knows_the_account(defect_id):
    """Task C2: the client render of the patched section masks the job's known accounts (any grouping, 8 digits
    too) and leaves a mobile number as printed, reported as S-5 instead of masked silently."""
    import pg.render as R

    entry = next(d for d in MANIFEST["defects"] if d["id"] == defect_id)
    defect = P.load(entry["file"])
    draft = P.apply(P.load(MANIFEST["baseline"]), defect)
    world = P._world(draft)
    md = draft["sections"]["s11"]["markdown_with_placeholders"]
    filled = R.fill_section(md, R.RenderContext(world.job, "s11", "client"))
    want = defect["expect_output"]
    assert want["shows"] in filled.text
    if want["masked"]:
        assert want["hides"] not in filled.text
        assert "account_number" not in [p.kind for p in filled.problems]
    else:                                    # Task C3: not masked, not a failure; a "Things to look at" item
        assert "account_number" not in [p.kind for p in filled.problems]
        from pg.render import redact as RD

        assert [i["check_id"] for i in RD.signoff_items(filled.text, "s11", world.job.account_numbers)] == ["S-5"]


def test_d27_does_not_block_and_lists_a_sign_off_item(result):
    """Task C3: the mobile number makes no gate failure; the step-12 sign-off items list it under S-5."""
    d = next(x for x in result["defects"] if x["id"] == "d27_mobile_number_not_masked")
    assert d["expect"] == "signoff_item" and d["outcome"] == P.CAUGHT
    assert d["checks"] == [] and d["reasons"] == [] and d["signoff"] == ["S-5"]
    for did in ("d26_grouped_account_number", "d28_known_8_digit_account"):
        x = next(y for y in result["defects"] if y["id"] == did)
        assert x["outcome"] == P.CAUGHT and "S-5" in x["checks"] and x["signoff"] == [], did


def test_g6_2_cases_split_as_the_pack_defines_them():
    by_id = {d["id"]: d for d in MANIFEST["defects"]}
    for did in ("d05a_same_figure_two_strings", "d05b_money_token_no_placeholder"):
        assert by_id[did]["pack_id"] == {"type": "check_id", "value": "G6-2"}
        assert by_id[did]["stage"] == "rendered"


def test_writer_is_served_the_fixture_jobs_inputs():
    """Task B2 item 5, C12: the seeded job's task rows answer "which inputs was this writer served?" with the
    slices `_section_spec` serves (claims package, fact sheet, the absences of Task E1c, task line), built by the production text
    builders."""
    served = P.served_inputs("s1")
    assert len(served) == 4
    kinds = [k for k, _ in served]
    assert kinds == ["claims_package", "fact_sheet", "claims_package", "claims_package"]
    chain, facts, absences, task = (t for _, t in served)
    # D154 default: the Not received line and the record field names, as write_test receives them
    assert "Not received (cite as nr:<item_id>" in absences and "nr:payroll_register | payroll register records"         in absences
    assert "nr:bank_statement" not in absences and "bank_statement: " in absences and "Record schema" in absences
    assert "Caveats a person required" in chain and "Metric catalogue" in chain
    assert "Client facts on file" in facts
    assert task.startswith("Your section: s1")


def test_each_section_is_served_the_outline_of_the_sections_before_it():
    """C12: as in production, a later section's task line carries the outline of the finished ones."""
    assert "(none yet)" in P.served_inputs("s1")[-1][1]
    line = P.served_inputs("s3")[-1][1]
    assert "- s1: " in line and "- s2: " in line and "- s4: " not in line


def test_the_seeded_job_serves_the_client_facts_and_leaves_nothing_behind():
    from pg.db.connect import connect

    draft = P.load(P.manifest()["baseline"])
    draft["served_world"]["client_facts"] = [{"fact_code": "F-9001", "kind": "goal", "subject": "synthetic goal"}]
    with P._served(draft) as (job, _world, _states):
        job_id, client_id = job.job_id, job.client_id
    assert "F-9001 | goal | synthetic goal" in P.served_inputs("s1", draft)[1][1]
    with connect() as conn:
        for table, col, val in (("jobs", "id", job_id), ("clients", "id", client_id), ("tasks", "job_id", job_id),
                                ("slices", "job_id", job_id), ("client_facts", "client_id", client_id)):
            assert conn.execute(f"SELECT count(*) FROM {table} WHERE {col} = %s", (val,)).fetchone()[0] == 0, table


def test_known_misses_are_exactly_the_listed_ones(result):
    """Every Task E1b defect is caught with its named reason except the known misses, which are reported (never
    hidden) with the reason recorded in the manifest note."""
    e1b = {d for d in EXPECTED_DEFECTS if d[:3] in {f"d{n}" for n in range(14, 26)}}
    by_id = {d["id"]: d for d in result["defects"]}
    assert {d for d in e1b if by_id[d]["outcome"] != P.CAUGHT} == KNOWN_MISSES
    for d in KNOWN_MISSES:
        assert by_id[d]["outcome"] == P.MISSED and "KNOWN MISS" in by_id[d]["why_missed"], d


def test_defect_is_reported(result):
    assert {d["id"] for d in result["defects"]} == EXPECTED_DEFECTS
    assert all(d["outcome"] in {P.CAUGHT, P.CAUGHT_OTHER, P.MISSED} for d in result["defects"])


@pytest.mark.parametrize("defect_id", sorted(EXPECTED_DEFECTS))
def test_defect_is_caught(result, defect_id):
    d = next(x for x in result["defects"] if x["id"] == defect_id)
    if d["outcome"] != P.CAUGHT:
        pid = d["pack_id"] or {"type": "no_pack_code", "value": "-"}
        pytest.xfail(f"{d['outcome']}: pack {pid['type']} {pid['value']}; fired: "
                     f"{', '.join(d['reasons'] + d['kinds']) or 'nothing'}"
                     + (f" ({d['why_missed']})" if d.get("why_missed") else ""))


@pytest.mark.parametrize("case_id", sorted(EXPECTED_TESTER_CASES))
def test_tester_case_replay(case_id):
    case = P.tester_case(case_id)
    assert case["status"] == "pending" and case["waits_for"] == "AT-6.9"
    assert case["expected_finding"]["kind"] in TESTER_KINDS
    assert P.apply(P.load(MANIFEST["baseline"]), case) != P.load(MANIFEST["baseline"])
    if not P.attended_evidence("AT-6.9") or case.get("tester_submission") is None:
        pytest.skip("BLOCKED: attended run not done (AT-6.9; no development-and-testing/test-results/attended/"
                    "AT-6.9.json and no replayed tester submission)")
    kinds = {f["kind"] for f in case["tester_submission"].get("findings") or []}
    assert case["expected_finding"]["kind"] in kinds
