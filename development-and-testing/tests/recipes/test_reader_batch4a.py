"""Recipe rework batch 4a (2026-11-13): plan features the schema allows (04 §6.5.1) that the reader ignored, so a
plan relying on them misread silently; and quantities scaled like money. Synthetic files, live reading path."""

from __future__ import annotations

import pytest

import io
import zipfile

from test_reader_batch3 import IN, ROWS, _checks, _csv, _docx, _plan, _read


def _with_paragraph(data: bytes, text: str) -> bytes:
    """The Word file with one more paragraph after its tables (rebuilt: the parts are zipped)."""
    src, out = zipfile.ZipFile(io.BytesIO(data)), io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name in src.namelist():
            part = src.read(name)
            if name == "word/document.xml":
                part = part.replace(b"</w:body>", f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body>".encode())
            z.writestr(name, part)
    return out.getvalue()


def _codes(ext):
    return {f["code"] for f in ext["flags"]}


# --- quantities are counts, never scaled -------------------------------------------------------------------------------

def test_a_quantity_is_not_scaled_but_a_rate_and_a_line_value_are():
    rows = [["Invoice", "Date", "Customer", "Item", "Qty", "Rate", "Line", "Total"],
            ["S-1", "01/05/2024", "Acme", "Rice", "12", "1.50", "18.00", "18.00"]]
    plan = _plan(doc_type="sales_register", foots=[], scale={"default": "thousands"},
                 columns={"invoice_no": {"col": 1}, "date": {"col": 2}, "customer": {"col": 3},
                          "description": {"col": 4, "line": True}, "qty": {"col": 5, "line": True},
                          "rate": {"col": 6, "line": True}, "value": {"col": 7, "line": True}, "amount": {"col": 8}})
    plan["format_fingerprint"]["header_regex"] = "^Invoice,"
    _, ext = _read(_csv(rows), "csv", plan)
    [line] = ext["records"][0]["lines"]
    assert (line["qty"], line["rate"], line["value"]) == ("12", "1500.00", "18000.00")


# --- skip[] ------------------------------------------------------------------------------------------------------------

def test_a_skipped_region_gives_no_records_and_its_money_counts_as_used():
    rows = ROWS + [["INTEREST TABLE", "", ""], ["Date", "Description", "Amount"], ["01/31/2024", "Interest 4%", "12.00"]]
    plan = _plan(regions=[{"id": "main", "header_row_regex": "^Date,", "end_regex": "^,Total,"},
                          {"id": "interest", "start_regex": "^INTEREST TABLE", "header_row_regex": "^Date,"}],
                 skip=[{"region": "interest", "reason": "informational_table"}])
    inv, ext = _read(_csv(rows), "csv", plan)
    assert [r["description"] for r in ext["records"]] == ["Rent", "Receipt"]
    assert _checks(inv, ext)["A-10"]["passed"] is True


# --- join_wrapped --------------------------------------------------------------------------------------------------------

def test_a_wrapped_description_is_joined_into_its_record():
    rows = [["Date", "Description", "Amount"], ["01/05/2024", "Rent for the", "-500.00"], ["", "warehouse, April", ""],
            ["01/09/2024", "Receipt", "900.00"], ["", "Total", "400.00"]]
    plan = _plan()
    plan["columns"]["description"]["join_wrapped"] = True
    inv, ext = _read(_csv(rows), "csv", plan)
    assert [r["description"] for r in ext["records"]] == ["Rent for the warehouse, April", "Receipt"]
    assert _checks(inv, ext)["A-03"]["passed"] is True


# --- controls: region, may_be_in_paragraph -------------------------------------------------------------------------------

def test_a_control_is_taken_only_in_the_region_it_names():
    rows = [["SAVINGS", "", ""], ["Date", "Description", "Amount"], ["", "Closing Balance", "50.00"],
            ["CHECKING", "", ""], ["Date", "Description", "Amount"], ["01/05/2024", "Rent", "-500.00"],
            ["", "Closing Balance", "700.00"]]
    plan = _plan(foots=[], regions=[{"id": "savings", "start_regex": "^SAVINGS", "header_row_regex": "^Date,"},
                                    {"id": "checking", "start_regex": "^CHECKING", "header_row_regex": "^Date,"}],
                 controls={"closing_balance": {"label_regex": "^Closing Balance", "region": "checking"}},
                 row_classes=[{"class": "not_a_record", "when": {"description_regex": "Balance"}},
                              {"class": "record", "when": "default"}])
    _, ext = _read(_csv(rows), "csv", plan)
    assert ext["controls"]["closing_balance"] == "700.00"


def test_a_balance_printed_in_a_sentence_is_read_when_the_plan_says_it_may_be():
    data = _with_paragraph(_docx([ROWS[:3]]), "Closing Balance as on 31-Mar-2025 is 1,250.00")
    plan = _plan(fmt="docx", foots=[],
                 controls={"closing_balance": {"label_regex": "^Closing Balance", "may_be_in_paragraph": True}})
    _, ext = _read(data, "docx", plan)
    assert ext["controls"]["closing_balance"] == "1250.00"


# --- word.paragraph_sources -----------------------------------------------------------------------------------------------

def test_word_paragraph_sources_say_which_paragraphs_are_read():
    data = _with_paragraph(_docx([ROWS]), "Refundable deposit 999.00 held")
    plan = _plan(fmt="docx", word={"paragraph_sources": {"tables": True, "paragraphs_regex": ["^Closing Balance"]}})
    inv, ext = _read(data, "docx", plan)
    assert [r["description"] for r in ext["records"]] == ["Rent", "Receipt"]
    assert _checks(inv, ext)["A-10"]["passed"] is True                     # the paragraph is skipped, not unread


# --- voucher_series ------------------------------------------------------------------------------------------------------

def test_vouchers_are_numbered_per_type_and_gaps_count_only_where_expected():
    rows = [["Date", "Description", "Vch Type", "Vch No", "Amount"],
            ["01/04/2024", "Rent", "Payment", "1", "-500.00"], ["01/05/2024", "Fees", "Payment", "2", "-50.00"],
            ["01/08/2024", "Power", "Payment", "4", "-80.00"], ["01/06/2024", "Sale", "Receipt", "1", "900.00"],
            ["01/07/2024", "Sale", "Receipt", "2", "100.00"], ["01/09/2024", "Adj", "Journal", "7", "0.00"]]
    plan = _plan(doc_type="account_ledger", foots=[], voucher_series=[
        {"type": "Payment", "expect_contiguous": True}, {"type": "Receipt", "expect_contiguous": True},
        {"type": "Journal", "expect_contiguous": False}],
        columns={"date": {"col": 1}, "description": {"col": 2}, "voucher_type": {"col": 3}, "voucher_no": {"col": 4},
                 "amount": {"col": 5}})
    inv, ext = _read(_csv(rows), "csv", plan)
    a04 = _checks(inv, ext)["A-04"]
    assert a04["passed"] is True                                           # Payment 1 and Receipt 1 are not duplicates
    assert a04["evidence"]["gaps_to_ask_about"] == ["Payment 3"]


# --- date_blocks ----------------------------------------------------------------------------------------------------------

def test_a_statement_period_header_bounds_the_dates():
    rows = [["Statement from 01-Apr-2024 to 30-Apr-2024", "", ""], ["Date", "Description", "Amount"],
            ["05/04/2024", "Rent", "-500.00"], ["05/05/2024", "Late entry", "900.00"]]
    plan = _plan(foots=[], date_blocks={"pattern": "statement_period_header",
                                        "regex": "from (\\S+) to (\\S+)$"})
    inv, ext = _read(_csv(rows), "csv", plan, locale=IN)
    assert ext["controls"]["_period"] == ["2024-04-01", "2024-04-30"]
    a05 = _checks(inv, ext)["A-05"]
    assert a05["passed"] is False and [x["date"] for x in a05["evidence"]["outside"]] == ["2024-05-05"]


def test_a_month_heading_holds_its_records_to_that_month():
    rows = [["Date", "Description", "Amount"], ["April 2024", "", ""], ["05/04/2024", "Rent", "-500.00"],
            ["May 2024", "", ""], ["05/05/2024", "Fees", "-50.00"], ["06/04/2024", "Misplaced", "-5.00"]]
    plan = _plan(foots=[], date_blocks={"pattern": "month_heading", "regex": "^([A-Za-z]+ \\d{4}),,$"})
    inv, ext = _read(_csv(rows), "csv", plan, locale=IN)
    a05 = _checks(inv, ext)["A-05"]
    assert a05["passed"] is False and [x["date"] for x in a05["evidence"]["outside"]] == ["2024-04-06"]
    assert [r["description"] for r in ext["records"]] == ["Rent", "Fees", "Misplaced"]


# --- scale.note_regex -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("note,flagged", [("(in thousands)", False), ("", True)])
def test_the_printed_scale_note_must_be_in_the_file(note, flagged):
    rows = [[f"Statement {note}".strip(), "", ""]] + ROWS
    plan = _plan(scale={"default": "thousands", "note_regex": "\\(in thousands\\)"})
    _, ext = _read(_csv(rows), "csv", plan)
    assert ("scale_uncertain" in _codes(ext)) is flagged
