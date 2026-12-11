"""Owner decision Q2 (2026-11-14, build/reports/owner-questions-step8-2026-11-14.md): a payroll register record carries
`pay_date` and `overtime` as well as 04 §6.3's fields, so step 8 can date pay runs (X-21) and work out overtime_share.
Both readers read them exactly (money as decimal strings, the date as printed and as ISO), and step 6 keeps them."""

from __future__ import annotations

import hashlib

import pytest

from pg.freeze.store import FIELDS
from pg.recipes.grammar import DOC_TYPE_FIELDS
from services.orchestrator.reading import reading_a, reading_b

CSV = (b"Employee,Period,Paid on,Gross,Overtime,Net\n"
       b"E01,2024-04,2024-04-30,\"52,000.00\",\"4,500.50\",\"46,210.25\"\n"
       b"E02,2024-04,2024-04-30,\"38,000.00\",,\"34,100.00\"\n")
CTX = {"job_id": "j", "file_id": "f", "file_sha256": hashlib.sha256(CSV).hexdigest(), "doc": "f", "format": "csv",
       "currency": "INR", "locale": {"country": "IN", "decimal": ".", "grouping": "2-2-3", "date_order": "DMY",
                                     "fy_start": "04-01"}}


def _recipe(rid: str) -> dict:
    return {"schema": "pg.recipe.v1", "recipe_id": rid, "version": 1, "format": "csv", "doc_type": "payroll_register",
            "format_fingerprint": {"producer": "synthetic payroll", "doc_type": "payroll_register",
                                   "header_regex": "^Employee,Period,Paid on"},
            "regions": [{"id": "main", "where": {"sheet": "csv", "range": "used"}, "header_row_regex": "^Employee,"}],
            "columns": {"employee_ref": {"col": 1}, "period": {"col": 2},
                        "pay_date": {"col": 3, "format": "YYYY-MM-DD"}, "gross": {"col": 4},
                        "overtime": {"col": 5}, "net": {"col": 6}},
            "sign": {"convention": "signed_amount"}, "scale": {"default": "units"}, "date_blocks": {"pattern": "none"},
            "row_classes": [{"class": "record", "when": "default"}]}


def test_the_record_fields_include_pay_date_and_overtime():
    assert {"pay_date", "overtime"} <= DOC_TYPE_FIELDS["payroll_register"]
    assert ("pay_date", "D") in FIELDS["payroll_register"] and ("overtime", "M") in FIELDS["payroll_register"]


@pytest.mark.parametrize("reader", [reading_a, reading_b])
def test_both_readers_read_pay_date_and_overtime_exactly(reader):
    _, ext = reader({"data": CSV, "format": "csv", "sha256": CTX["file_sha256"], "ctx": CTX}, _recipe("R-pay"))
    assert ext["status"] == "extracted", ext.get("flags")
    first, second = ext["records"]
    assert (first["pay_date"], first["gross"], first["overtime"], first["net"]) == \
        ("2024-04-30", "52000.00", "4500.50", "46210.25")
    assert second["overtime"] is None
