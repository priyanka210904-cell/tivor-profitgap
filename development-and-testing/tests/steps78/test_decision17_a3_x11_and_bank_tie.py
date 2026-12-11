"""Owner decision A3 (c) with (ii) 0.5%, 2026-10-16 (Tasks-7-8-Open-Owner-Decisions-2026-10-15.pdf):

"(c) Both [X-11 register revenue against trial-balance revenue, and the trial balance's bank account against the bank
statement's closing balance], with (ii) 0.5%. Any difference, even under 0.5%, is still shown with its amount, never
hidden. Above 0.5% it blocks and becomes a question."

- Both engines read a dated trial balance (contract v5) and must agree byte for byte.
- X-11: |register − trial balance| ≤ 0.5% of the trial balance's revenue passes, with the difference kept and listed
  for sign-off when it is not zero; above that it blocks G8 and is written as a question.
- TB-BANK: the trial balance's bank accounts equal the bank statement's balance on the same date, exactly (the 0.5%
  is for X-11 only; a tie has zero tolerance, N7 and 04 A-07).

The job is the pack's Indian synthetic sample (`development-and-testing/testdata/sample_in`, 06 §3.5 G-IN; owner choice 2026-10-16) with a
trial balance added as at 31-03-2025, the end of FY24-25. Expected values come from the trial balances the tests write
and from the sample's own bank file and answer key, never from an engine. Made-up data only (S6).
"""

import json
from decimal import Decimal

import pytest

from pg.efm.step8 import run_step8
from pg.xtests import x11_compare
import ledger_fixture as LF
from test_decision17_a1_account_classes import AS_AT, CLASSES, _facts

FY, FY_PREV, Q4 = "FY24-25", "FY23-24", "FY24-25Q4"
KEY = json.loads((LF.SAMPLE / "key.json").read_text(encoding="utf-8"))
REVENUE = Decimal(KEY["metrics"][FY]["revenue_invoiced"])     # 4,51,78,680.00
CASH = Decimal(KEY["metrics"][FY]["closing_cash"])            # 2,25,66,956.96
BANK_ROWS = json.loads((LF.SAMPLE / "proved" / "F1.extraction.json").read_text(encoding="utf-8"))["records"]


def _bank_balance_on(iso):
    """The sample bank statement's own running balance at the end of a day (its last line dated on or before it)."""
    rows = [r for r in BANK_ROWS if r["date"] <= iso]
    return Decimal(max(rows, key=lambda r: r["seq"])["balance"])


def _tb(file_id="F3", sales=REVENUE, bank=CASH, as_at=AS_AT, extra=()):
    """A balanced trial balance: the capital account takes whatever balances the two sides."""
    lines = [("Current account - bank", "1000", f"{bank:.2f}", "0.00"),
             ("Sundry debtors", "1100", "1500000.00", "0.00"),
             ("Sales", "4000", "0.00", f"{sales:.2f}"),
             ("Purchases", "5000", "30000000.00", "0.00"),
             ("Rent", "6000", "1320000.00", "0.00")] + list(extra)
    debit = sum(Decimal(x[2]) for x in lines)
    credit = sum(Decimal(x[3]) for x in lines)
    gap = debit - credit
    lines.append(("Capital account", "3000", "0.00", f"{gap:.2f}") if gap >= 0 else
                 ("Capital account", "3000", f"{-gap:.2f}", "0.00"))
    return LF.trial_balance(file_id, lines, as_at=as_at)


def _step8(tmp_path, files, facts=None, timeout=True):
    facts = _facts() if facts is None else facts
    job_dir, job, r6 = LF.job_with_files(tmp_path, files, extra_facts=facts)
    assert r6["status"] == "passed", r6["problems"]
    r7 = LF.step7(job_dir, job, tmp_path, timeout=timeout)
    assert r7["status"] == "passed", r7["problems"]
    r8 = run_step8(job_dir, replay_dir=LF.SAMPLE / "replay")
    return job_dir, r8


def _efm(job_dir, r8):
    return LF.read(job_dir / "step8" / "efm" / f"v{r8['efm_version']}" / "efm.json")


def _evidence_xtests(job_dir):
    return LF.read(job_dir / "step8" / "evidence.json")["xtests"]


def _x(job_dir, xid, period):
    return next(x for x in _evidence_xtests(job_dir) if x["id"] == xid and x["period"] == period)


def _metric(job_dir, mid, period):
    return next(m for m in LF.read(job_dir / "step8" / "engine_py.json")["metrics"]
                if m["id"] == mid and m["period"] == period)


# ---------------------------------------------------------------- the comparison rule itself

@pytest.mark.parametrize("register,books,result", [
    ("1005.00", "1000.00", "pass"),     # exactly 0.5% of the books: inside
    ("995.00", "1000.00", "pass"),      # the same below
    ("1005.01", "1000.00", "fail"),     # one cent more: above
    ("994.99", "1000.00", "fail"),
    ("1000.00", "1000.00", "pass"),
    ("0.00", "0.00", "pass"),
    ("0.01", "0.00", "fail"),           # books of 0 against a register that is not 0
])
def test_the_allowed_difference_is_half_a_percent_of_the_books_revenue(register, books, result):
    c = x11_compare(Decimal(register), Decimal(books), Decimal("0.005"))
    assert c["result"] == result
    assert c["difference"] == Decimal(register) - Decimal(books)    # always kept, whatever the result


# ---------------------------------------------------------------- both engines, end to end

def test_both_engines_read_the_trial_balance_and_both_checks_pass(tmp_path):
    job_dir, r8 = _step8(tmp_path, [_tb()])
    assert r8["status"] == "passed", r8["problems"]
    assert _metric(job_dir, "tb_revenue", Q4)["value"] == f"{REVENUE:.6f}"
    assert _metric(job_dir, "tb_bank_balance", Q4)["value"] == f"{CASH:.6f}"
    assert _metric(job_dir, "tb_revenue", FY_PREV)["status"] == "not_measurable"
    x11 = _x(job_dir, "X-11", FY)
    assert (x11["type"], x11["result"], x11["detail"]["difference"]) == ("block", "pass", "0.000000")
    assert x11["detail"]["trial_balance_revenue"] == f"{REVENUE:.6f}"
    tie = _x(job_dir, "TB-BANK", Q4)
    assert (tie["result"], tie["detail"]["difference"]) == ("pass", "0.000000")
    assert _x(job_dir, "X-11", FY_PREV)["result"] == "not_measurable"
    efm = _efm(job_dir, r8)
    assert efm["built_from"]["engines_agreed_payload"] == LF.read(job_dir / "step8" / "compare.json")["engine_py_sha256"]


def test_a_difference_inside_half_a_percent_passes_and_is_shown_for_sign_off(tmp_path):
    books = Decimal("45300000.00")                       # register 4,51,78,680.00: 1,21,320.00 less, 0.27% of the books
    job_dir, r8 = _step8(tmp_path, [_tb(sales=books)])
    assert r8["status"] == "passed", r8["problems"]
    x11 = _x(job_dir, "X-11", FY)
    assert x11["result"] == "pass" and x11["detail"]["within_tolerance"] == "yes"
    assert x11["detail"]["difference"] == f"{REVENUE - books:.6f}"
    items = [s for s in LF.read(job_dir / "step8" / "signoff_items.json") if s["kind"] == "x11_difference_within_tolerance"]
    assert [(s["period"], s["difference"]) for s in items] == [(FY, f"{REVENUE - books:.6f}")]


def test_a_difference_above_half_a_percent_blocks_and_becomes_a_question(tmp_path):
    books = Decimal("48000000.00")                       # 28,21,320.00 more than the register: 5.9%
    job_dir, r8 = _step8(tmp_path, [_tb(sales=books)])
    assert r8["status"] == "escalated"
    assert f"blocking X-test failed: X-11@{FY}" in r8["problems"]
    x11 = _x(job_dir, "X-11", FY)
    assert (x11["result"], x11["detail"]["within_tolerance"]) == ("fail", "no")
    assert x11["detail"]["difference"] == f"{REVENUE - books:.6f}"
    q = next(x for x in LF.read(job_dir / "step8" / "xtest_questions.json") if x["id"] == "X-11")
    assert q["question"]["conservative_option"] == "A" and len(q["question"]["options"]) == 3
    assert q["question"]["subject"] == f"xtest:X-11@{FY}"


def test_a_sales_return_account_reduces_the_books_revenue(tmp_path):
    returns = ("Sales returns", "4100", "100000.00", "0.00")     # a debit balance on a revenue account
    facts = _facts() + [LF.classification("F-0190", "Sales returns", "revenue")]
    job_dir, r8 = _step8(tmp_path, [_tb(sales=REVENUE + 100000, extra=[returns])], facts=facts)
    assert r8["status"] == "passed", r8["problems"]
    assert _metric(job_dir, "tb_revenue", Q4)["value"] == f"{REVENUE:.6f}"
    assert _x(job_dir, "X-11", FY)["detail"]["difference"] == "0.000000"


def test_a_bank_balance_one_cent_off_fails_the_tie(tmp_path):
    job_dir, r8 = _step8(tmp_path, [_tb(bank=CASH + Decimal("0.01"))])
    assert r8["status"] == "escalated"
    tie = _x(job_dir, "TB-BANK", Q4)
    assert (tie["result"], tie["detail"]["difference"]) == ("fail", "0.010000")
    assert tie["detail"]["bank_statement_balance"] == f"{CASH:.6f}"


def test_an_unclassified_account_fails_both_checks(tmp_path):
    job_dir, r8 = _step8(tmp_path, [_tb()], facts=_facts(skip=["Rent"]), timeout=True)
    assert r8["status"] == "escalated"
    x11 = _x(job_dir, "X-11", FY)
    assert x11["result"] == "fail" and "no class" in x11["detail"]["reason"]
    assert _x(job_dir, "TB-BANK", Q4)["result"] == "fail"


def test_a_trial_balance_no_one_dated_is_left_out_and_nothing_is_compared(tmp_path):
    job_dir, r8 = _step8(tmp_path, [_tb(as_at=None)], timeout=True)
    assert r8["status"] == "passed", r8["problems"]
    for period in (FY_PREV, FY, Q4, "ALL"):
        assert _metric(job_dir, "tb_revenue", period)["status"] == "not_measurable"
    assert {x["result"] for x in _evidence_xtests(job_dir) if x["id"] == "X-11"} == {"not_measurable"}
    assert not [x for x in _evidence_xtests(job_dir) if x["id"] == "TB-BANK"]
    assert _metric(job_dir, "revenue_invoiced", FY)["value"] == f"{REVENUE:.6f}"


def test_a_quarter_end_trial_balance_ties_to_the_bank_on_that_day(tmp_path):
    bank = _bank_balance_on("2024-09-30")
    job_dir, r8 = _step8(tmp_path, [_tb(bank=bank, as_at="30-09-2024")])
    tie = _x(job_dir, "TB-BANK", "FY24-25Q2")
    assert (tie["result"], tie["detail"]["bank_statement_balance"]) == ("pass", f"{bank:.6f}")
    x11 = _x(job_dir, "X-11", FY)
    assert x11["result"] == "not_measurable" and "part-year" in x11["detail"]["reason"]
    assert r8["status"] == "passed", r8["problems"]


def test_a_date_that_is_not_a_quarter_end_is_not_tied(tmp_path):
    job_dir, r8 = _step8(tmp_path, [_tb(as_at="15-08-2024")])
    tie = _x(job_dir, "TB-BANK", "FY24-25Q2")
    assert tie["result"] == "not_measurable"


def test_two_trial_balances_as_at_the_same_date_are_never_added_together(tmp_path):
    job_dir, r8 = _step8(tmp_path, [_tb("F3"), _tb("F4")])
    assert r8["status"] == "escalated"
    assert _x(job_dir, "X-11", FY)["result"] == "fail"
    assert {x["result"] for x in _evidence_xtests(job_dir) if x["id"] == "TB-BANK"} == {"fail"}


def test_the_model_record_table_carries_the_class_and_the_date(tmp_path):
    import pyarrow.parquet as pq
    job_dir, r8 = _step8(tmp_path, [_tb()])
    rows = pq.read_table(job_dir / "step8" / "efm" / f"v{r8['efm_version']}" / "records" / "F3.parquet").to_pylist()
    assert {(r["account"], r["account_class"], r["as_at"]) for r in rows} == {
        (a, c, "2025-03-31") for a, c in CLASSES.items()}


def test_a_job_without_a_trial_balance_is_unchanged(tmp_path):
    job_dir, r8 = _step8(tmp_path, [])
    assert r8["status"] == "passed", r8["problems"]
    assert {(x["type"], x["result"]) for x in _evidence_xtests(job_dir) if x["id"] == "X-11"} == {
        ("question", "not_measurable")}
    assert not [x for x in _evidence_xtests(job_dir) if x["id"] == "TB-BANK"]
    assert LF.read(job_dir / "step8" / "engine_py.json")["contract_version"] == "40"
