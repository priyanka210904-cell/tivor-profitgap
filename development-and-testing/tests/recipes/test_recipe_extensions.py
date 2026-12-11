"""recipe_extensions: new layout keys travel beside `recipe` (the MCP contract lock keeps `recipe` unchanged)."""

from pg.recipes import with_extensions
from pg.recipes.grammar import check_recipe
from pg.schemas import bundled, validate

BASE = {
    "schema": "pg.recipe.v1", "recipe_id": "R-t1", "version": 1, "format": "xlsx", "doc_type": "sales_register",
    "columns": {"invoice_no": {"col": "A"}, "amount_eur": {"col": "E", "as": "amount", "currency": "EUR"},
                "note": {"col": "D"}},
    "format_fingerprint": {"producer": "x", "doc_type": "sales_register", "header_regex": "Invoice"},
    "regions": [{"id": "main", "where": {"sheet": "S", "range": "used"}}], "scale": {"default": "units"},
    "sign": {"convention": "signed_amount"}, "row_classes": [{"class": "record", "when": "default"}],
}
EXT = {"control_rows": [{"name": "totals", "when": {"field": "invoice_no", "op": "empty"},
                         "fields": {"printed_grand_total": "amount"}, "foots": "all"}],
       "column_output": {"note": False}}


def test_without_the_extension_a_free_named_column_is_refused():
    assert any("note" in p for p in check_recipe(BASE))


def test_extensions_merge_and_make_the_plan_valid():
    merged = with_extensions(BASE, EXT)
    assert merged["columns"]["note"]["output"] is False
    assert merged["control_rows"] == EXT["control_rows"]
    assert check_recipe(merged) == []
    assert "output" not in BASE["columns"]["note"] and "control_rows" not in BASE   # the submitted recipe is untouched


def test_no_extension_returns_the_recipe_itself():
    assert with_extensions(BASE, None) is BASE


def test_submission_schema_takes_the_extension_and_the_inner_recipe_stays_frozen():
    body = {"recipe": BASE, "recipe_extensions": EXT, "basis": "x", "model_self_report": "m", "canaries_seen": []}
    assert validate("ai/recipe.v1", body) == []
    assert validate("ai/recipe.v1", {**body, "recipe_extensions": {"bogus": 1}}) != []
    assert validate("ai/recipe.v1", {**body, "recipe": merged_with_new_key()}) != []
    assert "recipe_extensions" not in bundled("ai/recipe.v1")["required"]


def merged_with_new_key():
    return {**BASE, "control_rows": []}
