"""Recipe rework batch 4b part 1 (2026-11-13): Excel binary workbooks (.xlsb) are read. Engine A is our own exact
[MS-XLSB] reader (pg.parsers.xlsb_a): every number decoded bit-exact (RK and doubles), printed with the cell's own
number format (so a date cell reads as its date); engine B is python-calamine, values only (04 §5.5). Synthetic
workbooks from tests/recipes/xlsb_maker.py; calamine reading them proves they are well formed."""

from __future__ import annotations

import hashlib
from decimal import Decimal as D

from pg.parsers import inventory_a, read_a
from pg.parsers_b import inventory_b
from test_reader_batch3 import US, _checks, _plan
from xlsb_maker import make_xlsb

ROWS = [["Date", "Description", "Amount"], [D("45383"), "Rent", D("-500.00")], [D("45387"), "Receipt", D("900.25")],
        [None, "Total", D("400.25")]]
FORMATS = {("Bank", 1, 0): 14, ("Bank", 2, 0): "dd/mm/yyyy", ("Bank", 1, 2): "#,##0.00", ("Bank", 2, 2): "#,##0.00",
           ("Bank", 3, 2): "#,##0.00"}


def _texts(inv):
    return [[inv["cells"][c]["printed_text"] if c else "" for c in row["cells"]] for row in inv["rows"]]


def test_engine_a_reads_text_exact_numbers_and_dates_by_their_formats():
    data = make_xlsb({"Bank": ROWS + [[None, "Odd", D("0.1234567")]]}, FORMATS)
    inv = inventory_a(data, "xlsb", "x")
    assert inv["engine"].startswith("A:biff12")
    texts = _texts(inv)
    assert texts[0] == ["Date", "Description", "Amount"]
    assert texts[1][1:] == ["Rent", "-500.00"]
    by_text = {inv["cells"][c]["printed_text"]: inv["cells"][c] for row in inv["rows"] for c in row["cells"] if c}
    assert by_text["Rent"]["kind"] == "text"
    dates = [inv["cells"][row["cells"][0]] for row in inv["rows"][1:3]]
    assert [d["kind"] for d in dates] == ["date", "date"] and [d["value"] for d in dates] == ["2024-04-01", "2024-04-05"]   # Excel serials 45383, 45387
    assert by_text["-500.00"]["value"] == "-500" and by_text["900.25"]["value"] == "900.25"   # exact, from RK
    assert by_text["0.1234567"]["value"] == "0.1234567"                                       # exact, from a double


def test_a_plan_reads_the_xlsb_like_an_xlsx_and_its_total_foots():
    data = make_xlsb({"Bank": ROWS}, FORMATS)
    plan = _plan(fmt="xlsx")
    inv = inventory_a(data, "xlsb", hashlib.sha256(data).hexdigest())
    ext = read_a(inv, plan, {"job_id": "t", "file_id": "f", "file_sha256": "x", "doc": "x.xlsb", "format": "xlsb",
                             "currency": "USD", "locale": US})
    assert [(r["date"], r["description"], r["amount"]) for r in ext["records"]] == \
        [("2024-04-01", "Rent", "-500"), ("2024-04-05", "Receipt", "900.25")]
    assert _checks(inv, ext)["A-03"]["passed"] is True


def test_engine_b_calamine_reads_the_same_workbook():
    data = make_xlsb({"Bank": ROWS}, FORMATS)
    inv = inventory_b(data, "xlsb", "x")
    assert inv is not None and inv["engine"].startswith("B:calamine")
    flat = [t for row in _texts(inv) for t in row if t]
    assert "Rent" in flat and "Receipt" in flat


def test_a_damaged_xlsb_is_refused_not_half_read():
    data = make_xlsb({"Bank": ROWS}, FORMATS)
    broken = data.replace(b"xl/sharedStrings.bin", b"xl/sharedStrings.bix")    # a cell names a string not in the file
    inv = inventory_a(broken, "xlsb", "x")
    assert inv["rows"] == [] and inv["flags"][0]["code"] == "excluded_row"
