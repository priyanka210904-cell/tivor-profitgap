"""A bank statement that prints 0 in the unused column ("Debit 0, Credit 57,988.14") instead of leaving it blank.
The reader kept both cells as the amount's proof, so A-12 compared 57,988.14 with the printed 0 and failed every
record (J-2026-4255F2, 2026-11-30); with in_out_columns every row was also flagged sign_mismatch. The amount is
read from the side with money; the 0 cell stays read (A-10) but is no longer named as its proof. Synthetic file."""

from __future__ import annotations

import hashlib
import io

import openpyxl
import pytest

from pg.checks import layer_a
from services.orchestrator import reading

ROWS = [("2025-04-01", "Receipt from buyer", 0, 57988.14, 677988.14),
        ("2025-04-02", "Supplier payment", 185143.84, 0, 492844.30),
        ("2025-04-03", "Bank charges", 0.0, 0, 492844.30)]


def workbook() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Statement"
    ws.append(["Opening Balance", "", "", "", 620000])
    ws.append(["Date", "Particulars", "Debit", "Credit", "Balance"])
    for r in ROWS:
        ws.append(list(r))
    ws.append(["Closing Balance", "", "", "", 492844.30])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def recipe(convention: str) -> dict:
    cols = ({"debit": {"col": 3}, "credit": {"col": 4}} if convention == "dr_cr_columns"
            else {"amount_out": {"col": 3}, "amount_in": {"col": 4}})
    return {"schema": "pg.recipe.v1", "recipe_id": "R-zero-test", "version": 1, "format": "xlsx",
            "doc_type": "bank_statement",
            "format_fingerprint": {"producer": "test", "doc_type": "bank_statement", "header_regex": "^Date,Particulars"},
            "regions": [{"id": "main", "where": {"sheet": "Statement", "range": "used"},
                         "header_row_regex": "^Date,Particulars,Debit,Credit,Balance$"}],
            "columns": {"date": {"col": 1, "format": "YYYY-MM-DD"}, "description": {"col": 2}, **cols,
                        "balance": {"col": 5}},
            "sign": {"convention": convention, "brackets_negative": True, "trailing_minus": False,
                     "unicode_minus": True},
            "scale": {"default": "units"}, "date_blocks": {"pattern": "none"},
            "row_classes": [{"class": "not_a_record", "when": {"date_regex": "^(Opening|Closing) Balance$"}},
                            {"class": "record", "when": "default"}],
            "foots": [], "controls": {"opening_balance": {"label_regex": "^Opening Balance$"},
                                      "closing_balance": {"label_regex": "^Closing Balance$"}},
            "voucher_series": [], "skip": [], "confirmed_by": None, "tester_checklist_ref": None}


@pytest.mark.parametrize("convention", ["dr_cr_columns", "in_out_columns"])
def test_the_printed_zero_is_not_the_amounts_proof(convention):
    data = workbook()
    sha = hashlib.sha256(data).hexdigest()
    ctx = {"job_id": "x", "file_id": "F1", "file_sha256": sha, "doc": "F1", "format": "xlsx", "currency": "INR",
           "locale": {"country": "IN", "decimal": ".", "grouping": "2-2-3", "date_order": "DMY", "fy_start": "04-01"}}
    inv, ext = reading.reading_a({"data": data, "format": "xlsx", "sha256": sha, "ctx": ctx}, recipe(convention))
    assert [r["amount"] for r in ext["records"]][:2] == ["57988.14", "-185143.84"]
    assert not any("sign_mismatch" in r["flags"] for r in ext["records"])
    checks = {c["check_id"]: c for c in layer_a.run(ext, inv)["checks"]}
    assert checks["A-12"]["passed"] is True, checks["A-12"]["evidence"]
    assert checks["A-02"]["passed"] is True and checks["A-01"]["passed"] is True
