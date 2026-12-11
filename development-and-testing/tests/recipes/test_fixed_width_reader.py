"""Recipe rework batch 4b part 2 (2026-11-13): fixed-width text files (04 §5: "TXT (delimited or fixed-width)")
are read. A .txt with no delimiter is fixed-width: engine A keeps each line as one cell and a plan's `chars`
columns cut each field out of it with its exact place (so A-12 re-reads every value); an amount on a record line
that no field covers is unread money (A-10's rule). Engine B finds the blank gutters running down the lines itself
and splits the columns there."""

from __future__ import annotations

import copy

from pg.parsers import inventory_a, read_a
from pg.parsers_b import inventory_b
from pg.recipes.grammar import check_recipe
from test_reader_batch3 import US, _checks, _plan

TEXT = "\n".join([
    "FIRST HARBOR BANK                     STATEMENT",
    "DATE        DESCRIPTION                   AMOUNT",
    "01/05/2024  Rent April                   -500.00",
    "01/09/2024  Customer receipt              900.00",
    "01/12/2024  Power and fuel               -150.25",
    "            TOTAL                         249.75",
]).encode()


def _fixed_plan():
    plan = _plan(format="txt_fixed")
    plan["format_fingerprint"]["header_regex"] = "^DATE +DESCRIPTION"
    plan["columns"] = {"date": {"col": {"chars": "1-10"}}, "description": {"col": {"chars": "13-41"}},
                       "amount": {"col": {"chars": "42-49"}}}
    plan["row_classes"] = [{"class": "total", "when": {"description_regex": "^TOTAL"}},
                           {"class": "record", "when": "default"}]
    # d3c0bf2: recipe.v1 is frozen (owner decision) and needs `regions`; this reader test checks the grammar only
    assert check_recipe(plan) == [], check_recipe(plan)
    return plan


def _ctx():
    return {"job_id": "t", "file_id": "f", "file_sha256": "x", "doc": "s.txt", "format": "txt", "currency": "USD",
            "locale": US}


def test_engine_a_keeps_each_line_whole_for_a_fixed_width_file():
    inv = inventory_a(TEXT, "txt", "x")
    assert inv["format"] == "txt_fixed"
    assert all(len([c for c in row["cells"] if c]) == 1 for row in inv["rows"])


def test_a_chars_plan_cuts_each_field_with_its_place_and_the_checks_pass():
    inv = inventory_a(TEXT, "txt", "x", _fixed_plan())
    ext = read_a(inv, _fixed_plan(), _ctx())
    assert [(r["date"], r["description"], r["amount"]) for r in ext["records"]] == [
        ("2024-01-05", "Rent April", "-500.00"), ("2024-01-09", "Customer receipt", "900.00"),
        ("2024-01-12", "Power and fuel", "-150.25")]
    checks = _checks(inv, ext)
    assert checks["A-12"]["passed"] is True and checks["A-03"]["passed"] is True


def test_an_amount_no_field_covers_is_unread_money():
    plan = copy.deepcopy(_fixed_plan())
    plan["columns"]["amount"] = {"col": {"chars": "42-44"}}                # cuts the amounts short
    inv = inventory_a(TEXT, "txt", "x", plan)
    ext = read_a(inv, plan, _ctx())
    assert "unknown_with_money" in {f["code"] for f in ext["flags"]}


def test_engine_b_splits_the_columns_at_the_gutters_itself():
    inv = inventory_b(TEXT, "txt", "x")
    assert inv["format"] == "txt_fixed"
    rows = [[inv["cells"][c]["printed_text"] for c in row["cells"] if c] for row in inv["rows"]]
    assert ["01/05/2024", "Rent April", "-500.00"] in rows and ["TOTAL", "249.75"] in rows


def test_a_delimited_txt_is_still_read_as_delimited():
    inv = inventory_a(b"Date,Description,Amount\n01/05/2024,Rent,-500.00\n", "txt", "x")
    assert inv["format"] == "csv"
