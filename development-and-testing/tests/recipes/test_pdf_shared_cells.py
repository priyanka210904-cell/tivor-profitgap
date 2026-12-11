"""A PDF's text layer can print two columns as one run of characters: a Tally bank book prints "1-Apr-23 By" (date and
By/To), even "11-Apr-23 To <party>"; an export register prints the invoice number against its date ("127.04.2024" =
invoice 1 of 27.04.2024). Found on J-2026-DE66FC (2026-11-17): no reading plan could split such a cell, so every
date failed, and a plan could not say both where a currency column sits (pdf.column_x) and its currency (columns).

The reader now places a shared cell by character: each column of the plan takes the characters whose centre falls in
its x range, and the value keeps its span of the cell, so A-12 re-reads exactly those characters. Synthetic files only
(S6): each test draws a small PDF by hand, with the same tight spacing.
"""

from __future__ import annotations

import hashlib

from pg.core.locator import check_records
from pg.parsers import inventory_a, read_a
from pg.recipes import placed_columns, with_extensions
from pg.recipes.reader_interpret import _shared_cell
from pg.schemas import validate

IN = {"country": "IN", "decimal": ".", "grouping": "2-3", "date_order": "DMY", "fy_start": "04-01"}


def _pdf(lines: list[list[tuple[str, str]]]) -> bytes:
    """One page; each line a list of (x, text) runs, Helvetica 9pt, lines 14pt apart from the top."""
    ops, y = [], 760
    for runs in lines:
        for x, text in runs:
            ops.append(b"BT /F1 9 Tf %s %d Td (%s) Tj ET" % (x.encode(), y, text.encode()))
        y -= 14
    content = b"\n".join(ops)
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content),
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (i, body)
    start = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % start


def _read(data: bytes, recipe: dict, extensions: dict | None = None):
    assert not validate("recipe.v1", recipe)          # a plan an AI may submit, as it is
    recipe = with_extensions(recipe, extensions)
    sha = hashlib.sha256(data).hexdigest()
    inv = inventory_a(data, "pdf", sha, recipe)
    ctx = {"job_id": "t", "file_id": "f", "file_sha256": sha, "doc": "x.pdf", "format": "pdf", "currency": "INR",
           "locale": IN}
    return inv, read_a(inv, recipe, ctx)


def _texts(inv: dict) -> list[str]:
    return [c["printed_text"] for c in inv["cells"].values()]


# ---- a Tally bank book: date and By/To printed as one run ------------------------------------------------------

BANK_BOOK = [
    [("60", "Date"), ("110", "Particulars"), ("489", "Debit"), ("562", "Credit")],
    [("46", "1-Apr-23"), ("85", "By"), ("104", "Bank Charges"), ("572", "99.00")],
    [("85", "By"), ("104", "Interest on PC"), ("566", "1,250.00")],
    [("42", "11-Apr-23"), ("85", "To"), ("100", "Acme Traders Ltd"), ("470", "2,00,000.00")],
]

BANK_PLAN = {
    "schema": "pg.recipe.v1", "recipe_id": "R-test-shared-bankbook", "version": 1, "format": "pdf",
    "doc_type": "bank_statement",
    "format_fingerprint": {"producer": "Tally bank book (synthetic)", "doc_type": "bank_statement",
                           "header_regex": "^Date,Particulars,Debit,Credit$"},
    "regions": [{"id": "book", "where": {"pages": "all"}, "header_row_regex": "^Date,Particulars,Debit,Credit$"}],
    "columns": {"date": {"col": "A", "format": "DD-Mon-YY", "carry_down": True}, "by_to": {"col": "B"}},
    "pdf": {"column_x": [{"field": "date", "x0": "30", "x1": "83"}, {"field": "by_to", "x0": "83", "x1": "99"},
                         {"field": "description", "x0": "99", "x1": "400"},
                         {"field": "amount_in", "x0": "440", "x1": "520"},
                         {"field": "amount_out", "x0": "520", "x1": "600"}]},
    "sign": {"convention": "in_out_columns"}, "scale": {"default": "units"},
    "row_classes": [{"class": "record", "when": "default"}],
}


def test_the_synthetic_file_prints_date_and_by_to_as_one_cell():
    """The test is only worth something if the text layer really merges them, as the client's file does."""
    inv, _ = _read(_pdf(BANK_BOOK), BANK_PLAN, {"column_output": {"by_to": False}})
    assert "1-Apr-23 By" in _texts(inv)
    assert any(t.startswith("11-Apr-23 To") and t.endswith("Acme Traders Ltd") for t in _texts(inv))


def test_a_shared_cell_gives_each_column_its_own_characters():
    inv, ext = _read(_pdf(BANK_BOOK), BANK_PLAN, {"column_output": {"by_to": False}})
    assert ext["status"] == "extracted"
    got = [(r["date"], r["description"], r.get("amount")) for r in ext["records"]]
    assert got == [("2023-04-01", "Bank Charges", "-99.00"), ("2023-04-01", "Interest on PC", "-1250.00"),
                   ("2023-04-11", "Acme Traders Ltd", "200000.00")]
    first, _, third = ext["records"]
    assert first["printed"]["date"] == "1-Apr-23" and first["printed"]["by_to"] == "By"
    assert third["printed"]["by_to"] == "To" and third["printed"]["description"] == "Acme Traders Ltd"
    assert "date_carried_down" in ext["records"][1]["flags"]


def test_every_split_value_is_re_read_at_its_own_characters():
    """A-12's rule: the printed value is exactly its span of the cell; the cell itself is unchanged."""
    inv, ext = _read(_pdf(BANK_BOOK), BANK_PLAN, {"column_output": {"by_to": False}})
    assert check_records(ext, inv) == []
    third = ext["records"][2]
    assert set(third["spans"]) == {"date", "by_to", "description"}
    cell = inv["cells"][third["cells"]["date"]]
    assert third["cells"]["date"] == third["cells"]["description"]
    assert cell["printed_text"][slice(*third["spans"]["description"])] == "Acme Traders Ltd"


def test_glyph_places_stay_out_of_the_locator():
    inv, _ = _read(_pdf(BANK_BOOK), BANK_PLAN, {"column_output": {"by_to": False}})
    for cell in inv["cells"].values():
        assert "glyphs" not in cell["locator"] and len(cell["glyphs"]) == len(cell["printed_text"])


# ---- an export register: invoice number against its date, currency columns placed by x ---------------------------

REGISTER = [
    [("90", "No"), ("120", "Date"), ("175", "Customer"), ("420", "EUR"), ("458", "USD"),
     ("488", "INR")],
    [("106", "1"), ("111.5", "27.04.2024"), ("175", "Alpine Pickles"), ("466", "19440")],
    [("106", "2"), ("111.5", "03.05.2024"), ("175", "Delta Agro"), ("494", "1094400")],
]

REGISTER_PLAN = {
    "schema": "pg.recipe.v1", "recipe_id": "R-test-shared-register", "version": 1, "format": "pdf",
    "doc_type": "sales_register",
    "format_fingerprint": {"producer": "Export register (synthetic)", "doc_type": "sales_register",
                           "header_regex": "^No,Date,Customer,EUR,USD,INR$"},
    "regions": [{"id": "register", "where": {"pages": "all"},
                 "header_row_regex": "^No,Date,Customer,EUR,USD,INR$"}],
    "columns": {"date": {"col": "B", "format": "DD.MM.YYYY"},
                "amount_eur": {"col": "D", "as": "amount", "currency": "EUR"},
                "amount_usd": {"col": "E", "as": "amount", "currency": "USD"},
                "amount_inr": {"col": "F", "as": "amount", "currency": "INR"}},
    "pdf": {"column_x": [{"field": "invoice_no", "x0": "70", "x1": "111"}, {"field": "date", "x0": "111", "x1": "165"},
                         {"field": "customer", "x0": "165", "x1": "415"},
                         {"field": "amount_eur", "x0": "415", "x1": "450"},
                         {"field": "amount_usd", "x0": "450", "x1": "484"},
                         {"field": "amount_inr", "x0": "484", "x1": "520"}]},
    "sign": {"convention": "signed_amount"}, "scale": {"default": "units"},
    "row_classes": [{"class": "record", "when": "default"}],
}


def test_an_invoice_number_printed_against_its_date_is_read_as_both():
    inv, ext = _read(_pdf(REGISTER), REGISTER_PLAN)
    assert "127.04.2024" in _texts(inv)
    got = [(r["printed"]["invoice_no"], r["date"], r["currency"], r["amount"]) for r in ext["records"]]
    assert got == [("1", "2024-04-27", "USD", "19440"), ("2", "2024-05-03", "INR", "1094400")]
    assert check_records(ext, inv) == []


def test_an_amount_that_crosses_a_column_edge_is_never_cut():
    """Invoice 1's USD amount runs a little past the USD range into INR's: it stays one amount, placed by its
    centre (cutting it read USD 1944 and INR 0 before this rule)."""
    inv, ext = _read(_pdf(REGISTER), REGISTER_PLAN)
    usd = next(c for c in inv["cells"].values() if c["printed_text"] == "19440")
    assert float(usd["locator"]["bbox"][2]) > 484   # float-ok: page geometry, not money
    assert ext["records"][0]["printed"]["amount"] == "19440" and "amount" not in ext["records"][0]["spans"]


def test_a_column_x_place_keeps_the_columns_entry_settings():
    placed = placed_columns(REGISTER_PLAN)["columns"]
    assert placed["amount_usd"] == {"col": {"x": ["450", "484"]}, "as": "amount", "currency": "USD"}
    assert placed["date"] == {"col": {"x": ["111", "165"]}, "format": "DD.MM.YYYY"}
    assert placed["invoice_no"] == {"col": {"x": ["70", "111"]}}
    assert placed_columns({**REGISTER_PLAN, "format": "xlsx"}) == {**REGISTER_PLAN, "format": "xlsx"}


# ---- never a guess -------------------------------------------------------------------------------------------------

SPECS = [("a", {"col": {"x": ["0", "10"]}}), ("b", {"col": {"x": ["10", "20"]}})]
SPANS = {"a": (0, 10), "b": (10, 20)}


def _cell(text: str, mids: list[int]) -> dict:
    return {"printed_text": text, "glyphs": [[str(m - 1), str(m + 1)] for m in mids]}


def test_a_cell_inside_one_column_is_not_split():
    assert _shared_cell(_cell("ab", [2, 5]), SPECS, SPANS) is None


def test_a_character_outside_every_column_leaves_the_cell_whole():
    assert _shared_cell(_cell("abc", [2, 12, 30]), SPECS, SPANS) is None


def test_a_column_broken_by_another_leaves_the_cell_whole():
    assert _shared_cell(_cell("aba", [2, 12, 5]), SPECS, SPANS) is None


def test_two_runs_left_to_right_are_split_and_spaces_are_left_out():
    assert _shared_cell(_cell("a b", [2, 9, 12]), SPECS, SPANS) == [(0, (0, 1)), (1, (2, 3))]


def test_a_cut_inside_a_printed_amount_leaves_the_cell_whole():
    assert _shared_cell(_cell("x 1,250.00", [1, 3, 5, 7, 9, 11, 13, 15, 17, 19]), SPECS, SPANS) is None
    assert _shared_cell({**_cell("12", [5, 15]), "kind": "money"}, SPECS, SPANS) is None


def test_a_cut_between_a_number_and_a_date_is_allowed():
    """"127.04.2024": invoice 1 and the date 27.04.2024; no amount is printed in it, so it may be cut."""
    mids = [5] + [15] * 10
    assert _shared_cell(_cell("127.04.2024", mids), SPECS, SPANS) == [(0, (0, 1)), (1, (1, 11))]
