"""The highlighted proof view (pg.proof_view; 02 §13 "Proof links", 05 §4 "Proof item", CLAUDE.md W13, items
107-108): a proof link that names a place shows that place marked, drawn by the server, in greys only. A box is drawn
only at exactly one place that code can locate exactly; zero or several matches, or any difference, mark nothing.

No database: the inventories are built here from synthetic files, as step 4 would build them.
"""

from __future__ import annotations

import hashlib
import io
import re
from pathlib import Path

import pytest
from PIL import Image

from pg.parsers import inventory_a
from pg.proof_view import matches, page, show

REPO = Path(__file__).resolve().parents[3]
CORPUS = REPO / "development-and-testing" / "testdata" / "synthetic" / "corpus"
CSV = b"Date,Narration,Amount\n01/04/2024,Opening,100.00\n02/04/2024,Sale to buyer,4210.50\n03/04/2024,Fee,4210.50\n"


def _inv(data: bytes, fmt: str) -> dict:
    return inventory_a(data, fmt, hashlib.sha256(data).hexdigest(), render_check=False)


def _image(png: bytes) -> Image.Image:
    return Image.open(io.BytesIO(png))


def _outline_is_ink(img: Image.Image, box) -> bool:
    """The heavy outline 3 px outside the box is black all round (the mark is there, not a guess)."""
    x0, y0, x1, y1 = box
    g = img.convert("L")
    xs = range(max(0, x0 - 3), min(img.width, x1 + 4))
    return all(g.getpixel((x, max(0, y0 - 3))) == 0 and g.getpixel((x, min(img.height - 1, y1 + 3))) == 0 for x in xs)


# ------------------------------------------------------------------ CSV: line and field

def test_a_csv_place_is_marked_at_its_line_and_field():
    inv = _inv(CSV, "csv")
    out = show(CSV, "csv", inv, {"kind": "csv", "line": 3, "field": 3})
    assert out.marked and out.box and out.png
    img = _image(out.png)
    assert img.mode == "L"                                          # greys only (U4)
    assert _outline_is_ink(img, out.box)
    assert "line and field" in out.note


def test_a_csv_place_that_matches_several_cells_marks_nothing():
    inv = _inv(CSV, "csv")
    out = show(CSV, "csv", inv, {"kind": "csv", "line": 3})        # a whole line: three cells
    assert len(matches(inv, {"kind": "csv", "line": 3})) == 3
    assert not out.marked and out.box is None
    assert "more than one" in out.note and out.png                  # the rows around it, nothing marked


def test_a_csv_place_that_matches_nothing_marks_nothing():
    inv = _inv(CSV, "csv")
    out = show(CSV, "csv", inv, {"kind": "csv", "line": 3, "field": 9})
    assert not out.marked and out.box is None and "could not find" in out.note


def test_the_cited_characters_must_be_what_is_printed_there():
    inv = _inv(CSV, "csv")
    ok = show(CSV, "csv", inv, {"kind": "csv", "line": 3, "field": 3}, expect="4210.50")
    bad = show(CSV, "csv", inv, {"kind": "csv", "line": 3, "field": 3}, expect="4,210.50")
    assert ok.marked and not bad.marked and bad.box is None and "does not print the figure the proof cites" in bad.note


def test_no_reading_of_the_file_marks_nothing():
    out = show(CSV, "csv", None, {"kind": "csv", "line": 3, "field": 3})
    assert not out.marked and out.box is None and out.png is None


def test_no_place_marks_nothing():
    out = show(CSV, "csv", _inv(CSV, "csv"), None)
    assert not out.marked and out.png is None


# ------------------------------------------------------------------ Excel: sheet and cell

def test_an_excel_cell_is_marked_by_its_own_address():
    data = (CORPUS / "trial_balance_2023.xlsx").read_bytes()
    inv = _inv(data, "xlsx")
    target = next(c for c in inv["cells"].values() if c["kind"] == "money")
    loc = target["locator"]
    out = show(data, "xlsx", inv, {"sheet": loc["sheet"], "cell": loc["cell"]}, expect=target["printed_text"])
    assert out.marked and _outline_is_ink(_image(out.png), out.box) and "cell" in out.note
    other = show(data, "xlsx", inv, {"sheet": loc["sheet"], "cell": "ZZ9999"})
    assert not other.marked and other.box is None


# ------------------------------------------------------------------ PDF: page and the cell's box

def _pdf():
    data = (CORPUS / "balance_sheet_2023.pdf").read_bytes()
    inv = _inv(data, "pdf")
    target = next(c for c in inv["cells"].values() if c["kind"] == "money")
    return data, inv, target


def test_a_pdf_cell_is_marked_by_its_box_after_the_page_text_is_read_again():
    data, inv, target = _pdf()
    loc = target["locator"]
    assert isinstance(loc.get("bbox"), list) and len(loc["bbox"]) == 4     # pdf_a keeps the box (points, top-left)
    place = {"page": loc["page"], "line": loc["line"], "field": loc["field"]}
    out = show(data, "pdf", inv, place, expect=target["printed_text"])
    assert out.marked, out.note
    img = _image(out.png)
    assert img.mode == "L" and _outline_is_ink(img, out.box)
    x0, y0, x1, y1 = out.box                                         # the box sits where the bbox says (2 px a point)
    assert abs(x0 - round(float(loc["bbox"][0]) * 2)) <= 2 and abs(y1 - round(float(loc["bbox"][3]) * 2)) <= 3  # float-ok: page geometry, not money


def test_a_pdf_box_whose_text_differs_from_the_page_marks_nothing():
    data, inv, target = _pdf()
    loc = target["locator"]
    moved = {**target, "locator": {**loc, "bbox": [str(float(loc["bbox"][0]) + 200), loc["bbox"][1],  # float-ok: page geometry, not money
                                                   str(float(loc["bbox"][2]) + 200), loc["bbox"][3]]}}  # float-ok: page geometry, not money
    inv2 = {**inv, "cells": {**inv["cells"], target["id"]: moved}}
    out = show(data, "pdf", inv2, {"page": loc["page"], "line": loc["line"], "field": loc["field"]})
    assert not out.marked and out.box is None and out.png and "did not match" in out.note


def test_a_pdf_place_matching_several_cells_shows_the_page_unmarked():
    data, inv, target = _pdf()
    loc = target["locator"]
    out = show(data, "pdf", inv, {"page": loc["page"], "line": loc["line"]})
    if len(matches(inv, {"page": loc["page"], "line": loc["line"]})) > 1:
        assert not out.marked and out.box is None and "more than one" in out.note and out.png


def test_a_pdf_page_only_link_shows_the_page_and_says_nothing_was_named():
    data, inv, _ = _pdf()
    out = show(data, "pdf", inv, {"page": "1"})
    assert not out.marked and out.png and "No single place" in out.note
    assert show(data, "pdf", inv, {"page": "99"}).png is None


def test_a_box_without_a_box_on_the_page_is_never_drawn():
    data, inv, target = _pdf()
    loc = {k: v for k, v in target["locator"].items() if k != "bbox"}
    inv2 = {**inv, "cells": {**inv["cells"], target["id"]: {**target, "locator": loc}}}
    out = show(data, "pdf", inv2, {"page": loc["page"], "line": loc["line"], "field": loc["field"]})
    assert not out.marked and out.box is None


# ------------------------------------------------------------------ the page around the picture

def test_the_page_is_plain_monochrome_and_has_no_script():
    out = show(CSV, "csv", _inv(CSV, "csv"), {"kind": "csv", "line": 3, "field": 3})
    doc = page("bank.csv", "line 3, field 3", out)
    assert "<script" not in doc.lower() and "http" not in doc.replace("http-equiv", "")
    colours = set(re.findall(r"#[0-9a-fA-F]{3,6}\b", doc))
    assert colours <= {"#fff", "#000"}, colours
    assert "rgb(" not in doc and "line 3, field 3" in doc and "Marked" in doc
    nothing = page("bank.csv", "line 3", show(CSV, "csv", _inv(CSV, "csv"), {"kind": "csv", "line": 3}))
    assert "Not marked" in nothing and "more than one" in nothing


def test_the_page_escapes_the_file_name():
    out = show(CSV, "csv", _inv(CSV, "csv"), {"kind": "csv", "line": 3, "field": 3})
    assert "<b>" not in page("<b>x</b>.csv", "line 3", out)


@pytest.mark.parametrize("fmt", ["xml_tally", "ofx"])
def test_a_kind_of_file_we_cannot_draw_says_so(fmt):
    out = show(b"<x/>", fmt, {"cells": {"C1": {"locator": {"path": "a"}, "printed_text": "1"}}}, {"path": "a"})
    assert not out.marked and out.png is None and "cannot draw" in out.note
