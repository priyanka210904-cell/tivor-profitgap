"""The synthetic Indian ledgers (testdata/sample_in) read with the scripted reading plans the 0-10 job test submits
(tests/fixtures/recipes/sample_in_ledger*.json) give what the answer key (testdata/sample_in/proved) says: the
ledger's printed name at its place, its positive side, and every "(as per details)" payment kept as one composite
voucher with its parts. Found 2026-11-30 (0-10 job run, step 3): the name printed as "Ledger,<name>" could not be read
without typing the name into the plan, and the parts (each printing the voucher's date, type and number) could not be
told apart from ordinary payments. Owner OK 2026-11-30."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

import readers_support  # noqa: F401  (puts packages/py on the path)
from pg.parsers import inventory_a, read_a
from pg.parsers_b import inventory_b, read_b
from pg.pipeline.runs import IN_LOCALE
from pg.recipes.grammar import check_recipe

ROOT = Path(__file__).resolve().parents[3]
SAMPLE = ROOT / "development-and-testing" / "testdata" / "sample_in"
RECIPES = ROOT / "development-and-testing" / "tests" / "fixtures" / "recipes"
# file stem -> (proved reading, the side the file prints its balances on)
FILES = {"bank_book_FY23-24_to_FY26-27Q1": ("F1", "Dr"),
         "ledger_sai_agro_industries_FY23-24_to_FY26-27Q1": ("F3", "Cr"),
         "ledger_packing_credit_FY23-24_to_FY26-27Q1": ("F4", "Cr")}


def _plan(reader: str, side: str) -> dict:
    plan = json.loads((RECIPES / f"sample_in_ledger{'_b' if reader == 'b' else ''}.json").read_text(encoding="utf-8"))
    plan["constants"]["balance_side_positive"] = side
    return plan


def _read(stem: str, reader: str) -> dict:
    data = (SAMPLE / "source" / f"{stem}.csv").read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    plan = _plan(reader, FILES[stem][1])
    ctx = {"job_id": "t", "file_id": FILES[stem][0], "file_sha256": sha, "doc": f"{stem}.csv", "format": "csv",
           "currency": "INR", "locale": dict(IN_LOCALE)}
    if reader == "a":
        return read_a(inventory_a(data, "csv", sha, plan), plan, ctx)
    return read_b(inventory_b(data, "csv", sha), plan, ctx)


def _proved(stem: str) -> dict:
    return json.loads((SAMPLE / "proved" / f"{FILES[stem][0]}.extraction.json").read_text(encoding="utf-8"))


def _shape(ext: dict) -> list[tuple]:
    """Each record by its line: composite or not, and the line of its parent."""
    line = {r["record_id"]: r["locator"]["line"] for r in ext["records"]}
    return [(r["locator"]["line"], bool(r.get("is_composite")),
             line.get(r.get("parent_record_id")) if r.get("parent_record_id") else None) for r in ext["records"]]


@pytest.mark.parametrize("reader", ["a", "b"])
@pytest.mark.parametrize("stem", sorted(FILES))
def test_the_name_and_side_are_what_the_answer_key_says(stem, reader):
    controls, proved = _read(stem, reader)["controls"], _proved(stem)["controls"]
    assert controls["ledger_name"]["printed"] == proved["ledger_name"]["printed"]
    assert {k: controls["ledger_name"]["locator"][k] for k in ("line", "field")} \
        == {k: proved["ledger_name"]["locator"][k] for k in ("line", "field")}
    assert controls["balance_side_positive"] == proved["balance_side_positive"]


@pytest.mark.parametrize("reader", ["a", "b"])
@pytest.mark.parametrize("stem", sorted(FILES))
def test_records_and_composite_vouchers_are_what_the_answer_key_says(stem, reader):
    assert _shape(_read(stem, reader)) == _shape(_proved(stem))


@pytest.mark.parametrize("reader", ["a", "b"])
@pytest.mark.parametrize("stem", sorted(FILES))
def test_each_narration_is_what_the_answer_key_says(stem, reader):
    # found 2026-11-30 (0-10 job run, step 7): the answer key held narrations the file did not print, so a lender's
    # interest and principal payments could not be told apart; the ledgers now print them in a "Narration" column
    got = [r.get("description") or "" for r in _read(stem, reader)["records"]]
    assert got == [r["description"] or "" for r in _proved(stem)["records"]]


def test_the_bank_book_has_its_three_composite_payments():
    parents = [r for r in _read("bank_book_FY23-24_to_FY26-27Q1", "a")["records"] if r.get("is_composite")]
    assert [p["printed"]["voucher_no"] for p in parents] == ["V141", "V290", "V439"]


def test_a_repeated_ordinary_voucher_is_not_absorbed_as_a_part():
    # the parent must be an "(as per details)" row (parent_when), so a voucher printed twice stays two records and
    # A-04 still sees the duplicate
    data = (SAMPLE / "source" / "bank_book_FY23-24_to_FY26-27Q1.csv").read_bytes().decode("utf-8").splitlines()
    data.insert(4, data[3])                      # line 4 (the first payment) printed twice
    raw = ("\n".join(data) + "\n").encode()
    sha = hashlib.sha256(raw).hexdigest()
    plan = _plan("a", "Dr")
    ctx = {"job_id": "t", "file_id": "F1", "file_sha256": sha, "doc": "x.csv", "format": "csv", "currency": "INR",
           "locale": dict(IN_LOCALE)}
    recs = read_a(inventory_a(raw, "csv", sha, plan), plan, ctx)["records"]
    first_two = [r for r in recs if r["locator"]["line"] in (4, 5)]
    assert len(first_two) == 2 and not any(r.get("parent_record_id") for r in first_two)


def _with(plan: dict, **cont) -> dict:
    out = copy.deepcopy(plan)
    out["continuation"] = cont
    return out


def test_same_as_above_with_children_needs_a_parent_condition():
    plan = _with(_plan("a", "Dr"), when={"field": "voucher_no", "op": "same_as_above"}, children=True)
    assert any("parent_when" in p for p in check_recipe(plan))


def test_same_as_above_is_refused_outside_a_continuation():
    plan = copy.deepcopy(_plan("a", "Dr"))
    plan["row_classes"].insert(0, {"class": "not_a_record", "when": {"field": "voucher_no", "op": "same_as_above"}})
    assert any("same_as_above" in p for p in check_recipe(plan))
