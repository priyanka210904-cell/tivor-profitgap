"""What an AI's reading plan may say, and what the reader (pg/recipes/reader_interpret.py) can apply, must fit together,
or the AI can only submit a weaker plan that then fails the checks (recipe rework batch 2, 2026-11-13).

d3c0bf2: schemas/recipe.v1.json is frozen (owner decision: the MCP contract is add-only, the `pg_submit_recipe.recipe`
input never changes). Layout keys it does not list travel beside it in `recipe_extensions` (schemas/ai/recipe.v1.json)
and are merged back before the plan runs (pg.recipes.with_extensions). So these tests check the frozen schema plus the
recipe_extensions properties, and the grammar (pg.recipes.grammar.check_recipe) on the merged plan.

Column settings frozen recipe.v1 does not list (`line`, `from` + `extract_regex`, a date format outside its list, such
as DD-MM-YYYY or a year-less DD/MM) travel in recipe_extensions.column_keys (owner, 2026-11-30; part of D125).
Not submittable, and not offered by the guide (owner, 2026-12-01, option A: follow 04 §6.5.1): region `start_regex` /
`set` / `header_lines`, controls `take` / `value_regex`, sign `suffix` / `group_from`, a PDF column's `col {x}` (its
place goes in pdf.column_x). The reader still runs them in the saved templates (build/PROGRESS.md D125, D159).

The submission stays strict: an unknown key, or a known key with the wrong shape, is still refused.
"""

import copy
import hashlib
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from pg.parsers import inventory_a, read_a
from pg.recipes import KEYS, split_extensions, with_extensions
from pg.schemas import bundled
from test_reader_batch3 import US, submit_problems

TEMPLATES = Path(__file__).parents[3] / "packages/py/pg/recipes/templates"
NOT_PDF = [(p.stem, side) for p in sorted(TEMPLATES.glob("*.json"))
           for side in ("recipe_a", "recipe_b")
           if json.loads(p.read_text(encoding="utf-8"))[side]["format"] != "pdf"]
RECIPE = bundled("recipe.v1")                                   # frozen (d3c0bf2)
EXTENSIONS = bundled("ai/recipe.v1")["properties"]["recipe_extensions"]


def _recipe(stem, side):
    return json.loads((TEMPLATES / f"{stem}.json").read_text(encoding="utf-8"))[side]


def test_every_key_the_reader_runs_has_a_place_in_a_submission():
    assert KEYS <= set(RECIPE["properties"]) | set(EXTENSIONS["properties"])


@pytest.mark.parametrize("stem,side", NOT_PDF)
def test_every_template_plan_splits_into_the_frozen_recipe_and_valid_extensions(stem, side):
    core, ext = split_extensions(_recipe(stem, side))
    assert set(core) <= set(RECIPE["properties"])
    assert set(ext) <= set(EXTENSIONS["properties"])
    assert list(Draft202012Validator(EXTENSIONS).iter_errors(ext)) == []
    assert with_extensions(core, ext) == _recipe(stem, side)            # the server merges back what was split


SALES = ("sample_us_sales_csv", "recipe_a")


def _submittable_sales() -> dict:
    """The sales register's plan as an AI can submit it: grand total and continuation in recipe_extensions, the
    invoice-line columns in recipe_extensions.column_keys, a fingerprint label within the schema's 80 characters."""
    r = copy.deepcopy(_recipe(*SALES))
    r["format_fingerprint"]["producer"] = "Sample sales register"
    return r


def test_a_sales_register_plan_with_continuation_and_a_grand_total_can_be_submitted():
    r = _submittable_sales()
    assert r["continuation"] and r["control_rows"]
    assert {"continuation", "control_rows"} <= set(split_extensions(r)[1])
    assert submit_problems(r) == []


@pytest.mark.parametrize("mutate", [
    lambda r: r.update(made_up_key=True),                                          # unknown top-level key
    lambda r: r["continuation"].pop("when"),                                       # continuation needs a condition
    lambda r: r["continuation"].update(join="description"),                        # join is a list of fields
    lambda r: r["columns"]["value"].update(made_up=True),                          # not a column setting
    lambda r: r["columns"]["value"].update(line="yes"),                            # line is true or false
    lambda r: r["columns"]["date"].update(format="whenever"),                      # not a date pattern
    lambda r: r["control_rows"][0].update(fields={}),                              # a control row reads a field
    lambda r: r["control_rows"][0].update(foots="everything"),                     # not a covering rule
    lambda r: r["regions"][0].update(made_up="2"),                                 # not a region setting
    lambda r: r["columns"]["value"].update(format="FY"),                           # FY only on period fields
    lambda r: r.update(constants={"total": 5}),                                    # never a number in a plan
    lambda r: r.update(constants={"total": "1,250.00"}),                           # nor one written as text
])
def test_the_submission_is_still_strict(mutate):
    r = _submittable_sales()
    mutate(r)
    assert submit_problems(r) != []


@pytest.mark.parametrize("fmt,printed", [("DD-Mon-YY", "05-Jan-24"), ("DD/MM/YY", "05/01/24"),
                                         ("DD/MM/YYYY", "05/01/2024"), ("MM/DD/YYYY", "01/05/2024"),
                                         ("YYYY-MM-DD", "2024-01-05"), ("DD.MM.YYYY", "05.01.2024")])
def test_every_date_format_the_frozen_schema_allows_is_read(fmt, printed):
    assert fmt in RECIPE["$defs"]["column"]["properties"]["format"]["enum"]
    plan = copy.deepcopy(_submittable_sales())
    plan.update(doc_type="bank_statement", foots=[],
                format_fingerprint={"producer": "s", "doc_type": "bank_statement", "header_regex": "^Date,"},
                regions=[{"id": "main", "where": {"sheet": "csv", "range": "used"}, "header_row_regex": "^Date,"}],
                columns={"date": {"col": 1, "format": fmt}, "description": {"col": 2}, "amount": {"col": 3}})
    plan.pop("continuation")
    plan.pop("control_rows")
    assert submit_problems(plan) == []
    data = f"Date,Description,Amount\n{printed},Rent,-500.00\n".encode()
    sha = hashlib.sha256(data).hexdigest()
    ext = read_a(inventory_a(data, "csv", sha, plan), plan, {"job_id": "t", "file_id": "f", "file_sha256": sha,
                                                            "doc": "x.csv", "format": "csv", "currency": "USD",
                                                            "locale": US})
    assert [r["date"] for r in ext["records"]] == ["2024-01-05"]


# --- the guide served with the sample says what the schema allows and what the reader does ---------------------------

from pg.recipes.grammar import recipe_guide            # noqa: E402
from pg.recipes.reader_interpret import row_text      # noqa: E402

READER_FEATURES = ["regions", "columns", "sign", "scale", "row_classes", "foots", "controls", "control_rows",
                   "continuation", "context", "line_patterns", "wide", "year", "constants",
                   "line", "from", "extract_regex", "output", "carry_down", "as"]          # a column's
# owner, 2026-12-01 (option A, follow 04 §6.5.1): settings the reader runs in saved templates but that neither 04
# §6.5.1 nor recipe_extensions describes are never offered to a plan writer
NOT_IN_THE_SPEC = ["start_regex", "end_regex", "header_lines", "set", "take", "value_regex", "suffix", "group_from",
                   "includes_opening", "nth"]


@pytest.mark.parametrize("fmt", ["csv", "xlsx", "docx"])
def test_the_guide_explains_every_reader_feature_the_schema_allows(fmt):
    guide = recipe_guide(fmt)
    missing = [k for k in READER_FEATURES if f"`{k}`" not in guide]
    assert missing == []


@pytest.mark.parametrize("fmt", ["csv", "xlsx", "docx", "pdf", "txt"])
def test_the_guide_offers_no_setting_the_spec_does_not_have(fmt):
    guide = recipe_guide(fmt)
    offered = [k for k in NOT_IN_THE_SPEC if f"`{k}`" in guide]
    assert offered == []
    for shape in ('"set": {', '"nth":', '"suffix":', '"group_from":', '"header_lines":', '"start_regex":'):
        assert shape not in guide, shape
    assert "at least one" in guide and '"x": [' not in guide


def test_the_spec_forms_the_guide_offers_are_what_the_frozen_schema_takes():
    # the region wheres and the pdf.column_x place the guide shows validate against frozen recipe.v1
    def errors(part: dict, value) -> list:
        return list(Draft202012Validator({**part, "$defs": RECIPE["$defs"]}).iter_errors(value))
    for where in ({"pages": "all"}, {"sheet": "Sheet1", "range": "used"}, {"table_index": 0},
                  {"pages": "all", "after_regex": "^Date,", "before_regex": "^Ending balance"}):
        assert errors(RECIPE["$defs"]["where"], where) == [], where
    assert errors(RECIPE["properties"]["pdf"], {"column_x": [{"field": "amount", "x0": "480", "x1": "560"}]}) == []
    assert errors(RECIPE["properties"]["controls"]["additionalProperties"], {"label_regex": "^Beginning balance"}) == []


@pytest.mark.parametrize("fmt", ["csv", "xlsx", "docx"])
def test_the_guide_says_how_a_rows_text_is_really_built(fmt):
    # the reader joins every row's cells with commas, empty cells included, whatever the format (the guide said
    # Excel and Word rows were joined by spaces, so header patterns written from it did not match)
    inv = {"rows": [{"cells": ["a", None, "c"]}], "cells": {"a": {"printed_text": "Date"},
                                                           "c": {"printed_text": "Particulars"}}}
    assert row_text(inv, inv["rows"][0]) == "Date,,Particulars"
    guide = recipe_guide(fmt)
    assert "joined by commas" in guide and "Date,,Particulars" in guide


def test_the_guide_offers_numbers_letters_and_year_less_dates_now_the_reader_reads_them():
    # batch 3: the reader places a column given as a letter and reads DD/MM dates with the period line's year
    guide = recipe_guide("xlsx")
    assert '(col: "B")' in guide and "(col: 2)" in guide and "DD/MM or MM/DD" in guide


def test_the_frozen_recipe_part_still_refuses_column_keys_settings():
    # owner, 2026-11-30: they travel in recipe_extensions.column_keys; the `recipe` input itself is unchanged (d3c0bf2)
    column = {"col": 8, "line": True}
    assert list(Draft202012Validator(RECIPE["$defs"]["column"]).iter_errors(column)) != []
    assert list(Draft202012Validator(RECIPE["$defs"]["column"]).iter_errors({"col": 2, "format": "DD-MM-YYYY"})) != []


def test_a_submission_accepted_before_column_keys_still_is():
    # add-only contract: recipe_extensions without column_keys validates as before
    core, ext = split_extensions(_submittable_sales())
    ext.pop("column_keys")
    assert list(Draft202012Validator(EXTENSIONS).iter_errors(ext)) == []


G_US = sorted((Path(__file__).parents[1] / "fixtures/recipes").glob("g_us_*.json"))


@pytest.mark.parametrize("path", G_US, ids=[p.stem for p in G_US])
def test_every_g_us_plan_is_one_an_ai_could_submit(path):
    # owner, 2026-12-01 (option A): the G-US plans are written in the 04 §6.5.1 form only, so the whole-job run
    # proves plans a real session could send through pg_submit_recipe
    from pg.recipes.grammar import check_recipe
    core, ext = split_extensions(json.loads(path.read_text(encoding="utf-8")))
    assert list(Draft202012Validator(RECIPE).iter_errors(core)) == []
    assert list(Draft202012Validator(EXTENSIONS).iter_errors(ext)) == []
    assert check_recipe(with_extensions(core, ext)) == []
