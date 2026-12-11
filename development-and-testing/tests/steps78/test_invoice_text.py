"""Step 7's lexicon scan reads an invoice's customer and descriptions, whether the register prints the lines nested
under the invoice or one row per line (J-2026-C5111D, 2026-11-11: a row-per-line register crashed step 7)."""

from pg.labels.step7 import _invoice_text


def test_nested_lines():
    r = {"customer": "Bluebird Market", "lines": [{"description": "Paper cups"}, {"description": "Lids"}]}
    assert _invoice_text(r) == "Bluebird Market Paper cups Lids"


def test_one_row_per_line():
    assert _invoice_text({"customer": "Bluebird Market", "lines": None, "description": "Paper cups"}) == \
        "Bluebird Market Paper cups"
    assert _invoice_text({"customer": "Bluebird Market", "description": None}) == "Bluebird Market"
