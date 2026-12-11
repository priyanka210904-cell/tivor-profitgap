"""Attended run 2026-11-05 (synthetic sample78): a sales register CSV prints its GRAND TOTAL under "Invoice Total",
which Claude's live recipe maps to the field `value`. A control rule that names no field must still take the row's
printed amount there; it was read as missing, and step 3 failed A-11 on a correct recipe."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from pg.checks import layer_a
from services.orchestrator.reading import reading_a

REPO = Path(__file__).resolve().parents[3]
RECIPE = REPO / "development-and-testing/tests/fixtures/recipes/sales_register_FY2022-FY2023.claude_live.json"
FILE = REPO / "development-and-testing/testdata/sample78/source/sales_register_FY2022-FY2023.csv"
# These 2026-11-05/10 live plans read one record per invoice LINE. Since 9094072 (2026-11-12) a register is read one
# record per invoice and A-04 blocks an invoice number read twice, so A-04 fails on these plans by design; this file
# tests only how a control row's total is found.
LINE_RECIPE_CHECKS = {"A-04"}


def _src() -> dict:
    data = FILE.read_bytes()
    ctx = {"job_id": "J", "file_id": "F", "file_sha256": hashlib.sha256(data).hexdigest(), "doc": "F", "format": "csv",
           "currency": "USD", "locale": {"country": "US", "decimal": ".", "grouping": "3-3", "date_order": "MDY",
                                         "fy_start": "01-01"}}
    return {"data": data, "format": "csv", "sha256": ctx["file_sha256"], "ctx": ctx}


def test_a_control_naming_no_field_takes_the_total_printed_in_the_value_column() -> None:
    recipe = json.loads(RECIPE.read_text(encoding="utf-8"))
    inv, ext = reading_a(_src(), recipe)
    assert ext["status"] == "extracted"
    assert ext["controls"]["printed_grand_total"] is not None
    result = layer_a.run(ext, inv)
    failed = [c for c in result["checks"] if c["passed"] is False and c["check_id"] not in LINE_RECIPE_CHECKS]
    assert failed == [], failed


def test_a_label_pattern_anchored_to_the_label_cell_matches_a_row_whose_description_is_blank() -> None:
    # Attended run 2026-11-10: reader B's plan used ^GRAND TOTAL$ (the label cell, as the recipe guide describes);
    # the reader tested the whole row (GRAND TOTAL,,,,,,,,1,362,006.80) and read no grand total (A-03, A-11).
    from services.orchestrator.reading import reading_b

    recipe = json.loads((REPO / "development-and-testing/tests/fixtures/recipes/sales_register_FY2022-FY2023.claude_live_b.json")
                        .read_text(encoding="utf-8"))
    assert recipe["controls"]["printed_grand_total"]["label_regex"] == "^GRAND TOTAL$"
    inv, ext = reading_b(_src(), recipe)
    assert ext["controls"]["printed_grand_total"] is not None
    failed = [c for c in layer_a.run(ext, inv)["checks"]
              if c["passed"] is False and c["check_id"] not in LINE_RECIPE_CHECKS]
    assert failed == [], failed
