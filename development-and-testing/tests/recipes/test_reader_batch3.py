"""Recipe rework batch 3 (2026-11-13): reader gaps that crash or misread a plan the schema allows. Each test builds a
small synthetic file (CSV, Excel or Word), reads it with the live path (pg.parsers.inventory_a + read_a, the reader
step 3 and step 4 use) and checks what comes out.

1. A column given as a letter ("B") is read, not a crash.
2. A region's `where` keeps it to its sheet (and rows) or its Word table: rows of another sheet or table never
   become its records.
3. A total that covers "records_in_region" or "subtotals_since_previous_total" covers them (it covered nothing, so
   line footing failed falsely).
4. Conditions is_money, is_date, row_kind and region work (they crashed or never matched).
5. dr_cr_suffix needs `suffix` (which printed side is negative), and it is applied.
6. Scale per region, per region override and per line (a per-share line in a statement printed in thousands).
7. A period line in Indian style (01/04/2024 to 31/03/2025, 01-Apr-2024 to 31-Mar-2025) gives the year of dates
   printed without one.
"""

from __future__ import annotations

import copy
import hashlib
import io
import zipfile

import openpyxl
import pytest

from pg.checks import layer_a
from pg.parsers import inventory_a, read_a
from pg.recipes import split_extensions
from pg.recipes.grammar import check_recipe
from pg.schemas import validate

# d3c0bf2: recipe.v1 is frozen (owner decision, the MCP contract is add-only); layout keys it does not list travel in
# recipe_extensions. These tests read plans the reader runs; what an AI may submit is checked by submit_problems.


def submit_problems(plan: dict) -> list[str]:
    """What pg_submit_recipe would refuse in this plan: the AI schema (frozen recipe.v1 + recipe_extensions) on the
    plan split as the server stores it, then the grammar on the merged plan."""
    core, ext = split_extensions(plan)
    submission = {"recipe": core, "basis": "test", "model_self_report": "test", "canaries_seen": []}
    if ext:
        submission["recipe_extensions"] = ext
    return validate("ai/recipe.v1", submission) + check_recipe(plan)

US = {"country": "US", "decimal": ".", "grouping": "3-3", "date_order": "MDY", "fy_start": "01-01"}
IN = {"country": "IN", "decimal": ".", "grouping": "2-3", "date_order": "DMY", "fy_start": "04-01"}


def _read(data: bytes, fmt: str, recipe: dict, locale=US):
    sha = hashlib.sha256(data).hexdigest()
    inv = inventory_a(data, fmt, sha, recipe)
    ctx = {"job_id": "t", "file_id": "f", "file_sha256": sha, "doc": f"x.{fmt}", "format": fmt,
           "currency": "USD" if locale is US else "INR", "locale": locale}
    ext = read_a(inv, recipe, ctx)
    return inv, ext


def _checks(inv, ext):
    return {c["check_id"]: c for c in layer_a.run(ext, inv)["checks"]}


def _csv(rows) -> bytes:
    return "\n".join(",".join(f'"{c}"' if "," in c else c for c in r) for r in rows).encode()


def _xlsx(sheets: dict) -> bytes:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _docx(tables: list[list[list[str]]]) -> bytes:
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    def tc(t):
        return f"<w:tc><w:p><w:r><w:t xml:space=\"preserve\">{t}</w:t></w:r></w:p></w:tc>"
    body = "".join("<w:p><w:r><w:t>Table follows</w:t></w:r></w:p><w:tbl>"
                   + "".join("<w:tr>" + "".join(tc(c) for c in r) + "</w:tr>" for r in t) + "</w:tbl>"
                   for t in tables)
    doc = f'<?xml version="1.0" encoding="UTF-8"?><w:document {w}><w:body>{body}</w:body></w:document>'
    types = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/'
             'content-types"><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/'
             'document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.'
             'main+xml"/></Types>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", types)
        z.writestr("word/document.xml", doc)
    return buf.getvalue()


def _plan(fmt="csv", doc_type="bank_statement", **extra) -> dict:
    plan = {"schema": "pg.recipe.v1", "recipe_id": "R-batch3", "version": 1, "format": fmt, "doc_type": doc_type,
            "format_fingerprint": {"producer": "synthetic", "doc_type": doc_type, "header_regex": "^Date,"},
            "columns": {"date": {"col": 1}, "description": {"col": 2}, "amount": {"col": 3}},
            "sign": {"convention": "signed_amount"}, "scale": {"default": "units"},
            "row_classes": [{"class": "total", "when": {"description_regex": "^Total"}},
                            {"class": "record", "when": "default"}],
            "foots": [{"total_row_class": "total", "sums": "records_since_previous_total", "fields": ["amount"]}]}
    plan.update(extra)
    return plan


ROWS = [["Date", "Description", "Amount"], ["01/05/2024", "Rent", "-500.00"], ["01/09/2024", "Receipt", "900.00"],
        ["", "Total", "400.00"]]


# --- 1. column letters ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("fmt", ["csv", "xlsx"])
def test_a_column_given_as_a_letter_is_read_like_its_number(fmt):
    data = _csv(ROWS) if fmt == "csv" else _xlsx({"Sheet1": ROWS})
    by_number = _plan(fmt="csv" if fmt == "csv" else "xlsx")
    by_letter = copy.deepcopy(by_number)
    by_letter["columns"] = {"date": {"col": "A"}, "description": {"col": "B"}, "amount": {"col": "C"}}
    _, a = _read(data, fmt, by_number)
    _, b = _read(data, fmt, by_letter)
    assert [r["amount"] for r in b["records"]] == [r["amount"] for r in a["records"]] == ["-500.00", "900.00"]


# --- 2. where: a region keeps to its sheet or table -------------------------------------------------------------------

def test_a_region_reads_only_the_sheet_its_where_names():
    other = [["Date", "Description", "Amount"], ["02/01/2024", "Not this sheet", "77.00"]]
    data = _xlsx({"Notes": other, "Bank": ROWS})
    plan = _plan(fmt="xlsx", regions=[{"id": "bank", "where": {"sheet": "Bank", "range": "used"},
                                       "header_row_regex": "^Date,"}])
    inv, ext = _read(data, "xlsx", plan)
    assert [r["description"] for r in ext["records"]] == ["Rent", "Receipt"]
    assert _checks(inv, ext)["A-03"]["passed"] is True


def test_two_regions_on_two_sheets_keep_their_own_rows():
    data = _xlsx({"April": ROWS, "May": [["Date", "Description", "Amount"], ["05/02/2024", "Fees", "-10.00"],
                                          ["", "Total", "-10.00"]]})
    plan = _plan(fmt="xlsx", regions=[
        {"id": "apr", "where": {"sheet": "April", "range": "used"}, "header_row_regex": "^Date,", "set": {"group": "April"}},
        {"id": "may", "where": {"sheet": "May", "range": "used"}, "header_row_regex": "^Date,", "set": {"group": "May"}}])
    inv, ext = _read(data, "xlsx", plan)
    assert [(r["description"], r["group"]) for r in ext["records"]] == [("Rent", "April"), ("Receipt", "April"),
                                                                        ("Fees", "May")]
    assert _checks(inv, ext)["A-03"]["passed"] is True


def test_a_regions_row_range_limits_it():
    rows = ROWS + [["", "", ""], ["Date", "Description", "Amount"], ["02/01/2024", "Below the range", "5.00"]]
    plan = _plan(fmt="xlsx", regions=[{"id": "top", "where": {"sheet": "S", "range": "A1:C4"},
                                       "header_row_regex": "^Date,"}])
    _, ext = _read(_xlsx({"S": rows}), "xlsx", plan)
    assert [r["description"] for r in ext["records"]] == ["Rent", "Receipt"]


def test_a_word_region_reads_only_the_table_its_where_names():
    first = [["Date", "Description", "Amount"], ["01/03/2024", "Wrong table", "1.00"]]
    data = _docx([first, ROWS])
    plan = _plan(fmt="docx", regions=[{"id": "t2", "where": {"table_index": 1}, "header_row_regex": "^Date,"}])
    inv, ext = _read(data, "docx", plan)
    assert [r["description"] for r in ext["records"]] == ["Rent", "Receipt"]


# --- 3. what a total covers ------------------------------------------------------------------------------------------

def test_a_total_of_the_records_in_its_region_foots():
    plan = _plan(foots=[{"total_row_class": "total", "sums": "records_in_region", "fields": ["amount"]}])
    inv, ext = _read(_csv(ROWS), "csv", plan)
    [t] = ext["controls"]["printed_totals"]
    assert len(t["covers"]) == 2 and _checks(inv, ext)["A-03"]["passed"] is True


def test_a_grand_total_of_the_subtotals_since_the_last_total_foots():
    rows = [["Date", "Description", "Amount"], ["01/05/2024", "Rent", "-500.00"], ["", "Subtotal", "-500.00"],
            ["01/09/2024", "Receipt", "900.00"], ["", "Subtotal", "900.00"], ["", "Total", "400.00"]]
    plan = _plan(row_classes=[{"class": "subtotal", "when": {"description_regex": "^Subtotal"}},
                              {"class": "total", "when": {"description_regex": "^Total"}},
                              {"class": "record", "when": "default"}],
                 foots=[{"total_row_class": "subtotal", "sums": "records_since_previous_total", "fields": ["amount"]},
                        {"total_row_class": "total", "sums": "subtotals_since_previous_total", "fields": ["amount"]}])
    inv, ext = _read(_csv(rows), "csv", plan)
    assert _checks(inv, ext)["A-03"]["passed"] is True


def test_a_covering_rule_the_reader_cannot_apply_is_refused_at_submit():
    # frozen recipe.v1 (d3c0bf2) lists rows_between / class covering, so the grammar refuses them
    plan = _plan()
    for sums in ({"rows_between": ["^A", "^B"]}, {"class": "record"}):
        bad = dict(plan, foots=[{"total_row_class": "total", "sums": sums, "fields": ["amount"]}])
        assert any(p.startswith("foots/0/sums") for p in submit_problems(bad))


# --- 4. conditions -----------------------------------------------------------------------------------------------------

def test_is_money_is_date_row_kind_and_region_conditions_work():
    rows = [["Date", "Description", "Amount"], ["01/05/2024", "Rent", "-500.00"], ["Note", "see below", ""],
            ["01/09/2024", "Receipt", "900.00"]]
    plan = _plan(foots=[], row_classes=[
        {"class": "not_a_record", "when": {"not": {"field": "amount", "op": "is_money"}}},
        {"class": "record", "when": {"all": [{"field": "date", "op": "is_date"}, {"row_kind": "mixed"},
                                             {"region": "main"}]}},
        {"class": "record", "when": "default"}],
        regions=[{"id": "main", "header_row_regex": "^Date,"}])
    _, ext = _read(_csv(rows), "csv", plan)
    assert [r["description"] for r in ext["records"]] == ["Rent", "Receipt"]


def test_a_condition_the_reader_cannot_apply_is_refused_at_submit():
    # frozen recipe.v1 (d3c0bf2) lists date_in_block, so the grammar refuses it
    plan = _plan()
    bad = dict(plan, row_classes=[{"class": "record", "when": {"date_in_block": True}},
                                  {"class": "record", "when": "default"}])
    assert any("date_in_block" in p for p in submit_problems(bad))


# --- 5. Dr/Cr suffix -----------------------------------------------------------------------------------------------------

def test_dr_cr_suffix_needs_its_suffix_signs_and_applies_them():
    plan = _plan()
    assert any("needs `suffix`" in p for p in submit_problems(dict(plan, sign={"convention": "dr_cr_suffix"})))
    rows = [["Date", "Description", "Amount"], ["01/05/2024", "Rent", "500.00 Dr"], ["01/09/2024", "Receipt", "900.00 Cr"]]
    plan = _plan(foots=[], sign={"convention": "dr_cr_suffix", "suffix": {"Dr": "-", "Cr": "+"}})
    _, ext = _read(_csv(rows), "csv", plan)
    assert [r["amount"] for r in ext["records"]] == ["-500.00", "900.00"]


# --- 6. scale ------------------------------------------------------------------------------------------------------------

def test_scale_per_line_per_region_and_region_override():
    rows = [["Date", "Description", "Amount"], ["03/31/2024", "Net sales", "87,632"],
            ["03/31/2024", "Earnings per share - basic", "0.48"]]
    plan = _plan(foots=[], scale={"default": "thousands",
                                  "per_line_exceptions": [{"label_regex": "per share", "scale": "units"}]})
    _, ext = _read(_csv(rows), "csv", plan)
    assert [r["amount"] for r in ext["records"]] == ["87632000", "0.48"]

    plan = _plan(foots=[], regions=[{"id": "main", "header_row_regex": "^Date,"}],
                 scale={"default": "units", "per_region": {"main": "thousands"}})
    _, ext = _read(_csv(rows[:2]), "csv", plan)
    assert ext["records"][0]["amount"] == "87632000"

    plan = _plan(foots=[], regions=[{"id": "main", "header_row_regex": "^Date,", "scale_override": "lakhs"}])
    _, ext = _read(_csv(rows[:2]), "csv", plan)
    assert ext["records"][0]["amount"] == "8763200000"


# --- 7. Indian period lines ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("period", ["Statement period: 01/04/2024 to 31/03/2025",
                                    "Statement period: 01-Apr-2024 to 31-Mar-2025",
                                    "Statement period: 1 April 2024 to 31 March 2025"])
def test_an_indian_period_line_gives_the_year_of_dates_printed_without_one(period):
    rows = [[period, "", ""], ["Date", "Description", "Amount"], ["15/04", "Rent", "-500.00"],
            ["10/01", "Receipt", "900.00"]]
    plan = _plan(foots=[], year={"from_row_regex": "^Statement period"})
    plan["columns"]["date"] = {"col": 1, "format": "DD/MM"}
    assert "year" in split_extensions(plan)[1]          # `year` travels in recipe_extensions (d3c0bf2)
    _, ext = _read(_csv(rows), "csv", plan, locale=IN)
    assert [r["date"] for r in ext["records"]] == ["2024-04-15", "2025-01-10"]
    assert ext["controls"]["_period"] == ["2024-04-01", "2025-03-31"]
