"""Owner decision A1 (a), 2026-10-16 (Tasks-7-8-Open-Owner-Decisions-2026-10-15.pdf):

"A person confirms each account's class with a classification fact, into a class list the owner approves."

So at step 7 every trial-balance and general-ledger account gets its class only from an active `classification` fact
(04 §8) whose value is a class of `registry/labels.yaml` `account_classes`, or from a person's answer. Nothing is
guessed: an account with no such fact becomes a question for a person (it holds step 7, item 92); no answer by the
timeout leaves it "unclassified", tagged A, and listed for sign-off.

The job is the pack's Indian synthetic sample (`development-and-testing/testdata/sample_in`, 06 §3.5 G-IN; owner choice 2026-10-16), with a
trial balance added as at the end of FY24-25 (G-IN has none). Made-up data only (S6). Expected classes come from the
facts and answers the tests give, never from the code.
"""

import pytest

from pg.labels.registry import load_labels
import ledger_fixture as LF

AS_AT = "31-03-2025"            # printed DD-MM-YYYY, the end of FY24-25 (April-March)
TB = [("Current account - bank", "1000", "22566956.96", "0.00"),
      ("Sundry debtors", "1100", "1500000.00", "0.00"),
      ("Sales", "4000", "0.00", "45178680.00"),
      ("Purchases", "5000", "30000000.00", "0.00"),
      ("Rent", "6000", "1320000.00", "0.00"),
      ("Capital account", "3000", "0.00", "10208276.96")]
CLASSES = {"Current account - bank": "bank", "Sundry debtors": "receivables", "Sales": "revenue",
           "Purchases": "cost_of_sales", "Rent": "operating_expenses", "Capital account": "equity"}


def _facts(skip=()):
    return [LF.classification(f"F-01{n:02d}", acct, cls) for n, (acct, cls) in enumerate(sorted(CLASSES.items()))
            if acct not in skip]


def _run(tmp_path, facts=(), answers=(), timeout=True, files=None):
    files = files if files is not None else [LF.trial_balance("F3", TB, as_at=AS_AT)]
    job_dir, job, r6 = LF.job_with_files(tmp_path, files, extra_facts=facts)
    assert r6["status"] == "passed", r6["problems"]
    r7 = LF.step7(job_dir, job, tmp_path, extra_answers=answers, timeout=timeout)
    out = job_dir / "step7"
    return r7, out, LF.read(out / "labels.json")


def _account_questions(out):
    return [q for q in LF.read(out / "questions.json") if q.get("origin") == "account_class"]


def _tb_label(labels, account, file_id="F3"):
    n = next(i for i, a in enumerate(TB, start=1) if a[0] == account)
    return labels[f"{file_id}-R{n:04d}"]


def _signoff(out, kind):
    return [s for s in LF.read(out / "signoff_items.json") if s["kind"] == kind]


# ---------------------------------------------------------------- the class list

def test_the_class_list_is_approved_with_one_statement_each_and_no_category_ids():
    reg = load_labels()
    assert reg.status == "approved"  # decision 21; approved by the owner 2026-11-27
    assert {"revenue", "bank"} <= set(reg.account_classes)   # the two A3 reads
    assert all(c.statement in ("pl", "bs") for c in reg.account_classes.values())
    assert not set(reg.account_classes) & set(reg.categories)
    assert not {"unclassified", "n/a"} & set(reg.account_classes)


# ---------------------------------------------------------------- classified by a fact

def test_every_account_with_a_fact_gets_that_class_and_no_question(tmp_path):
    facts = _facts()
    r7, out, labels = _run(tmp_path, facts=facts)
    assert r7["status"] == "passed", r7["problems"]
    by_subject = {f["subject"]: f["fact_id"] for f in facts}
    for account, cls in CLASSES.items():
        lab = _tb_label(labels, account)
        assert (lab["account_class"], lab["label_source"], lab["tag"]) == (cls, f"fact:{by_subject[account]}", "V")
    assert _account_questions(out) == []


def test_a_fact_whose_value_is_a_money_category_does_not_classify_an_account(tmp_path):
    facts = _facts(skip=["Sales"]) + [LF.classification("F-0199", "Sales", "customer_receipts")]
    r7, out, labels = _run(tmp_path, facts=facts, timeout=True)
    assert _tb_label(labels, "Sales")["account_class"] == "unclassified"
    assert [q["account"] for q in _account_questions(out)] == ["Sales"]


def test_an_account_class_fact_never_labels_bank_lines(tmp_path):
    _, _, before = _run(tmp_path / "a", facts=_facts())
    # "Sunrise Estates" is a payee in the sample's bank file; a class fact on that name must not touch its lines
    _, _, after = _run(tmp_path / "b", facts=_facts() + [LF.classification("F-0198", "Sunrise Estates", "bank")])
    bank = {rid: lab for rid, lab in after.items() if rid.startswith("F1-")}
    assert bank == {rid: lab for rid, lab in before.items() if rid.startswith("F1-")}


# ---------------------------------------------------------------- no fact: a question for a person

def test_an_account_without_a_fact_becomes_a_question_that_holds_step_7(tmp_path):
    r7, out, labels = _run(tmp_path, facts=_facts(skip=["Rent"]), timeout=False)
    qs = _account_questions(out)
    assert [q["account"] for q in qs] == ["Rent"]
    q = qs[0]
    assert q["kind"] == "label" and q["blocks_gate"] is True and q["conservative_option"] == "A"
    assert q["subject"].startswith("account:") and q["answer"] is None
    assert [o["account_class"] for o in q["options"]] == ["unclassified", None]   # A leave it, B a person picks
    assert q["recommendation"] is None and q["no_recommendation_text"]          # no proof to recommend a class from
    assert q["question_id"] in LF.read(out / "evidence.json")["waiting_questions"]
    assert r7["status"] != "passed"
    assert _tb_label(labels, "Rent")["account_class"] == "unclassified"


def test_a_persons_answer_classifies_the_account_and_records_a_fact(tmp_path):
    _, out, _ = _run(tmp_path / "ask", facts=_facts(skip=["Rent"]), timeout=False)
    key = _account_questions(out)[0]["subject"].split(":", 1)[1]
    answer = {"account_key": key, "account_class": "operating_expenses", "by": LF.PERSON}
    r7, out, labels = _run(tmp_path / "answer", facts=_facts(skip=["Rent"]), answers=[answer], timeout=False)
    lab = _tb_label(labels, "Rent")
    assert (lab["account_class"], lab["label_source"], lab["tag"]) == ("operating_expenses", "person", "V")
    new = LF.read(out / "new_facts.json")
    assert len(new) == 1
    f = new[0]
    assert (f["kind"], f["subject"], f["value"], f["recorded_by"], f["status"]) == (
        "classification", "Rent", {"type": "enum", "v": "operating_expenses"}, LF.PERSON, "active")
    assert r7["status"] == "passed", r7["problems"]


def test_the_recorded_fact_classifies_the_account_on_the_next_run(tmp_path):
    _, out, _ = _run(tmp_path / "ask", facts=_facts(skip=["Rent"]), timeout=False)
    key = _account_questions(out)[0]["subject"].split(":", 1)[1]
    _, out, _ = _run(tmp_path / "answer", facts=_facts(skip=["Rent"]),
                     answers=[{"account_key": key, "account_class": "operating_expenses", "by": LF.PERSON}])
    recorded = LF.read(out / "new_facts.json")
    r7, out, labels = _run(tmp_path / "next", facts=_facts(skip=["Rent"]) + recorded)
    assert _tb_label(labels, "Rent")["label_source"] == f"fact:{recorded[0]['fact_id']}"
    assert _account_questions(out) == []


def test_choosing_to_leave_it_unclassified_is_an_assumption_listed_for_sign_off(tmp_path):
    _, out, _ = _run(tmp_path / "ask", facts=_facts(skip=["Rent"]), timeout=False)
    key = _account_questions(out)[0]["subject"].split(":", 1)[1]
    r7, out, labels = _run(tmp_path / "answer", facts=_facts(skip=["Rent"]),
                           answers=[{"account_key": key, "account_class": "unclassified", "by": LF.PERSON}],
                           timeout=False)
    lab = _tb_label(labels, "Rent")
    assert (lab["account_class"], lab["label_source"], lab["tag"]) == ("unclassified", "person", "A")
    assert [s["account"] for s in _signoff(out, "account_unclassified")] == ["Rent"]
    assert LF.read(out / "new_facts.json") == []
    assert r7["status"] == "passed", r7["problems"]


def test_no_answer_by_the_timeout_leaves_it_unclassified_tagged_a(tmp_path):
    r7, out, labels = _run(tmp_path, facts=_facts(skip=["Rent"]), timeout=True)
    lab = _tb_label(labels, "Rent")
    assert (lab["account_class"], lab["label_source"], lab["tag"]) == ("unclassified", "question:timed_out", "A")
    assert [s["account"] for s in _signoff(out, "account_unclassified")] == ["Rent"]
    assert r7["status"] == "passed", r7["problems"]


@pytest.mark.parametrize("bad", ["customer_receipts", "made_up_class", None])
def test_an_answer_that_is_not_a_class_is_refused_and_the_question_stays_open(tmp_path, bad):
    _, out, _ = _run(tmp_path / "ask", facts=_facts(skip=["Rent"]), timeout=False)
    key = _account_questions(out)[0]["subject"].split(":", 1)[1]
    r7, out, labels = _run(tmp_path / "answer", facts=_facts(skip=["Rent"]),
                           answers=[{"account_key": key, "account_class": bad, "by": LF.PERSON}], timeout=False)
    assert _account_questions(out)[0]["answer"] is None
    assert [s["account_key"] for s in _signoff(out, "rejected_answer")] == [key]
    assert _tb_label(labels, "Rent")["account_class"] == "unclassified"


def test_two_facts_that_disagree_become_a_question_never_a_pick(tmp_path):
    facts = _facts() + [LF.classification("F-0197", "Rent", "cost_of_sales")]
    r7, out, labels = _run(tmp_path, facts=facts, timeout=False)
    q = next(q for q in _account_questions(out) if q["account"] == "Rent")
    assert q["why_queued"] == ["facts_disagree"]
    assert _tb_label(labels, "Rent")["account_class"] == "unclassified"


# ---------------------------------------------------------------- general-ledger accounts

def test_general_ledger_accounts_are_classified_the_same_way(tmp_path):
    gl = LF.general_ledger("F4", [
        ("4000 Sales", "30-03-2025", "Sales", "1001", "Kaveri Foods Pvt Ltd", "", "-50000.00", "-50000.00"),
        ("4000 Sales", "31-03-2025", "Sales", "1002", "Kaveri Foods Pvt Ltd", "", "-25000.00", "-75000.00"),
        ("6100 Rent", "31-03-2025", "Journal", "77", "Sunrise Estates", "", "110000.00", "110000.00")])
    files = [LF.trial_balance("F3", TB, as_at=AS_AT), gl]
    r7, out, labels = _run(tmp_path, facts=_facts() + [LF.classification("F-0196", "4000 Sales", "revenue")],
                           files=files, timeout=False)
    assert labels["F4-R0001"]["account_class"] == labels["F4-R0002"]["account_class"] == "revenue"
    assert labels["F4-R0001"]["label_source"] == "fact:F-0196"
    assert [q["account"] for q in _account_questions(out)] == ["6100 Rent"]
    assert labels["F4-R0003"]["account_class"] == "unclassified"


def test_bank_and_sales_rows_carry_no_account_class(tmp_path):
    _, _, labels = _run(tmp_path, facts=_facts())
    for rid, lab in labels.items():
        if rid.startswith(("F1-", "F2-")):
            assert (lab["account_class"], lab["as_at"]) == ("n/a", "")
