"""A red-team fix revision replaces a recommendation but keeps what it is about (J-2026-41D95A, 2026-12-04: the
revised R_DUP, R_REL, R_DRAW and R_REC lost `subject`, so step 12 refused every action as unconfirmed)."""

from pg.attack import package


def test_fix_revision_keeps_subject_and_finding_ids(monkeypatch) -> None:
    acc = {"submission": {"recommendations": [
        {"rec_id": "R1", "subject": "action:A1", "finding_ids": ["F01"], "recommendation": {"strength": "weak"}},
        {"rec_id": "R2", "subject": "action:A2", "recommendation": {"strength": "weak"}},
        {"rec_id": "R3", "subject": "action:A3", "recommendation": {"strength": "weak"}}]}}
    revised = {"R1": {"rec_id": "R1", "recommendation": {"strength": "strong"}},
               "R3": {"rec_id": "R3", "subject": "action:A9", "recommendation": {"strength": "moderate"}}}
    monkeypatch.setattr(package, "revisions", lambda job: {"findings": {}, "recommendations": revised})
    r1, r2, r3 = package._recommendations(None, acc)
    assert r1 == {"rec_id": "R1", "subject": "action:A1", "finding_ids": ["F01"],
                  "recommendation": {"strength": "strong"}}                    # revised text, link kept
    assert r2 == acc["submission"]["recommendations"][1]                       # not revised: unchanged
    assert r3["subject"] == "action:A9"                                        # a restated link wins
