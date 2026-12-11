"""Step 7: a label vote is served the categories it may choose from, besides the party list (J-2026-C5111D,
2026-11-10: voters guessed names and the server refused them as "not a category in labels.yaml")."""

import pytest

from pg.labels.registry import load_labels
from services.orchestrator import steps78


def test_the_category_sheet_lists_every_votable_category_with_its_direction():
    sheet = steps78.category_sheet()
    for key, cat in load_labels().categories.items():
        line = f"{key}: {cat.label} (money {cat.direction})"      # category_sheet's line form
        if key in ("unknown", "unsorted_assumed"):
            assert line not in sheet
        else:
            assert line in sheet
    assert "CANNOT_DETERMINE" in sheet


def test_a_vote_task_gets_the_party_list_and_the_category_sheet(monkeypatch):
    slices, posted = [], []
    monkeypatch.setattr(steps78, "find_task", lambda *a: None)
    monkeypatch.setattr(steps78, "add_slice", lambda conn, **kw: slices.append(kw) or f"slice{len(slices)}")
    monkeypatch.setattr(steps78, "post_task", lambda conn, **kw: posted.append(kw) or "task1")

    class Conn:
        def execute(self, *a):
            return None

    p = steps78.QueueProvider(Conn(), "job", {"id": "s"})
    vote = {"task_id": "T7-VOTE-A1-B01-V1", "kind": "label_vote_a", "inputs": "<client_document>[]</client_document>",
            "schema_id": "label_votes", "prompt_version": "v1", "model_tier": "standard",
            "independence_group": "g", "differ_session_from": []}
    monkeypatch.setitem(steps78.SCHEMA_OF, "label_votes", ("label_votes", "v1"))
    with pytest.raises(steps78.Pending):
        p.prepare([vote])
    assert [s["kind"] for s in slices] == ["party_list", "fact_sheet"]
    assert slices[1]["content"] == steps78.category_sheet()
    assert posted[0]["input_slice_ids"] == ["slice1", "slice2"]


def test_the_label_check_is_told_the_exact_rule_form_and_the_categories(monkeypatch):
    from pg.labels.tasks import _RULE
    sheet = steps78.label_test_guide()
    assert steps78.category_sheet() in sheet
    example = next(line for line in sheet.splitlines() if line.startswith("  description contains"))
    assert _RULE.match(example.strip())

    slices = []
    monkeypatch.setattr(steps78, "find_task", lambda *a: None)
    monkeypatch.setattr(steps78, "add_slice", lambda conn, **kw: slices.append(kw) or f"slice{len(slices)}")
    p = steps78.QueueProvider(None, "job", {"id": "s"})
    check = {"task_id": "T7-TEST", "kind": "label_test", "inputs": "<client_document>[]</client_document>",
             "schema_id": "test_findings", "prompt_version": "v1", "model_tier": "standard",
             "independence_group": "g", "differ_session_from": []}
    monkeypatch.setitem(steps78.SCHEMA_OF, "test_findings", ("test_findings", "v1"))
    with pytest.raises(steps78.Pending):
        p.prepare([check])
    assert [s["kind"] for s in slices] == ["records_of", "fact_sheet"]
    assert slices[1]["content"] == sheet
    assert p.specs[0]["input_slice_ids"] == ["slice1", "slice2"]
