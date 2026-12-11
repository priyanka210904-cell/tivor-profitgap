"""Financial statements print their column headings (the period dates) once, above several titled sections
("Current assets:", "Liabilities:", ...). The reader looked for a section's heading row only after the section's
title, so a plan that split a statement into titled sections never found its headings and failed with "the recipe's
header row is not in this file" (job J-2026-C3A915, Crown Crafts 10-K workbook, public data, 2026-11-14). A titled
section with no heading row of its own now uses the last heading row printed above it on the same sheet."""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from test_reader_batch3 import _checks, _plan, _read, _xlsx

STATEMENT = [
    ["Example Co. - Consolidated Balance Sheets", None, None],
    ["USD in thousands", None, None],
    [None, "Mar. 31, 2024", "Apr. 02, 2023"],
    ["Current assets:", None, None],
    ["Cash", D("829"), D("1742")],
    ["Receivables", D("100"), D("200")],
    ["Total current assets", D("929"), D("1942")],
    ["Liabilities:", None, None],
    ["Payables", D("50"), D("60")],
    ["Total liabilities", D("50"), D("60")],
]


def _sections_plan():
    plan = _plan(fmt="xlsx", doc_type="financial_statements",
                 columns={"label": {"col": 1}},
                 wide={"header_regex": "^[A-Z][a-z]{2}\\. \\d{1,2}, \\d{4}$", "field": "value"},
                 regions=[{"id": "current", "start_regex": "^Current assets:", "set": {"statement": "balance_sheet"}},
                          {"id": "liabilities", "start_regex": "^Liabilities:", "set": {"statement": "balance_sheet"}}],
                 row_classes=[{"class": "subtotal", "when": {"label_regex": "^Total"}},
                              {"class": "record", "when": "default"}],
                 foots=[{"total_row_class": "subtotal", "sums": "records_since_previous_total", "fields": ["value"]}])
    plan["format_fingerprint"]["header_regex"] = "^,[A-Z][a-z]{2}\\. \\d{1,2}, \\d{4},"
    return plan


def test_titled_sections_use_the_heading_row_printed_once_above_them():
    inv, ext = _read(_xlsx({"Balance Sheet": STATEMENT}), "xlsx", _sections_plan())
    assert ext["status"] == "extracted", ext["flags"][:1]
    assert [(r["label"], r["value"]) for r in ext["records"]] == [
        ("Cash", ["829", "1742"]), ("Receivables", ["100", "200"]), ("Payables", ["50", "60"])]
    assert {r["statement"] for r in ext["records"]} == {"balance_sheet"}
    checks = _checks(inv, ext)
    assert checks["A-03"]["passed"] is True and checks["A-10"]["passed"] is True


def test_a_heading_row_on_another_sheet_is_not_borrowed():
    other = [[None, "Mar. 31, 2024", "Apr. 02, 2023"], ["Note", None, None]]
    no_header = [row for row in STATEMENT if row[0] is not None]               # the statement without its headings
    plan = _sections_plan()
    for region in plan["regions"]:
        region["where"] = {"sheet": "Balance Sheet", "range": "used"}
    _, ext = _read(_xlsx({"Other": other, "Balance Sheet": no_header}), "xlsx", plan)
    assert ext["status"] != "extracted" or not ext["records"]


def test_a_heading_row_the_plan_also_skips_is_still_used_by_the_sections_below():
    # the plan of J-2026-C3A915 listed the heading row itself in skip[] (reason "header")
    plan = _sections_plan()
    plan["skip"] = [{"where": {"sheet": "Balance Sheet", "range": "A3:C3"}, "reason": "header"}]
    inv, ext = _read(_xlsx({"Balance Sheet": STATEMENT}), "xlsx", plan)
    assert [r["label"] for r in ext["records"]] == ["Cash", "Receivables", "Payables"]


CASH_FLOWS = [
    ["Example Co. - Consolidated Statements of Cash Flows", None, None],
    [None, "Mar. 31, 2024", "Apr. 02, 2023"],
    ["Net income", D("100"), D("200")],
    ["Depreciation", D("10"), D("20")],
    ["Net cash provided by operating activities", D("110"), D("220")],
    ["Cash used in investing activities:", None, None],
    ["Capital expenditures", D("-30"), D("-40")],
    ["Net cash used in investing activities", D("-30"), D("-40")],
]
DATES = r"^,[A-Z][a-z]{2}\. \d{1,2}, \d{4},"


def _cash_flow_plan(skip_heading: bool = False):
    # J-2026-C3A915 try 6: the first section starts ON the heading row (its start pattern is the date pattern)
    plan = _sections_plan()
    plan["regions"] = [
        {"id": "operating", "start_regex": DATES, "header_row_regex": DATES,
         "end_regex": "^Net cash provided", "set": {"statement": "cash_flows"}},
        {"id": "investing", "start_regex": "^Cash used in investing", "end_regex": "^Net cash used in investing",
         "set": {"statement": "cash_flows"}}]
    plan["row_classes"] = [{"class": "subtotal", "when": {"label_regex": "^Net cash"}},
                           {"class": "record", "when": "default"}]
    plan["foots"] = [{"total_row_class": "subtotal", "sums": "records_since_previous_total", "fields": ["value"]}]
    if skip_heading:
        plan["skip"] = [{"where": {"sheet": "Cash Flows", "range": "A2:C2"}, "reason": "header"}]
    return plan


@pytest.mark.parametrize("skip_heading", [False, True])
def test_a_section_that_starts_on_its_own_heading_row_reads_its_columns(skip_heading):
    inv, ext = _read(_xlsx({"Cash Flows": CASH_FLOWS}), "xlsx", _cash_flow_plan(skip_heading))
    assert ext["status"] == "extracted", ext["flags"][:1]
    assert [(r["label"], r["value"]) for r in ext["records"]] == [
        ("Net income", ["100", "200"]), ("Depreciation", ["10", "20"]), ("Capital expenditures", ["-30", "-40"])]
    assert _checks(inv, ext)["A-03"]["passed"] is True
