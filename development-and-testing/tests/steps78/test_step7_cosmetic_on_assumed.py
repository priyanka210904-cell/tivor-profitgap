"""Step 7, gate G7 (2026-11-19, user-approved after J-2026-A7D807 escalated): a cosmetic note of the label check on lines
that are already "unsorted, assumed" (a label question timed out; tagged A) names no wrong label. It goes on the
sign-off list and does not fail the step. A blocking finding on those lines, and a cosmetic note that also cites a
firmly labelled line, still fail it.

The US synthetic sample (development-and-testing/testdata/sample78) with no recorded answers and the question timeout
elapsed, so timed-out names become `unsorted_assumed`; the label check's finding is scripted per test from the lines it
was served (their labels as served, never from the code under test).
"""

import json

from test_step7_retries import Scripted, _run, _served


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _assumed_and_firm(task):
    """(record ids of served names whose every line is unsorted_assumed, record ids of one firmly labelled line)."""
    assumed, firm = [], []
    for item in _served(task):
        cats = {ln["label"] for ln in item["lines"]}
        if cats == {"unsorted_assumed"}:
            assumed += [ln["record_id"] for ln in item["lines"]]
        elif not firm:
            firm = [ln["record_id"] for ln in item["lines"]
                    if ln["label"] not in ("unsorted_assumed", "unknown", "n/a")][:1]
    return assumed, firm


def _check(severity, with_firm=False):
    seen = {}

    def test(task, sub):
        assumed, firm = _assumed_and_firm(task)
        assert assumed, "the label check was served no unsorted_assumed name"
        rids = assumed + (firm if with_firm else [])
        if with_firm:
            assert firm, "the label check was served no firmly labelled line"
        seen["rids"] = rids
        sub["findings"] = [{"finding_id": "LT-AS", "severity": severity, "kind": "label", "locator": None,
                            "printed_value": None, "extracted_value": None, "record_ids": rids, "rule": None,
                            "text": "these unsorted lines read as a different category"}]
        sub["verdict"] = "pass"
        return sub
    return test, seen


def _baseline(tmp_path):
    r7, out, _ = _run(tmp_path, Scripted(), answers=False, timeout_elapsed=True)
    return r7


def test_baseline_passes_without_the_note(tmp_path):
    # the comparison point: the same run with no note passes, so any failure below comes from the note alone
    assert _baseline(tmp_path)["status"] == "passed"


def test_a_cosmetic_note_on_assumed_lines_passes_and_is_listed_for_sign_off(tmp_path):
    hook, seen = _check("cosmetic")
    r7, out, _ = _run(tmp_path, Scripted(test=hook), answers=False, timeout_elapsed=True)
    assert r7["status"] == "passed", r7.get("problems")
    items = [s for s in _read(out / "signoff_items.json") if s["kind"] == "label_check_note_on_assumed_lines"]
    assert [(s["finding_id"], s["record_ids"]) for s in items] == [("LT-AS", sorted(seen["rids"]))]
    labels = _read(out / "labels.json")
    assert {labels[r]["category"] for r in seen["rids"]} == {"unsorted_assumed"}     # the lines stay unsorted


def test_a_blocking_finding_on_assumed_lines_still_fails(tmp_path):
    hook, _ = _check("blocking")
    r7, out, attempts = _run(tmp_path, Scripted(test=hook), answers=False, timeout_elapsed=True)
    assert r7["status"] != "passed"
    assert attempts[0]["failing_set"]["wrong_label_names"]
    assert not [s for s in _read(out / "signoff_items.json") if s["kind"] == "label_check_note_on_assumed_lines"]


def test_a_cosmetic_note_that_also_cites_a_firm_label_still_fails(tmp_path):
    hook, _ = _check("cosmetic", with_firm=True)
    r7, out, attempts = _run(tmp_path, Scripted(test=hook), answers=False, timeout_elapsed=True)
    assert r7["status"] != "passed"
    assert attempts[0]["failing_set"]["wrong_label_names"]
