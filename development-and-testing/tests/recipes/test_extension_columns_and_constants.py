"""A region extension adds column settings to what the region reads, and a `constants` value that names a record's
text field reaches every record (J-2026-844864, 2026-12-10).

Before: a region extension giving only period_start's quarter format left the region with that one column, so every
row read as empty and was skipped (the plan read 0 records); and `constants: {statement: income_statement}` passed
the grammar but every line read "statement None", so reader B's plan was refused twice."""

from __future__ import annotations

from pg.recipes import with_extensions
from pg.recipes.reader_interpret import _record_constants

BASE = {"columns": {"description": {"col": 1}, "period_end": {"col": 3}, "period_start": {"col": 4}},
        "regions": [{"id": "quarters", "where": {"table_index": 0}}], "doc_type": "financial_statements"}


def test_a_region_extension_adds_to_the_plans_columns() -> None:
    merged = with_extensions(BASE, {"regions": [{"id": "quarters", "columns": {"period_start": {"format": "quarter"}},
                                                 "set": {"statement": "income_statement"}}]})
    cols = merged["regions"][0]["columns"]
    assert set(cols) == {"description", "period_end", "period_start"}
    assert cols["period_start"] == {"col": 4, "format": "quarter"}
    assert merged["regions"][0]["set"] == {"statement": "income_statement"}
    assert "columns" not in BASE["regions"][0]                     # the plan itself is not touched


def test_a_region_with_its_own_columns_keeps_them_and_gains_the_extension() -> None:
    base = {**BASE, "regions": [{"id": "r", "columns": {"label": {"col": 2}}}]}
    merged = with_extensions(base, {"regions": [{"id": "r", "columns": {"label": {"col": 2, "output": False}}}]})
    assert merged["regions"][0]["columns"] == {"label": {"col": 2, "output": False}}


def test_a_new_region_from_an_extension_is_added_as_it_is() -> None:
    merged = with_extensions(BASE, {"regions": [{"id": "other", "columns": {"label": {"col": 2}}}]})
    assert merged["regions"][1] == {"id": "other", "columns": {"label": {"col": 2}}}


def test_constants_that_name_a_record_text_field_reach_the_records() -> None:
    plan = {**BASE, "constants": {"statement": "income_statement", "account_name": {"kind": "text", "label_regex": "x"},
                                  "totals_include_opening": True, "value": "5"}}
    assert _record_constants(plan) == {"statement": "income_statement"}   # never money, never a printed-name rule


def test_no_constants_no_record_values() -> None:
    assert _record_constants(BASE) == {}
    assert _record_constants({**BASE, "doc_type": None, "constants": {"statement": "x"}}) == {}


def test_a_derived_column_from_the_wide_field_is_refused_with_a_reason() -> None:
    """J-2026-844864 try 2 of reader B: `statement` cut `from: label`, the wide table's field; the reader crashed with
    KeyError('label'). The grammar now says why, before the plan is run."""
    from pg.recipes.grammar import check_recipe
    plan = {"schema": "pg.recipe.v1", "recipe_id": "R-x", "version": 1, "format": "csv",
            "doc_type": "financial_statements", "sign": {"convention": "signed_amount"},
            "row_classes": [{"class": "record", "when": "default"}],
            "columns": {"period_end": {"col": 3}, "statement": {"from": "label", "extract_regex": "^(Revenue)"}},
            "wide": {"explode": True, "field": "label", "header_regex": "^Revenue$"}}
    problems = [p for p in check_recipe(plan) if p.startswith("columns/statement/from")]
    assert len(problems) == 1 and "wide table's field" in problems[0]
    plan["columns"]["statement"] = {"from": "period_end", "extract_regex": "^(\\w+)"}
    assert not [p for p in check_recipe(plan) if "/from" in p]


def test_a_wide_table_must_fill_a_field_of_the_right_kind() -> None:
    """J-2026-844864: reader B's `wide.keyed` into `value` gave each statement line a dict of three amounts and no
    label (12 records against reader A's 36). keyed fills a map field, list a period list, explode a text field."""
    from pg.recipes.grammar import check_recipe
    plan = {"schema": "pg.recipe.v1", "recipe_id": "R-x", "version": 1, "format": "csv",
            "doc_type": "financial_statements", "sign": {"convention": "signed_amount"},
            "row_classes": [{"class": "record", "when": "default"}], "columns": {"period_end": {"col": 3}},
            "wide": {"keyed": True, "field": "value", "header_regex": "^Revenue$"}}
    assert [p for p in check_recipe(plan) if p.startswith("wide/field: keyed")]
    plan["wide"] = {"explode": True, "field": "label", "header_regex": "^Revenue$"}
    assert not [p for p in check_recipe(plan) if p.startswith("wide/field")]
