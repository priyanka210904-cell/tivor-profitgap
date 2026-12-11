"""Decision 17, stage 1, at step 7: account ledgers (04 §6.3 `account_ledger`).

- A ledger is an account keyed by its printed name (owner rule 2026-10-16) and gets its class like A1: only from a
  person-confirmed `classification` fact or a person's answer; no class, no use as a bank account.
- A bank-class ledger (a Tally bank book) is a bank record: its lines are labelled like bank lines (04 §9.2), the party
  read from Tally's Particulars column, and the hard rule "voucher type Contra -> own-account transfer" applies. Only
  the parts of a composite "(as per details)" voucher are labelled (04 A-14). Ledgers of other classes (a loan, a
  sister company) carry their class only, so no payment is counted twice.
- Owner decision 2026-10-17: when a bank-class ledger and a bank statement overlap in dates, a person confirms which one
  feeds that account's figures (kept as a fact); the other is marked `feeds = no`. Code never adds both.

The job is the pack's Indian synthetic sample (06 §3.5 G-IN). Made-up data only (S6).
"""

import pytest

import ledger_fixture as LF
from test_decision17_stage1_step6_ledgers import BANK

BOOK_NAME = "Current account - bank"


def _book(file_id="F5"):
    return LF.account_ledger(file_id, BOOK_NAME, BANK, opening="1250000.00", side="Dr")


def _loan():
    return LF.account_ledger("F6", "Packing credit loan A/c", [
        {"date": "03-04-2024", "vch": "Receipt", "no": "7", "party": BOOK_NAME, "debit": "200000.00"},
        {"date": "15-04-2024", "vch": "Journal", "no": "8", "party": "PC interest", "credit": "12500.00"},
    ], opening="2500000.00", side="Cr")


def _cls(fid, name, cls):
    return LF.classification(fid, name, cls)


def _run(tmp_path, files, facts=(), answers=(), timeout=True):
    job_dir, job, r6 = LF.job_with_files(tmp_path, files, extra_facts=list(facts))
    assert r6["status"] == "passed", r6["problems"]
    r7 = LF.step7(job_dir, job, tmp_path, extra_answers=answers, timeout=timeout)
    out = job_dir / "step7"
    return r7, out, LF.read(out / "labels.json")


def _rows(labels, fid):
    return {rid: lab for rid, lab in labels.items() if rid.startswith(f"{fid}-")}


def _q(out, origin):
    return [q for q in LF.read(out / "questions.json") if q.get("origin") == origin]


def _signoff(out, kind):
    return [s for s in LF.read(out / "signoff_items.json") if s["kind"] == kind]


def _book_answer(choice):
    return {"bank_source": "F5|F1", "choice": choice, "by": LF.PERSON}


# ---------------------------------------------------------------- the ledger's class

def test_a_ledger_is_classed_by_its_printed_name(tmp_path):
    _, out, labels = _run(tmp_path, [_loan()], facts=[_cls("F-0201", "Packing credit loan A/c", "loans")])
    rows = _rows(labels, "F6")
    assert {(l["account_class"], l["label_source"], l["category"], l["feeds"]) for l in rows.values()} == {
        ("loans", "fact:F-0201", "n/a", "yes")}
    assert _q(out, "account_class") == []


def test_a_ledger_with_no_class_is_asked_about_and_never_used_as_a_bank(tmp_path):
    r7, out, labels = _run(tmp_path, [_book()], timeout=False)
    assert [q["account"] for q in _q(out, "account_class")] == [BOOK_NAME]
    assert r7["status"] != "passed"
    assert all(l["category"] == "n/a" and l["account_class"] == "unclassified" for l in _rows(labels, "F5").values())


def test_a_non_bank_ledger_adds_nothing_to_money_in_or_out(tmp_path):
    _, base, _ = _run(tmp_path / "a", [])
    _, out, _ = _run(tmp_path / "b", [_loan()], facts=[_cls("F-0201", "Packing credit loan A/c", "loans")])
    ev_a, ev_b = LF.read(base / "evidence.json"), LF.read(out / "evidence.json")
    assert (ev_b["money_in"], ev_b["money_out"]) == (ev_a["money_in"], ev_a["money_out"])


# ---------------------------------------------------------------- a bank book overlapping a bank statement

def test_a_bank_book_and_a_statement_of_the_same_dates_open_a_source_question(tmp_path):
    r7, out, _ = _run(tmp_path, [_book()], facts=[_cls("F-0202", BOOK_NAME, "bank")], timeout=False)
    qs = _q(out, "bank_source")
    assert len(qs) == 1
    q = qs[0]
    assert (q["kind"], q["subject"], q["blocks_gate"]) == ("intake", "files:F5|F1", True)
    assert [o["choice"] for o in q["options"]] == ["statement", "ledger", "both"]
    assert q["question_id"] in LF.read(out / "evidence.json")["waiting_questions"]
    assert r7["status"] != "passed"


@pytest.mark.parametrize("choice,book_feeds,statement_feeds", [
    ("ledger", "yes", "no"), ("statement", "no", "yes"), ("both", "yes", "yes")])
def test_the_persons_choice_decides_which_file_feeds(tmp_path, choice, book_feeds, statement_feeds):
    r7, out, labels = _run(tmp_path, [_book()], facts=[_cls("F-0202", BOOK_NAME, "bank")],
                           answers=[_book_answer(choice)], timeout=False)
    assert r7["status"] == "passed", r7["problems"]
    assert {l["feeds"] for l in _rows(labels, "F5").values()} == {book_feeds}
    assert {l["feeds"] for l in _rows(labels, "F1").values()} == {statement_feeds}
    new = [f for f in LF.read(out / "new_facts.json") if f["subject"].startswith("bank_source:")]
    assert [(f["kind"], f["value"]["v"], f["recorded_by"]) for f in new] == [("question_answer", choice, LF.PERSON)]


def test_the_kept_fact_answers_the_same_pair_next_time(tmp_path):
    _, out, _ = _run(tmp_path / "a", [_book()], facts=[_cls("F-0202", BOOK_NAME, "bank")],
                     answers=[_book_answer("ledger")], timeout=False)
    kept = [f for f in LF.read(out / "new_facts.json") if f["subject"].startswith("bank_source:")]
    r7, out, labels = _run(tmp_path / "b", [_book()], facts=[_cls("F-0202", BOOK_NAME, "bank")] + kept, timeout=False)
    assert _q(out, "bank_source") == [] and r7["status"] == "passed", r7.get("problems")
    assert {l["feeds"] for l in _rows(labels, "F1").values()} == {"no"}


def test_no_answer_by_the_timeout_never_adds_both(tmp_path):
    _, out, labels = _run(tmp_path, [_book()], facts=[_cls("F-0202", BOOK_NAME, "bank")], timeout=True)
    feeds = ({l["feeds"] for l in _rows(labels, "F5").values()}, {l["feeds"] for l in _rows(labels, "F1").values()})
    assert feeds == ({"no"}, {"yes"})                 # the bank statement feeds; the book does not
    assert [s["subject"] for s in _signoff(out, "bank_source_assumed")] == ["files:F5|F1"]
    text = _signoff(out, "bank_source_assumed")[0]["text"]     # no comparison of the two files is built: never claim one
    assert "check" not in text and "not compared" in text and "left out of the figures" in text


@pytest.mark.parametrize("choice", ["statement", "ledger"])
def test_a_persons_source_choice_lists_nothing_that_claims_a_check(tmp_path, choice):
    _, out, _ = _run(tmp_path, [_book()], facts=[_cls("F-0300", BOOK_NAME, "bank")], answers=[_book_answer(choice)])
    assert _signoff(out, "bank_source_assumed") == []
    assert not any("check" in s.get("text", "") and "bank" in s.get("text", "") for s in LF.read(out / "signoff_items.json"))


@pytest.mark.parametrize("bad", [{"choice": "maybe"}, {"by": None}, {"bank_source": "F5|F9"}])
def test_a_bad_source_answer_is_refused(tmp_path, bad):
    ans = dict(_book_answer("ledger"), **bad)
    _, out, _ = _run(tmp_path, [_book()], facts=[_cls("F-0202", BOOK_NAME, "bank")], answers=[ans], timeout=False)
    assert _q(out, "bank_source")[0]["answer"] is None
    assert _signoff(out, "rejected_answer")


# ---------------------------------------------------------------- labelling a bank book that feeds

def test_a_feeding_bank_book_is_labelled_like_bank_lines(tmp_path):
    r7, out, labels = _run(tmp_path, [_book()], facts=[_cls("F-0202", BOOK_NAME, "bank")],
                           answers=[_book_answer("ledger")], timeout=True)
    rows = _rows(labels, "F5")
    recs = {r["record_id"]: r for r in _book()["envelope"]["records"]}
    contra = next(rid for rid, r in recs.items() if r["voucher_type"] == "Contra")
    assert (rows[contra]["category"], rows[contra]["label_source"]) == ("own_transfer_out", "rule:contra_out")
    parent = next(rid for rid, r in recs.items() if r["is_composite"])
    assert rows[parent]["category"] == "n/a"                      # the composite voucher itself is not counted
    parts = [rid for rid, r in recs.items() if r["parent_record_id"]]
    assert all(rows[p]["category"] not in ("n/a", None) for p in parts)    # its parts are
    assert all(l["account_class"] == "bank" for l in rows.values())
    ev = LF.read(out / "evidence.json")
    statement = sum(1 for rid in labels if rid.startswith("F1-"))
    assert len([rid for rid in labels if rid.startswith("F1-") and labels[rid]["category"] != "n/a"]) == 0 < statement
    assert ev["money_in"] == "835050.000000"                        # only the book feeds: one receipt
