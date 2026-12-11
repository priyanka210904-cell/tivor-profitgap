"""A label vote must pick a labels.yaml key (04 §6.7 classify.v1), so the voter has to be given the list. Found
2026-11-05: real Claude was served the names only and, correctly, answered CANNOT_DETERMINE for every one."""

from pg.labels.registry import load_labels
from services.orchestrator.steps78 import category_sheet


def test_the_sheet_lists_every_category_a_voter_may_pick():
    sheet = category_sheet()
    labels = load_labels()
    for key, cat in labels.categories.items():
        if key in ("unsorted_assumed", "unknown"):
            assert f"{key}:" not in sheet                     # code's own markers, never a vote
        else:
            assert f"{key}: {cat.label} (money {cat.direction})" in sheet
    assert "CANNOT_DETERMINE" in sheet


def _label_test_payload(rule_test: str) -> dict:
    from services.mcp.tools.submit import CHECKLIST_KEYS
    keys = CHECKLIST_KEYS.get("label_test")
    return {"checklist": {k: {"verdict": "ok", "note": ""} for k in keys}, "verifications": [],
            "findings": [{"finding_id": "F1", "severity": "blocking", "rule": {"statement": "s", "test": rule_test},
                          "record_ids": [], "locator": None}]}


def test_a_badly_written_rule_is_a_shape_problem_so_it_gets_the_free_re_ask():
    """04 §2.6: a wrong shape gets one re-ask. Found 2026-11-10: a rule in the wrong form was refused outright as a
    failed try, and every corrected resend then got the stored refusal back."""
    from services.mcp.tools.submit import _findings_checks
    task = {"kind": "label_test", "prompt_version": "v1"}
    assert any("rule must read" in p for p in _findings_checks(_label_test_payload("Demo Holdings is related"), task))
    assert not _findings_checks(_label_test_payload("description contains 'DEMO HOLDINGS' => related_party_out"), task)
