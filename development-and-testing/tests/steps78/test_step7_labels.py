"""Step 7: label every transaction (04 §3 step 7, §8, §9; 06 W-08, C-T04, X17-T01, Q-T02; CLAUDE.md §9.2 items 57, 61, 92)."""

import json

import pytest

from helpers import KEY, job_through_step7
from pg.labels import tasks as T
from pg.labels.memory import LabelMemory, party_hash
from pg.labels.registry import load_labels
from scripts import sample_steps as S


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    base = tmp_path_factory.mktemp("s7")
    job_dir, job, r6, r7 = job_through_step7(base)
    out = job_dir / "step7"
    return {"base": base, "job_dir": job_dir, "job": job, "r7": r7,
            "labels": json.loads((out / "labels.json").read_text(encoding="utf-8")),
            "questions": json.loads((out / "questions.json").read_text(encoding="utf-8")),
            "names": {n["party_key"]: n for n in json.loads((out / "names.json").read_text(encoding="utf-8"))}}


def _q(run, printed):
    pk = next(k for k, n in run["names"].items() if n["name_as_printed"] == printed)
    return next((q for q in run["questions"] if q["subject"] == f"party:{pk}"), None)


def test_gate_passes_with_the_recorded_answers(run):
    assert run["r7"]["status"] == "passed", run["r7"]["problems"]
    assert all(run["r7"]["checks"].values())


def test_labels_match_the_answer_key_except_the_unanswered_name(run):
    """Every bank line gets the true category; the only exception is the name nobody answered, which is
    shown as unsorted and tagged A instead of being guessed (CLAUDE.md N5)."""
    bank = {k: v for k, v in run["labels"].items() if k.startswith("F1-")}
    wrong = {k: (v["category"], KEY["categories"][k]) for k, v in bank.items() if v["category"] != KEY["categories"][k]}
    assert wrong and all(got == "unsorted_assumed" and true == "other_income" for got, true in wrong.values())
    assert all(bank[k]["tag"] == "A" for k in wrong)
    assert {v["tag"] for k, v in bank.items() if k not in wrong} == {"V"}


def test_non_customer_money_is_never_customer_receipts(run):
    """R-039 / C-T04: government money, tax refunds and side sales are labelled as such."""
    true = KEY["categories"]
    for rid, v in run["labels"].items():
        if rid.startswith("F1-") and true[rid] in ("government_receipts", "tax_refunds", "side_sales", "related_party_in"):
            assert v["category"] == true[rid]


def test_split_vote_goes_to_the_person_and_is_never_a_label_by_itself(run):
    q = _q(run, "GREENLEAF RECYCLING")
    assert "split_vote" in q["why_queued"] and q["recommendation"] is None
    assert q["conservative_option"] == "A" and q["options"][0]["category"] == "unsorted_assumed"


def test_sensitive_class_goes_to_the_person_even_when_unanimous(run):
    q = _q(run, "JORDAN RIVERS")
    assert "sensitive_class" in q["why_queued"]
    assert q["recommendation"]["strength"] == "moderate"   # unanimous, but a vote alone is never strong


def test_unanimous_vote_below_threshold_is_accepted_without_a_person(run):
    assert _q(run, "FIXIT MECHANICAL")["why_queued"] == ["split_vote"]
    pk = next(k for k, n in run["names"].items() if n["name_as_printed"] == "LAKESIDE INSURANCE")
    assert run["names"][pk]["above_threshold"]   # inside the top-95% set, so a person confirms it


def test_cross_client_memory_needs_two_clients(run):
    """Item 61: Summit (2 clients) is labelled from memory; Lakeside (1 client) is not, so it is voted on."""
    srcs = {v["label_source"] for k, v in run["labels"].items() if v["party_key"] == next(
        pk for pk, n in run["names"].items() if n["name_as_printed"].startswith("SUMMIT POWER"))}
    assert srcs == {"memory:cross_client"}
    assert _q(run, "LAKESIDE INSURANCE") is not None


def test_x17_advance_is_held_out_of_collections(run):
    """X17-T01: the customer advance raises a question and is held until answered. Unanswered, it keeps the
    conservative option A as an assumption (item 57) and is listed for sign-off."""
    held = [k for k, v in run["labels"].items() if v["hold"] == "yes"]
    assert len(held) == 1
    q = next(q for q in run["questions"] if q["subject"] == f"record:{held[0]}")
    assert q["check"] == "X-17" and q["term"] == "advance"
    assert q["answer"]["choice"] == "assumption" and q["answer"]["option"] == "A" and q["answer"]["by"] is None
    signoff = json.loads((run["job_dir"] / "step7" / "signoff_items.json").read_text(encoding="utf-8"))
    assert any(s["kind"] == "deferred_as_assumption" and s["subject"] == q["subject"] for s in signoff)


def test_without_answers_the_step_waits_for_a_person(tmp_path):
    _, _, _, r7 = job_through_step7(tmp_path, answers=False, timeout_elapsed=False)
    assert r7["status"] == "waiting_person"
    assert r7["checks"]["queue_settled"] is False


def test_after_the_timeout_the_conservative_option_is_applied(tmp_path):
    """Item 92 / Q-T02: unanswered gate questions become unsorted, tagged A, listed for sign-off."""
    job_dir, _, _, r7 = job_through_step7(tmp_path, answers=False, timeout_elapsed=True)
    assert r7["status"] == "passed"
    signoff = json.loads((job_dir / "step7" / "signoff_items.json").read_text(encoding="utf-8"))
    assert {s["kind"] for s in signoff} == {"timed_out", "deferred_as_assumption"}
    labels = json.loads((job_dir / "step7" / "labels.json").read_text(encoding="utf-8"))
    assert all(v["tag"] == "A" for v in labels.values() if v["category"] == "unsorted_assumed")


def test_choosing_against_the_recommendation_needs_a_reason(tmp_path):
    pk = None
    rows = json.loads((S.SAMPLE / "replay" / "label_answers.json").read_text(encoding="utf-8"))["answers"]
    for a in rows:
        if a["category"] == "owner_drawings":
            a["category"], pk = "salaries", a["party_key"]   # differs from the recommended owner drawings
    job_dir, _, _, r7 = job_through_step7(tmp_path, answer_rows=rows, timeout_elapsed=True)
    signoff = json.loads((job_dir / "step7" / "signoff_items.json").read_text(encoding="utf-8"))
    assert any(s["kind"] == "rejected_answer" and s["party_key"] == pk and "reason" in s["problem"] for s in signoff)


def _vote_task():
    return {"task_id": "T", "party_keys": ["PK-0001"], "differ_session_from": ["T2"],
            "inputs": T.client_document("x", [{"party_key": "PK-0001", "name": "ACME TOOLS"}])}


@pytest.mark.parametrize("vote,problem", [
    ({"party_key": "PK-0001", "category": "made_up", "reason_quote": "ACME TOOLS"}, "not a category"),
    ({"party_key": "PK-0001", "category": "raw_material", "reason_quote": "ACME TOOLZ"}, "not exact text"),
    ({"party_key": "PK-0001", "category": "customer_receipts", "reason_quote": "ACME TOOLS"}, "direction"),
    ({"party_key": "PK-0009", "category": "raw_material", "reason_quote": "ACME TOOLS"}, "not in this task"),
])
def test_vote_submissions_are_checked_by_code(vote, problem):
    sub = {"votes": [vote], "basis": "b", "model_self_report": "m", "canaries_seen": []}
    errs = T.check_vote(_vote_task(), sub, load_labels(), {"PK-0001": {"out"}}, {}, "ws-1")
    assert any(problem in e for e in errs), errs


def test_same_session_and_deny_listed_models_are_refused():
    sub = {"votes": [{"party_key": "PK-0001", "category": "raw_material", "reason_quote": "ACME TOOLS"}],
           "basis": "b", "model_self_report": "Haiku 4.5", "canaries_seen": []}
    errs = T.check_vote(_vote_task(), sub, load_labels(), {"PK-0001": {"out"}}, {"T2": "ws-1"}, "ws-1")
    assert any("REFUSED_SAME_SESSION" in e for e in errs) and any("deny list" in e for e in errs)


def test_a_number_typed_as_a_json_number_is_refused():
    sub = {"votes": [{"party_key": "PK-0001", "category": "raw_material", "reason_quote": 5}],
           "basis": "b", "model_self_report": "m", "canaries_seen": []}
    assert any(e.startswith("SCHEMA") for e in T.check_vote(_vote_task(), sub, load_labels(), {"PK-0001": {"out"}}, {}, "w"))


def test_label_memory_stores_no_names_and_forgets_a_client(tmp_path):
    m = LabelMemory(tmp_path / "c.json", tmp_path / "p.json", "client-a", b"k" * 32, b"p" * 32)
    m.learn("acme tools", "raw_material", source="person", job_id="J1", confirmed_by="u1")
    m.save()
    assert "acme" not in (tmp_path / "c.json").read_text() + (tmp_path / "p.json").read_text()
    assert m.lookup("acme tools").scope == "client"
    other = LabelMemory(tmp_path / "c2.json", tmp_path / "p.json", "client-b", b"q" * 32, b"p" * 32)
    assert other.lookup("acme tools") is None                 # one client only: cross-client row not applied
    other.learn("acme tools", "raw_material", source="unanimous_vote", job_id="J2", confirmed_by=None)
    third = LabelMemory(tmp_path / "c3.json", tmp_path / "p.json", "client-c", b"r" * 32, b"p" * 32)
    third.cross_rows = other.cross_rows
    assert third.lookup("acme tools").scope == "cross_client"  # confirmed in two clients now
    third.forget_client("client-a")
    third.forget_client("client-b")
    assert third.cross_rows == []
    with pytest.raises(ValueError):
        m.learn("x", "raw_material", source="vote", job_id="J", confirmed_by=None)   # split votes never teach memory


def test_party_hash_differs_per_key():
    assert party_hash(b"a" * 32, "acme") != party_hash(b"b" * 32, "acme")


# ---------------- G7 "every line labelled" (audit fix 3) ----------------
# 04 §9.1: every money movement gets one category. 04 §9.3: `unknown` is a category that must be 0 above the
# money threshold. 04 §9.5/§11.3: `unsorted_assumed` after a timed-out question counts as labelled (tagged A).

from decimal import Decimal as _D

from pg.core.registry import settings as _settings
from pg.labels.step7 import RETRYABLE, Label, NameInfo, _evidence, gate7

_TESTER_OK = {"verdict": "pass", "findings": [],
              "checklist": {"sample_correct": {"verdict": "ok"}, "sensitive_classes": {"verdict": "ok"}}}


def _g7(labels, required=("PK-0001",)):
    """Two names: PK-0001 (big, above the threshold) and PK-0002 (small). One out-line each."""
    recs = [{"record_id": "F1-R0001", "direction": "out", "abs_amount": _D("1000")},
            {"record_id": "F1-R0002", "direction": "out", "abs_amount": _D("5")}]
    names = {"big": NameInfo("big", "PK-0001", "BIG SUPPLIER", [recs[0]]),
             "small": NameInfo("small", "PK-0002", "SMALL VENDOR", [recs[1]])}
    ev = _evidence(recs, labels, names, set(required), load_labels(), _settings()["labels"], [], [], [], set(),
                   _TESTER_OK, [], [])
    return ev, gate7(ev)


def _ok_labels():
    return {"F1-R0001": Label("raw_material", "memory:client"), "F1-R0002": Label("bank_charges", "rule:bank_charges")}


def test_g7_passes_when_every_line_has_a_category():
    ev, g = _g7(_ok_labels())
    assert g["passed"], g["problems"]
    assert ev["unlabelled"] == [] and ev["unknown_lines"] == []


def test_g7_fails_for_a_line_with_no_label_row():
    labels = _ok_labels()
    del labels["F1-R0002"]                                   # a below-threshold line: still must be labelled
    ev, g = _g7(labels)
    assert ev["unlabelled"] == ["F1-R0002"]
    assert not g["passed"] and "every_line_labelled" in g["problems"]
    assert "x01_categories_equal_money_out" in g["problems"]  # the missing line's money cannot be placed


@pytest.mark.parametrize("bad", [None, "made_up_category"])
def test_g7_fails_for_a_null_or_undefined_category(bad):
    labels = _ok_labels()
    labels["F1-R0002"] = Label(bad, "rule:x")
    ev, g = _g7(labels)
    assert ev["unlabelled"] == ["F1-R0002"]
    assert not g["passed"] and "every_line_labelled" in g["problems"]


def test_g7_fails_for_unknown_above_the_money_threshold():
    labels = _ok_labels()
    labels["F1-R0001"] = Label("unknown", "none", "A")
    ev, g = _g7(labels)
    assert ev["unknown_lines"] == ["F1-R0001"]
    assert not g["passed"] and g["problems"] == ["names_above_threshold_labelled"]


def test_g7_fails_for_a_missing_label_above_the_threshold():
    labels = _ok_labels()
    del labels["F1-R0001"]
    _, g = _g7(labels)
    assert {"every_line_labelled", "names_above_threshold_labelled"} <= set(g["problems"])


def test_g7_allows_unknown_below_the_threshold_and_keeps_it_an_assumption():
    """04 §9.3: `unknown` must be 0 only above the threshold; below it the line passes, recorded with tag A."""
    labels = _ok_labels()
    labels["F1-R0002"] = Label("unknown", "none", "A")
    ev, g = _g7(labels)
    assert g["passed"], g["problems"]
    assert ev["unknown_lines"] == ["F1-R0002"] and labels["F1-R0002"].tag == "A"


def test_g7_keeps_the_conservative_timeout_outcome_above_the_threshold():
    """Item 92: an unanswered gate question puts the money in `unsorted_assumed`, tagged A; that counts as labelled."""
    labels = _ok_labels()
    labels["F1-R0001"] = Label("unsorted_assumed", "question:timed_out", "A")
    _, g = _g7(labels)
    assert g["passed"], g["problems"]


# ---- missing tests: "Other" over its share, and an X-17 hit with no question, fail G7 (04 §9.3, §9.5) ----

def _gate_with(**changes):
    ev, _ = _g7(_ok_labels())
    ev.update(changes)
    return gate7(ev)


@pytest.mark.parametrize("other,passes", [("0.000000", True), ("50.250000", True), ("50.250001", False),
                                          ("1005.000000", False)])
def test_g7_other_may_be_at_most_its_share_of_money_out(other, passes):
    """money_out is 1005; "Other" may be at most 5% of it (labels.yaml other_out; settings other_max_share_of_parent)."""
    g = _gate_with(other_out=other)
    assert g["checks"]["other_within_share"] is passes
    assert ("other_within_share" in g["problems"]) is not passes


def test_g7_fails_for_an_x17_hit_that_did_not_become_a_question():
    g = _gate_with(x17_hits=[{"record_id": "F1-R0001", "term": "advance", "category": "customer_receipts",
                              "kind": "receipt"}])
    assert g["checks"]["x17_hits_turned_into_questions"] is False and "x17_hits_turned_into_questions" in g["problems"]
    ok = _gate_with(x17_hits=[{"record_id": "F1-R0001", "term": "advance", "question_id": "Q7-0001"}])
    assert ok["checks"]["x17_hits_turned_into_questions"] is True


def test_neither_failure_is_sent_back_to_a_vote():
    """Another vote cannot fix them, so step 7 escalates at once (04 §2.4; audit fix 5)."""
    assert not {"other_within_share", "x17_hits_turned_into_questions"} & RETRYABLE


# ---- missing test: a 2-of-3 vote gives a weak recommendation, never a stronger one (04 §9, §6.8) ----

def test_a_two_of_three_vote_gives_a_weak_recommendation(run):
    by_pk = {q["subject"]: q for q in run["questions"] if q.get("votes")}
    weak = [q for q in by_pk.values() if q["recommendation"] and q["recommendation"]["strength"] == "weak"]
    assert {q["subject"] for q in weak} >= {"party:PK-0022", "party:PK-0006"}
    for q in weak:
        votes = [v for v in q["votes"].values() if v != "CANNOT_DETERMINE"]
        top = q["recommendation"]["category"]
        assert votes.count(top) == 2 and len(set(q["votes"].values())) == 2           # two agree, one differs
        assert q["recommendation"]["reasoning_tpl"].startswith("Most of the separate checks chose this category")
        assert all(e["confirmed"] for e in q["recommendation"]["evidence"])
    for q in by_pk.values():
        if q["recommendation"] and q["recommendation"]["strength"] == "moderate":
            assert len(set(q["votes"].values())) == 1                                 # moderate needs unanimity
        assert not q["recommendation"] or q["recommendation"]["strength"] != "strong"  # a vote is never strong
    # no two votes agree (one each, or a split with "cannot determine") -> no recommendation at all
    assert by_pk["party:PK-0009"]["recommendation"] is None and by_pk["party:PK-0020"]["recommendation"] is None
