"""A statement printed with Debit / Credit columns (the bank's side) is read into one signed amount (04 §6.3), so
its opening + amounts = closing and its running balance tie out (synthetic only)."""

import hashlib

import pytest

from readers_support import LOCALE  # noqa: F401  (puts the repo on sys.path)
from pg.checks import layer_a
from pg.parsers import inventory_a, read_a

CSV = (b"Bank Statement - Current Account - Fictional Co - SYNTHETIC TEST DATA\n"
       b"Account No. XXXXXX0001 | Currency INR | Statement period 2023-04-01 to 2023-04-30\n"
       b"Opening Balance,,,,1000.00\n"
       b"Date,Description,Debit,Credit,Balance\n"
       b"2023-04-01,RTGS CR FICT BUYER,,250.50,1250.50\n"
       b"2023-04-03,NEFT DR FICT SUPPLIER,100.25,,1150.25\n"
       b"2023-04-05,CHQ DEP FICT CUSTOMER,,49.75,1200.00\n"
       b"Closing Balance,,,,1200.00\n")


def recipe(doc_type: str = "bank_statement") -> dict:
    return {
        "schema": "pg.recipe.v1", "recipe_id": "R-test-dr-cr", "version": 1, "format": "csv", "doc_type": doc_type,
        "text": {"delimiter": ",", "quote_char": "\""},
        "sign": {"convention": "dr_cr_columns"},
        "scale": {"default": "units", "per_region": {}, "per_line_exceptions": []},
        "columns": {"date": {"col": 1, "format": "YYYY-MM-DD"}, "description": {"col": 2}, "debit": {"col": 3},
                    "credit": {"col": 4}, "balance": {"col": 5}},
        "regions": [{"id": "transactions", "where": {"range": "used", "sheet": "csv"},
                     "header_row_regex": "^Date,Description,Debit,Credit,Balance", "repeat_header": False}],
        "controls": {"opening_balance": {"label_regex": "^Opening Balance$"},
                     "closing_balance": {"label_regex": "^Closing Balance$"}},
        "row_classes": [{"when": {"row_text_regex": "^(Opening Balance|Closing Balance),"}, "class": "not_a_record"},
                        {"when": "default", "class": "record"}],
        "date_blocks": {"pattern": "statement_period_header",
                        "regex": "Statement period (\\d{4}-\\d{2}-\\d{2}) to (\\d{4}-\\d{2}-\\d{2})"},
        "skip": [], "foots": [], "voucher_series": [],
    }


def reading(data: bytes, rec: dict):
    sha = hashlib.sha256(data).hexdigest()
    ctx = {"job_id": "test", "file_id": "f", "file_sha256": sha, "doc": "bank.csv", "format": "csv",
           "currency": "INR", "locale": {"country": "IN", "decimal": ".", "grouping": "2-2-3", "date_order": "DMY",
                                         "fy_start": "04-01"}}
    inv = inventory_a(data, "csv", sha, rec)
    return inv, read_a(inv, rec, ctx)


def test_bank_debit_credit_columns_become_one_signed_amount_and_tie_out():
    inv, ext = reading(CSV, recipe())
    assert [r["amount"] for r in ext["records"]] == ["250.50", "-100.25", "49.75"]
    assert all("debit" not in r and "credit" not in r for r in ext["records"])
    assert ext["controls"]["opening_balance"] == "1000.00" and ext["controls"]["closing_balance"] == "1200.00"
    failed = [c["check_id"] for c in layer_a.run(ext, inv)["checks"] if c["passed"] is False]
    assert failed == []


def test_an_amount_in_both_columns_is_flagged_not_guessed():
    data = CSV.replace(b"2023-04-05,CHQ DEP FICT CUSTOMER,,49.75", b"2023-04-05,CHQ DEP FICT CUSTOMER,1.00,49.75")
    _, ext = reading(data, recipe())
    rec = ext["records"][2]
    assert rec["amount"] is None and "sign_mismatch" in rec["flags"]


@pytest.mark.parametrize("doc_type", ["account_ledger"])
def test_a_ledger_keeps_debit_and_credit_apart(doc_type):
    _, ext = reading(CSV, recipe(doc_type))
    first = ext["records"][0]
    assert "amount" not in first and first["debit"] == "0" and first["credit"] == "250.50"
