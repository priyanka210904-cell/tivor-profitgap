"""Export sales registers with EUR / USD / INR columns, in the two layouts seen in an agro exporter's books (2026-11-14).
The workbooks here are made up (S6): same layout, invented customers and amounts.

- last_line: a multi-line invoice prints its amount on its LAST line (the shared template took a numbered line with
  no amount as "not a record" and gave its amount to the invoice above); a TOTAL line per currency; VALUE IN INR and
  TOTAL VALUE IN RS. lines with no printed rate (information only: a rate is never taken from outside the file).
- one_line: one row per invoice; an unlabelled column-totals row (no invoice, no description, an FCL count), an
  unlabelled converted row and a grand total below it.
"""

import hashlib
import io
import json
from pathlib import Path

import pytest
from openpyxl import Workbook

from pg.checks import layer_a, layer_b
from pg.parsers import inventory_a
from pg.parsers_b import inventory_b
from pg.recipes.reader_interpret import interpret

TEMPLATES = Path(__file__).parents[3] / "packages/py/pg/recipes/templates"
HEADER = ["Invoice No", "Invoice Date", "Customer Name", "Description", "Value Euro", "Value USD", "INR", "No of FCL"]


def _book(rows) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    for r in rows:
        ws.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _last_line() -> bytes:
    return _book([
        HEADER,
        [1, "05.04.2024", "Alpine Pickles GmbH", "Gherkins in Brine 10/20", None, 12000, None, 1],
        [2, "09.04.2024", "Baltic Foods OU", "Gherkins in Vinegar 40/60 - 1st fcl", None, None, None, 2],
        [None, None, None, "Gherkins in Vinegar 60/80 - 2nd fcl", None, None, None, None],
        [None, None, None, "Gherkins in Vinegar 80/120 - 2nd fcl", None, 23500.5, None, None],
        [3, "14.05.2024", "Coastal Traders", "Gherkins in Acetic Acid 150/300", 18000, None, None, 1],
        [4, "20.06.2024", "Delta Agro (IUT)", "Gherkins in Brine 300/450", None, None, 950000, 1],
        [5, "02.07.2024", "Eastern Cannery", "Gherkins in Acetic Acid 250/400 - lot 1", None, None, None, 2],
        [None, None, None, "Gherkins in Acetic Acid 250/400 - lot 2", 21000.4, None, None, None],
        [None, None, None, None, None, None, 950000, 7],          # an FCL total row, with a stray repeat of an INR amount
        [None, None, None, "TOTAL", 39000.4, 35500.5, None, None],
        [None, None, None, "VALUE IN INR", 3510036, 2946541.5, 950000, None],
        [None, None, None, "TOTAL VALUE IN RS.", 7406577.5, None, None, None],
    ])


def _one_line() -> bytes:
    return _book([
        HEADER[:7] + ["No.of FCL"],
        [1, "03.04.2025", "Alpine Pickles GmbH", "Gherkins in Vinegar 150/300", None, 15000, None, 1],
        [2, "11.05.2025", "Delta Agro", "Gherkins in Brine 30/60", None, None, 240000, 0.5],
        [3, "18.06.2025", "Baltic Foods OU", "Gherkins in Brine 10/30\nGherkins in Brine 20/30", None, 14290.56, None, 2],
        [4, "21.07.2025", "Coastal Traders", "Gherkins in Acetic Acid 250/400", 16000, None, None, 1],
        [None, None, None, None, 16000, 29290.56, 240000, 4.5],
        [None, None, None, None, 1600000, 2577569.28, 240000, None],
        [None, None, None, None, 4417569.28, None, None, None],
    ])


CTX = {"job_id": "00000000-0000-0000-0000-000000000001", "file_id": "F1", "doc": "x", "format": "xlsx",
       "currency": "INR", "locale": {"country": "IN", "decimal": ".", "grouping": "2-2-3", "date_order": "DMY",
                                     "fy_start": "04-01"}}


def _read(stem: str, data: bytes):
    pair = json.loads((TEMPLATES / f"{stem}.json").read_text(encoding="utf-8"))
    sha = hashlib.sha256(data).hexdigest()
    ctx = {**CTX, "file_sha256": sha}
    inv_a, inv_b = inventory_a(data, "xlsx", sha), inventory_b(data, "xlsx", sha)
    return (interpret(pair["recipe_a"], inv_a, ctx, "A"), inv_a), (interpret(pair["recipe_b"], inv_b, ctx, "B"), inv_b)


CASES = [("synthetic_export_sales_register_last_line", _last_line, 5,
          {1: ("USD", "12000"), 2: ("USD", "23500.5"), 3: ("EUR", "18000"), 4: ("INR", "950000"), 5: ("EUR", "21000.4")}),
         ("synthetic_export_sales_register_one_line", _one_line, 4,
          {1: ("USD", "15000"), 2: ("INR", "240000"), 3: ("USD", "14290.56"), 4: ("EUR", "16000")})]


@pytest.mark.parametrize("stem,make,count,expected", CASES)
def test_both_readers_read_every_invoice_foot_every_total_and_agree(stem, make, count, expected):
    (ext_a, inv_a), (ext_b, inv_b) = _read(stem, make())
    for ext, inv in ((ext_a, inv_a), (ext_b, inv_b)):
        assert ext["status"] == "extracted"
        failed = [(c["check_id"], c.get("evidence")) for c in layer_a.run(ext, inv)["checks"] if c.get("passed") is False]
        assert failed == []
        got = {int(r["printed"]["invoice_no"]): (r["currency"], r["amount"]) for r in ext["records"]}
        assert len(ext["records"]) == count and got == expected
    assert layer_b.run(ext_a, ext_b, inv_a, inv_b)["result"] == "pass"


def test_a_numbered_line_without_its_amount_still_starts_the_invoice():
    """Invoice 2's amount is on its third line: it is invoice 2's, not invoice 1's (the shared template merged them)."""
    (ext, _), _ = _read("synthetic_export_sales_register_last_line", _last_line())
    by_no = {int(r["printed"]["invoice_no"]): r["amount"] for r in ext["records"]}
    assert by_no[1] == "12000" and by_no[2] == "23500.5"


def test_an_fcl_total_row_is_not_part_of_the_invoice_above():
    """A row with no invoice and no description but an FCL count is the FCL column total. An INR amount repeated in it
    is not a second line of the last invoice (a real register's own INR total counted that repeat twice)."""
    (ext, _), _ = _read("synthetic_export_sales_register_last_line", _last_line())
    by_no = {int(r["printed"]["invoice_no"]): r["amount"] for r in ext["records"]}
    assert by_no[4] == "950000" and len(by_no) == 5


def test_value_in_inr_lines_without_a_rate_are_information_not_proved_figures():
    (ext, _), _ = _read("synthetic_export_sales_register_last_line", _last_line())
    assert "conversion" not in ext["controls"]
    assert ext["controls"]["printed_grand_total"] == {"EUR": "39000.4", "USD": "35500.5"}


def test_an_impossible_printed_date_still_blocks_the_file():
    """A date the file prints wrongly (22.03.3035) is never guessed: it blocks until a corrected file comes."""
    data = _book([HEADER, [1, "05.04.3035", "Alpine Pickles GmbH", "Gherkins in Brine 10/20", None, 12000, None, 1],
                  [None, None, None, "TOTAL", None, 12000, None, None]])
    (ext, inv), _ = _read("synthetic_export_sales_register_last_line", data)
    a13 = next(c for c in layer_a.run(ext, inv)["checks"] if c["check_id"] == "A-13")
    assert a13["passed"] is False


def _inr_checked(recipe: dict) -> dict:
    """The last-line plan, with the VALUE IN INR row's INR cell checked as the INR column total (`currencies`); its EUR
    and USD cells are conversions and stay unchecked (2026-11-18: a real register's INR total held a stray repeat)."""
    r = json.loads(json.dumps(recipe))
    r["row_classes"] = [rc for rc in r["row_classes"] if "VALUE IN INR" not in json.dumps(rc)]
    r["row_classes"].insert(0, {"class": "informational", "when": {"description_regex": r"^TOTAL VALUE IN RS\."}})
    r["control_rows"].append({"name": "inr_column_total", "when": {"description_regex": "^VALUE IN INR$"},
                              "fields": {"printed_grand_total": "amount"}, "foots": "all", "currencies": ["INR"]})
    return r


def _read_inr_checked(data: bytes):
    pair = json.loads((TEMPLATES / "synthetic_export_sales_register_last_line.json").read_text(encoding="utf-8"))
    sha = hashlib.sha256(data).hexdigest()
    inv = inventory_a(data, "xlsx", sha)
    ext = interpret(_inr_checked(pair["recipe_a"]), inv, {**CTX, "file_sha256": sha}, "A")
    return ext, layer_a.run(ext, inv)


def _last_line_inr_total(inr_total) -> bytes:
    rows = [list(r) for r in [
        HEADER,
        [1, "05.04.2024", "Alpine Pickles GmbH", "Gherkins in Brine 10/20", None, 12000, None, 1],
        [2, "20.06.2024", "Delta Agro (IUT)", "Gherkins in Brine 300/450", None, None, 950000, 1],
        [3, "02.07.2024", "Eastern Cannery", "Gherkins in Acetic Acid 250/400", 21000.4, None, None, 1],
        [None, None, None, "TOTAL", 21000.4, 12000, None, None],
        [None, None, None, "VALUE IN INR", 1890036, 972000, inr_total, None],
        [None, None, None, "TOTAL VALUE IN RS.", 3812036, None, None, None]]]
    return _book(rows)


def test_a_value_in_inr_row_can_check_its_inr_cell_only():
    """`currencies: ["INR"]`: the INR cell is the INR total and foots the INR invoices; EUR and USD keep the TOTAL row's
    figures (the row's EUR and USD cells are conversions, never compared with the invoices)."""
    ext, result = _read_inr_checked(_last_line_inr_total(950000))
    assert ext["controls"]["printed_grand_total"] == {"EUR": "21000.4", "USD": "12000", "INR": "950000"}
    assert result["result"] == "pass"


def test_an_inr_total_holding_a_stray_repeat_fails_with_the_difference_shown():
    """The INR total counts an invoice twice: the footing fails and shows the difference (never a plug)."""
    ext, result = _read_inr_checked(_last_line_inr_total(1900000))
    failed = {c["check_id"]: c["evidence"] for c in result["checks"] if c.get("passed") is False}
    assert "A-03" in failed and "950000" in json.dumps(failed["A-03"])


def test_without_currencies_a_control_row_still_reads_every_currency_column():
    """Plans that do not name `currencies` behave as before."""
    pair = json.loads((TEMPLATES / "synthetic_export_sales_register_last_line.json").read_text(encoding="utf-8"))
    r = _inr_checked(pair["recipe_a"])
    del r["control_rows"][-1]["currencies"]
    data = _last_line_inr_total(950000)
    sha = hashlib.sha256(data).hexdigest()
    inv = inventory_a(data, "xlsx", sha)
    ext = interpret(r, inv, {**CTX, "file_sha256": sha}, "A")
    assert set(ext["controls"]["printed_grand_total"]) == {"EUR", "USD", "INR"}
    assert ext["controls"]["printed_grand_total"]["EUR"] == "1890036"
