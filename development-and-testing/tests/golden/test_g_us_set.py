"""G-US, the synthetic 3-year US set (06 §3.5): the committed files are what the generator writes, and they hold
together the way a real company's books do.

Independent truth (CLAUDE.md §4.4): every check reads the written files back with a reader of its own (pdfminer for
PDF text, python-calamine for XLSX cells, the csv module) and tests them against the files' own printed totals,
against each other (CSV and PDF twins, P&L against the balance sheets, the loan statement against its stated rate)
and against key.json. The generator's internal objects are never consulted. Each planted trap is checked to be
there, exactly as traps.json describes it, and nowhere else.
"""

from __future__ import annotations

import csv
import io
import json
import re
import runpy
from collections import defaultdict
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pytest
from pdfminer.high_level import extract_text
from python_calamine import CalamineWorkbook

ROOT = Path(__file__).resolve().parents[3]
SET3Y = ROOT / "development-and-testing" / "testdata" / "synthetic3y"
FOLDERS = {"full": SET3Y / "g_us", "e2e": SET3Y / "g_us_e2e"}
CENT = Decimal("0.01")
CHECKING, PAYROLL = "summit_checking_x3862_Jan2023-Mar2026", "casco_payroll_x5521_Jan2023-Mar2026"
SR = "qb_sales_register_Jan2023-Mar2026.xlsx"
PL = "qb_profit_and_loss_by_month_Jan2023-Mar2026.xlsx"


def d(x) -> Decimal:
    """A printed or cell value as exact cents ('1,234.56', '(12.00)', '-5.00' or a calamine number)."""
    s = str(x).replace(",", "").strip()
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    return (-Decimal(s) if neg else Decimal(s)).quantize(CENT)


def key(profile: str) -> dict:
    return json.loads((FOLDERS[profile] / "key.json").read_text(encoding="utf-8"))


def rows(profile: str, name: str) -> list[list]:
    return CalamineWorkbook.from_path(str(FOLDERS[profile] / name)).get_sheet_by_index(0).to_python()


@pytest.mark.parametrize("profile", sorted(FOLDERS))
def test_the_committed_files_are_exactly_what_the_generator_writes(profile, tmp_path):
    runpy.run_path(str(SET3Y / "generate_g_us.py"), run_name="g_us")["write_all"](profile, tmp_path)
    made = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    kept = {p.name: p.read_bytes() for p in FOLDERS[profile].iterdir() if p.is_file()}
    assert sorted(made) == sorted(kept)
    # An .xlsx is compared member by member: its parts are fixed, but the deflate bytes depend on the zlib build
    # (Windows, CI's Linux and zlib-ng differ). SHA256SUMS lists those zip bytes, so only its other lines compare.
    assert [n for n in made if _same(n, made[n], kept[n]) is False] == []


def _members(data: bytes) -> list[tuple[str, bytes]]:
    import io
    import zipfile

    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return [(i.filename, z.read(i.filename)) for i in z.infolist()]


def _same(name: str, a: bytes, b: bytes) -> bool:
    if name.endswith(".xlsx"):
        return _members(a) == _members(b)
    if name == "SHA256SUMS":
        keep = lambda t: sorted(ln for ln in t.decode("utf-8").splitlines() if not ln.endswith(".xlsx"))  # noqa: E731
        return keep(a) == keep(b)
    return a == b


@pytest.mark.parametrize("profile", sorted(FOLDERS))
def test_the_traps_are_the_ones_06_3_5_lists_and_only_the_full_profile_misses_a_month(profile):
    traps = {t["id"] for t in json.loads((FOLDERS[profile] / "traps.json").read_text(encoding="utf-8"))["traps"]}
    expected = {"thousands_scaled_statement", "par_value_line", "bracket_negatives", "stray_value_in_sum_range",
                "duplicated_invoice_row"}
    assert traps == (expected | {"missing_month"} if profile == "full" else expected)


@pytest.mark.parametrize("profile", sorted(FOLDERS))
def test_bank_downloads_run_from_the_opening_to_the_closing_balance_with_one_planted_gap(profile):
    k = key(profile)
    for stem in (CHECKING, PAYROLL):
        info = k["files"][f"{stem}.csv"]
        data = list(csv.DictReader(io.StringIO((FOLDERS[profile] / f"{stem}.csv").read_text(encoding="utf-8"))))
        bal = d(info["opening_balance"])
        breaks = []
        for r in data:
            if bal + d(r["Amount"]) != d(r["Running Balance"]):
                breaks.append(datetime.strptime(r["Posting Date"], "%m/%d/%Y").strftime("M%Y-%m"))
            bal = d(r["Running Balance"])
        assert bal == d(info["closing_balance"])
        assert len(data) == info["lines"]
        gap = ["M2024-09"] if (profile == "full" and stem == PAYROLL) else []
        assert breaks == gap, (stem, breaks)


def _pdf_months(folder: Path, stem: str) -> dict[str, dict[str, Decimal]]:
    """Per monthly statement file (<account>_<yyyy-mm>.pdf, one statement each): the printed beginning, deposits,
    withdrawals and ending figures (pdfium's line order). The file's name and its printed period must agree."""
    out = {}
    for path in sorted(folder.glob(f"{stem.rsplit('_', 1)[0]}_????-??.pdf")):
        blocks = [b for b in _lines_joined(path).split("Statement period ")[1:] if "Page 1 of" in b[:60]]
        assert len(blocks) == 1, (path.name, len(blocks))
        start = datetime.strptime(blocks[0][:10], "%m/%d/%Y")
        assert path.stem.endswith(start.strftime("%Y-%m")), path.name
        found = re.findall(r"^(Beginning balance|Deposits and other credits \(\d+\)|Withdrawals and other debits "
                           r"\(\d+\)|Ending balance) (-?[\d,]+\.\d\d)$", blocks[0], re.M)
        assert len(found) == 4, blocks[0][:400]
        out[start.strftime("M%Y-%m")] = dict(zip(("begin", "dep", "wd", "end"), (d(v) for _, v in found)))
    return out


@pytest.mark.parametrize("profile", sorted(FOLDERS))
def test_each_pdf_statement_month_ties_and_agrees_with_its_csv_twin(profile):
    for stem in (CHECKING, PAYROLL):
        months = _pdf_months(FOLDERS[profile], stem)
        data = list(csv.DictReader(io.StringIO((FOLDERS[profile] / f"{stem}.csv").read_text(encoding="utf-8"))))
        by_month = defaultdict(list)
        for r in data:
            by_month[datetime.strptime(r["Posting Date"], "%m/%d/%Y").strftime("M%Y-%m")].append(r)
        assert sorted(months) == sorted(by_month)
        for m, f in months.items():
            assert f["begin"] + f["dep"] + f["wd"] == f["end"], (stem, m)
            amounts = [d(r["Amount"]) for r in by_month[m]]
            assert f["dep"] == sum(a for a in amounts if a > 0) and f["wd"] == sum(a for a in amounts if a < 0)
            assert f["end"] == d(by_month[m][-1]["Running Balance"]), (stem, m)
        missing = {"M2024-08"} if (profile == "full" and stem == PAYROLL) else set()
        all_months = {f"M{y}-{mm:02d}" for y in (2023, 2024, 2025) for mm in range(1, 13)} | \
                     {"M2026-01", "M2026-02", "M2026-03"}
        assert all_months - set(months) == missing


def _sales(profile: str):
    recs, totals, strays = [], {}, []
    for r in rows(profile, SR)[5:]:
        first, amount = r[0], r[6]
        if isinstance(first, (date, datetime)):
            recs.append({"date": first if isinstance(first, date) else first.date(), "num": r[2], "name": r[3],
                         "amount": d(amount)})
        elif isinstance(first, str) and first.startswith("Total ") or first == "TOTAL":
            totals[first] = d(amount)
        elif amount != "":
            strays.append(d(amount))
    return recs, totals, strays


@pytest.mark.parametrize("profile", sorted(FOLDERS))
def test_the_sales_register_foots_except_for_its_stray_value_and_repeats_one_invoice(profile):
    recs, totals, strays = _sales(profile)
    info = key(profile)["files"][SR]
    assert strays == [d(info["stray_value"])]
    for y in ("2023", "2024", "2025", "2026"):
        lines = sum(r["amount"] for r in recs if str(r["date"].year) == y)
        assert totals[f"Total {y}"] - lines == (strays[0] if y == "2024" else 0), y
    assert totals["TOTAL"] == sum(totals[f"Total {y}"] for y in ("2023", "2024", "2025", "2026"))
    seen = defaultdict(int)
    for r in recs:
        seen[(r["num"], r["date"], r["name"], r["amount"])] += 1
    assert [x[0] for x, n in seen.items() if n > 1] == [info["duplicate_invoice"]]
    assert any(r["amount"] < 0 for r in recs)   # credit memos print as negatives


def _pl(profile: str) -> tuple[list[str], dict[str, list[Decimal]]]:
    grid = rows(profile, PL)
    months = [h for h in grid[4][1:] if h and h != "Total"]
    lines = {}
    for r in grid[5:]:
        if r[0] and any(v != "" for v in r[1:]):
            lines[r[0].strip()] = [d(v) if v != "" else Decimal("0.00") for v in r[1:len(months) + 2]]
    return months, lines


@pytest.mark.parametrize("profile", sorted(FOLDERS))
def test_the_pl_foots_in_every_month_and_its_income_equals_sales_invoiced(profile):
    months, pl = _pl(profile)
    assert len(months) == 39
    leaves = {k2: v for k2, v in pl.items() if re.match(r"^\d{4} ", k2)}
    exp = [k2 for k2 in leaves if k2[0] == "6"]
    for i in range(len(months) + 1):
        assert pl["Total Income"][i] == leaves["4000 Sales"][i]
        assert pl["Gross Profit"][i] == pl["Total Income"][i] - pl["Total Cost of Goods Sold"][i]
        assert pl["Total Expenses"][i] == sum(leaves[e][i] for e in exp)
        assert pl["Net Income"][i] == pl["Gross Profit"][i] - pl["Total Expenses"][i] - pl["Total Other Expenses"][i]
    for line, v in pl.items():
        assert v[-1] == sum(v[:-1]), line
    recs, _, _ = _sales(profile)
    uniq = {(r["num"], r["date"], r["name"], r["amount"]): r for r in recs}.values()
    k = key(profile)["metrics"]
    for fy, y in (("FY2023", 2023), ("FY2024", 2024), ("FY2025", 2025), ("FY2026Q1", 2026)):
        cols = [i for i, m in enumerate(months) if m.endswith(str(y))]
        income = sum(pl["Total Income"][i] for i in cols)
        assert income == sum(r["amount"] for r in uniq if r["date"].year == y) == d(k[fy]["revenue_invoiced"])
        assert income == d(k[fy]["pl_income"])
        assert sum(pl["Total Cost of Goods Sold"][i] for i in cols) == d(k[fy]["cogs"])
        assert sum(pl["Net Income"][i] for i in cols) == d(k[fy]["pl_net_result"])


def _bs(profile: str, day: str) -> dict[str, Decimal]:
    return {r[0].strip(): d(r[1]) for r in rows(profile, f"qb_balance_sheet_{day}.xlsx")[5:] if r[0] and r[1] != ""}


@pytest.mark.parametrize("profile", sorted(FOLDERS))
def test_the_balance_sheets_balance_and_their_earnings_move_by_the_pls_net_income(profile):
    months, pl = _pl(profile)
    k = key(profile)["metrics"]
    sheets = {day: _bs(profile, day) for day in ("2024-12-31", "2025-12-31", "2026-03-31")}
    for day, b in sheets.items():
        assert b["Total Assets"] == b["Total Liabilities"] + b["Total Equity"] == b["TOTAL LIABILITIES AND EQUITY"]
        fy = {"2024-12-31": "FY2024", "2025-12-31": "FY2025", "2026-03-31": "FY2026Q1"}[day]
        assert b["1200 Accounts Receivable (A/R)"] == d(k[fy]["bs_receivables"])
        assert b["2000 Accounts Payable (A/P)"] == d(k[fy]["bs_payables"])
        par = [lab for lab in b if "$0.01 par value" in lab]
        assert len(par) == 1 and b[par[0]] == Decimal("12500.00")
    earn = {day: b["3100 Retained Earnings"] + b["Net Income"] for day, b in sheets.items()}
    ni = lambda suffix: sum(pl["Net Income"][i] for i, m in enumerate(months) if m.endswith(suffix))  # noqa: E731
    assert earn["2025-12-31"] - earn["2024-12-31"] == ni("2025")
    assert earn["2026-03-31"] - earn["2025-12-31"] == ni("2026")
    assert sheets["2026-03-31"]["Net Income"] == ni("2026")


@pytest.mark.parametrize("profile", sorted(FOLDERS))
def test_the_reviewed_2023_balance_sheet_is_in_thousands_foots_and_prints_the_par_line_as_13(profile):
    text = extract_text(str(FOLDERS[profile] / "balance_sheet_2023-12-31_reviewed.pdf"))
    assert "(In thousands of US dollars, except unit data)" in text
    nums = [int(x.strip("()").replace(",", "")) * (-1 if x.startswith("(") else 1)
            for x in re.findall(r"^\(?[\d,]+\)?$", text, re.M)][1:]   # [0] is the column year
    assets, ta, liab, tl, equity, te, tle = nums[:6], nums[6], nums[7:10], nums[10], nums[11:14], nums[14], nums[15]
    assert sum(assets) == ta and sum(liab) == tl and sum(equity) == te and tl + te == tle == ta
    assert equity[0] == 13
    info = key(profile)["files"]["balance_sheet_2023-12-31_reviewed.pdf"]
    assert info["scale"] == "1000"
    assert d(info["lines"]["Accounts receivable"]) == Decimal(assets[2] * 1000)
    assert d(key(profile)["metrics"]["FY2023"]["bs_receivables"]) == Decimal(assets[2] * 1000)


@pytest.mark.parametrize("profile", sorted(FOLDERS))
def test_the_loan_statement_follows_its_stated_rate_and_ends_where_the_balance_sheet_says(profile):
    text = extract_text(str(FOLDERS[profile] / "harborline_term_loan_statement_Jan2023-Mar2026.pdf"))
    assert "Rate 6.75% fixed" in text
    pdf_rows = re.findall(r"^(\d\d/\d\d/\d{4}) Payment received - thank you ([\d,.]+) ([\d,.]+) ([\d,.]+) ([\d,.]+)$",
                          _lines_joined(FOLDERS[profile] / "harborline_term_loan_statement_Jan2023-Mar2026.pdf"),
                          re.M)
    assert len(pdf_rows) == 39
    bal = Decimal("180000.00")
    for _, pay, interest, principal, balance in pdf_rows:
        want = (bal * Decimal("0.0675") / 12).quantize(CENT, ROUND_HALF_UP)
        assert d(interest) == want and d(pay) == d(interest) + d(principal) and bal - d(principal) == d(balance)
        bal = d(balance)
    assert _bs(profile, "2026-03-31")["2300 Harborline Capital Term Loan"] == bal


def _lines_joined(path: Path) -> str:
    """The loan PDF's rows as single lines, through pdfium's own text order (a second PDF reader)."""
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(str(path))
    try:
        return "\n".join(pdf[i].get_textpage().get_text_range().replace("\r\n", "\n") for i in range(len(pdf)))
    finally:
        pdf.close()


@pytest.mark.parametrize("profile", sorted(FOLDERS))
def test_the_card_statement_and_trial_balance_and_general_ledger_tie(profile):
    card = _lines_joined(FOLDERS[profile] / "meridian_card_4417_statement_Mar2026.pdf")
    head = {lab: d(v) for lab, v in re.findall(r"^(Previous balance|Payments and credits|Purchases|New balance) "
                                               r"(-?[\d,]+\.\d\d)$", card, re.M)}
    assert head["Previous balance"] + head["Payments and credits"] + head["Purchases"] == head["New balance"]
    lines = [d(v) for v in re.findall(r"^\d\d/\d\d \d\d/\d\d .+ (-?[\d,]+\.\d\d)$", card, re.M)]
    assert sum(v for v in lines if v > 0) == head["Purchases"] and sum(v for v in lines if v < 0) == \
        head["Payments and credits"]
    assert _bs(profile, "2026-03-31")["2100 Meridian Card 4417"] == head["New balance"]

    tb = rows(profile, "qb_trial_balance_2025-12-31.xlsx")
    total = next(r for r in tb if r[0] == "TOTAL")
    body = [r for r in tb[5:] if r[0] and r[0] != "TOTAL"]
    assert d(total[1]) == d(total[2]) == sum(d(r[1]) for r in body if r[1] != "") == \
        sum(d(r[2]) for r in body if r[2] != "")

    gl = rows(profile, "qb_general_ledger_Jan2023-Mar2026.xlsx")
    acct, run, ends = None, None, {}
    for r in gl[5:]:
        if r[0] and re.match(r"^\d{4} ", str(r[0])):
            acct = r[0]
        elif r[0] == "Beginning Balance":
            run = d(r[8])
        elif r[1] != "" and isinstance(r[1], (date, datetime)):
            run += d(r[7])
            assert run == d(r[8]), (acct, r)
        elif isinstance(r[0], str) and r[0] == f"Total for {acct}":
            assert d(r[8]) == run
            ends[acct] = run
    k = key(profile)["files"]
    assert ends["1000 Summit Checking x3862"] == d(k[f"{CHECKING}.csv"]["closing_balance"])
    assert ends["1020 Casco Payroll Checking x5521"] == d(k[f"{PAYROLL}.csv"]["closing_balance"])


@pytest.mark.parametrize("profile", sorted(FOLDERS))
def test_the_key_ratios_follow_the_registry_formulas_from_the_files_figures(profile):
    m = key(profile)["metrics"]
    for fy, days in (("FY2023", 365), ("FY2024", 366), ("FY2025", 365), ("FY2026Q1", 90)):
        r = m[fy]
        q = Decimal("0.0000000001")
        assert r["whole_period_days"] == str(days)
        assert Decimal(r["gross_margin_pct"]) == (d(r["gross_profit"]) / d(r["pl_income"])).quantize(q)
        assert Decimal(r["days_sales_outstanding"]) == \
            (d(r["bs_receivables"]) * days / d(r["revenue_invoiced"])).quantize(q)
        assert Decimal(r["days_payable"]) == (d(r["bs_payables"]) * days / d(r["cogs"])).quantize(q)
    assert m["FY2024Q2"]["days_sales_outstanding"] == {"not_measurable": "no balance sheet dated on the period's "
                                                                         "last day"}
