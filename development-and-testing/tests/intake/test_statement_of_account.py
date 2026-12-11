"""A bank statement titled "STATEMENT OF ACCOUNT" is a bank statement; a party's statement of account stays a ledger
(pg.intake.identify.find_kind; note-dev-authors-2026-11-25)."""

from __future__ import annotations

from pg.intake.identify import find_kind


def _lines(*texts: str) -> list[tuple[int, int, str]]:
    return [(1, n, t) for n, t in enumerate(texts, 1)]


def test_a_bank_statement_titled_statement_of_account_is_a_bank_statement():
    lines = _lines("SAMPLE BANK LTD", "STATEMENT OF ACCOUNT", "Branch: Main Road  IFSC: SMPL0000123",
                   "Date Narration Chq No Withdrawals Deposits Balance")
    header = [["date", "narration", "chq no", "withdrawals", "deposits", "balance"]]
    assert find_kind(lines, header) == "bank_statement"


def test_a_partys_statement_of_account_stays_a_ledger():
    lines = _lines("Sample Supplies Pvt Ltd", "STATEMENT OF ACCOUNT", "Party: Sample Traders",
                   "Date Particulars Vch No Debit Credit")
    header = [["date", "particulars", "vch no", "debit", "credit"]]
    assert find_kind(lines, header) == "account_ledger"


def test_a_title_that_says_ledger_stays_a_ledger_even_with_bank_words():
    lines = _lines("Customer ledger - statement of account", "Paid by cheque at branch")
    assert find_kind(lines, [["date", "particulars", "debit", "credit"]]) == "account_ledger"
