"""A skip[] entry with reason "header" by place names the header row: the region still learns its columns from it.
J-2026-93FC53 (2026-11-14): a plan with skip A1:H1 "header" and header_row_regex on that same row read nothing, so
step 5's first reading was "the recipe's header row is not in this file"."""

import hashlib
import io

from openpyxl import Workbook

from pg.parsers import inventory_a
from pg.recipes.reader_interpret import interpret


def _xlsx() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(["Invoice No", "Invoice Date", "Customer Name", "Value"])
    ws.append([1, "18.04.2025", "Alpha Foods", 21600])
    ws.append([2, "25.04.2025", "Beta Traders", 15960])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_a_header_skipped_by_place_still_gives_the_columns():
    data = _xlsx()
    sha = hashlib.sha256(data).hexdigest()
    recipe = {
        "recipe_id": "R-t", "version": 1, "format": "xlsx", "doc_type": "sales_register", "sign": {"convention": "signed_amount"},
        "columns": {"invoice_no": {"col": "A"}, "date": {"col": "B", "format": "DD.MM.YYYY"},
                    "customer": {"col": "C"}, "amount": {"col": "D"}},
        "skip": [{"where": {"sheet": "Sheet1", "range": "A1:D1"}, "reason": "header"}],
        "regions": [{"id": "r", "where": {"sheet": "Sheet1", "range": "used"},
                     "header_row_regex": "^Invoice No Invoice Date Customer Name"}],
    }
    inv = inventory_a(data, "xlsx", sha)
    ctx = {"job_id": "00000000-0000-0000-0000-000000000001", "file_id": "F1", "file_sha256": sha, "doc": "x",
           "format": "xlsx", "currency": "INR",
           "locale": {"country": "IN", "decimal": ".", "grouping": "2-2-3", "date_order": "DMY", "fy_start": "04-01"}}
    from pg.recipes import with_extensions
    out = interpret(with_extensions(recipe, {}), inv, ctx, "A")
    assert out["status"] == "extracted", out.get("flags")
    assert [r["printed"]["customer"] for r in out["records"]] == ["Alpha Foods", "Beta Traders"]
