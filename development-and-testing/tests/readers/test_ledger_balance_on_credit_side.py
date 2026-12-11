"""A Dr-positive ledger's balances printed in the Credit column are negative (an overdrawn bank book), whether the
recipe reads them as `controls` or as `control_rows`.

2023-24 Canara bank book CSV (2026-11-19): the recipe read "Opening Balance" and "Closing Balance" as `controls`;
that path kept a Credit-side balance positive (+85,178.50, +1,25,252.00), so A-01 failed every try although the
movements (debit - credit) were right. Synthetic rows below, same layout and the recipe the AI wrote for it.
"""

from __future__ import annotations

import hashlib

import readers_support  # noqa: F401  (puts packages/py on the path)
from pg.checks import layer_a

HEADER = "Date,Vch Type,Vch No,Ledger,Debit,Credit,Narration"
RECIPE = {
    "schema": "pg.recipe.v1", "version": 2, "recipe_id": "R-tally-bank-book-csv", "format": "csv",
    "doc_type": "account_ledger", "constants": {"balance_side_positive": "debit"},
    "sign": {"convention": "dr_cr_columns", "trailing_minus": True, "brackets_negative": True},
    "scale": {"default": "units"}, "skip": [], "text": {"delimiter": ",", "quote_char": "\""},
    "date_blocks": {"pattern": "none"}, "voucher_series": [],
    "format_fingerprint": {"doc_type": "account_ledger", "header_regex": f"^{HEADER}"},
    "regions": [{"id": "ledger", "where": {"table_index": 0}, "repeat_header": False,
                 "header_row_regex": f"^{HEADER}"}],
    "columns": {"date": {"col": 1, "format": "YYYY-MM-DD"}, "voucher_type": {"col": 2}, "voucher_no": {"col": 3},
                "party": {"col": 4}, "debit": {"col": 5}, "credit": {"col": 6}, "description": {"col": 7}},
    "controls": {"opening_balance": {"region": "ledger", "label_regex": "^[0-9-]*,Opening Balance,"},
                 "closing_balance": {"region": "ledger", "label_regex": "^,Closing Balance,"}},
    "row_classes": [{"when": {"row_text_regex": f"^{HEADER}"}, "class": "header"},
                    {"when": {"voucher_type_regex": "^Opening Balance$"}, "class": "bf_echo"},
                    {"when": {"voucher_type_regex": "^Total$"}, "class": "total"},
                    {"when": {"voucher_type_regex": "^Closing Balance$"}, "class": "not_a_record"},
                    {"when": "default", "class": "record"}],
    "foots": [{"sums": {"rows_between": [f"^{HEADER}", "^,Total,"]}, "fields": ["debit", "credit"],
               "label_regex": "^,Total,", "total_row_class": "total"}],
    "control_rows": [{"name": "column_totals", "when": {"voucher_type_regex": "^Total$"},
                      "fields": {"total_debit": "debit", "total_credit": "credit"}}],
}


def _read(rows: list[str]) -> dict:
    from pg.parsers import inventory_a, read_a
    from pg.pipeline.runs import IN_LOCALE
    data = ("\n".join([HEADER, *rows]) + "\n").encode()
    sha = hashlib.sha256(data).hexdigest()
    ctx = {"job_id": "t", "file_id": "F1", "file_sha256": sha, "doc": "bank_book.csv", "format": "csv",
           "currency": "INR", "locale": dict(IN_LOCALE)}
    inv = inventory_a(data, "csv", sha, RECIPE)
    return {"ext": read_a(inv, RECIPE, ctx), "inv": inv}


def _a01(r: dict) -> dict:
    out = layer_a.run(r["ext"], r["inv"])
    checks = out["checks"] if isinstance(out, dict) and "checks" in out else out
    return next(c for c in checks if c["check_id"] == "A-01")


OVERDRAWN = ["2023-04-01,Opening Balance,,,,100.00,",
             "2023-04-05,Receipt,1,Customer A,30.00,,",
             "2023-04-09,Payment,2,Supplier B,,80.00,",
             ",Total,,,30.00,80.00,",
             ",Closing Balance,,,,150.00,"]


def test_an_overdrawn_books_balances_in_the_credit_column_are_negative_and_tie_out():
    r = _read(OVERDRAWN)
    controls = r["ext"]["controls"]
    assert controls["opening_balance"] == "-100.00" and controls["closing_balance"] == "-150.00", controls
    assert _a01(r)["passed"] is True, _a01(r)


def test_balances_in_the_debit_column_stay_positive():
    rows = ["2023-04-01,Opening Balance,,,100.00,,",
            "2023-04-05,Receipt,1,Customer A,30.00,,",
            "2023-04-09,Payment,2,Supplier B,,80.00,",
            ",Total,,,30.00,80.00,",
            ",Closing Balance,,,50.00,,"]
    r = _read(rows)
    assert (r["ext"]["controls"]["opening_balance"], r["ext"]["controls"]["closing_balance"]) == ("100.00", "50.00")
    assert _a01(r)["passed"] is True, _a01(r)
