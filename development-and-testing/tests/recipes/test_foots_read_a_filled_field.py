"""A plan whose totals add up a field the plan never fills (J-2026-C3A915 try 6, Crown Crafts 10-K workbook, public
data, 2026-11-17): the amounts went into the wide field `period_end`, the totals added up `value`, and every total
came back "the printed total has no value", which did not tell the AI what was wrong. The plan check now says so
when the plan is handed in."""

from __future__ import annotations

from pg.recipes.grammar import check_recipe

from test_shared_header_regions import _sections_plan


def test_totals_that_add_up_a_field_the_plan_never_fills_are_refused_with_the_reason():
    plan = _sections_plan()
    plan["wide"]["field"] = "period_end"                 # the amounts land in period_end; the totals add up value
    problems = check_recipe(plan)
    assert any("foots/0/fields" in p and "value" in p and "period_end" in p for p in problems), problems


def test_totals_that_add_up_the_wide_field_pass():
    assert not [p for p in check_recipe(_sections_plan()) if "foots" in p]


def test_totals_of_a_mapped_column_or_a_sign_convention_amount_pass():
    plan = _sections_plan()
    del plan["wide"]
    plan["columns"]["value"] = {"col": 2}
    assert not [p for p in check_recipe(plan) if "foots" in p]
