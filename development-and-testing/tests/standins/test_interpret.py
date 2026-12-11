"""recipe.interpret + layer (a) (04 §4.2, §6.5) on hand-built synthetic inventories, so the interpreter is tested
independently of the readers. Every check has its negative test (CLAUDE.md §4.4): a wrong scale, swapped columns,
an "(as per details)" line read as a record, a stray money cell, a footing difference, a duplicate voucher and a
year-3035 date must each fail."""

from __future__ import annotations

import copy
import re
from decimal import Decimal

from pg.standins.inventory import Cell, Inventory, cell_id
from pg.recipes.grammar import check_recipe
from pg.standins.interpret import interpret, layer_a
from pg.schemas import validate

ROWS = [
    ["Date", "Narration", "Vch No", "Withdrawal", "Deposit", "Balance"],
    ["", "Opening Balance", "", "", "", "1,000.00"],
    ["2024-04-02", "Rent April", "11", "500.00", "", "500.00"],
    ["2024-04-05", "Customer receipt", "12", "", "900.00", "1,400.00"],
    ["2024-04-09", "Electricity", "13", "150.00", "", "1,250.00"],
    ["", "Total", "", "650.00", "900.00", ""],
    ["", "Closing Balance", "", "", "", "1,250.00"],
]

RECIPE = {
    "schema": "pg.recipe.v1", "recipe_id": "R-test-bank", "version": 1, "format": "csv", "doc_type": "bank_statement",
    "format_fingerprint": {"producer": "Synthetic Bank", "doc_type": "bank_statement", "header_regex": "^Date,Narration"},
    "regions": [{"id": "main", "where": {"sheet": "csv", "range": "used"}, "header_row_regex": "^Date,Narration"}],
    "columns": {"date": {"col": 1}, "description": {"col": 2}, "check_number": {"col": 3},
                "amount_out": {"col": 4}, "amount_in": {"col": 5}, "balance": {"col": 6}},
    "sign": {"convention": "in_out_columns", "brackets_negative": True, "trailing_minus": True},
    "scale": {"default": "units"},
    "date_blocks": {"pattern": "none"},
    "row_classes": [
        {"class": "not_a_record", "when": {"description_regex": "^(Opening|Closing) Balance"}},
        {"class": "total", "when": {"description_regex": "^Total"}},
        {"class": "record", "when": "default"},
    ],
    "foots": [{"total_row_class": "total", "sums": "records_since_previous_total", "fields": ["amount_out", "amount_in"]}],
    "controls": {"opening_balance": {"label_regex": "Opening Balance"}, "closing_balance": {"label_regex": "Closing Balance"}},
    "voucher_series": [], "skip": [],
}


def _cell(r: int, c: int, text: str) -> Cell:
    loc = {"kind": "csv", "line": r, "field": c}
    if re.fullmatch(r"-?[\d,]+\.\d{2}", text):
        return Cell(cell_id(0, r, c), loc, None, r, c, text, "money", Decimal(text.replace(",", "")))
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return Cell(cell_id(0, r, c), loc, None, r, c, text, "date", date=text)
    if re.fullmatch(r"\d+", text):
        return Cell(cell_id(0, r, c), loc, None, r, c, text, "number", Decimal(text))
    return Cell(cell_id(0, r, c), loc, None, r, c, text, "text")


def inv(rows=ROWS) -> Inventory:
    cells = [_cell(r, c, t) for r, row in enumerate(rows, 1) for c, t in enumerate(row, 1) if t != ""]
    return Inventory("csv", "0" * 64, [], cells, [], {"delimiter": ","})


def _run(recipe=RECIPE, rows=ROWS) -> dict[str, dict]:
    i = inv(rows)
    return {c["check_id"]: c for c in layer_a(recipe, i, interpret(recipe, i))}


def _failed(checks: dict) -> set[str]:
    return {k for k, c in checks.items() if not c["pass"]}


def test_the_test_recipe_is_a_valid_recipe() -> None:
    assert validate("recipe.v1", RECIPE) == [] and check_recipe(RECIPE) == []


def test_a_good_recipe_ties_out() -> None:
    checks = _run()
    assert _failed(checks) == set(), checks
    reading = interpret(RECIPE, inv())
    assert [r["record_id"] for r in reading.records] == ["R-0001", "R-0002", "R-0003"]
    assert reading.records[1]["signed"] == Decimal("900.00")
    assert reading.records[0]["printed"]["amount_out"] == "500.00"
    assert reading.controls["closing_balance"]["value"] == Decimal("1250.00")
    assert checks["A-02:opening_to_closing"]["pass"] and checks["A-02:running_balance"]["pass"]


def test_a_thousands_statement_read_as_units_fails() -> None:
    rows = [["Synthetic Bank statement (in thousands)"]] + ROWS
    assert "A-08" in _failed(_run(rows=rows))


def test_swapped_in_and_out_columns_fail_the_balance_chain() -> None:
    recipe = copy.deepcopy(RECIPE)
    recipe["columns"]["amount_out"], recipe["columns"]["amount_in"] = {"col": 5}, {"col": 4}
    failed = _failed(_run(recipe))
    assert {"A-02:opening_to_closing", "A-02:running_balance"} <= failed


def test_a_detail_echo_line_read_as_a_record_fails() -> None:
    rows = copy.deepcopy(ROWS)
    rows.insert(4, ["2024-04-05", "(as per details)", "", "", "900.00", ""])
    failed = _failed(_run(rows=rows))
    assert "A-09" in failed and "A-03:7:amount_in" in failed           # the fake line also breaks footing


def test_a_footing_difference_fails_and_names_the_difference() -> None:
    rows = copy.deepcopy(ROWS)
    rows[5][3] = "651.00"
    checks = _run(rows=rows)
    assert not checks["A-03:6:amount_out"]["pass"] and "difference 1.00" in checks["A-03:6:amount_out"]["note"]


def test_a_stray_money_cell_fails_coverage() -> None:
    rows = copy.deepcopy(ROWS)
    rows[2] = rows[2] + ["77.00"]                                       # a value outside every mapped column
    assert "A-10" in _failed(_run(rows=rows))


def test_a_duplicate_voucher_fails() -> None:
    recipe = copy.deepcopy(RECIPE)
    recipe["doc_type"] = "account_ledger"
    recipe["columns"] = {"date": {"col": 1}, "description": {"col": 2}, "voucher_no": {"col": 3},
                         "debit": {"col": 4}, "credit": {"col": 5}, "voucher_type": {"col": 7}}
    recipe["sign"] = {"convention": "dr_cr_columns"}
    recipe["controls"] = {}
    recipe["foots"] = []
    recipe["voucher_series"] = [{"type": "Payment", "expect_contiguous": True}]
    rows = [r + ([""] if i else ["Type"]) for i, r in enumerate(ROWS)]
    for r in (2, 3, 4):
        rows[r][6] = "Payment"
    rows[4][2] = "12"                                                   # 11, 12, 12
    checks = _run(recipe, rows)
    assert not checks["A-04:Payment"]["pass"] and "[12]" in checks["A-04:Payment"]["note"]


def test_an_impossible_date_fails() -> None:
    rows = copy.deepcopy(ROWS)
    rows[3][0] = "3035-03-22"
    assert "A-06" in _failed(_run(rows=rows))


def test_a_missing_control_fails() -> None:
    recipe = copy.deepcopy(RECIPE)
    recipe["controls"]["closing_balance"]["label_regex"] = "Final balance"
    assert "A-11" in _failed(_run(recipe))


def test_an_account_named_opening_balance_equity_is_a_record() -> None:
    """A trial-balance account named like a control is still a record (found on the synthetic TB workbook)."""
    recipe = copy.deepcopy(RECIPE)
    recipe["row_classes"] = recipe["row_classes"][1:]               # only the Total rule and the default
    recipe["controls"], recipe["foots"] = {}, []
    rows = [ROWS[0], ["2024-04-03", "Opening Balance Equity", "", "", "100.00", "100.00"]]
    checks = _run(recipe, rows)
    assert checks["A-09"]["pass"], checks["A-09"]


# --- regressions found by the live run on the synthetic trial balance (Claude Code wrote this recipe) -------------

def test_claudes_live_trial_balance_recipe_ties_out_on_the_real_workbook() -> None:
    import json
    from pathlib import Path

    from pg.standins.xlsx_exact import read

    repo = Path(__file__).resolve().parents[3]
    recipe = json.loads((repo / "development-and-testing/tests/fixtures/recipes/trial_balance_2023.claude_live.json").read_text(encoding="utf-8"))
    workbook = read((repo / "development-and-testing/testdata/synthetic/corpus/trial_balance_2023.xlsx").read_bytes(), {"country": "US"})
    reading = interpret(recipe, workbook)
    checks = {c["check_id"]: c for c in layer_a(recipe, workbook, reading)}
    assert _failed(checks) == set(), checks
    assert reading.controls["total_debit"]["printed"] == reading.controls["total_credit"]["printed"]  # both columns
    assert len(reading.records) == 21


def test_a_control_label_matches_its_label_cell_and_takes_its_own_column() -> None:
    recipe = copy.deepcopy(RECIPE)
    recipe["doc_type"] = "trial_balance"
    recipe["columns"] = {"account": {"col": 2}, "debit": {"col": 4}, "credit": {"col": 5}}
    recipe["sign"] = {"convention": "dr_cr_columns"}
    recipe["row_classes"] = [{"class": "total", "when": {"account_regex": "^Total$"}},
                             {"class": "not_a_record", "when": {"account_regex": "Balance$"}},
                             {"class": "record", "when": "default"}]
    recipe["foots"] = [{"total_row_class": "total", "sums": "records_in_region", "fields": ["debit", "credit"]}]
    recipe["controls"] = {"total_debit": {"label_regex": "^Total$"}, "total_credit": {"label_regex": "^Total$"}}
    i = inv()
    reading = interpret(recipe, i)
    assert reading.controls["total_debit"]["printed"] == "650.00"
    assert reading.controls["total_credit"]["printed"] == "900.00"


def test_a_file_with_no_record_dates_passes_the_period_check() -> None:
    recipe = copy.deepcopy(RECIPE)
    recipe["columns"].pop("date")
    recipe["date_blocks"] = {"pattern": "statement_period_header", "regex": "^As at (.+)$"}
    assert _run(recipe)["A-05"]["pass"]


def test_the_recipe_guide_says_what_a_register_value_column_is() -> None:
    # Attended run 2026-11-10: a writer left a register's "Invoice Total" column unmapped because the guide named
    # the field `value` without saying what it holds; its money cells were then unread (A-10) and the grand total
    # printed there was missing (A-11).
    from pg.recipes.grammar import recipe_guide

    guide = recipe_guide("csv")
    assert "value" in guide and "Map every money column" in guide


def test_the_recipe_guide_says_one_record_per_invoice_with_its_lines() -> None:
    # J-2026-C5111D, 2026-11-12: the guide said `amount` was the line amount and `value` the invoice total, the
    # reverse of the engines and of the saved template for that very file; the writer read every invoice LINE as an
    # invoice, and matching, customer collections and step 7 all ran on lines. The guide now says what the template
    # (pg/recipes/templates/sample_us_sales_csv.json) does.
    import json
    from pathlib import Path
    from pg.recipes.grammar import recipe_guide

    guide = recipe_guide("csv")
    assert "one record per invoice" in guide
    assert "`amount` is the invoice total" in guide and "`line` true" in guide and "continuation" in guide
    tpl = json.loads((Path(__file__).parents[3] / "packages/py/pg/recipes/templates/sample_us_sales_csv.json")
                     .read_text(encoding="utf-8"))["recipe_a"]
    example = json.dumps(tpl["continuation"], separators=(", ", ": "))
    assert example in guide                                            # the guide's example is the template's rule
    assert tpl["columns"]["value"].get("line") is True and not tpl["columns"]["amount"].get("line")
