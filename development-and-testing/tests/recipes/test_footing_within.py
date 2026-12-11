"""Totals in a long-format statements export (one row per line and period; a line's periods on consecutive rows).

Found on the public Crown Crafts FY2022-FY2024 statements CSV (2026-11-26): every period's subtotal ties to its own
period's lines, but a plan could not say so. A rollup took the open lines just above the total, which mix the
periods, and `key` came only from a heading or a region's `set`, never from the total's own row. Two additions to a
control_rows entry (recipe_extensions; recipe.v1 itself is unchanged):

- `within`: fields the total shares with the lines it covers. A rollup then takes only the open lines with the same
  values as the total's own row ("Total current assets" of 2024-03-31 adds only 2024-03-31 lines).
- `subtracts_label_regex`: lines the total takes away, by their label ("Less accumulated depreciation", printed
  positive under "Property, plant and equipment - gross"). The lines keep their printed values; only the footing
  subtracts them, and it is still exact (N7).

`key` may also name one of the row's own mapped fields (`period_end`), so the total is kept under its period.
Synthetic figures only.
"""

from __future__ import annotations

from test_reader_batch3 import _checks, _csv, _read

from pg.recipes.grammar import check_recipe

HEAD = ["statement", "label", "period_start", "period_end", "fiscal_year", "value", "unit"]


def _row(label, end, value, statement="balance_sheet"):
    return [statement, label, "", end, "FY" + end[:4], value, "USD (thousands)"]


A, B = "2024-03-31", "2023-03-31"
ROWS = [HEAD,
        _row("Cash", A, "10"), _row("Cash", B, "20"),
        _row("Stock", A, "5"), _row("Stock", B, "7"),
        _row("Total current assets", A, "15"), _row("Total current assets", B, "27"),
        _row("Equipment", A, "9"), _row("Equipment", B, "9"),
        _row("Less accumulated depreciation", A, "4"), _row("Less accumulated depreciation", B, "3"),
        _row("Equipment - net", A, "5"), _row("Equipment - net", B, "6"),
        _row("Total Assets", A, "20"), _row("Total Assets", B, "33")]

WITHIN = ["statement", "period_end"]


def _plan(control_rows):
    return {"schema": "pg.recipe.v1", "recipe_id": "R-long", "version": 1, "format": "csv",
            "doc_type": "financial_statements",
            "format_fingerprint": {"producer": "synthetic", "doc_type": "financial_statements",
                                   "header_regex": "^statement,label"},
            "columns": {"statement": {"col": 1}, "label": {"col": 2}, "period_start": {"col": 3},
                        "period_end": {"col": 4, "format": "YYYY-MM-DD"}, "value": {"col": 6}},
            "sign": {"convention": "signed_amount"}, "scale": {"default": "thousands"},
            "row_classes": [{"class": "record", "when": "default"}], "foots": [],
            "control_rows": control_rows}


def _rule(name, label_regex, **extra):
    return {"name": name, "when": {"label_regex": label_regex}, "fields": {name: "value"}, "key": "period_end",
            "foots": "rollup", **extra}


GOOD = [_rule("current_assets", "^Total current assets$", within=WITHIN),
        _rule("equipment_net", "^Equipment - net$", within=WITHIN, subtracts_label_regex="^Less "),
        _rule("total_assets", "^Total Assets$", within=WITHIN)]


def _footing(rows, rules):
    inv, ext = _read(_csv(rows), "csv", _plan(rules))
    return ext, _checks(inv, ext)["A-03"]


def test_each_periods_total_foots_against_its_own_periods_lines():
    ext, a03 = _footing(ROWS, GOOD)
    assert a03["passed"] is True, a03
    assert a03["evidence"]["totals"] == 6 and a03["evidence"]["footed"] == 6


def test_the_total_is_kept_under_its_own_rows_period():
    ext, _ = _footing(ROWS, GOOD)
    assert ext["controls"]["total_assets"] == {A: "20000", B: "33000"}
    assert ext["controls"]["current_assets"] == {A: "15000", B: "27000"}


def test_the_lines_keep_their_printed_values():
    ext, _ = _footing(ROWS, GOOD)
    less = [r for r in ext["records"] if r["label"].startswith("Less")]
    assert [r["value"] for r in less] == ["4000", "3000"]


def test_without_within_the_mixed_periods_do_not_foot():
    rules = [_rule("current_assets", "^Total current assets$"),
             _rule("equipment_net", "^Equipment - net$", subtracts_label_regex="^Less "),
             _rule("total_assets", "^Total Assets$")]
    _, a03 = _footing(ROWS, rules)
    assert a03["passed"] is False


def test_a_wrong_line_in_one_period_fails_that_periods_total_only():
    rows = [r if r[:2] != ["balance_sheet", "Stock"] or r[3] != B else _row("Stock", B, "8") for r in ROWS]
    _, a03 = _footing(rows, GOOD)
    assert a03["passed"] is False
    failed = [(p["total"], p.get("printed")) for p in a03["evidence"]["problems"]]
    # only 2023's current assets: its printed total then stands for those lines, so the totals above it still foot
    assert failed == [("Total current assets", {"value": "27000"})]


def test_a_line_the_plan_does_not_subtract_fails_the_footing():
    rules = [GOOD[0], _rule("equipment_net", "^Equipment - net$", within=WITHIN), GOOD[2]]
    _, a03 = _footing(ROWS, rules)
    assert a03["passed"] is False


def test_subtracting_a_line_the_statement_adds_fails_the_footing():
    rules = [_rule("current_assets", "^Total current assets$", within=WITHIN, subtracts_label_regex="^Stock$"),
             *GOOD[1:]]
    _, a03 = _footing(ROWS, rules)
    assert a03["passed"] is False


def test_the_plan_check_refuses_a_bad_within_or_subtracts():
    assert check_recipe(_plan(GOOD)) == []
    assert any("within" in p for p in check_recipe(_plan([_rule("t", "^T$", within="period_end")])))
    assert any("within" in p for p in check_recipe(_plan([_rule("t", "^T$", within=["nowhere"])])))
    assert any("subtracts_label_regex" in p for p in check_recipe(_plan([_rule("t", "^T$", subtracts_label_regex="(")])))
    assert any("within" in p for p in check_recipe(_plan([{**_rule("t", "^T$", within=WITHIN), "foots": None}])))


# --- a control that is also a line of the totals below it --------------------------------------------------------------

IS_ROWS = [HEAD,
           _row("Net sales", A, "100", "income_statement"), _row("Net sales", B, "90", "income_statement"),
           _row("Cost of products sold", A, "60", "income_statement"),
           _row("Cost of products sold", B, "50", "income_statement"),
           _row("Gross profit", A, "40", "income_statement"), _row("Gross profit", B, "40", "income_statement")]
REVENUE = {"name": "revenue", "when": {"label_regex": "^Net sales$"}, "fields": {"revenue": "value"},
           "key": "period_end", "also_a_line": True}
GROSS = _rule("gross_profit", "^Gross profit$", within=WITHIN, subtracts_label_regex="^Cost of products sold$")


def test_a_control_kept_also_as_a_line_feeds_the_total_below_it():
    ext, a03 = _footing(IS_ROWS, [REVENUE, GROSS])
    assert ext["controls"]["revenue"] == {A: "100000", B: "90000"}
    assert [r["label"] for r in ext["records"]].count("Net sales") == 2
    assert a03["passed"] is True, a03


def test_without_also_a_line_the_control_is_not_a_line_and_the_total_does_not_foot():
    ext, a03 = _footing(IS_ROWS, [{k: v for k, v in REVENUE.items() if k != "also_a_line"}, GROSS])
    assert ext["controls"]["revenue"] == {A: "100000", B: "90000"}
    assert a03["passed"] is False


def test_also_a_line_is_refused_on_a_total_that_foots():
    assert check_recipe(_plan([REVENUE, GROSS])) == []
    assert any("also_a_line" in p for p in check_recipe(_plan([{**GROSS, "also_a_line": True}])))
