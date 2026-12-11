"""Step 1's tester sees the first and last page of the RECORDS (04 step 1; item 88). A workbook whose last sheet is a
summary or a list of checks showed the tester that sheet as the last page: no date on it, so the tester answered
CANNOT_DETERMINE for the period's end and the period check failed ("the check could not read the period's last
date"; J-2026-4255F2, 2026-11-30: three yearly statements, combined transactions, then Annual Summary, Monthly Summary
and Data Validation). The last page is now the last block of rows that holds a printed date. Synthetic workbook."""

from __future__ import annotations

import io
from datetime import date, timedelta

import openpyxl
import pytest

from pg.intake.pages import first_last_images

pytest.importorskip("pg.parsers_b")


def workbook(transactions: int = 130, checks: bool = True) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Bank Statement"
    ws.append(["Date", "Particulars", "Debit", "Credit", "Balance"])
    day = date(2025, 4, 1)
    for i in range(transactions):
        ws.append([(day + timedelta(days=i * 2)).isoformat(), f"Party {i}", 0, 100 + i, 1000 + i])
    if checks:
        summary = wb.create_sheet("Annual Summary")
        summary.append(["Financial Year", "Opening", "Closing"])
        summary.append(["FY2025-26", 1000, 2000])
        valid = wb.create_sheet("Data Validation")
        valid.append(["Check", "Status"])
        for n in range(5):
            valid.append([f"Check {n}", "PASS"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_the_last_page_is_the_last_dated_rows_not_the_checks_sheet():
    images = first_last_images(workbook(), "xlsx")
    assert images[0][0]["sheet"] == "Bank Statement"
    assert images[-1][0]["sheet"] == "Bank Statement"           # not "Data Validation"
    assert images[-1][0]["range"].endswith("131")               # the block holding the final transaction row


def test_a_workbook_of_records_only_keeps_its_last_page():
    images = first_last_images(workbook(checks=False), "xlsx")
    assert images[-1][0]["sheet"] == "Bank Statement" and images[-1][0]["range"].endswith("131")


def test_a_workbook_with_no_dates_keeps_the_old_last_page():
    wb = openpyxl.Workbook()
    for name in ("A", "B", "C"):
        ws = wb.create_sheet(name)
        for n in range(70):
            ws.append([f"row {n}", n])
    del wb["Sheet"]
    buf = io.BytesIO()
    wb.save(buf)
    images = first_last_images(buf.getvalue(), "xlsx")
    assert images[-1][0]["sheet"] == "C"
