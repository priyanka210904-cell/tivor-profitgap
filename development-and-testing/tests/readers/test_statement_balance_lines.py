"""A bank CSV prints its balances on lines of their own: "Opening Balance,,,,1000.00" above the table and
"Closing Balance,,,,1200.00" in the date column under it. A plan that names the label exactly finds both, so the
statement ties out (J-2026-11C2BC: the plan failed A-11 "opening_balance missing" before; synthetic only)."""

import hashlib

from readers_support import LOCALE  # noqa: F401  (puts the repo on sys.path)
from pg.checks import layer_a
from pg.parsers import inventory_a, read_a

CSV = (b"Bank Statement - Current Account - Fictional Co - SYNTHETIC TEST DATA\n"
       b"Account No. XXXXXX0001 | Currency INR | Statement period 2023-04-01 to 2023-04-30\n"
       b"Opening Balance,,,,1000.00\n"
       b"Date,Description,Debit,Credit,Balance\n"
       b"2023-04-01,RTGS CR FICT BUYER,,250.50,1250.50\n"
       b"2023-04-03,NEFT DR FICT SUPPLIER,100.25,,1150.25\n"
       b"Closing Balance,,,,1150.25\n")

PLAN = {  # the shape of that job's first plan: money out and money in as their own columns
    "schema": "pg.recipe.v1", "recipe_id": "R-test-balance-lines", "version": 1, "format": "csv",
    "doc_type": "bank_statement", "text": {"delimiter": ",", "quote_char": "\""},
    "sign": {"convention": "in_out_columns"},
    "scale": {"default": "units", "per_region": {}, "per_line_exceptions": []},
    "columns": {"date": {"col": 1, "format": "YYYY-MM-DD"}, "description": {"col": 2}, "amount_out": {"col": 3},
                "amount_in": {"col": 4}, "balance": {"col": 5}},
    "regions": [{"id": "statement", "where": {"range": "used", "sheet": "csv"},
                 "header_row_regex": "^Date,Description,Debit,Credit,Balance$", "repeat_header": False}],
    "controls": {"opening_balance": {"region": "statement", "label_regex": "^Opening Balance$"},
                 "closing_balance": {"region": "statement", "label_regex": "^Closing Balance$"}},
    "row_classes": [{"when": {"row_text_regex": "^Opening Balance,"}, "class": "bf_echo"},
                    {"when": {"row_text_regex": "^Closing Balance,"}, "class": "not_a_record"},
                    {"when": "default", "class": "record"}],
    "skip": [], "foots": [], "voucher_series": [],
}


def test_balance_lines_above_and_inside_the_table_are_the_controls_and_the_statement_ties_out():
    sha = hashlib.sha256(CSV).hexdigest()
    ctx = {"job_id": "test", "file_id": "f", "file_sha256": sha, "doc": "bank.csv", "format": "csv",
           "currency": "INR", "locale": {"country": "IN", "decimal": ".", "grouping": "2-2-3", "date_order": "DMY",
                                         "fy_start": "04-01"}}
    inv = inventory_a(CSV, "csv", sha, PLAN)
    ext = read_a(inv, PLAN, ctx)
    assert (ext["controls"]["opening_balance"], ext["controls"]["closing_balance"]) == ("1000.00", "1150.25")
    assert [r["amount"] for r in ext["records"]] == ["250.50", "-100.25"]          # the balance lines are not records
    assert [c["check_id"] for c in layer_a.run(ext, inv)["checks"] if c["passed"] is False] == []
