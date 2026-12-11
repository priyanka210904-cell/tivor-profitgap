"""A quarterly table that prints each row's end month and a quarter label (J-2026-844864: "Mar 2023", "Q1 2023").

Step 8 refused every line: no period_start. `"format": "quarter"` on period_start reads the label only to know the
row is a quarter; the start is the first day of the 3 months ending on the row's own period_end. Anything else is
flagged, never guessed (N5).
"""

import pytest

from pg.recipes.grammar import check_recipe
from pg.recipes.reader_interpret import QUARTER_LABEL, quarter_start


@pytest.mark.parametrize("end, start", [("2023-03-31", "2023-01-01"), ("2025-12-31", "2025-10-01"),
                                        ("2024-02-29", "2023-12-01"), ("2026-06-30", "2026-04-01")])
def test_the_start_is_the_first_day_of_the_three_months_ending_on_period_end(end, start):
    assert quarter_start(end) == (start, None)


def test_a_row_with_no_period_end_or_one_that_does_not_end_a_month_is_flagged():
    assert quarter_start(None) == (None, "date_impossible")
    assert quarter_start("2023-03-15") == (None, "date_impossible")


@pytest.mark.parametrize("text", ["Q1 2023", "q4 FY24", "Q2-2025", "Q3"])
def test_quarter_labels(text):
    assert QUARTER_LABEL.match(text)


@pytest.mark.parametrize("text", ["Q5 2023", "Q12", "H1 2023", "2023", "Mar 2023", ""])
def test_text_that_is_not_a_quarter_label(text):
    assert not QUARTER_LABEL.match(text)


def _plan(columns):
    return {"doc_type": "financial_statements", "columns": columns}


def test_the_format_is_only_for_period_start_and_needs_period_end():
    ok = check_recipe(_plan({"period_end": {"col": 3, "format": "Mon YYYY"},
                             "period_start": {"col": 4, "format": "quarter"}}))
    assert not [p for p in ok if "quarter" in p]
    wrong_field = check_recipe(_plan({"period_end": {"col": 4, "format": "quarter"}}))
    assert any("quarter is only for period_start" in p for p in wrong_field)
    no_end = check_recipe(_plan({"period_start": {"col": 4, "format": "quarter"}}))
    assert any("quarter needs a period_end column" in p for p in no_end)


def test_a_statement_line_without_its_period_fails_the_plans_own_check():
    # the check that would have stopped J-2026-844864's plan at step 3 instead of at step 8
    from pg.checks.layer_a import _flags_and_controls
    rec = {"record_id": "R-0001", "statement": "income_statement", "period_end": "2023-03-31"}
    ext = {"doc_type": "financial_statements", "flags": [], "controls": {}, "records": [rec]}
    problems = _flags_and_controls(ext)["evidence"]["problems"]
    assert any("R-0001: period_start is empty" in p for p in problems)
    rec["period_start"] = "2023-01-01"
    problems = _flags_and_controls(ext)["evidence"]["problems"]
    assert not any("is empty" in p for p in problems)


def test_a_plan_that_reads_no_record_from_a_file_with_money_fails_coverage():
    # J-2026-844864: a region's own `columns` replaced the plan's, every data row was classed informational,
    # and the plan passed every check with 0 records
    from pg.checks.layer_a import _coverage
    ext = {"records": [], "coverage": {"money_tokens": 36, "money_tokens_assigned": 36}}
    assert _coverage(ext)["passed"] is False
    ext["records"] = [{"record_id": "R-0001"}]
    assert _coverage(ext)["passed"] is True
    assert _coverage({"records": [], "coverage": {"money_tokens": 0, "money_tokens_assigned": 0}})["passed"] is True
