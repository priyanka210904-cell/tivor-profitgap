"""A reading plan an AI submits is checked by schemas/ai/recipe.v1.json; code then runs it with pg.recipes. The two must
accept the same plans, or a plan the readers can run cannot be submitted at all. Found 2026-11-04: the schema refused
`control_rows` and `continuation`, so no AI could write a plan for a multi-line sales register.

d3c0bf2: schemas/recipe.v1.json is frozen (owner decision, the MCP contract is add-only); the keys it does not list
travel in the submission's `recipe_extensions` and are merged back before the plan runs (pg.recipes.with_extensions).
"""

import json
from pathlib import Path

import jsonschema
import pytest

from pg.recipes import KEYS, TEMPLATES, split_extensions, with_extensions
from pg.recipes.grammar import check_recipe

ROOT = Path(__file__).resolve().parents[3]
RECIPE = json.loads((ROOT / "schemas" / "recipe.v1.json").read_text(encoding="utf-8"))
AI = json.loads((ROOT / "schemas" / "ai" / "recipe.v1.json").read_text(encoding="utf-8"))
EXTENSIONS = AI["properties"]["recipe_extensions"]


def test_the_schema_allows_every_key_the_reader_runs():
    assert KEYS <= set(RECIPE["properties"]) | set(EXTENSIONS["properties"])


def _sales_plan() -> dict:
    plan = json.loads((TEMPLATES / "sample_us_sales_csv.json").read_text(encoding="utf-8"))["recipe_a"]
    plan["format_fingerprint"]["producer"] = "Sample sales register"        # a saved label longer than the schema's limit
    return plan


def _submit(plan: dict) -> None:
    """Raise ValidationError where pg_submit_recipe would refuse the plan: the frozen recipe.v1 on the recipe part,
    recipe_extensions' own schema on the rest, the grammar on the merged plan."""
    core, ext = split_extensions(plan)
    jsonschema.validate(core, RECIPE)
    jsonschema.validate(ext, EXTENSIONS)
    if problems := check_recipe(with_extensions(core, ext)):
        raise jsonschema.ValidationError("; ".join(problems))


def test_a_multi_line_sales_register_plan_can_be_submitted():
    plan = _sales_plan()
    assert plan["control_rows"] and plan["continuation"]
    assert {"control_rows", "continuation"} <= set(split_extensions(plan)[1])
    _submit(plan)


def test_the_schema_still_refuses_a_key_the_reader_does_not_know():
    plan = dict(_sales_plan(), made_up_key=True)
    with pytest.raises(jsonschema.ValidationError):
        _submit(plan)


@pytest.mark.parametrize("change", [{"continuation": {}}, {"control_rows": [{"name": "grand_total"}]}])
def test_a_grouping_rule_without_its_condition_is_refused(change):
    # Found 2026-11-04: a `continuation` with no `when` got through and stopped the job engine for every job.
    with pytest.raises(jsonschema.ValidationError):
        _submit({**_sales_plan(), **change})


# Found 2026-11-30 (the 0-10 job run): the guide offers column settings frozen recipe.v1 does not list (`line` for an
# invoice line, `from` + `extract_regex` for a derived column, a date format such as DD-MM-YYYY), so no AI could
# submit an invoice-line or check-number plan. They travel in recipe_extensions.column_keys.

def test_invoice_line_columns_travel_in_column_keys():
    plan = _sales_plan()
    lines = {name for name, col in plan["columns"].items() if col.get("line")}
    assert lines
    core, ext = split_extensions(plan)
    assert not any("line" in col for col in core["columns"].values())
    assert set(ext["column_keys"]) == lines
    assert with_extensions(core, ext) == plan
    _submit(plan)


def test_a_derived_column_travels_whole_in_column_keys():
    plan = json.loads((TEMPLATES / "sample_us_bank_csv.json").read_text(encoding="utf-8"))["recipe_a"]
    derived = {n: c for n, c in plan["columns"].items() if "from" in c}
    assert derived and not any("col" in c for c in derived.values())
    core, ext = split_extensions(plan)
    assert not set(derived) & set(core["columns"])
    assert ext["column_keys"] == derived
    assert with_extensions(core, ext) == plan
    _submit(plan)


def test_a_date_format_the_schema_does_not_list_travels_in_column_keys():
    plan = _sales_plan()
    plan["columns"]["date"]["format"] = "DD-MM-YYYY"
    core, ext = split_extensions(plan)
    assert "format" not in core["columns"]["date"]
    assert ext["column_keys"]["date"] == {"format": "DD-MM-YYYY"}
    assert with_extensions(core, ext) == plan
    _submit(plan)


@pytest.mark.parametrize("bad", [{"line": "yes"}, {"format": "DD-MM-YYYY; drop"}, {"made_up": True}])
def test_column_keys_refuses_anything_but_its_own_settings(bad):
    core, ext = split_extensions(_sales_plan())
    ext.setdefault("column_keys", {})["description"] = bad
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(ext, EXTENSIONS)
