"""S7-4 (2026-10-27): step 7's part of AT-5.13 as named tests (08 Phase 5; 06 §9.4 and W-21; R-163, CLAUDE.md
§9.2 item 107):

  W-21      a recommendation is shown only when every proof row is confirmed by code; a blocked one is shown without
            a recommendation and listed for sign-off as exactly "No recommendation: we couldn't prove one"
  U-REC-05  the person decides: an answer against the recommendation without a reason is refused; with a reason it is
            saved (followed = false) and listed for sign-off
  U-REC-06  the step-7 escalation card carries a block built by code from registry/escalation_rules.yaml

The US synthetic sample (development-and-testing/testdata/sample78) with recorded answers; a cited figure is made unreadable by changing its
cell in the original file, as development-and-testing/tests/steps78/test_step7_escalation_proof.py does.
"""

import csv
import io

from pg.core.registry import load_yaml
from pg.labels.registry import load_labels
from pg.labels.step7 import NO_RECOMMENDATION_PROVED
from scripts import sample_steps as S
from test_step7_escalation_proof import _cell, _provider, _split_vote_escalation
from test_step7_retries import Scripted, _read, _run
from test_step7_retries import plain  # noqa: F401  (fixture)

PERSON = "00000000-0000-4000-8000-000000000002"


def _change(job_dir, ref, value="9,999.99"):
    path, rows, _ = _cell(job_dir, ref)
    rows[ref["line"] - 1][ref["field"] - 1] = value
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    path.write_text(buf.getvalue(), encoding="utf-8")


def test_W21_a_shown_recommendation_has_every_proof_row_confirmed(tmp_path):
    _, out, _ = _run(tmp_path, Scripted(), answers=False, timeout_elapsed=False)
    shown = [q for q in _read(out / "questions.json") if q.get("recommendation")]
    assert shown
    assert all(q["recommendation"]["evidence"] and all(e["confirmed"] for e in q["recommendation"]["evidence"])
               for q in shown)


def test_W21_a_blocked_label_recommendation_is_shown_without_one_and_listed_with_the_exact_line(tmp_path):
    _, out, _ = _run(tmp_path, Scripted(), answers=False, timeout_elapsed=False)
    q = next(q for q in _read(out / "questions.json") if q.get("recommendation"))
    _change(out.parent, q["recommendation"]["evidence"][0]["ref"])
    job = _read(out.parent / "job.json")
    S.step7(out.parent, job, data_dir=tmp_path, provider=Scripted(), answers=False, timeout_elapsed=False)
    again = next(x for x in _read(out / "questions.json") if x["subject"] == q["subject"])
    assert again["recommendation"] is None and again["recommendation_blocked"]
    listed = [s for s in _read(out / "signoff_items.json")
              if s["kind"] == "recommendation_blocked" and s["subject"] == q["subject"]]
    assert [s["text"] for s in listed] == [NO_RECOMMENDATION_PROVED]


def test_W21_a_blocked_escalation_recommendation_is_listed_with_the_exact_line_and_never_passes(tmp_path, plain):
    r7, out, _ = _split_vote_escalation(tmp_path, plain)
    _change(out.parent, r7["escalation"]["proof"][0]["evidence"][0]["ref"])
    job = _read(out.parent / "job.json")
    r7 = S.step7(out.parent, job, data_dir=tmp_path, provider=_provider(plain), answers=False, timeout_elapsed=True)
    assert r7["status"] == "escalated" and r7["escalation"]["recommendation"] is None
    listed = [s for s in _read(out / "signoff_items.json") if s["subject"] == "escalation:step7"]
    assert [s["text"] for s in listed] == [NO_RECOMMENDATION_PROVED]


def test_UREC05_the_person_decides_and_a_different_choice_needs_a_reason_listed_for_sign_off(tmp_path):
    _, out, _ = _run(tmp_path, Scripted(), answers=False, timeout_elapsed=False)
    q = next(q for q in _read(out / "questions.json") if q.get("recommendation"))
    pk = q["subject"].split(":", 1)[1]
    reg = load_labels()                  # a unanimous vote offers one category: the person types another that fits
    rec_cat = reg.categories[q["recommendation"]["category"]]
    other = next(k for k, c in sorted(reg.categories.items()) if c.direction == rec_cat.direction
                 and k not in (rec_cat.key, "unsorted_assumed", "unknown") and not c.sensitive)
    job = _read(out.parent / "job.json")

    def run(answer):
        return S.step7(out.parent, job, data_dir=tmp_path, provider=Scripted(), answers=False, timeout_elapsed=False,
                       answer_rows=[dict(answer, by=PERSON)])
    run({"party_key": pk, "category": other, "reason": None})
    refused = [s for s in _read(out / "signoff_items.json") if s["kind"] == "rejected_answer"]
    assert any(s.get("party_key") == pk and "reason" in s["problem"] for s in refused)
    assert next(x for x in _read(out / "questions.json") if x["subject"] == q["subject"])["answer"] is None
    run({"party_key": pk, "category": other, "reason": "the client's invoice says so"})
    answered = next(x for x in _read(out / "questions.json") if x["subject"] == q["subject"])["answer"]
    assert (answered["category"], answered["followed"], answered["override_reason"]) == \
        (other, False, "the client's invoice says so")
    listed = [s for s in _read(out / "signoff_items.json") if s["kind"] == "label_differs_from_recommendation"]
    assert [(s["subject"], s["reason"]) for s in listed] == [(q["subject"], "the client's invoice says so")]


def test_UREC06_the_escalation_card_carries_a_block_built_by_code_from_the_rule_table(tmp_path, plain):
    r7, _, _ = _split_vote_escalation(tmp_path, plain)
    card = r7["escalation"]
    rules = {r["id"]: r for r in load_yaml("escalation_rules.yaml")["rules"]}
    rec = card["recommendation"]
    rule = rules[rec["rule_id"]]                                       # created by a rule, never invented per job
    assert rule["step"] == "7" and rule["situation"] == card["situation"]
    assert (rec["option"], rec["strength"]) == (rule["recommend"], rule["strength"])
    assert rec["reasoning_tpl"] == rule["reasoning_tpl"] and rec["would_change_if_tpl"] == rule["would_change_if_tpl"]
    assert card["proof"] and all(e["confirmed"] for item in card["proof"] for e in item["evidence"])
