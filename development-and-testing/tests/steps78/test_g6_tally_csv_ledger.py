"""G6 re-checks of a Tally bank book exported to CSV (2026-11-19, step 6 refused a real bank book twice):

- the export starts with a byte-order mark, so the ledger name on line 1 must re-read without it (the readers drop it);
- Tally adds the opening balance into its own column's printed total: when the reader marks the printed total
  `includes_opening`, the voucher lines plus the opening reach it.
"""

from decimal import Decimal

from pg.freeze import trace

CSV = ("﻿Canara Bank Book,,,,,,\n1-Apr-23 to 31-Mar-24,,,,,,\nDate,Vch Type,Vch No,Ledger,Debit,Credit,Narration\n"
       "2023-04-01,Opening Balance,,,,100.00,\n2023-04-05,Receipt,1,Customer A,30.00,,\n"
       "2023-04-09,Payment,2,Supplier B,,80.00,\n,Total,,,30.00,180.00,\n,Closing Balance,,,,150.00,\n")


def _rec(rid, debit=None, credit=None):
    return {"record_id": rid, "debit": Decimal(debit) if debit else None, "credit": Decimal(credit) if credit else None,
            "parent_record_id": None, "is_composite": False}


RECORDS = [_rec("R-0001", debit="30.00"), _rec("R-0002", credit="80.00")]


def _controls(**extra):
    return {"ledger_name": {"printed": "Canara Bank Book", "locator": {"kind": "csv", "line": 1, "field": 1}},
            "balance_side_positive": "Dr", "opening_balance": "-100.00", "closing_balance": "-150.00", **extra}


def _original(tmp_path):
    path = tmp_path / "bank_book.csv"
    path.write_bytes(CSV.encode("utf-8"))
    return path


def test_a_ledger_name_after_a_byte_order_mark_re_reads_as_printed(tmp_path):
    f = {"controls": _controls(), "doc_type": "account_ledger", "file_id": "F1"}
    assert trace._ledger_rechecks(f, RECORDS, _original(tmp_path)) == []


def test_a_printed_total_that_includes_the_opening_is_reached_by_the_lines_plus_the_opening(tmp_path):
    marked = [{"label": ",Total,,,30.00,180.00,", "includes_opening": True,
               "fields": {"debit": "30.00", "credit": "180.00"}}]
    f = {"controls": _controls(total_debit="30.00", total_credit="180.00", printed_totals=marked),
         "doc_type": "account_ledger", "file_id": "F1"}
    assert trace._ledger_rechecks(f, RECORDS, _original(tmp_path)) == []


def test_without_the_mark_the_opening_is_not_added_and_the_total_still_fails(tmp_path):
    f = {"controls": _controls(total_debit="30.00", total_credit="180.00"), "doc_type": "account_ledger",
         "file_id": "F1"}
    assert trace._ledger_rechecks(f, RECORDS, _original(tmp_path)) == [
        "the credit lines do not add up to the printed total_credit"]
