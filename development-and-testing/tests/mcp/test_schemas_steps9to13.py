"""The AI submission schemas of steps 9-13 (04 §6.7; SCHEMAS-2026-10-02b §11 for the v2 versions).

One realistic synthetic submission per schema must validate; changed copies of it (unknown key, a JSON number
where a string is required, a missing required field, a value outside a closed list, and the contract rules a
schema can say) must be refused. The lint of every file under schemas/ai/ is in test_schemas.py.
Synthetic data only; every figure is a placeholder.
"""

from __future__ import annotations

import copy
import json

import pytest

from pg.schemas import bundled, validate

COMMON = {"basis": "Claims package and fact sheet only.", "model_self_report": "Claude Opus 5.5", "canaries_seen": []}


def _rec(key: str = "A", strength: str = "moderate") -> dict:
    return {
        "recommended_option_key": key,
        "strength": strength,
        "reasoning_tpl": "Customer collections of {{m:customer_collections@FY2025}} trail invoiced revenue of "
                         "{{m:revenue_invoiced@FY2025}}.",
        "evidence": [{"kind": "metric", "ref": "customer_collections@FY2025"},
                     {"kind": "file_locator", "ref": {"kind": "xlsx", "sheet": "Ledger", "cell": "G50"}}],
        "counter_evidence_tpl": "Some receipts may sit in a second bank account not received.",
        "would_change_if_tpl": "A statement for the second account showing the missing receipts.",
    }


# --- step 9 ---------------------------------------------------------------------------------------------

def _question(v2: bool) -> dict:
    options = [
        {"option_key": "A", "label": "Salary", "effect_tpl": "Spend on salaries becomes {{m:category_out[salaries]@FY2025|alt=A}}."},
        {"option_key": "B", "label": "Raw material", "effect_tpl": "Raw material spend becomes {{m:category_out[raw_material]@FY2025|alt=B}}."},
    ]
    if v2:
        options[0]["implies_wrongdoing"] = "no"
        options[1]["implies_wrongdoing"] = "no"
    return {"question_id": "Q-011", "text_tpl": "What were the payments to {{p:PK-0031}} for?",
            "why_we_ask_tpl": "They change how much the business spends on materials.",
            "options": options, "recommendation": _rec("B")}


FORK_V1 = {"questions": [_question(False)], **COMMON}
FORK_V2 = {"questions": [_question(True)], **COMMON,
           "notes": {"injection_suspect": "no", "text": "missing_reading: payments are a loan to the supplier"}}


# --- step 10 --------------------------------------------------------------------------------------------

def _tree(v2: bool) -> list[dict]:
    nodes = [
        {"node_id": "N1", "parent": None, "text": "Why profit is low", "leaf_ref": None},
        {"node_id": "N2", "parent": "N1", "text": "Customers pay late", "leaf_ref": "m:customer_collections"},
        {"node_id": "N3", "parent": "N1", "text": "Where did the cash come from", "leaf_ref": "aq:aq_cash_from"},
    ]
    if v2:
        for n in nodes:
            n["metric_gap"] = "no"
        nodes.append({"node_id": "N4", "parent": "N1", "text": "Delivery-app fees", "leaf_ref": "free", "metric_gap": "yes"})
    return nodes


MANDATORY = [
    {"aq_id": "aq_cash_from", "outcome": "finding", "ref": "FND-01"},
    {"aq_id": "aq_cash_to", "outcome": "finding", "ref": "FND-02"},
    {"aq_id": "aq_debt_funding", "outcome": "question", "ref": "Q-011"},
    {"aq_id": "aq_customers_paid", "outcome": "finding", "ref": "FND-01"},
    {"aq_id": "aq_loan_balance", "outcome": "cannot_answer", "ref": "the loan statement for the term loan"},
    {"aq_id": "aq_export_proceeds", "outcome": "cannot_answer", "ref": "the business does not export"},
    {"aq_id": "aq_cannot_show", "outcome": "finding", "ref": "FND-02"},
]


def _analysis(v2: bool) -> dict:
    findings = [
        {"finding_id": "FND-01", "claim_template_with_placeholders":
            "Customer collections were {{m:customer_collections@FY2025}} against invoices of {{m:revenue_invoiced@FY2025}}.",
         "cites": ["m:customer_collections@FY2025", "m:revenue_invoiced@FY2025"], "tag": "VERIFIED"},
        {"finding_id": "FND-02", "claim_template_with_placeholders": "The files cannot show the term loan balance.",
         "cites": ["nr:loan_statement"] if v2 else ["F-0042"], "tag": "ASSUMPTION"},
    ]
    payload = {
        "tree": _tree(v2),
        "hypotheses": ["Late customer payments drain cash (m:customer_collections, test: records by party).",
                       "Raw material costs grew faster than sales (m:rm_pct_of_sales).",
                       "Loan repayments were funded by a related party (aq:aq_debt_funding)."],
        "findings": findings,
        "mandatory_answers": copy.deepcopy(MANDATORY),
        "recommendations": [{
            "rec_id": "REC-01", "subject": "action:ACT-01",
            "options": [{"option_key": "do_it", "label": "Chase invoices weekly", "effect_ref": "efm:alt/SC-01/do_it"},
                        {"option_key": "dont", "label": "Leave collections as they are", "effect_ref": "customer_collections@FY2025"}],
            "recommendation": _rec("do_it", "strong"), "finding_ids": ["FND-01"]}],
        **COMMON,
    }
    if v2:
        payload["actions"] = [{"action_id": "ACT-01", "owner_role": "accounts person",
                               "target_metric": "customer_collections", "by": "next_quarter_end"}]
        payload["levers"] = [{"lever_id": "LV-01", "action_id": "ACT-01", "metric_ref": "customer_collections@FY2025",
                              "target_basis": "past_period", "target_ref": "customer_collections@FY2024"}]
    return payload


TREE_V1 = _analysis(False)
TREE_V2 = _analysis(True)
BREADTH = {"tree": _tree(False), "must_answer": [{"leaf_ref": "aq:aq_debt_funding", "why": "Who paid the loan instalments."}],
           **COMMON}


# --- step 11 --------------------------------------------------------------------------------------------

def _attack(claims: bool, v2: bool) -> dict:
    issue = {"severity": "major", "kind": "evidence", "claim_id": "CL-031",
             "text": "The claim says collections fell but {{m:customer_collections@FY2024}} is lower.", "query_ids": ["VQ-0007"]}
    if v2:
        issue = {"issue_id": "I-1", **issue, "finding_kind": "direction"}
    payload = {}
    if claims:
        payload["checks"] = [{"claim_id": "CL-031", "query_ids": ["VQ-0007"], "supported": "no"}]
    payload["issues"] = [issue]
    if v2:
        payload["absence_checks"] = [{"claim_id": "CL-040", "true_per_files": "yes", "ref": "nr:loan_statement", "note": ""}]
    payload["recommendation_checks"] = [{"rec_id": "REC-0044", "follows_evidence": "yes", "strongest_chosen": "yes",
                                         "counter_evidence_considered": "yes", "options_neutral": "yes", "note": "",
                                         "query_ids": []}]
    payload.update(COMMON)
    return payload


RT_V1, RT_V2 = _attack(False, False), _attack(False, True)
RC_V1, RC_V2 = _attack(True, False), _attack(True, True)


def _replies(v2: bool) -> dict:
    fix = {"issue_id": "ISS-0012", "action": "fix", "evidence_ids": ["m:customer_collections@FY2024"],
           "revised_finding": {"finding_id": "FND-01", "claim_template_with_placeholders":
                               "Customer collections rose to {{m:customer_collections@FY2025}}.",
                               "cites": ["m:customer_collections@FY2025"], "tag": "VERIFIED"},
           "text": "Direction corrected.", "recommendation": None}
    judgment = {"issue_id": "ISS-0013", "action": "judgment", "evidence_ids": [], "revised_finding": None,
                "text": "Whether the related-party reading stands is a judgment call.", "recommendation": _rec("uphold_with_caveat")}
    if v2:
        fix["revised_recommendation"] = {
            "rec_id": "REC-01",
            "options": [{"option_key": "do_it", "label": "Chase invoices weekly", "effect_ref": "efm:alt/SC-01/do_it"},
                        {"option_key": "dont", "label": "Leave collections as they are", "effect_ref": "customer_collections@FY2025"},
                        {"option_key": "deposit", "label": "Ask for a deposit on new orders", "effect_ref": None}],
            "recommendation": _rec("do_it", "moderate")}
        judgment["revised_recommendation"] = None
    return {"replies": [fix, judgment], **COMMON}


AR_V1, AR_V2 = _replies(False), _replies(True)


# --- step 12 --------------------------------------------------------------------------------------------

def _draft(v2: bool, section_id: str) -> dict:
    claims = [{"claim_id": "C1", "sentence_ref": "markdown_with_placeholders:2",
               "cites": ["m:customer_collections@FY2025"], "tag": "VERIFIED"}]
    if v2:
        claims.append({"claim_id": "C2", "sentence_ref": "markdown_with_placeholders:1", "cites": [], "tag": "NONE"})
    action = {"action_id": "ACT-01", "rec_id": "REC-01", "sentence_ref": "markdown_with_placeholders:3",
              "why_sentence_ref": "markdown_with_placeholders:4", "proof_refs": ["customer_collections@FY2025"],
              "strength": "strong", "counter_evidence_sentence_ref": "markdown_with_placeholders:5", "order": "1"}
    if v2:
        action["would_change_sentence_ref"] = "markdown_with_placeholders:6"
    return {"section_id": section_id,
            "markdown_with_placeholders": "## The bottom line\nCustomers paid {{m:customer_collections@FY2025}}.\n"
                                          "- Chase every open invoice each week.\n",
            "claims": claims, "actions": [action], **COMMON}


WPB_V1, WPB_V2 = _draft(False, "s01_summary"), _draft(True, "s01_summary")
WPN_V1, WPN_V2 = _draft(False, "panel"), _draft(True, "panel")

K1_ALL = [{"pattern": f"K1-{n}", "result": "clear", "issue_ids": []} for n in range(1, 13)]
RT_V3, RC_V3 = {**RT_V2, "k1_checks": K1_ALL}, {**RC_V2, "k1_checks": K1_ALL}      # v3: RT-D1, PROGRESS D116

VALID = {
    "ai/fork_writer.v1": FORK_V1, "ai/fork_writer.v2": FORK_V2,
    "ai/analyst_tree.v1": TREE_V1, "ai/analyst_tree.v2": TREE_V2, "ai/breadth.v1": BREADTH,
    "ai/redteam.v1": RT_V1, "ai/redteam.v2": RT_V2, "ai/redteam_claims.v1": RC_V1, "ai/redteam_claims.v2": RC_V2,
    "ai/redteam.v3": RT_V3, "ai/redteam_claims.v3": RC_V3,
    "ai/analyst_respond.v1": AR_V1, "ai/analyst_respond.v2": AR_V2,
    "ai/writer_playbook.v1": WPB_V1, "ai/writer_playbook.v2": WPB_V2,
    "ai/writer_panel.v1": WPN_V1, "ai/writer_panel.v2": WPN_V2,
}

# For each schema: a path to a required string, and a path to a closed-list value with a value outside it.
STRING_AT = {
    "ai/fork_writer.v1": ("questions", 0, "text_tpl"), "ai/fork_writer.v2": ("questions", 0, "options", 0, "label"),
    "ai/analyst_tree.v1": ("findings", 0, "claim_template_with_placeholders"),
    "ai/analyst_tree.v2": ("actions", 0, "owner_role"), "ai/breadth.v1": ("must_answer", 0, "why"),
    "ai/redteam.v1": ("issues", 0, "text"), "ai/redteam.v2": ("issues", 0, "issue_id"),
    "ai/redteam_claims.v1": ("checks", 0, "claim_id"), "ai/redteam_claims.v2": ("absence_checks", 0, "ref"),
    "ai/redteam.v3": ("issues", 0, "issue_id"), "ai/redteam_claims.v3": ("absence_checks", 0, "ref"),
    "ai/analyst_respond.v1": ("replies", 0, "text"), "ai/analyst_respond.v2": ("replies", 0, "issue_id"),
    "ai/writer_playbook.v1": ("section_id",), "ai/writer_playbook.v2": ("actions", 0, "order"),
    "ai/writer_panel.v1": ("markdown_with_placeholders",), "ai/writer_panel.v2": ("claims", 0, "sentence_ref"),
}
ENUM_AT = {
    "ai/fork_writer.v1": (("questions", 0, "options", 0, "option_key"), "E"),
    "ai/fork_writer.v2": (("questions", 0, "options", 0, "implies_wrongdoing"), "maybe"),
    "ai/analyst_tree.v1": (("mandatory_answers", 0, "outcome"), "unknown"),
    "ai/analyst_tree.v2": (("actions", 0, "by"), "this_week"),
    "ai/breadth.v1": (("tree", 1, "leaf_ref"), "free"),
    "ai/redteam.v1": (("issues", 0, "severity"), "critical"),
    "ai/redteam.v2": (("issues", 0, "finding_kind"), "vague_noun"),
    "ai/redteam_claims.v1": (("checks", 0, "supported"), "partly"),
    "ai/redteam_claims.v2": (("absence_checks", 0, "true_per_files"), "unsure"),
    "ai/redteam.v3": (("k1_checks", 0, "result"), "maybe"),
    "ai/redteam_claims.v3": (("k1_checks", 0, "pattern"), "K1-13"),
    "ai/analyst_respond.v1": (("replies", 0, "action"), "close"),
    "ai/analyst_respond.v2": (("replies", 1, "recommendation", "recommended_option_key"), "A"),
    "ai/writer_playbook.v1": (("claims", 0, "tag"), "NONE"),
    "ai/writer_playbook.v2": (("actions", 0, "strength"), "very_strong"),
    "ai/writer_panel.v1": (("actions", 0, "strength"), "medium"),
    "ai/writer_panel.v2": (("claims", 0, "tag"), "V"),
}


def _set(payload: dict, path: tuple, value) -> None:
    node = payload
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value


@pytest.mark.parametrize("name", sorted(VALID))
def test_a_good_submission_validates(name: str) -> None:
    assert validate(name, VALID[name]) == []


@pytest.mark.parametrize("name", sorted(VALID))
def test_schema_has_the_common_fields_and_the_block_is_bundled(name: str) -> None:
    schema = bundled(name)
    assert schema["$id"] == f"urn:tivor:schema:{name}"
    for field in ("model_self_report", "canaries_seen", "basis", "notes"):
        assert field in schema["properties"], field
    for field in ("model_self_report", "canaries_seen", "basis"):
        assert field in schema["required"], field
    assert "notes" not in schema["required"]
    assert '"$ref": "urn:' not in json.dumps(schema)


@pytest.mark.parametrize("name", sorted(VALID))
@pytest.mark.parametrize("change", ["unknown_top", "unknown_nested", "number_for_string", "missing_required",
                                   "missing_common", "outside_enum"])
def test_bad_submissions_are_refused(name: str, change: str) -> None:
    bad = copy.deepcopy(VALID[name])
    first_list = next(k for k, v in bad.items() if isinstance(v, list) and v and isinstance(v[0], dict))
    if change == "unknown_top":
        bad["confidence"] = "high"
    elif change == "unknown_nested":
        bad[first_list][0]["score"] = "7"
    elif change == "number_for_string":
        _set(bad, STRING_AT[name], 7)
    elif change == "missing_required":
        bad.pop(next(k for k in VALID[name] if k not in COMMON and k != "notes"))
    elif change == "missing_common":
        bad.pop("model_self_report")
    else:
        path, value = ENUM_AT[name]
        _set(bad, path, value)
    assert validate(name, bad), change


# --- contract rules a schema can say -------------------------------------------------------------------

def test_fork_writer_options_and_recommended_key() -> None:
    for name, good in (("ai/fork_writer.v1", FORK_V1), ("ai/fork_writer.v2", FORK_V2)):
        bad = copy.deepcopy(good)
        bad["questions"][0]["options"] = bad["questions"][0]["options"][:1]               # 2-4 options
        assert validate(name, bad)
        bad = copy.deepcopy(good)
        bad["questions"][0]["recommendation"]["recommended_option_key"] = "do_it"          # A-D only
        assert validate(name, bad)
        bad = copy.deepcopy(good)
        bad["questions"][0]["recommendation"] = None                                        # required, not nullable
        assert validate(name, bad)
    bad = copy.deepcopy(FORK_V2)
    del bad["questions"][0]["options"][0]["implies_wrongdoing"]                             # v2 field required
    assert validate("ai/fork_writer.v2", bad)
    assert validate("ai/fork_writer.v1", FORK_V2)                                           # v1 refuses the v2 field


def test_analysis_rules() -> None:
    bad = copy.deepcopy(TREE_V1)
    bad["mandatory_answers"][5]["aq_id"] = "aq_cash_from"                                   # all 7 must be there
    assert validate("ai/analyst_tree.v1", bad)
    bad = copy.deepcopy(TREE_V1)
    bad["tree"][1]["leaf_ref"] = "free"                                                     # v1 has no free leaves
    assert validate("ai/analyst_tree.v1", bad)
    bad = copy.deepcopy(TREE_V1)
    bad["findings"][1]["cites"] = ["nr:loan_statement"]                                     # absence cites are v2
    assert validate("ai/analyst_tree.v1", bad)
    bad = copy.deepcopy(TREE_V2)
    bad["tree"][3]["metric_gap"] = "no"                                                     # free leaf needs metric_gap yes
    assert validate("ai/analyst_tree.v2", bad)
    bad = copy.deepcopy(TREE_V2)
    bad["levers"][0]["target_basis"] = "set_at_review"                                      # then target_ref is null
    assert validate("ai/analyst_tree.v2", bad)
    bad["levers"][0]["target_ref"] = None
    assert validate("ai/analyst_tree.v2", bad) == []
    bad = copy.deepcopy(TREE_V2)
    bad["levers"][0]["target_ref"] = "BM-restaurant-food-cost"                             # past_period needs a metric ref
    assert validate("ai/analyst_tree.v2", bad)
    bad = copy.deepcopy(TREE_V2)
    bad["hypotheses"] = bad["hypotheses"][:2]                                               # 3-7 hypotheses
    assert validate("ai/analyst_tree.v2", bad)
    bad = copy.deepcopy(BREADTH)
    bad["findings"] = TREE_V1["findings"]                                                   # breadth: tree and must_answer only
    assert validate("ai/breadth.v1", bad)


def test_red_team_rules() -> None:
    bad = copy.deepcopy(RT_V2)
    bad["issues"][0]["issue_id"] = "ISS-1"                                                  # I-<n>
    assert validate("ai/redteam.v2", bad)
    bad = copy.deepcopy(RT_V1)
    bad["issues"][0]["query_ids"] = ["select * from records"]                              # stored query ids only
    assert validate("ai/redteam.v1", bad)
    bad = copy.deepcopy(RC_V1)
    bad["checks"][0]["query_ids"] = []                                                      # a claim check needs a query
    assert validate("ai/redteam_claims.v1", bad)
    assert validate("ai/redteam.v1", RC_V1)                                                 # checks[] only in redteam_claims
    assert validate("ai/redteam.v1", RT_V2)                                                 # v1 refuses issue_id / absence_checks


def test_reply_rules() -> None:
    bad = copy.deepcopy(AR_V1)
    bad["replies"][1]["recommendation"] = None                                              # judgment needs the block
    assert validate("ai/analyst_respond.v1", bad)
    bad = copy.deepcopy(AR_V1)
    bad["replies"][0]["recommendation"] = _rec("uphold")                                    # only judgment carries one
    assert validate("ai/analyst_respond.v1", bad)
    bad = copy.deepcopy(AR_V1)
    bad["replies"][0]["revised_finding"] = None                                             # fix carries the revised finding
    assert validate("ai/analyst_respond.v1", bad)
    bad = copy.deepcopy(AR_V2)
    bad["replies"][1]["revised_recommendation"] = copy.deepcopy(AR_V2["replies"][0]["revised_recommendation"])
    assert validate("ai/analyst_respond.v2", bad)                                           # revised block only on fix
    ok = copy.deepcopy(AR_V2)
    ok["replies"][0]["revised_finding"] = None                                              # fix with only a revised block
    assert validate("ai/analyst_respond.v2", ok) == []


def test_writer_rules() -> None:
    for name, good in (("ai/writer_playbook.v1", WPB_V1), ("ai/writer_panel.v1", WPN_V1),
                       ("ai/writer_playbook.v2", WPB_V2), ("ai/writer_panel.v2", WPN_V2)):
        bad = copy.deepcopy(good)
        bad["actions"][0]["order"] = 1                                                      # order is a digit string
        assert validate(name, bad)
        bad = copy.deepcopy(good)
        bad["claims"][0]["sentence_ref"] = "sentence 2"
        assert validate(name, bad)
        bad = copy.deepcopy(good)
        bad["actions"][0]["proof_refs"] = []                                                # every action has proof
        assert validate(name, bad)
    section12 = copy.deepcopy(WPB_V2)
    section12.update(section_id="s12_intro", actions=[])
    assert validate("ai/writer_playbook.v2", section12) == []
    bad = copy.deepcopy(WPB_V2)
    bad["claims"][1]["cites"] = ["m:customer_collections@FY2025"]                          # NONE never with cites
    assert validate("ai/writer_playbook.v2", bad)
    bad = copy.deepcopy(WPN_V2)
    del bad["actions"][0]["would_change_sentence_ref"]
    assert validate("ai/writer_panel.v2", bad)
    assert validate("ai/writer_panel.v1", WPN_V2)                                           # v1 refuses the v2 field
