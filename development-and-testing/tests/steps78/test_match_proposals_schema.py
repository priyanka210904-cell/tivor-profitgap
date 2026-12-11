"""Sub-step 8a's AI output contract (8a.3; spec C7 #29 §4; MATCH-T13, MATCH-T14).

`schemas/ai/match_proposals.v1.json` is linted with every other AI schema by development-and-testing/tests/mcp/test_schemas.py (no `number`
type, integers only on the structural keys of schemas/integer_keys.json, every object closed). These tests add what
is specific to 8a: no field can carry an amount, the outcome rules, and the numeral scan on 8a's prose.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from pg.schemas import bundled, validate

SCHEMA = Path(__file__).resolve().parents[3] / "schemas" / "ai" / "match_proposals.v1.json"
NAME = "ai/match_proposals.v1"
AMOUNT_WORDS = ("amount", "value", "total", "sum", "difference", "open", "paid", "balance", "rest")


def _item(**over):
    item = {"receipt_id": "F1-R0001", "outcome": "match", "reasoning_tpl": "The narration names both invoices.",
            "evidence": [{"kind": "record", "ref": "F1-R0001"}],
            "match": {"invoice_ids": ["F2-R0001", "F2-R0002"], "allocation": "all_full",
                      "deductions": [{"record_id": "F2-R0003", "kind": "credit_note"}],
                      "party_link_fact_id": None, "situation": ["bundled_payment", "deduction"]}}
    item.update(over)
    return item


def _sub(*items):
    return {"items": list(items), "basis": "The served candidates.", "model_self_report": "test-model",
            "canaries_seen": [], "notes": {"injection_suspect": "no"}}


def _keys(node):
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "properties":
                yield from v
            yield from _keys(v)
    elif isinstance(node, list):
        for v in node:
            yield from _keys(v)


def test_a_good_submission_validates() -> None:
    assert validate(NAME, _sub(_item())) == []


def test_matchT14_no_field_can_carry_an_amount() -> None:
    """MATCH-T14: no property is named for an amount, and the AI cannot add one (every object is closed)."""
    names = set(_keys(json.loads(SCHEMA.read_text(encoding="utf-8"))))
    assert not [n for n in names if any(w in n.lower() for w in AMOUNT_WORDS)], names
    bad = _item()
    bad["match"]["amount"] = "150.00"
    assert validate(NAME, _sub(bad)) != []
    assert validate(NAME, _sub(dict(_item(), amount="150.00"))) != []


def test_matchT14_the_lint_refuses_a_number_type() -> None:
    """MATCH-T14: the schema lint of development-and-testing/tests/mcp/test_schemas.py refuses a `number` type planted in this schema."""
    from tests.mcp.test_schemas import _walk
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    planted = copy.deepcopy(schema)
    planted["$defs"]["proposed_set"]["properties"]["share"] = {"type": "number"}
    found = [k for k, node, _ in _walk(planted) if "number" in (node.get("type") if isinstance(node.get("type"), list)
                                                               else [node.get("type")])]
    assert found == ["share"]
    assert not [k for k, node, _ in _walk(schema) if node.get("type") == "number"]


@pytest.mark.parametrize("item, ok", [
    (_item(), True),
    (_item(outcome="unclear"), False),                                   # unclear needs `unclear` and a recommendation
    ({"receipt_id": "F1-R0001", "outcome": "not_invoice_payment", "reasoning_tpl": "A loan drawdown.",
      "evidence": [{"kind": "record", "ref": "F1-R0001"}]}, True),
    ({"receipt_id": "F1-R0001", "outcome": "not_invoice_payment", "reasoning_tpl": "x",
      "evidence": [{"kind": "record", "ref": "F1-R0001"}], "match": _item()["match"]}, False),
    (_item(match=dict(_item()["match"], invoice_ids=[f"F2-R000{n}" for n in range(1, 7)])), False),   # at most 5
    (_item(match=dict(_item()["match"], allocation="netted")), False),
    (_item(match=dict(_item()["match"], deductions=[{"record_id": "F2-R0003", "kind": "short_payment"}])), False),
    (_item(evidence=[]), False),
])
def test_the_outcome_rules(item, ok) -> None:
    assert (validate(NAME, _sub(item)) == []) is ok


def test_an_unclear_item_with_two_sets_and_a_recommendation_validates() -> None:
    sets = [{"set_key": "S1", "invoice_ids": ["F2-R0001"], "allocation": "all_full", "deductions": []},
            {"set_key": "S2", "invoice_ids": ["F2-R0002"], "allocation": "all_full", "deductions": []}]
    rec = {"recommended_option_key": "B", "strength": "weak",
           "reasoning_tpl": "The narration names the earlier invoice.",
           "evidence": [{"kind": "file_locator", "ref": {"kind": "csv", "line": 4, "field": 3}}],
           "counter_evidence_tpl": "Both invoices are for the same customer.",
           "would_change_if_tpl": "A remittance advice would settle it."}
    item = {"receipt_id": "F1-R0001", "outcome": "unclear", "reasoning_tpl": "Two sets tie.",
            "evidence": [{"kind": "record", "ref": "F1-R0001"}],
            "unclear": {"candidate_sets": sets, "missing_record_tpl": ""}, "recommendation": rec}
    assert validate(NAME, _sub(item)) == []
    assert "recommendation" in bundled(NAME)["properties"]["items"]["items"]["properties"]


def test_matchT13_a_typed_digit_in_8a_prose_is_refused_by_the_numeral_scan() -> None:
    """MATCH-T13 (digits): 8a's tasks are step 8, and the submit pipeline scans their prose (approved item B3)."""
    from services.mcp.submit import scan_prose
    clean = _sub(_item(reasoning_tpl="The narration names {{p:PK-0001}} and both invoices."))
    typed = _sub(_item(reasoning_tpl="Paid 145.00 against 2 invoices."))
    assert scan_prose(8, clean, ("*",), "match_propose") == []
    assert scan_prose(8, typed, ("*",), "match_propose") != []
    assert scan_prose(8, typed, ("*",), "compute_test") == []          # other step-8 tasks are not prose tasks


def test_matchT13_a_number_word_in_8a_prose_is_refused() -> None:
    from services.mcp.submit import scan_prose
    assert scan_prose(8, _sub(_item(reasoning_tpl="It pays two invoices.")), ("*",), "match_propose") != []
