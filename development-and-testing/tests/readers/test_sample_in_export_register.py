"""The Indian sample's export-register add-on (testdata/sample_in/customers, file F6) read with the scripted reading
plans the whole-job test submits (tests/fixtures/recipes/sample_in_export_sales*.json, built from the reader template
`synthetic_export_sales_register` for CSV and its two currency columns) gives what its answer key
(testdata/sample_in/customers/proved) says: every invoice and credit note, in its own currency, exactly as printed;
the per-currency totals and the printed USD rate as controls; and step 5's printed arithmetic passes (A-03 footing per
currency, A-07 the rate). Plan A3, 2026-11-30."""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from pathlib import Path

import pytest

import readers_support  # noqa: F401  (puts packages/py on the path)
from pg.checks import layer_a
from pg.parsers import inventory_a, read_a
from pg.parsers_b import inventory_b, read_b
from pg.pipeline.runs import IN_LOCALE
from pg.recipes.grammar import check_recipe

ROOT = Path(__file__).resolve().parents[3]
ADDON = ROOT / "development-and-testing" / "testdata" / "sample_in" / "customers"
RECIPES = ROOT / "development-and-testing" / "tests" / "fixtures" / "recipes"
DOC = "export_sales_register_FY23-24_to_FY26-27Q1.csv"


def _plan(reader: str) -> dict:
    return json.loads((RECIPES / f"sample_in_export_sales{'_b' if reader == 'b' else ''}.json").read_text("utf-8"))


def _read(reader: str) -> tuple[dict, dict, bytes]:
    data = (ADDON / "source" / DOC).read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    plan = _plan(reader)
    ctx = {"job_id": "t", "file_id": "F6", "file_sha256": sha, "doc": DOC, "format": "csv", "currency": "INR",
           "locale": dict(IN_LOCALE)}
    if reader == "a":
        inv = inventory_a(data, "csv", sha, plan)
        return read_a(inv, plan, ctx), inv, data
    inv = inventory_b(data, "csv", sha)
    return read_b(inv, plan, ctx), inv, data


def _proved() -> dict:
    return json.loads((ADDON / "proved" / "F6.extraction.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("reader", ["a", "b"])
def test_the_plans_are_valid_recipes(reader):
    assert check_recipe(_plan(reader)) == []


@pytest.mark.parametrize("reader", ["a", "b"])
def test_every_invoice_and_credit_note_is_read_in_its_own_currency_as_printed(reader):
    got, want = _read(reader)[0]["records"], _proved()["records"]
    assert len(got) == len(want)
    for g, w in zip(got, want):
        assert (g["invoice_no"], g["date"], g["customer"], g["currency"]) == \
            (w["invoice_no"], w["date"], w["customer"], w["currency"]), w["record_id"]
        assert Decimal(g["amount"]) == Decimal(w["amount"]), w["record_id"]
        assert g["printed"]["amount"] == w["printed"]["amount"], w["record_id"]
        assert g["locator"]["line"] == w["locator"]["line"], w["record_id"]


@pytest.mark.parametrize("reader", ["a", "b"])
def test_the_totals_and_the_printed_rate_are_controls(reader):
    c, want = _read(reader)[0]["controls"], _proved()["controls"]
    assert {k: Decimal(v) for k, v in c["printed_grand_total"].items()} == \
        {k: Decimal(v) for k, v in want["printed_grand_total"].items()}
    assert c["conversion"]["to"] == "INR" and c["conversion"]["rates"] == want["conversion"]["rates"]
    assert Decimal(c["conversion"]["converted_total"]) == Decimal(want["conversion"]["converted_total"])


@pytest.mark.parametrize("reader", ["a", "b"])
def test_step_5s_printed_arithmetic_passes(reader):
    ext, inv, _ = _read(reader)
    la = layer_a.run(ext, inv)
    assert la["result"] == "pass", [c for c in la["checks"] if c["passed"] is False][:3]
    for check_id in ("A-03", "A-07"):                 # footing per currency; the printed rate's arithmetic
        assert next(c for c in la["checks"] if c["check_id"] == check_id)["passed"] is True, check_id
