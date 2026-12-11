"""Quarterly re-check, the comparison core (change request 2026-11-22, H-1, H-2, H-3, H-5, H-7, H-8; add-on F-11 FT-89,
FT-90). No database. Expected values are exact Fractions computed here, independent of the module's Decimal code.
Synthetic figures only."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import pytest
import yaml

from pg.analysis import three_year_comparison as t3
from pg.rediagnosis import compare as c
from pg.rediagnosis.compare_sql import EnginesDiffer, both_engines, sql_numbers

REPO = Path(__file__).resolve().parents[3]
BASIS = c.Basis("m@1", "quarter", "INR", 0, ("Acme Pvt Ltd",), 4, "labels-7")
Q1, Q2 = "FY26-27Q1", "FY26-27Q2"
IN = {"country": "IN", "fy_start_month": 4}


def fig(value, period=Q2, metric="sales", unit="money", display=None, tag="V", basis=BASIS, missing=()):
    return c.Figure(metric, period, value, unit, display if display is not None else value, tag, basis, missing)


def frac_pct(before: str, after: str) -> Fraction:
    b, a = Fraction(before), Fraction(after)
    return (a - b) / b


def as_frac(s: str | None) -> Fraction | None:
    return None if s is None else Fraction(s)


# --- golden: two synthetic quarters (FT-89) ---------------------------------------------------------------------

GOLDEN = [  # metric, unit, polarity, before, after, direction, wording
    ("sales", "money", "up_good", "1200000", "1380000", "improved", "improved"),
    ("costs", "money", "up_bad", "800000", "760000", "improved", "improved"),
    ("days_to_collect", "count", "down_good", "52", "61", "worse", "worse"),
    ("gross_margin_pct", "pct", "up_good", "0.3125", "0.2980", "worse", "worse"),
    ("current_ratio", "ratio", "up_good", "1.40", "1.40", "same", "same"),
    ("headcount", "count", "neutral", "14", "16", None, "higher"),
]


@pytest.mark.parametrize("metric,unit,polarity,before,after,direction,wording", GOLDEN)
def test_golden_quarters_match_the_answer_key(metric, unit, polarity, before, after, direction, wording):
    row = c.compare_figure(fig(before, Q1, metric, unit), fig(after, Q2, metric, unit), polarity, "quarter")
    assert row.comparable and row.direction == direction and row.wording == wording
    assert as_frac(row.change_dec) == Fraction(after) - Fraction(before)
    if unit in ("money", "count"):
        expected = frac_pct(before, after)
        assert abs(as_frac(row.pct_change) - expected) <= Fraction(1, 2 * 10 ** 10)
    else:
        assert row.pct_change is None                       # H-7: points or difference, never %
    assert row.change_kind == c.CHANGE_KIND[unit]


def test_both_engines_agree_on_the_golden_set():
    before = [fig(b, Q1, m, u) for m, u, _, b, _, _, _ in GOLDEN]
    after = [fig(a, Q2, m, u) for m, u, _, _, a, _, _ in GOLDEN]
    pol = {m: p for m, _, p, *_ in GOLDEN}
    result = c.compare_sets(before, after, [("quarter", Q1, Q2)], pol, **IN)
    assert len(both_engines(result.rows)) == len(GOLDEN)
    assert not result.held


@pytest.mark.parametrize("before,after", [("1", "3"), ("3", "1"), ("7", "2"), ("0.0000000003", "0.0000000004"),
                                          ("123456789012.5", "98765432109.25"), ("2", "1.0000000001")])
def test_both_engines_round_the_same_way(before, after):
    row = c.compare_figure(fig(before, Q1), fig(after), "up_good", "quarter")
    assert sql_numbers([row])[0] == (row.change_dec, row.pct_change, row.pct_note)


def test_a_wrong_python_number_is_caught_by_the_second_engine():
    row = c.compare_figure(fig("100", Q1), fig("110"), "up_good", "quarter")
    with pytest.raises(EnginesDiffer, match="sales"):
        both_engines([replace(row, change_dec="-10")])        # planted: flipped sign


def test_the_same_numbers_as_task_3():
    """Same arithmetic as Task 3's year-on-year rule on the same pair of values."""
    prev = t3.SeriesValue("sales", "Sales", "FY2024", "money", "USD", "1000.50", "OK", "v@1", "test")
    cur = replace(prev, period="FY2025", value="1250.25")
    t3row = t3._compare("sales", prev, cur, "FY2024", False)
    row = c.compare_figure(fig("1000.50", "FY2024"), fig("1250.25", "FY2025"), "up_good", "year_on_year")
    assert Decimal(row.change_dec) == Decimal(t3row.absolute_change)
    assert Decimal(row.pct_change) == Decimal(t3row.pct_change)


# --- H-7: percentages only where they mean something -----------------------------------------------------------

@pytest.mark.parametrize("before,after,note", [("0", "500", "new"), ("200", "-50", "changed_sign"),
                                               ("-200", "-50", "negative_base"), ("0", "0", None)])
def test_no_percentage_on_a_zero_flipped_or_negative_base(before, after, note):
    row = c.compare_figure(fig(before, Q1), fig(after), "up_good", "quarter")
    assert row.pct_change is None and row.pct_note == note
    assert as_frac(row.change_dec) == Fraction(after) - Fraction(before)
    assert sql_numbers([row])[0] == (row.change_dec, None, note)


def test_ratios_move_in_points_not_percent():
    row = c.compare_figure(fig("0.40", Q1, unit="pct"), fig("0.35", unit="pct"), "up_good", "quarter")
    assert row.change_kind == "points" and row.change_dec == "-0.05" and row.pct_change is None


# --- H-1: like with like only (FT-90) --------------------------------------------------------------------------

@pytest.mark.parametrize("field,value,reason", [
    ("definition_version", "m@2", "definition changed"),
    ("period_grain", "month", "period length changed"),
    ("currency", "USD", "currency changed"),
    ("scale", 3, "scale changed"),
    ("entity_set", ("Acme Pvt Ltd", "Acme Exports LLP"), "set of companies changed"),
    ("fy_start_month", 1, "financial year start changed"),
    ("mapping_version", "labels-8", "category mapping changed"),
])
def test_a_changed_basis_is_not_comparable_with_the_reason_and_no_direction(field, value, reason):
    after = fig("150", basis=replace(BASIS, **{field: value}))
    row = c.compare_figure(fig("100", Q1), after, "up_good", "quarter")
    assert not row.comparable and row.not_comparable_reason == reason
    assert row.direction is None and row.change_dec is None and row.pct_change is None
    assert row.wording == f"not comparable ({reason})"


def test_the_reasons_match_the_registry_draft():
    draft = yaml.safe_load((REPO / "build" / "registry-drafts" / "rediagnosis.yaml").read_text("utf-8"))
    assert draft["not_comparable_reasons"] == c.REASONS
    assert tuple(draft["basis_fields"]) == c.BASIS_FIELDS


def test_fewer_records_the_second_time_lists_the_figure_as_not_comparable():
    before = [fig("100", Q1, "sales"), fig("40", Q1, "costs")]
    after = [fig("120", Q2, "sales")]                         # the client sent no cost records
    rows = {r.metric_id: r for r in c.compare_sets(before, after, [("quarter", Q1, Q2)],
                                                   {"sales": "up_good", "costs": "up_bad"}, **IN).rows}
    assert rows["sales"].comparable
    assert not rows["costs"].comparable and rows["costs"].not_comparable_reason == "no value this time"


# --- H-2: complete periods only --------------------------------------------------------------------------------

def test_a_quarter_missing_a_month_is_not_comparable():
    row = c.compare_figure(fig("100", Q1), fig("70", missing=("Sep",)), "up_good", "quarter")
    assert not row.comparable and row.not_comparable_reason == "Sep missing"
    assert row.direction is None and row.pct_change is None


# --- H-8: words match numbers ----------------------------------------------------------------------------------

def test_equal_looking_figures_read_about_the_same():
    row = c.compare_figure(fig("0.1244", Q1, unit="pct", display="12.4%"),
                           fig("0.1245", unit="pct", display="12.4%"), "up_bad", "quarter")
    assert row.direction == "same" and row.wording == "about the same"


@pytest.mark.parametrize("polarity,before,after,word", [
    ("up_good", "100", "101", "improved"), ("up_good", "100", "99", "worse"),
    ("up_bad", "100", "101", "worse"), ("down_good", "100", "99", "improved"),
])
def test_the_word_follows_the_sign_and_the_polarity(polarity, before, after, word):
    assert c.compare_figure(fig(before, Q1), fig(after), polarity, "quarter").direction == word


# --- N11: projections never in history -------------------------------------------------------------------------

def test_a_projection_in_the_after_column_is_held():
    with pytest.raises(c.ProjectionInHistory):
        c.compare_figure(fig("100", Q1), fig("130", tag="A"), "up_good", "quarter")


# --- H-3: restatements -----------------------------------------------------------------------------------------

def test_a_back_dated_invoice_is_a_restatement_that_waits_for_a_person():
    before = [fig("1000", Q1)]
    after = [fig("1000.01", Q1), fig("1100", Q2)]             # the year-to-date files restate Q1 by one paisa
    result = c.compare_sets(before, after, [("quarter", Q1, Q2)], {"sales": "up_good"}, **IN)
    assert result.held
    assert result.restatements == (c.Restatement("sales", Q1, "1000", "1000.01"),)


def test_equal_overlap_is_not_a_restatement():
    result = c.compare_sets([fig("1000", Q1)], [fig("1000.00", Q1), fig("1100", Q2)],
                            [("quarter", Q1, Q2)], {"sales": "up_good"}, **IN)
    assert not result.held


# ---------------------------------------------------------------- H-12: seasons -------------------------------------------

def _row(metric, view, direction, comparable=True):
    return {"metric_id": metric, "view": view, "direction": direction, "comparable": comparable}


def test_the_seasonal_list_and_notes_match_the_registry_draft():
    draft = yaml.safe_load((REPO / "build" / "registry-drafts" / "rediagnosis.yaml").read_text("utf-8"))
    assert tuple(sorted(draft["seasonal"])) == c.SEASONAL
    assert draft["headline_notes"] == c.HEADLINE_NOTES


def test_a_seasonal_figure_headlines_the_same_quarter_last_year():
    rows = [_row("revenue_invoiced", "quarter", "worse"), _row("revenue_invoiced", "year_on_year", "improved"),
            _row("revenue_invoiced", "month", "worse")]
    (head,) = c.headline_rows(rows)
    assert (head["headline_view"], head["direction"]) == ("year_on_year", "improved")
    assert head["headline_note"] == c.HEADLINE_NOTES["seasonal_lead"]


def test_a_figure_that_is_not_seasonal_headlines_quarter_on_quarter():
    rows = [_row("contribution_pct", "quarter", "worse"), _row("contribution_pct", "year_on_year", "improved")]
    (head,) = c.headline_rows(rows)
    assert (head["headline_view"], head["direction"], head["headline_note"]) == ("quarter", "worse", None)


def test_a_seasonal_figure_without_last_year_falls_back_and_says_so():
    rows = [_row("revenue_invoiced", "quarter", "worse"),
            _row("revenue_invoiced", "year_on_year", None, comparable=False)]
    (head,) = c.headline_rows(rows)
    assert head["headline_view"] == "quarter"
    assert head["headline_note"] == c.HEADLINE_NOTES["seasonal_no_year_on_year"]


def test_month_rows_never_lead_and_each_figure_has_one_headline():
    rows = [_row("money_in", "month", "worse"), _row("money_in", "quarter", "same"),
            _row("closing_cash", "quarter", "improved")]
    heads = c.headline_rows(rows)
    assert [(h["metric_id"], h["headline_view"]) for h in heads] == [("closing_cash", "quarter"), ("money_in", "quarter")]
