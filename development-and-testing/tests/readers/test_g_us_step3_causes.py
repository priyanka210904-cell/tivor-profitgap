"""G-US run 3 (2026-12-01) stopped at step 3 on three files. Read-only replay (both the plans from before and after the
Option A rewrite read them identically) found two causes, fixed here (owner, 2026-12-01):

1. The two bank CSV downloads print no opening or closing balance line, only a running balance. Check A-11 demanded
   both for every bank statement, so no plan could ever pass. Owner's choice: A-11 looks in the file itself. A
   balance the file does not print is recorded as `no_printed_total` (04 §6.4), never required; a balance the file
   prints but the reading does not carry still fails, whatever the reading claims.
2. The sales register's planted stray value (traps.json `stray_value_in_total`: 17,171.47 on a row that is not an
   invoice; "line footing fails on Total 2024 and TOTAL by exactly that amount") was caught, but the footing reported
   the difference against every open line above each total (including the closed Total 2023 and the failed Total
   2024), so the escalation showed -755,778.81 and -945,364.97 and never named the stray value.

Independent truth: the G-US answer key (testdata/synthetic3y/g_us_e2e/key.json, traps.json) and the files themselves.
Synthetic data only (S6)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from pg.checks import layer_a
from pg.parsers import inventory_a, read_a
from pg.recipes import split_extensions, with_extensions

REPO = Path(__file__).resolve().parents[3]
SET = REPO / "development-and-testing/testdata/synthetic3y/g_us_e2e"
PLANS = REPO / "development-and-testing/tests/fixtures/recipes"
LOCALE = {"country": "US", "decimal": ".", "grouping": "3-3", "date_order": "MDY", "fy_start": "01-01"}
KEY = json.loads((SET / "key.json").read_text(encoding="utf-8"))
TRAPS = {t["id"]: t for t in json.loads((SET / "traps.json").read_text(encoding="utf-8"))["traps"]}


def _plan(stem: str) -> dict:
    core, ext = split_extensions(json.loads((PLANS / f"{stem}.json").read_text(encoding="utf-8")))
    return with_extensions(core, ext)


def _read(data: bytes, fmt: str, stem: str, name: str = "x"):
    sha = hashlib.sha256(data).hexdigest()
    plan = _plan(stem)
    inv = inventory_a(data, fmt, sha, plan)
    ext = read_a(inv, plan, {"job_id": "t", "file_id": "f", "file_sha256": sha, "doc": name, "format": fmt,
                             "currency": "USD", "locale": LOCALE})
    return ext, inv


def _check(ext, inv, check_id: str) -> dict:
    return next(c for c in layer_a.run(ext, inv)["checks"] if c["check_id"] == check_id)


def _not_printed(ext) -> set[str]:
    return {f["detail"].split(":")[0] for f in ext["flags"] if f["code"] == "no_printed_total"}


# ---------- 1. balances the file does not print ----------

@pytest.mark.parametrize("name", ["summit_checking_x3862_Jan2023-Mar2026.csv", "casco_payroll_x5521_Jan2023-Mar2026.csv"])
def test_a_bank_download_that_prints_no_balance_lines_passes_a11_marked_not_printed(name):
    data = (SET / name).read_bytes()
    assert b"balance," not in data.lower().split(b"\n", 1)[1]          # truth: no balance line below the header
    ext, inv = _read(data, "csv", "g_us_bank_csv", name)
    assert len(ext["records"]) == KEY["files"][name]["lines"]
    a11 = _check(ext, inv, "A-11")
    assert a11["passed"] is True, a11
    assert {"opening_balance", "closing_balance"} <= _not_printed(ext)
    assert _check(ext, inv, "A-02")["passed"] is True                  # the running balance still chains, every line


OPENING_PRINTED = (b"Beginning balance,1000.00\n"
                   b"Posting Date,Description,Amount,Running Balance\n"
                   b"01/02/2023,RENT,-250.00,750.00\n"
                   b"01/03/2023,DEPOSIT,100.00,850.00\n")


def test_a_balance_the_file_prints_but_the_reading_lacks_still_fails():
    ext, inv = _read(OPENING_PRINTED, "csv", "g_us_bank_csv")
    a11 = _check(ext, inv, "A-11")
    assert a11["passed"] is False
    assert "opening_balance missing" in a11["evidence"]["problems"]
    assert "opening_balance" not in _not_printed(ext)                  # never marked "not printed" when it is
    assert "closing_balance" in _not_printed(ext)                      # the closing line really is not printed


def test_a_reading_that_claims_a_printed_balance_is_not_printed_is_not_believed():
    ext, inv = _read(OPENING_PRINTED, "csv", "g_us_bank_csv")
    ext["flags"].append({"code": "no_printed_total", "detail": "opening_balance: not printed in the file",
                         "locator": None})
    assert _check(ext, inv, "A-11")["passed"] is False


# ---------- 2. the planted stray value in the sales register ----------

@pytest.fixture(scope="module")
def register():
    name = "qb_sales_register_Jan2023-Mar2026.xlsx"
    return _read((SET / name).read_bytes(), "xlsx", "g_us_sales_register", name)


def test_footing_fails_total_2024_and_total_by_exactly_the_stray_value_and_names_it(register):
    ext, inv = register
    stray = KEY["files"]["qb_sales_register_Jan2023-Mar2026.xlsx"]["stray_value"]
    assert "stray_value_in_sum_range" in TRAPS
    a03 = _check(ext, inv, "A-03")
    assert a03["passed"] is False                                       # N7: never passes, zero tolerance
    problems = {p["total"].split(",")[0]: p for p in a03["evidence"]["problems"]}
    assert set(problems) == {"Total 2024", "TOTAL"}                     # 2023, 2025 and 2026 foot
    for p in problems.values():
        assert p["difference"] == stray, p
        assert p["flag"] == "stray_value_in_total"
        assert p["explained_by"] == [{"kind": "xlsx", "sheet": "Invoice List", "line": 161, "field": 7,
                                      "cell": "G161", "printed": "17,171.47"}]


def test_the_planted_duplicate_invoice_is_found(register):
    ext, inv = register
    a04 = _check(ext, inv, "A-04")
    assert a04["passed"] is False
    assert list(a04["evidence"]["duplicates"]) == [KEY["files"]["qb_sales_register_Jan2023-Mar2026.xlsx"]["duplicate_invoice"]]
