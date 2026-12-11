"""Step 7 re-asks, retries and escalation cards (04 §2.4, §3 step 7 "Retries", §3.18, §3.18a, §9.4).

Audit defects fixed here:
  1. a bad-shape submission gets one re-ask that is not a try; a second bad shape, a refusal or wrong work is a failed try;
  2. failures another vote can fix are retried up to the limit (wrong labels go back to a vote); the same failing
     set twice escalates at once; a failure no vote can fix escalates at once;
  3. the escalation card's recommendation comes from the situation the evidence shows, else "no recommendation".
"""

import copy
import json
import re

import pytest

from pg.freeze.store import read_records
from pg.labels import tasks as T
from pg.core.decimal_ctx import D
from pg.labels.step7 import NameInfo, CardContext, _escalation
from scripts import sample_steps as S


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _served(task):
    """The JSON payload inside the task's <client_document> wrapper."""
    return json.loads(task["inputs"].split("\n", 1)[1].rsplit("\n", 1)[0])


def _records_of(task, pk):
    return [ln["record_id"] for item in _served(task) if item["party_key"] == pk for ln in item["lines"]]


def _attempt(task):
    return int(task["task_id"].split("-A", 1)[1].split("-")[0])


def _finding(fid, rids, rule=None):
    # test_findings.v1 (04 §6.7): a label finding names its records, not a printed place; rule = {statement, test}
    return {"finding_id": fid, "severity": "blocking", "kind": "label", "locator": None,
            "printed_value": None, "extracted_value": None, "record_ids": rids,
            "rule": {"statement": "these lines are a different category", "test": rule} if rule else None,
            "text": "wrong label"}


class Scripted:
    """The recorded replay, changed per task by `vote(task, sub)` / `test(task, sub)` hooks; logs every call."""

    def __init__(self, vote=None, test=None, session=None):
        self.base = T.ReplayProvider(S.SAMPLE / "replay")
        self.vote, self.test, self.session = vote, test, session
        self.calls = []

    def submit(self, task):
        session, sub = self.base.submit(task)
        sub = copy.deepcopy(sub)
        self.calls.append((task["task_id"], bool(task.get("reask"))))
        # person votes (part 4.6) pass through unchanged: these hooks change label votes and the label check only
        hook = self.test if task["kind"] == "label_test" else (self.vote if task["kind"].startswith("label_vote_") else None)
        if hook:
            sub = hook(task, sub)
        return (self.session(task, session) if self.session else session), sub


@pytest.fixture(scope="module")
def plain(tmp_path_factory):
    """One untouched run, for the labels the sample gets with no changes."""
    base = tmp_path_factory.mktemp("plain")
    job_dir, job = S.prepare(regenerate=False, data_dir=base)
    S.step6(job_dir, job)
    r7 = S.step7(job_dir, job, data_dir=base)
    assert r7["status"] == "passed"
    return _read(job_dir / "step7" / "labels.json")


def _run(tmp_path, provider, **kw):
    job_dir, job = S.prepare(regenerate=False, data_dir=tmp_path)
    S.step6(job_dir, job)
    r7 = S.step7(job_dir, job, data_dir=tmp_path, provider=provider, **kw)
    out = job_dir / "step7"
    return r7, out, _read(out / "attempts.json")


def _verdicts(out, task_id):
    return [s["verdict"] for s in _read(out / "submissions.json") if s["task_id"] == task_id]


def _fill_missing_votes(categories):
    """A vote hook that votes for names the recorded vote never saw (names sent back from label memory)."""
    def hook(task, sub):
        have = {v["party_key"] for v in sub["votes"]}
        sub["votes"] += [{"party_key": pk, "category": categories[pk], "reason_quote": pk}
                         for pk in task["party_keys"] if pk not in have]
        return sub
    return hook


def _category_of(labels, pk):
    return next(v["category"] for v in labels.values() if v["party_key"] == pk)


# ---- defect 1: one re-ask for a bad shape (04 §2.4) ----

def test_a_bad_shape_vote_is_reasked_once_and_is_not_a_try(tmp_path):
    def vote(task, sub):
        if task["kind"] == "label_vote_1" and not task.get("reask"):
            sub["votes"][0]["reason_quote"] = 5          # a JSON number: fails the schema
        return sub
    p = Scripted(vote=vote)
    r7, out, attempts = _run(tmp_path, p)
    assert r7["status"] == "passed" and r7["attempt"] == 1
    v1 = "T7-VOTE-A1-B01-V1"
    assert _verdicts(out, v1) == ["reasked", "accepted"]
    assert [c for c in p.calls if c[0] == v1] == [(v1, False), (v1, True)]
    reasked = next(s for s in _read(out / "submissions.json") if s["verdict"] == "reasked")
    assert any(r.startswith("SCHEMA") for r in reasked["reasons"])   # the validator message goes back with the re-ask
    assert len(attempts) == 1


def test_a_second_bad_shape_counts_as_a_failed_try(tmp_path):
    def vote(task, sub):
        if task["kind"] == "label_vote_1" and _attempt(task) == 1:
            sub["votes"][0]["reason_quote"] = "text that is not in the inputs"
        return sub
    r7, out, attempts = _run(tmp_path, Scripted(vote=vote))
    assert [a["status"] for a in attempts] == ["retrying", "passed"]
    assert attempts[0]["problems"] == ["vote_submissions_accepted"]
    assert attempts[0]["failing_set"]["rejected"] == ["label_vote_1"]
    assert r7["status"] == "passed" and r7["attempt"] == 2


def test_a_same_session_refusal_is_a_failed_try_without_a_reask(tmp_path):
    def session(task, ws):
        return "ws-replay-T7-VOTE-A1-B01-V1" if task["task_id"] == "T7-VOTE-A1-B01-V2" else ws
    p = Scripted(session=session)
    r7, out, attempts = _run(tmp_path, p)
    assert [c for c in p.calls if c[0] == "T7-VOTE-A1-B01-V2"] == [("T7-VOTE-A1-B01-V2", False)]
    assert [a["status"] for a in attempts] == ["retrying", "passed"]
    assert attempts[0]["failing_set"]["rejected"] == ["label_vote_2"]


def test_a_wrong_direction_vote_is_a_failed_try_without_a_reask():
    task = {"task_id": "T", "party_keys": ["PK-0001"], "differ_session_from": [],
            "inputs": T.client_document("x", [{"party_key": "PK-0001", "name": "ACME TOOLS"}])}
    sub = {"votes": [{"party_key": "PK-0001", "category": "customer_receipts", "reason_quote": "ACME TOOLS"}],
           "basis": "b", "model_self_report": "m", "canaries_seen": []}
    errs = T.check_vote(task, sub, S.load_labels(), {"PK-0001": {"out"}}, {}, "ws")
    assert errs and not T.is_bad_shape(errs)
    assert T.is_bad_shape(["SCHEMA: x", "PK-0001: the quote is not exact text from the inputs"])
    assert not T.is_bad_shape([])


def test_a_bad_shape_tester_submission_is_reasked(tmp_path):
    def test(task, sub):
        if not task.get("reask"):
            del sub["checklist"]["sensitive_classes"]
        return sub
    r7, out, attempts = _run(tmp_path, Scripted(test=test))
    assert r7["status"] == "passed" and len(attempts) == 1
    assert _verdicts(out, "T7-TEST-A1") == ["reasked", "accepted"]


def test_the_replay_provider_plays_the_recorded_reask(tmp_path):
    rec = _read(S.SAMPLE / "replay" / "label_test.json")
    first = copy.deepcopy(rec["submission"])
    first["verdict"] = "fail"
    (tmp_path / "label_test.json").write_text(json.dumps(dict(rec, submission=first, reask_submission=rec["submission"])),
                                              encoding="utf-8")
    p = T.ReplayProvider(tmp_path)
    task = {"task_id": "T7-TEST-A1", "kind": "label_test"}
    assert p.submit(task)[1]["verdict"] == "fail"
    assert p.submit(dict(task, reask={"validator_message": ["x"]}))[1]["verdict"] == "pass"


# ---- defect 2: retries, send-back to a vote, stagnation (04 §2.4, §9.4) ----

def test_a_wrong_label_goes_back_to_a_vote_and_the_retry_can_pass(tmp_path, plain):
    def test(task, sub):
        if _attempt(task) == 1:
            sub["findings"] = [_finding("F1", _records_of(task, "PK-0001")[:1])]
            sub["verdict"] = "fail"
        return sub
    cats = {"PK-0001": _category_of(plain, "PK-0001")}
    r7, out, attempts = _run(tmp_path, Scripted(vote=_fill_missing_votes(cats), test=test))
    assert [a["status"] for a in attempts] == ["retrying", "passed"]
    assert attempts[0]["failing_set"]["wrong_label_names"] == ["PK-0001"]
    assert attempts[1]["sent_back"] == ["PK-0001"]
    sources = {v["label_source"] for v in _read(out / "labels.json").values() if v["party_key"] == "PK-0001"}
    assert sources and not any(s.startswith("memory") for s in sources), sources   # re-voted, not from memory
    assert any("PK-0001" in t["party_keys"] for t in (_read(p) for p in (out / "tasks").glob("T7-VOTE-A2-*.json")))


def test_a_rejected_tester_submission_is_retried_not_escalated(tmp_path):
    def test(task, sub):
        if _attempt(task) == 1:
            sub["verifications"] = [{"x": "y"}]     # wrong work for a label test, both times on try 1
        return sub
    r7, out, attempts = _run(tmp_path, Scripted(test=test))
    assert [a["status"] for a in attempts] == ["retrying", "passed"]
    assert attempts[0]["problems"] == ["tester_accepted"]


def test_a_finding_naming_its_records_stands_even_with_a_rule_code_cannot_apply(tmp_path, plain):
    """J-2026-11C2BC: the label check named the records of a big line left 'unknown' and added a general rule
    ("label == 'unknown' and amount above the job money threshold"). The records are enough: the submission is
    accepted, the name is voted again, the rule is not applied."""
    def test(task, sub):
        if _attempt(task) == 1:
            sub["findings"] = [_finding("F1", _records_of(task, "PK-0001")[:1],
                                        "label == 'unknown' and amount above the job money threshold")]
            sub["verdict"] = "fail"
        return sub
    cats = {"PK-0001": _category_of(plain, "PK-0001")}
    r7, out, attempts = _run(tmp_path, Scripted(vote=_fill_missing_votes(cats), test=test))
    assert "tester_accepted" not in attempts[0]["problems"]                # not refused as a bad shape
    assert [a["status"] for a in attempts] == ["retrying", "passed"]


def test_the_same_failing_set_twice_escalates_at_once(tmp_path, plain):
    def test(task, sub):
        sub["findings"] = [_finding("F1", _records_of(task, "PK-0001")[:1])]
        sub["verdict"] = "fail"
        return sub
    cats = {"PK-0001": _category_of(plain, "PK-0001")}
    r7, out, attempts = _run(tmp_path, Scripted(vote=_fill_missing_votes(cats), test=test))
    assert [a["status"] for a in attempts] == ["retrying", "escalated"]     # not 3 tries: stagnation
    assert r7["escalation"]["reason"] == "stagnation"
    assert _read(out / "gate.json")["escalation"]["reason"] == "stagnation"


def test_tries_run_out_at_the_retry_limit(tmp_path, plain):
    flagged = {1: "PK-0001", 2: "PK-0003", 3: "PK-0008"}   # a different failing set each try: no stagnation

    def test(task, sub):
        sub["findings"] = [_finding("F1", _records_of(task, flagged[_attempt(task)])[:1])]
        sub["verdict"] = "fail"
        return sub
    cats = {pk: _category_of(plain, pk) for pk in flagged.values()}
    r7, out, attempts = _run(tmp_path, Scripted(vote=_fill_missing_votes(cats), test=test))
    assert [a["status"] for a in attempts] == ["retrying", "retrying", "escalated"]
    assert r7["attempt"] == 3 and r7["escalation"]["reason"] == "tries_used"
    assert attempts[2]["sent_back"] == ["PK-0001", "PK-0003"]


def test_a_failure_no_vote_can_fix_escalates_at_once(tmp_path):
    def test(task, sub):   # a tester rule that moves almost all money out to "other": "Other" over its share
        sub["findings"] = [_finding("F1", [], "description contains 'e' => other_out")]
        return sub
    r7, out, attempts = _run(tmp_path, Scripted(test=test))
    assert "other_within_share" in r7["problems"]
    assert [a["status"] for a in attempts] == ["escalated"]
    assert r7["escalation"]["reason"] == "not_retryable"


def test_waiting_for_a_person_is_still_not_an_escalation(tmp_path):
    r7, out, attempts = _run(tmp_path, Scripted(), answers=False, timeout_elapsed=False)
    assert r7["status"] == "waiting_person" and "escalation" not in r7
    assert len(attempts) == 1


# ---- defect 3: the escalation card follows the evidence (04 §3.18a) ----

def _ev(split=(), wrong=(), findings=(), rejected=()):
    return {"split_votes_above_threshold": list(split), "wrong_label_names": list(wrong),
            "wrong_label_findings": list(findings), "vote_tasks_rejected": list(rejected)}


RULE = "description contains 'REVERSAL' => own_transfer_in"


class _ConfirmingReader:
    """Stands in for the original files: every locator shows the locked record's printed amount."""

    def __init__(self, recs):
        self.amounts = {(r["file_id"], r["locator"]["line"]): r["printed"]["amount"] for r in recs}

    def reread(self, file_id, locator, printed=None, inventory_ids=None):
        return self.amounts.get((file_id, locator["line"]))


def _ctx():
    """Three names with one line each; every line mentions REVERSAL, so the pattern rule hits all three."""
    recs, by_pk = [], {}
    for n, pk in enumerate(("PK-0001", "PK-0003", "PK-0022"), start=1):
        rec = {"record_id": f"F1-R{n:04d}", "file_id": "F1", "seq": n, "abs_amount": D(f"{n}00"),
               "description": f"ACH CREDIT REVERSAL {n}", "locator": {"kind": "csv", "line": n + 1, "field": 3},
               "printed": {"amount": f"{n}00.00"}}
        recs.append(rec)
        by_pk[pk] = NameInfo(pk.lower(), pk, f"NAME {n}", [rec], value_in=D(f"{n}00"))
    questions = [{"subject": "party:PK-0022", "votes": {"variant_1": "government_receipts",
                                                        "variant_2": "government_receipts",
                                                        "variant_3": "customer_receipts"}}]
    return CardContext(by_pk, questions, recs, _ConfirmingReader(recs))


@pytest.mark.parametrize("ev,situation,option,strength", [
    (_ev(split=["PK-0022"]), "split_votes_above_threshold", "label_by_hand", "strong"),
    (_ev(wrong=["PK-0001", "PK-0003"], findings=[{"finding_id": "F1", "rule": RULE, "party_keys": ["PK-0001"]},
                                                 {"finding_id": "F2", "rule": RULE, "party_keys": ["PK-0003"]}]),
     "tester_wrong_labels_share_pattern", "send_back", "moderate"),
    (_ev(split=["PK-0022"], wrong=["PK-0001"], findings=[{"finding_id": "F1", "rule": RULE, "party_keys": ["PK-0001"]}]),
     "split_votes_above_threshold", "label_by_hand", "strong"),        # both: the first row of the rule table
])
def test_the_card_recommends_from_the_situation_found(ev, situation, option, strength):
    card = _escalation(ev, ["tester_found_no_wrong_label"], None, _ctx())
    assert card["situation"] == situation
    assert card["recommendation"]["option"] == option and card["recommendation"]["strength"] == strength


@pytest.mark.parametrize("ev", [
    _ev(wrong=["PK-0001"], findings=[{"finding_id": "F1", "rule": None, "party_keys": ["PK-0001"]}]),
    _ev(wrong=["PK-0001", "PK-0003"], findings=[{"finding_id": "F1", "rule": RULE, "party_keys": ["PK-0001"]},
                                                {"finding_id": "F2", "rule": None, "party_keys": ["PK-0003"]}]),
    _ev(wrong=["PK-0001", "PK-0003"],
        findings=[{"finding_id": "F1", "rule": RULE, "party_keys": ["PK-0001"]},
                  {"finding_id": "F2", "rule": "description contains 'NEFT' => loan_in", "party_keys": ["PK-0003"]}]),
    _ev(rejected=["T7-VOTE-A3-B01-V1"]),
    _ev(),
])
def test_with_no_matching_situation_the_card_has_no_recommendation(ev):
    card = _escalation(ev, ["vote_submissions_accepted"], None, _ctx())
    assert card["situation"] is None and card["recommendation"] is None
    assert card["no_recommendation_text"] == "We don't have a recommendation for this one."
    assert card["choices"] == ["label_by_hand", "send_back"] and card["failing_checks"] == ["vote_submissions_accepted"]


def test_a_wrong_label_without_a_rule_escalates_with_no_recommendation(tmp_path, plain):
    def test(task, sub):
        sub["findings"] = [_finding("F1", _records_of(task, "PK-0001")[:1])]
        return sub
    r7, _, _ = _run(tmp_path, Scripted(vote=_fill_missing_votes({"PK-0001": _category_of(plain, "PK-0001")}), test=test))
    card = r7["escalation"]
    assert card["situation"] is None and card["recommendation"] is None   # was: "split votes" or "pattern", wrongly
    assert card["subjects"]["wrong_label_names"] == ["PK-0001"]


def test_a_timed_out_split_vote_above_the_threshold_gets_the_split_vote_card(tmp_path, plain):
    def test(task, sub):
        sub["findings"] = [_finding("F1", _records_of(task, "PK-0001")[:1])]
        return sub
    r7, out, _ = _run(tmp_path, Scripted(vote=_fill_missing_votes({"PK-0001": _category_of(plain, "PK-0001")}), test=test),
                      answers=False, timeout_elapsed=True)
    assert _read(out / "evidence.json")["split_votes_above_threshold"] == ["PK-0022"]
    card = r7["escalation"]
    assert card["situation"] == "split_votes_above_threshold"
    assert card["recommendation"]["option"] == "label_by_hand" and card["recommendation"]["rule_id"] == "esc7_split_votes_above_threshold"


# ---- audit fix A3: the canary check (03 §6.2) ----

def test_a_vote_reporting_another_voters_canary_is_a_failed_try(tmp_path):
    v1 = "T7-VOTE-A1-B01-V1"

    def vote(task, sub):
        if task["task_id"] == "T7-VOTE-A1-B01-V2":   # this chat also saw variant 1's session (same conversation)
            sub["canaries_seen"] = [T.session_canary(f"ws-replay-{v1}")]
        return sub
    p = Scripted(vote=vote)
    r7, out, attempts = _run(tmp_path, p)
    assert [c for c in p.calls if c[0] == "T7-VOTE-A1-B01-V2"] == [("T7-VOTE-A1-B01-V2", False)]   # no re-ask
    assert [a["status"] for a in attempts] == ["retrying", "passed"]
    assert attempts[0]["failing_set"]["rejected"] == ["label_vote_2"]


def test_a_tester_reporting_a_voters_canary_is_refused(tmp_path):
    def test(task, sub):
        if _attempt(task) == 1:
            sub["canaries_seen"] = [T.session_canary("ws-replay-T7-VOTE-A1-B01-V3")]
        return sub
    r7, out, attempts = _run(tmp_path, Scripted(test=test))
    assert [a["status"] for a in attempts] == ["retrying", "passed"]
    assert attempts[0]["problems"] == ["tester_accepted"]


def test_its_own_or_an_unrelated_canary_is_accepted(tmp_path):
    def vote(task, sub):
        sub["canaries_seen"] = [T.session_canary(f"ws-replay-{task['task_id']}"), "amber-falcon-91"]
        return sub
    r7, out, attempts = _run(tmp_path, Scripted(vote=vote))
    assert r7["status"] == "passed" and len(attempts) == 1
    subs = _read(out / "submissions.json")
    assert all(s["canary"] == T.session_canary(s["session"]) for s in subs)    # recorded per task (03 §6.2)
    tasks = [_read(p) for p in (out / "tasks").glob("T7-*.json")]
    assert tasks and all(t["canary_question"] == T.CANARY_QUESTION for t in tasks)


def test_a_session_canary_is_stable_and_differs_between_sessions():
    a, b = T.session_canary("ws-1"), T.session_canary("ws-2")
    assert a == T.session_canary("ws-1") and a != b
    assert re.fullmatch(r"[a-z]+-[a-z]+-\d{2}", a)


def test_the_canary_refusal_is_not_a_bad_shape():
    assert not T.is_bad_shape(["REFUSED_CANARY: the submission reports the canary of the session that did X"])


# ---- missing test: a tester's rule is applied to every matching record (04 §9.4, D-45) ----

def test_a_tester_rule_is_applied_to_every_matching_record(tmp_path, plain):
    rule = "description contains 'ach' => rent"            # money-out category: only money-out lines may take it

    def test(task, sub):
        sub["findings"] = [_finding("F1", [], rule)]
        return sub
    r7, out, attempts = _run(tmp_path, Scripted(test=test))
    assert r7["status"] == "passed" and len(attempts) == 1
    store = sorted((out.parent / "step6" / "fact_store").glob("v*"))[-1]
    bank = read_records(store / "records" / "F1.parquet")
    labels = _read(out / "labels.json")
    served = {ln["record_id"] for item in _served(_read_task(out, "T7-TEST-A1")) for ln in item["lines"]}
    hits = [r for r in bank if "ach" in r["description"].lower()]
    out_hits = [r for r in hits if r["amount"] < 0]
    in_hits = [r for r in hits if r["amount"] >= 0]
    assert out_hits and in_hits
    assert any(r["record_id"] not in served for r in out_hits)    # reaches lines the tester never saw
    x17 = {q["subject"].split(":", 1)[1] for q in _read(out / "questions.json") if q.get("check") == "X-17"}
    for r in out_hits:                                             # computed here from the locked descriptions
        if r["record_id"] in x17:
            # moved into operating spend, where its warning word ("interest") opened a question nobody answered:
            # owner decision 2 (2026-10-15) then keeps the payment out, tagged A
            lab = labels[r["record_id"]]
            assert (lab["category"], lab["label_source"]) == ("unsorted_assumed", "question:x17_timeout")
            continue
        assert labels[r["record_id"]]["category"] == "rent"
        assert labels[r["record_id"]]["label_source"] == "tester_rule:F1"
    assert any(r["record_id"] not in x17 for r in out_hits)
    for r in in_hits:                                              # the rule's category does not fit money in
        assert labels[r["record_id"]] == plain[r["record_id"]]
    untouched = [r for r in bank if "ach" not in r["description"].lower()]
    assert all(labels[r["record_id"]] == plain[r["record_id"]] for r in untouched)


def _read_task(out, task_id):
    """The task as served: the stored task record plus the inputs file written next to it."""
    return dict(_read(out / "tasks" / f"{task_id}.json"),
                inputs=(out / "tasks" / f"{task_id}.inputs.txt").read_text(encoding="utf-8"))
