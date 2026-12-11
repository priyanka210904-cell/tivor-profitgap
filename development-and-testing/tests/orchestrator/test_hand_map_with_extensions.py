"""The hand map starts from the stored plan, which carries the AI's recipe_extensions merged in. Checked against the
frozen recipe.v1 as a whole it was always refused ("Additional properties are not allowed ('constants',
'continuation', 'control_rows' were unexpected)", 2026-11-14); the schema sees the core, the grammar the whole."""

from pg.recipes import split_extensions, with_extensions
from pg.recipes.grammar import check_recipe
from pg.schemas import validate
from services.orchestrator.recipe_step import hand_mapped

CORE = {"schema": "pg.recipe.v1", "version": 1, "recipe_id": "R-t", "format": "xlsx", "doc_type": "sales_register",
        "sign": {"convention": "signed_amount"}, "scale": {"default": "units"}, "confirmed_by": None,
        "tester_checklist_ref": None,
        "format_fingerprint": {"producer": "t", "header_regex": "^Invoice No", "doc_type": "sales_register"},
        "regions": [{"id": "r", "where": {"sheet": "Sheet1", "range": "used"}, "header_row_regex": "^Invoice No"}],
        "columns": {"invoice_no": {"col": 1}, "date": {"col": 2, "format": "DD.MM.YYYY"}, "amount": {"col": 3},
                    "description": {"col": 4}}}
EXT = {"continuation": {"when": {"all": [{"field": "invoice_no", "op": "empty"}, {"field": "amount", "op": "nonempty"}]},
                        "sum": ["amount"]},
       "column_output": {"description": False}}


def test_a_stored_plan_with_extensions_splits_back_into_a_valid_core():
    assert validate("recipe.v1", CORE) == []
    stored = with_extensions(CORE, EXT)
    mapped = hand_mapped(stored, {"invoice_no": "A", "date": "B", "amount": "C", "description": "D"})
    core, ext = split_extensions(mapped)
    assert validate("recipe.v1", core) == []
    assert check_recipe(mapped) == []
    assert ext["continuation"] == EXT["continuation"] and ext["column_output"] == {"description": False}
