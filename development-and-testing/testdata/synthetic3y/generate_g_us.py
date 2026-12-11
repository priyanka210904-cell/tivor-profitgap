"""G-US (06 §3.5): a 3-year US company plus the latest quarter, USD, calendar fiscal year, Western grouping.

Made up end to end (CLAUDE.md S6): "Harbor & Pine Provisions LLC (synthetic)", the company the one-year books family
(`testdata/synthetic/generators/g1_books.py`) and E-01 (06 §15) already use, carried from 1 Jan 2023 to 31 Mar 2026
(FY2023, FY2024, FY2025 and FY2026Q1). One double-entry ledger in integer cents; every file is printed from it.

    python development-and-testing/testdata/synthetic3y/generate_g_us.py                 # both profiles
    python development-and-testing/testdata/synthetic3y/generate_g_us.py --profile e2e   # one profile
    python development-and-testing/testdata/synthetic3y/generate_g_us.py --out <dir>     # elsewhere (tests)

Profiles: `full` -> `synthetic3y/g_us/` (every trap of 06 §3.5 on); `e2e` -> `synthetic3y/g_us_e2e/` (the missing
month switched off, as 06 §3.5 says for E2E; every other trap stays). Seed `20261001` (06 §3.5). Re-running gives
byte-identical files (XLSX archives are rewritten with fixed timestamps; PDFs carry no date).

Files (06 §3.5's list, plus balance sheets; see below):
  qb_general_ledger_Jan2023-Mar2026.xlsx       QuickBooks-style general ledger, every account
  qb_trial_balance_2025-12-31.xlsx             QuickBooks-style trial balance as of the FY2025 year end
  qb_profit_and_loss_by_month_Jan2023-Mar2026.xlsx   monthly P&L, 39 month columns and a total
  balance_sheet_2023-12-31_reviewed.pdf        the outside accountant's balance sheet, in thousands (trap)
  qb_balance_sheet_2024-12-31.xlsx, qb_balance_sheet_2025-12-31.xlsx, qb_balance_sheet_2026-03-31.xlsx
  summit_checking_x3862_Jan2023-Mar2026.csv + summit_checking_x3862_<yyyy-mm>.pdf (one statement per month)
                                               operating account, two versions of the same records
  casco_payroll_x5521_Jan2023-Mar2026.csv + casco_payroll_x5521_<yyyy-mm>.pdf
                                               payroll account, two versions of the same records
  meridian_card_4417_statement_Mar2026.pdf     one card statement
  harborline_term_loan_statement_Jan2023-Mar2026.pdf   the lender's loan statement
  qb_sales_register_Jan2023-Mar2026.xlsx       every invoice and credit memo
Each output folder also holds key.json (the answer key), traps.json and SHA256SUMS.

Balance sheets are not in 06 §3.5's G-US list. They are added because the generic pack's key numbers
(`build/registry-drafts/industries/generic.yaml`: days to collect, days to pay suppliers) and its required records
(P&L and balance sheet) need one dated on each period's last day; without them 12b's V-03 cannot pass on G-US.

The key holds only figures that follow from the registry formulas without a person's choice: sales invoiced, the P&L
lines, gross profit and margin, balance-sheet receivables and payables, days to collect and to pay, closing cash.
Figures that depend on step-7 labels (money out, cash buffer, result after interest) are not keyed; instead every
bank and card line carries its true nature (the ledger account it hits) for the label answers.
"""

from __future__ import annotations

import argparse
import calendar
import csv
import hashlib
import io
import json
import random
import sys
import zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from pdfmini import Document  # noqa: E402

SEED = 20261001
COMPANY = "Harbor & Pine Provisions LLC (synthetic)"
START, END = date(2023, 1, 1), date(2026, 3, 31)
OPENING_DATE = date(2022, 12, 31)
PROFILES = {"full": "g_us", "e2e": "g_us_e2e"}
MISSING_MONTH = (2024, 8)          # payroll account: no statement for August 2024 (full profile only)
FIXED_ZIP_TIME = (2026, 1, 1, 0, 0, 0)
FIXED_CORE_TIME = "2026-01-01T00:00:00Z"

# ------------------------------------------------------------------------------------------------ chart of accounts
# code, name, QuickBooks type, statement section
CHART = [
    ("1000", "Summit Checking x3862", "Bank", "assets"),
    ("1020", "Casco Payroll Checking x5521", "Bank", "assets"),
    ("1200", "Accounts Receivable (A/R)", "Accounts receivable (A/R)", "assets"),
    ("1300", "Inventory Asset", "Other Current Assets", "assets"),
    ("1500", "Equipment", "Fixed Assets", "assets"),
    ("1510", "Accumulated Depreciation", "Fixed Assets", "assets"),
    ("2000", "Accounts Payable (A/P)", "Accounts payable (A/P)", "liabilities"),
    ("2100", "Meridian Card 4417", "Credit Card", "liabilities"),
    ("2300", "Harborline Capital Term Loan", "Long Term Liabilities", "liabilities"),
    ("3000", "Common Units", "Equity", "equity"),
    ("3010", "Additional Paid-in Capital", "Equity", "equity"),
    ("3100", "Retained Earnings", "Equity", "equity"),
    ("4000", "Sales", "Income", "income"),
    ("5000", "Cost of Goods Sold", "Cost of Goods Sold", "cogs"),
    ("6000", "Bank Charges", "Expenses", "expenses"),
    ("6050", "Depreciation Expense", "Expenses", "expenses"),
    ("6110", "Payroll Taxes", "Expenses", "expenses"),
    ("6120", "Wages", "Expenses", "expenses"),
    ("6200", "Rent", "Expenses", "expenses"),
    ("6300", "Utilities", "Expenses", "expenses"),
    ("6400", "Insurance", "Expenses", "expenses"),
    ("6500", "Software and Supplies", "Expenses", "expenses"),
    ("7000", "Interest Expense", "Other Expense", "other_expenses"),
]
NAME = {c: f"{c} {n}" for c, n, _, _ in CHART}
SECTION = {c: s for c, _, _, s in CHART}
PL_CODES = [c for c, _, _, s in CHART if s in ("income", "cogs", "expenses", "other_expenses")]
BS_CODES = [c for c, _, _, s in CHART if s in ("assets", "liabilities", "equity")]

OPENING = {   # 31 Dec 2022, debit positive (the company's position when this ledger starts)
    "1000": 8962118, "1020": 500000, "1200": 3145000, "1300": 2280000, "1500": 18500000, "1510": -3700000,
    "2000": -1432050, "2100": -321580, "2300": -18000000, "3000": -1250000, "3010": -8750000,
}
OPENING["3100"] = -sum(OPENING.values())
assert OPENING["3100"] == 66512   # an opening deficit of $665.12
for _c in PL_CODES:
    OPENING[_c] = 0

CUSTOMERS = ["Bayside Bistro", "Casco Bay Grill", "Old Port Oyster House", "Fore Street Market", "Pine State Catering",
             "Munjoy Hill Deli", "Harbor Fish Market LLC", "Back Cove Kitchen", "Commercial St Smokehouse",
             "Eastern Prom Provisions", "Falmouth Farm Stand", "Deering Oaks Cafe"]
ITEMS = [("Dill Spears 12x32oz (case)", 5400), ("Bread & Butter Chips 12x16oz (case)", 4200),
         ("Spicy Garlic Dills 12x24oz (case)", 4950), ("Pickled Red Onions 12x16oz (case)", 3875),
         ("Bulk Dill Brine 5 gal pail", 2750), ("Half-Sour Pickles 5 gal pail", 9600),
         ("Wild Blueberry Preserves 12x10oz (case)", 5820), ("Pickled Beets 12x16oz (case)", 4440),
         ("Dilly Beans 12x16oz (case)", 4685)]
VENDORS = ["Coastal Packaging Co.", "Atlantic Produce Supply", "Maine Brine & Spice", "Northeast Glass Jar Co.",
           "Kennebec Cucumber Farms", "Downeast Label & Print"]
CARD_MERCHANTS = [("INTUIT *QUICKBOOKS ONLINE", 8500, 8500), ("STAPLES 00412 PORTLAND ME", 2400, 14800),
                  ("SHELL OIL 57441 SOUTH PORTLAND", 4200, 9800), ("ULINE *SHIP SUPPLIES", 6500, 21000)]
LOAN_RATE = Decimal("0.0675")
LOAN_PAYMENT = 410000
INVOICES_PER_MONTH = {2023: 7, 2024: 8, 2025: 8, 2026: 8}
PRICE_UP = {2023: Decimal("1"), 2024: Decimal("1.03"), 2025: Decimal("1.0609"), 2026: Decimal("1.0609")}
COGS_PCT = {2023: (3400, 3700), 2024: (3800, 4100), 2025: (4250, 4500), 2026: (4400, 4600)}   # basis points
PAY_LAG = {2023: (15, 45), 2024: (20, 55), 2025: (25, 70), 2026: (25, 70)}
WAGES = {2023: (900000, 1100000), 2024: (936000, 1144000), 2025: (973000, 1190000), 2026: (973000, 1190000)}


def money(cents: int) -> str:
    """1234567 -> '12,345.67' (no sign)."""
    c = abs(cents)
    return f"{c // 100:,}.{c % 100:02d}"


def signed(cents: int) -> str:
    return ("-" if cents < 0 else "") + money(cents)


def bracket(cents: int) -> str:
    return f"({money(cents)})" if cents < 0 else money(cents)


def plain(cents: int) -> str:
    """Digits only, for CSV: -1234.56."""
    c = abs(cents)
    return ("-" if cents < 0 else "") + f"{c // 100}.{c % 100:02d}"


def dec(cents: int) -> Decimal:
    return Decimal(cents) / 100


def mdy(d: date) -> str:
    return d.strftime("%m/%d/%Y")


def month_iter():
    y, m = START.year, START.month
    while date(y, m, 1) <= END:
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def last_day(y: int, m: int) -> date:
    return date(y, m, calendar.monthrange(y, m)[1])


def biz(d: date, back: bool = False) -> date:
    while d.weekday() >= 5:
        d += timedelta(days=-1 if back else 1)
    return d


MONTHS = list(month_iter())


# ------------------------------------------------------------------------------------------------------ the ledger
class Ledger:
    def __init__(self, rng: random.Random) -> None:
        self.rng = rng
        self.txns: list[dict] = []

    def add(self, d: date, ttype: str, num: str | None, name: str | None, memo: str, lines: list[tuple[str, int]],
            **extra) -> dict:
        assert sum(a for _, a in lines) == 0 and all(a != 0 for _, a in lines), (d, memo, lines)
        assert START <= d <= END, d
        t = {"id": len(self.txns) + 1, "date": d, "type": ttype, "num": num, "name": name, "memo": memo,
             "lines": lines, **extra}
        self.txns.append(t)
        return t

    def pay(self, d, ttype, num, name, memo, dr, cr, amt, **extra):
        return self.add(d, ttype, num, name, memo, [(dr, amt), (cr, -amt)], **extra)


def build(rng: random.Random) -> dict:
    L = Ledger(rng)
    cents = lambda lo, hi: rng.randint(lo, hi)   # noqa: E731

    # ---- invoices and credit memos
    invoices, credit_memos = [], []
    inv_no = 3001
    for y, m in MONTHS:
        days = [d for d in (date(y, m, k) for k in range(1, calendar.monthrange(y, m)[1] + 1)) if d.weekday() < 5]
        for d in sorted(rng.sample(days, INVOICES_PER_MONTH[y])):
            lines = []
            for item, rate in rng.sample(ITEMS, rng.choice([1, 2, 2, 3, 3])):
                qty = rng.randint(50, 130) if rate < 9000 else rng.randint(22, 58)
                price = int((Decimal(rate) * PRICE_UP[y]).quantize(Decimal(1), ROUND_HALF_UP))
                lines.append({"item": item, "qty": qty, "rate": price, "amount": qty * price})
            amt = sum(x["amount"] for x in lines)
            inv = {"no": str(inv_no), "date": d, "customer": rng.choice(CUSTOMERS), "lines": lines, "amount": amt,
                   "terms": 30 if y < 2025 else 45}
            inv_no += 1
            L.pay(d, "Invoice", inv["no"], inv["customer"], "", "1200", "4000", amt, inv=inv["no"])
            invoices.append(inv)
        if m == 6:   # one credit memo a year, damaged cases on an earlier invoice
            prior = [i for i in invoices if i["date"].year == y and i["date"].month <= 5]
            ref = rng.choice(prior)
            d = biz(date(y, 6, 14))
            amt = rng.randint(30000, 60000)
            cm = {"no": f"CM-{y}-01", "date": d, "customer": ref["customer"], "amount": amt, "ref": ref["no"]}
            L.pay(d, "Credit Memo", cm["no"], cm["customer"], f"Damaged cases - Inv {ref['no']}", "4000", "1200", amt)
            credit_memos.append(cm)

    # opening receivables collected in January 2023
    open_ar = [("Casco Bay Grill", 1184000), ("Old Port Oyster House", 962500), ("Fore Street Market", 998500)]
    assert sum(a for _, a in open_ar) == OPENING["1200"]
    for i, (cust, a) in enumerate(open_ar):
        L.pay(biz(date(2023, 1, 6 + 4 * i)), "Payment", None, cust, "Bal fwd 12/31/2022", "1000", "1200", a,
              bank=("1000", f"ACH CREDIT {cust.upper()}"))

    for inv in invoices:
        lo, hi = PAY_LAG[inv["date"].year]
        pd = biz(inv["date"] + timedelta(days=rng.randint(lo, hi)))
        inv["paid"] = pd if pd <= END else None
        if inv["paid"]:
            L.pay(pd, "Payment", None, inv["customer"], f"Inv {inv['no']}", "1000", "1200", inv["amount"],
                  bank=("1000", f"ACH CREDIT {inv['customer'].upper()}"))

    # ---- purchases (stock on account), sized to the month's cost of sales
    month_sales = defaultdict(int)
    for inv in invoices:
        month_sales[(inv["date"].year, inv["date"].month)] += inv["amount"]
    for cm in credit_memos:
        month_sales[(cm["date"].year, cm["date"].month)] -= cm["amount"]
    cogs_pct = {ym: rng.randint(*COGS_PCT[ym[0]]) for ym in MONTHS}
    month_cogs = {ym: int((Decimal(month_sales[ym] * cogs_pct[ym]) / 10000).quantize(Decimal(1), ROUND_HALF_UP))
                  for ym in MONTHS}
    bills, used = [], set()
    for y, m in MONTHS:
        target = month_cogs[(y, m)] * rng.randint(96, 106) // 100
        parts = [rng.randint(25, 40) for _ in range(3)]
        amts = [target * p // sum(parts) for p in parts]
        amts[-1] = target - sum(amts[:-1])
        days = sorted(rng.sample([d for d in (date(y, m, k) for k in range(1, 26)) if d.weekday() < 5], 3))
        for d, amt in zip(days, amts):
            while (n := rng.randint(7001, 9899)) in used:
                pass
            used.add(n)
            v = rng.choice(VENDORS)
            b = {"num": f"INV-{n}", "date": d, "vendor": v, "amount": amt}
            L.pay(d, "Bill", b["num"], v, f"PO {rng.randint(4100, 4899)}", "1300", "2000", amt)
            bills.append(b)
    open_ap = [("Coastal Packaging Co.", 612000), ("Maine Brine & Spice", 820050)]
    assert sum(a for _, a in open_ap) == -OPENING["2000"]
    for i, (v, a) in enumerate(open_ap):
        L.pay(biz(date(2023, 1, 10 + 7 * i)), "Bill Payment", None, v, "Bal fwd 12/31/2022", "2000", "1000", a,
              bank=("1000", f"ACH DEBIT {v.upper().rstrip('.')}"))
    for b in bills:
        pd = biz(b["date"] + timedelta(days=rng.randint(12, 40)))
        b["paid"] = pd if pd <= END else None
        if b["paid"]:
            L.pay(pd, "Bill Payment", None, b["vendor"], b["num"], "2000", "1000", b["amount"],
                  bank=("1000", f"ACH DEBIT {b['vendor'].upper().rstrip('.')}"))

    # ---- card: charges in the month, the month-end balance paid in full on the 18th of the next month
    card_charges = []
    for y, m in MONTHS:
        picks = [CARD_MERCHANTS[0]] + rng.sample(CARD_MERCHANTS[1:], rng.randint(1, 3))
        if m % 2 == 0:
            picks.append(("PORTLAND WATER DISTRICT", 18000, 32000))
        for merchant, lo, hi in picks:
            d = date(y, m, rng.randint(2, 27))
            amt = cents(lo, hi)
            acct = "6300" if "WATER" in merchant else "6500"
            t = L.pay(d, "Expense", None, merchant.title(), merchant, acct, "2100", amt,
                      card=merchant, post=min(d + timedelta(days=rng.randint(1, 2)), last_day(y, m)))
            card_charges.append(t)
    card_bal = -OPENING["2100"]
    for y, m in MONTHS:
        pd = biz(date(y, m, 18))
        L.pay(pd, "Credit Card Payment", None, "Meridian Bank", "Payment - Card 4417", "2100", "1000", card_bal,
              bank=("1000", "MERIDIAN BANK CARD PMT 4417"), card="PAYMENT - THANK YOU", post=pd)
        card_bal = sum(t["lines"][0][1] for t in card_charges if (t["date"].year, t["date"].month) == (y, m))

    # ---- monthly entries
    loan_bal = -OPENING["2300"]
    loan_rows = []
    for y, m in MONTHS:
        ld = last_day(y, m)
        mn = calendar.month_name[m]
        L.pay(biz(date(y, m, 1)), "Expense", None, "Wharf Street Properties LLC", f"{mn} rent - 418 Wharf St",
              "6200", "1000", 425000 if y == 2023 else 445000, bank=("1000", "ACH DEBIT WHARF STREET PROPERTIES"))
        L.pay(biz(date(y, m, rng.randint(10, 14))), "Expense", None, "Central Maine Power", f"Electric {mn[:3]}",
              "6300", "1000", cents(60000, 115000), bank=("1000", "CENTRAL MAINE POWER ACH"))
        L.pay(biz(ld, back=True), "Expense", None, "Summit National Bank", "Monthly service fee", "6000", "1000",
              cents(1500, 4500), bank=("1000", "MONTHLY SERVICE FEE"))
        if m in (1, 4, 7, 10):
            L.pay(biz(date(y, m, 5)), "Expense", None, "Acadia Mutual Insurance", f"Q{(m + 2) // 3} premium",
                  "6400", "1000", 240000 if y < 2025 else 262000, bank=("1000", "ACADIA MUTUAL INS PREM"))
        # loan: interest on the outstanding principal, exact to the cent (half up), paid on the 25th
        interest = int((Decimal(loan_bal) * LOAN_RATE / 12).quantize(Decimal(1), ROUND_HALF_UP))
        principal = LOAN_PAYMENT - interest
        loan_bal -= principal
        pd = biz(date(y, m, 25))
        L.add(pd, "Check", None, "Harborline Capital", "Loan payment 0042",
              [("2300", principal), ("7000", interest), ("1000", -LOAN_PAYMENT)],
              bank=("1000", "HARBORLINE CAPITAL LOAN PMT 0042"))
        loan_rows.append({"date": pd, "interest": interest, "principal": principal, "payment": LOAN_PAYMENT,
                          "balance": loan_bal})
        # payroll: wages twice a month and the month's payroll tax, each funded the day before by a transfer rounded
        # up to the next $1,000; what builds up above $5,000 is swept back at each quarter end
        up = lambda c: -(-c // 100000) * 100000   # noqa: E731
        for pday in (biz(date(y, m, 15), back=True), biz(ld, back=True)):
            w = cents(*WAGES[y])
            tday = biz(pday - timedelta(days=1), back=True)
            L.pay(tday, "Transfer", None, None, "Transfer to payroll", "1020", "1000", up(w),
                  bank=("1000", "ONLINE TRANSFER TO CHK x5521"), bank2=("1020", "ONLINE TRANSFER FROM CHK x3862"))
            L.pay(pday, "Expense", None, "ADP", f"Payroll {mdy(pday)}", "6120", "1020", w,
                  bank=("1020", "ADP WAGE PAY"))
        tax = cents(138000, 168000)
        tax_day = biz(date(y, m, 20))
        L.pay(biz(tax_day - timedelta(days=1), back=True), "Transfer", None, None, "Transfer to payroll", "1020",
              "1000", up(tax), bank=("1000", "ONLINE TRANSFER TO CHK x5521"),
              bank2=("1020", "ONLINE TRANSFER FROM CHK x3862"))
        L.pay(tax_day, "Expense", None, "ADP", f"Payroll taxes {m:02d}/{y}", "6110", "1020", tax,
              bank=("1020", "ADP TAX"))
        if m % 3 == 0:
            surplus = OPENING["1020"] + sum(a for t in L.txns for acct, a in t["lines"] if acct == "1020") - 500000
            if surplus > 0:
                L.pay(biz(ld, back=True), "Transfer", None, None, "Sweep to operating", "1000", "1020", surplus,
                      bank=("1020", "ONLINE TRANSFER TO CHK x3862"),
                      bank2=("1000", "ONLINE TRANSFER FROM CHK x5521"))
        # month-end journals
        L.pay(ld, "Journal Entry", None, None, f"Monthly COGS - {mn} {y}", "5000", "1300", month_cogs[(y, m)])
        L.pay(ld, "Journal Entry", None, None, "Depreciation - equipment", "6050", "1510", 154167)

    # journal numbers in date order
    je = 1
    for t in sorted(L.txns, key=lambda t: (t["date"], t["id"])):
        if t["type"] == "Journal Entry":
            t["num"] = f"JE-{je:03d}"
            je += 1
    return {"ledger": L, "invoices": invoices, "credit_memos": credit_memos, "bills": bills, "loan_rows": loan_rows,
            "cogs_pct": cogs_pct}


# ------------------------------------------------------------------------------------------- balances and checks
def balances(txns: list[dict]):
    ordered = sorted(txns, key=lambda t: (t["date"], t["id"]))

    def at(d: date) -> dict[str, int]:
        bal = dict(OPENING)
        for t in ordered:
            if t["date"] > d:
                break
            for a, amt in t["lines"]:
                bal[a] += amt
        return bal

    def activity(a: date, b: date) -> dict[str, int]:
        act = defaultdict(int)
        for t in ordered:
            if a <= t["date"] <= b:
                for acct, amt in t["lines"]:
                    act[acct] += amt
        return act

    return ordered, at, activity


# ---------------------------------------------------------------------------------------------------- xlsx output
def save_xlsx(wb, path: Path) -> None:
    buf = io.BytesIO()
    wb.save(buf)
    src = zipfile.ZipFile(io.BytesIO(buf.getvalue()))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename == "docProps/core.xml":
                text = data.decode("utf-8")
                for tag in ("dcterms:created", "dcterms:modified"):
                    i = text.find(f"<{tag}")
                    if i >= 0:
                        j = text.find(">", i) + 1
                        k = text.find(f"</{tag}>", j)
                        text = text[:j] + FIXED_CORE_TIME + text[k:]
                data = text.encode("utf-8")
            zi = zipfile.ZipInfo(info.filename, date_time=FIXED_ZIP_TIME)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o600 << 16
            z.writestr(zi, data)
    path.write_bytes(out.getvalue())


def write_all(profile: str, out_dir: Path) -> None:
    import openpyxl
    from openpyxl.styles import Alignment, Font

    rng = random.Random(SEED)
    world = build(rng)
    L = world["ledger"]
    ordered, bal_at, activity = balances(L.txns)
    BOLD = Font(bold=True)
    AMT = "#,##0.00;-#,##0.00"
    PAREN = "#,##0.00;(#,##0.00)"
    out_dir.mkdir(parents=True, exist_ok=True)
    traps: list[dict] = []
    key_files: dict[str, dict] = {}
    missing = MISSING_MONTH if profile == "full" else None

    # realism guards (the ledger must look like a working business)
    for code in ("1000", "1020", "1300"):
        run = OPENING[code]
        low = run
        for t in ordered:
            for a, amt in t["lines"]:
                if a == code:
                    run += amt
            low = min(low, run)
        assert low > 0, (code, low)
    final = bal_at(END)
    assert sum(final.values()) == 0

    def header(ws, title: str, span: str) -> None:
        for r, text in enumerate((COMPANY, title, span), 1):
            ws.cell(row=r, column=1, value=text).font = BOLD

    # ======================================================= general ledger (QuickBooks style)
    gl = "qb_general_ledger_Jan2023-Mar2026.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "General Ledger"
    header(ws, "General Ledger", "January 1, 2023 - March 31, 2026")
    cols = ["", "Date", "Transaction Type", "Num", "Name", "Memo/Description", "Split", "Amount", "Balance"]
    for i, h in enumerate(cols, 1):
        if h:
            ws.cell(row=5, column=i, value=h).font = BOLD
    r = 6
    grand = 0
    per_acct = defaultdict(list)
    for t in ordered:
        for a, amt in t["lines"]:
            others = [x for x, _ in t["lines"] if x != a]
            split = NAME[others[0]] if len(others) == 1 else "-Split-"
            per_acct[a].append((t, amt, split))
    gl_rows = 0
    for code, *_ in CHART:
        ws.cell(row=r, column=1, value=NAME[code]).font = BOLD
        r += 1
        run = OPENING[code]
        ws.cell(row=r, column=1, value="Beginning Balance")
        ws.cell(row=r, column=9, value=dec(run)).number_format = AMT
        r += 1
        for t, amt, split in per_acct[code]:
            run += amt
            ws.cell(row=r, column=2, value=datetime(t["date"].year, t["date"].month, t["date"].day)
                    ).number_format = "mm/dd/yyyy"
            ws.cell(row=r, column=3, value=t["type"])
            ws.cell(row=r, column=4, value=t["num"])
            ws.cell(row=r, column=5, value=t["name"])
            ws.cell(row=r, column=6, value=t["memo"] or None)
            ws.cell(row=r, column=7, value=split)
            ws.cell(row=r, column=8, value=dec(amt)).number_format = AMT
            ws.cell(row=r, column=9, value=dec(run)).number_format = AMT
            r += 1
            gl_rows += 1
        act = run - OPENING[code]
        grand += act
        ws.cell(row=r, column=1, value=f"Total for {NAME[code]}").font = BOLD
        ws.cell(row=r, column=8, value=dec(act)).number_format = AMT
        ws.cell(row=r, column=9, value=dec(run)).number_format = AMT
        r += 2
    assert grand == 0
    ws.cell(row=r, column=1, value="TOTAL").font = BOLD
    ws.cell(row=r, column=8, value=dec(grand)).number_format = AMT
    r += 2
    ws.cell(row=r, column=1, value="Accrual Basis Thursday, April 9, 2026 10:12 AM GMT-04:00")
    ws.column_dimensions["E"].width = 30
    ws.column_dimensions["F"].width = 34
    save_xlsx(wb, out_dir / gl)
    key_files[gl] = {"doc_type": "general_ledger", "records": gl_rows, "accounts": len(CHART), "grand_total": "0.00"}

    # ======================================================= trial balance as of 2025-12-31
    tb = "qb_trial_balance_2025-12-31.xlsx"
    tb_date = date(2025, 12, 31)
    bal = bal_at(tb_date)
    fy_act = activity(date(2025, 1, 1), tb_date)
    tb_lines = {}
    for code, *_ in CHART:
        if code in PL_CODES:
            v = fy_act[code]
        elif code == "3100":   # retained earnings = everything before FY2025 that is not a balance-sheet account
            v = bal["3100"] + sum(bal[c] - fy_act[c] for c in PL_CODES)
        else:
            v = bal[code]
        tb_lines[code] = v
    assert sum(tb_lines.values()) == 0
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Trial Balance"
    header(ws, "Trial Balance", "As of December 31, 2025")
    ws.cell(row=5, column=2, value="Debit").font = BOLD
    ws.cell(row=5, column=3, value="Credit").font = BOLD
    r = 6
    tdr = tcr = 0
    for code, *_ in CHART:
        v = tb_lines[code]
        if v == 0:
            continue
        ws.cell(row=r, column=1, value=NAME[code])
        col = 2 if v > 0 else 3
        ws.cell(row=r, column=col, value=dec(abs(v))).number_format = "#,##0.00"
        tdr += max(v, 0)
        tcr += max(-v, 0)
        r += 1
    ws.cell(row=r, column=1, value="TOTAL").font = BOLD
    ws.cell(row=r, column=2, value=dec(tdr)).number_format = "#,##0.00"
    ws.cell(row=r, column=3, value=dec(tcr)).number_format = "#,##0.00"
    ws.column_dimensions["A"].width = 38
    save_xlsx(wb, out_dir / tb)
    key_files[tb] = {"doc_type": "trial_balance", "as_at": tb_date.isoformat(), "total_debit": plain(tdr),
                     "total_credit": plain(tcr),
                     "lines": {NAME[c]: plain(v) for c, v in tb_lines.items() if v != 0}}

    # ======================================================= P&L by month
    pl = "qb_profit_and_loss_by_month_Jan2023-Mar2026.xlsx"
    monthly = {c: [] for c in PL_CODES}
    for y, m in MONTHS:
        act = activity(date(y, m, 1), last_day(y, m))
        for c in PL_CODES:
            monthly[c].append(-act[c] if SECTION[c] == "income" else act[c])   # natural sign

    def vec(codes):
        return [sum(monthly[c][i] for c in codes) for i in range(len(MONTHS))]

    inc, cogs = vec(["4000"]), vec(["5000"])
    gp = [a - b for a, b in zip(inc, cogs)]
    exp_codes = [c for c in PL_CODES if SECTION[c] == "expenses"]
    exp = vec(exp_codes)
    noi = [a - b for a, b in zip(gp, exp)]
    oexp = vec(["7000"])
    ni = [a - b for a, b in zip(noi, oexp)]
    rows = [("Income", None, "head"), ("   4000 Sales", monthly["4000"], "leaf"), ("Total Income", inc, "total"),
            ("Cost of Goods Sold", None, "head"), ("   5000 Cost of Goods Sold", monthly["5000"], "leaf"),
            ("Total Cost of Goods Sold", cogs, "total"), ("Gross Profit", gp, "total"), ("Expenses", None, "head")]
    rows += [(f"   {NAME[c]}", monthly[c], "leaf") for c in exp_codes]
    rows += [("Total Expenses", exp, "total"), ("Net Operating Income", noi, "total"),
             ("Other Expenses", None, "head"), ("   7000 Interest Expense", monthly["7000"], "leaf"),
             ("Total Other Expenses", oexp, "total"), ("Net Other Income", [-x for x in oexp], "total"),
             ("Net Income", ni, "total")]
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Profit and Loss"
    header(ws, "Profit and Loss", "January 2023 - March 2026")
    labels = [f"{calendar.month_abbr[m]} {y}" for y, m in MONTHS] + ["Total"]
    for i, h in enumerate(labels, 2):
        c = ws.cell(row=5, column=i, value=h)
        c.font = BOLD
        c.alignment = Alignment(horizontal="right")
    r = 6
    for lab, v, kind in rows:
        ws.cell(row=r, column=1, value=lab).font = Font(bold=(kind != "leaf"))
        if v is not None:
            for i, x in enumerate(list(v) + [sum(v)]):
                if x != 0:
                    c = ws.cell(row=r, column=i + 2, value=dec(x))
                    c.number_format = PAREN     # trap: negative figures print in brackets
                    if kind == "total":
                        c.font = BOLD
        r += 1
    r += 1
    ws.cell(row=r, column=1, value="Accrual Basis Thursday, April 9, 2026 10:14 AM GMT-04:00")
    ws.column_dimensions["A"].width = 38
    save_xlsx(wb, out_dir / pl)
    neg_cells = sum(1 for _, v, _ in rows if v for x in v if x < 0)
    traps.append({"id": "bracket_negatives", "file": pl,
                  "what": f"{neg_cells} negative monthly figures print in brackets (format #,##0.00;(#,##0.00)); "
                          "the balance sheets print negatives the same way",
                  "expect": "read as negative values; the printed brackets kept as printed"})
    key_files[pl] = {"doc_type": "profit_and_loss", "months": [f"M{y}-{m:02d}" for y, m in MONTHS],
                     "net_income_by_month": [plain(x) for x in ni], "net_income_total": plain(sum(ni)),
                     "leaf_lines": {lab.strip(): [plain(x) for x in v] for lab, v, kind in rows if kind == "leaf"}}

    # ======================================================= balance sheets
    def bs_lines(d: date) -> list[tuple[str, str, int]]:
        """(section, label, natural amount) at date d, QuickBooks layout; Net Income = the fiscal year to date."""
        b = bal_at(d)
        fy0 = date(d.year, 1, 1)
        ytd = activity(fy0, d)
        ni_ytd = -sum(ytd[c] for c in PL_CODES)
        re = -b["3100"] + (-sum(b[c] for c in PL_CODES)) - ni_ytd
        out = []
        for code in BS_CODES:
            sec = SECTION[code]
            v = b[code] if sec == "assets" else -b[code]
            if code == "3100":
                v = re
            out.append((sec, NAME[code], v))
        out.append(("equity", "Net Income", ni_ytd))
        return out

    BS_TOT = {}
    PAR_LABEL = "Common Units, $0.01 par value; 2,000,000 units authorized; 1,250,000 units issued and outstanding"

    for d in (date(2024, 12, 31), date(2025, 12, 31), date(2026, 3, 31)):
        name = f"qb_balance_sheet_{d.isoformat()}.xlsx"
        lines = bs_lines(d)
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Balance Sheet"
        header(ws, "Balance Sheet", f"As of {d.strftime('%B')} {d.day}, {d.year}")
        ws.cell(row=5, column=2, value="Total").font = BOLD
        r = 6
        tot = {}
        for sec, title in (("assets", "ASSETS"), ("liabilities", "LIABILITIES"), ("equity", "EQUITY")):
            ws.cell(row=r, column=1, value=title).font = BOLD
            r += 1
            s = 0
            for sec2, lab, v in lines:
                if sec2 != sec:
                    continue
                label = PAR_LABEL if lab == NAME["3000"] else f"   {lab}"
                ws.cell(row=r, column=1, value=label)
                ws.cell(row=r, column=2, value=dec(v)).number_format = PAREN
                s += v
                r += 1
            tot[sec] = s
            ws.cell(row=r, column=1, value=f"Total {title.title()}").font = BOLD
            ws.cell(row=r, column=2, value=dec(s)).number_format = PAREN
            r += 1
            if sec == "equity":
                ws.cell(row=r, column=1, value="TOTAL LIABILITIES AND EQUITY").font = BOLD
                ws.cell(row=r, column=2, value=dec(tot["liabilities"] + s)).number_format = PAREN
                r += 1
            r += 1
        assert tot["assets"] == tot["liabilities"] + tot["equity"]
        ws.column_dimensions["A"].width = 60
        save_xlsx(wb, out_dir / name)
        BS_TOT[d] = {lab: v for _, lab, v in lines}
        key_files[name] = {"doc_type": "balance_sheet", "as_at": d.isoformat(), "scale": "1",
                           "lines": {lab: plain(v) for _, lab, v in lines},
                           "total_assets": plain(tot["assets"]), "total_liabilities": plain(tot["liabilities"]),
                           "total_equity": plain(tot["equity"])}

    # FY2023: the outside accountant's reviewed balance sheet, in thousands (trap), with the par-value line
    d = date(2023, 12, 31)
    name = "balance_sheet_2023-12-31_reviewed.pdf"
    lines = bs_lines(d)
    k = lambda v: int((Decimal(v) / 100000).quantize(Decimal(1), ROUND_HALF_UP))   # noqa: E731  cents -> $000
    printed = [(sec, lab, k(v)) for sec, lab, v in lines]
    # the accountant shows earnings as one Retained earnings line and casts the statement from the rounded lines
    eq_other = sum(v for sec, lab, v in printed if sec == "equity" and lab not in (NAME["3100"], "Net Income"))
    assets_k = sum(v for sec, _, v in printed if sec == "assets")
    liab_k = sum(v for sec, _, v in printed if sec == "liabilities")
    re_k = assets_k - liab_k - eq_other
    true_re = sum(v for sec, lab, v in lines if lab in (NAME["3100"], "Net Income"))
    assert abs(re_k * 100000 - true_re) <= 300000, (re_k, true_re)
    label_of = {NAME["1000"]: "Cash - operating account", NAME["1020"]: "Cash - payroll account",
                NAME["1200"]: "Accounts receivable", NAME["1300"]: "Inventory", NAME["1500"]: "Equipment",
                NAME["1510"]: "Less accumulated depreciation", NAME["2000"]: "Accounts payable",
                NAME["2100"]: "Credit card payable", NAME["2300"]: "Term loan payable",
                NAME["3000"]: PAR_LABEL.replace("Common Units", "Common units"),
                NAME["3010"]: "Additional paid-in capital"}
    sheet = [(sec, label_of[lab], v) for sec, lab, v in printed if lab in label_of]
    sheet.append(("equity", "Retained earnings", re_k))
    doc = Document("Balance Sheet December 31, 2023")
    p = doc.page()
    p.text(72, 740, "HARBOR & PINE PROVISIONS LLC (SYNTHETIC)", "F2", 12)
    p.text(72, 724, "Balance Sheet", "F2", 11)
    p.text(72, 710, "December 31, 2023", "F1", 10)
    p.text(72, 696, "(In thousands of US dollars, except unit data)", "F1", 9)
    p.text(72, 682, "See Independent Accountant's Review Report - Bayview CPA Group (synthetic)", "F1", 8)
    p.right(540, 660, "2023", 9)
    y = 640
    tot_k = {}
    for sec, title in (("assets", "ASSETS"), ("liabilities", "LIABILITIES"), ("equity", "MEMBERS' EQUITY")):
        p.text(72, y, title, "F2", 9)
        y -= 14
        s = 0
        for sec2, lab, v in sheet:
            if sec2 == sec:
                if len(lab) > 70:
                    p.text(84, y, lab[:lab.index(";") + 1], "F1", 8)
                    y -= 11
                    p.text(96, y, lab[lab.index(";") + 2:], "F1", 8)
                else:
                    p.text(84, y, lab, "F1", 9)
                p.right(540, y, bracket(v * 100)[:-3] if v >= 0 else f"({money(-v * 100)[:-3]})", 9)
                s += v
                y -= 13
        tot_k[sec] = s
        p.line(470, y + 9, 540, y + 9)
        label = {"assets": "Total assets", "liabilities": "Total liabilities", "equity": "Total members' equity"}[sec]
        p.text(72, y, label, "F2", 9)
        p.right(540, y, f"{s:,}", 9)
        y -= 20
    assert tot_k["assets"] == tot_k["liabilities"] + tot_k["equity"]
    p.text(72, y, "Total liabilities and members' equity", "F2", 9)
    p.right(540, y, f"{tot_k['liabilities'] + tot_k['equity']:,}", 9)
    p.text(72, 60, "The accompanying notes are an integral part of these financial statements.", "F1", 8)
    doc.save(out_dir / name)
    BS_TOT[d] = {lab: v * 100000 for _, lab, v in sheet}
    key_files[name] = {"doc_type": "balance_sheet", "as_at": d.isoformat(), "scale": "1000",
                       "lines": {lab: plain(v * 100000) for _, lab, v in sheet},
                       "printed_lines": {lab: str(v) for _, lab, v in sheet},
                       "total_assets": plain(tot_k["assets"] * 100000),
                       "total_liabilities": plain(tot_k["liabilities"] * 100000),
                       "total_equity": plain(tot_k["equity"] * 100000),
                       "note": "Printed in thousands and rounded by the accountant; the key is the printed figure "
                               "times 1,000, so it differs from the ledger by rounding (never adjusted here)."}
    traps.append({"id": "thousands_scaled_statement", "file": name,
                  "what": "the whole statement is printed in thousands of US dollars ('In thousands of US dollars, "
                          "except unit data'); every amount must be multiplied by 1,000",
                  "expect": "values = printed x 1,000; a reader that drops the scale fails the cross-checks against "
                            "the ledger and bank balances"})
    traps.append({"id": "par_value_line", "file": name,
                  "what": "the equity line 'Common units, $0.01 par value; 2,000,000 units authorized; 1,250,000 "
                          "units issued and outstanding' prints its amount as 13 (thousands): the label holds "
                          "three other numbers and the amount is tiny (the Crown Crafts pattern, 06 G-US-03)",
                  "expect": "amount 13,000.00; never 0.01, 2,000,000 or 1,250,000; line footing holds only with "
                            "the right value. The QuickBooks balance sheets carry the same label at full value"})

    # ======================================================= bank accounts: CSV and PDF twins
    bank_lines = {"1000": [], "1020": []}
    for t in ordered:
        for slot in ("bank", "bank2"):
            if slot in t:
                acct, desc = t[slot]
                amt = dict(t["lines"]).get(acct) if len([1 for a, _ in t["lines"] if a == acct]) == 1 else None
                assert amt is not None
                nature = [NAME[a] for a, _ in t["lines"] if a != acct]
                bank_lines[acct].append({"date": t["date"], "desc": desc, "amount": amt, "txn": t["id"],
                                         "nature": nature[0] if len(nature) == 1 else " + ".join(nature)})
    banks = {"1000": ("summit_checking_x3862_Jan2023-Mar2026", "Summit National Bank (synthetic)",
                      "Business Checking", "XXXXXX3862"),
             "1020": ("casco_payroll_x5521_Jan2023-Mar2026", "Casco Federal Savings (synthetic)",
                      "Business Payroll Checking", "XXXXXX5521")}
    closing_by_month = {}
    for acct, (stem, bank_name, product, masked) in banks.items():
        run = OPENING[acct]
        rows = []
        for ln in bank_lines[acct]:
            run += ln["amount"]
            rows.append({**ln, "balance": run})
        assert run == final[acct]
        skip = (lambda r: (r["date"].year, r["date"].month) == missing) if (missing and acct == "1020") else \
            (lambda r: False)
        kept = [r for r in rows if not skip(r)]
        # CSV: the bank's download
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(["Posting Date", "Description", "Amount", "Running Balance"])
        for r in kept:
            w.writerow([mdy(r["date"]), r["desc"], plain(r["amount"]), plain(r["balance"])])
        (out_dir / f"{stem}.csv").write_bytes(buf.getvalue().encode("utf-8"))
        # PDF: one statement file per month, as a bank sends them (owner, 2026-12-01: a file of 39 statements joined
        # together cannot be described by a reading plan, whose period line and balances are one per file)
        pdf_stem = stem.rsplit("_", 1)[0]
        pdf_names = []
        for y, m in MONTHS:
            if acct == "1020" and missing == (y, m):
                continue
            doc = Document(f"{bank_name} {product} statement {calendar.month_name[m]} {y}")
            mrows = [r for r in rows if (r["date"].year, r["date"].month) == (y, m)]
            opening = (mrows[0]["balance"] - mrows[0]["amount"]) if mrows else None
            if opening is None:
                prev = [r for r in rows if r["date"] < date(y, m, 1)]
                opening = prev[-1]["balance"] if prev else OPENING[acct]
            closing = mrows[-1]["balance"] if mrows else opening
            closing_by_month[(acct, y, m)] = closing
            dep = [r["amount"] for r in mrows if r["amount"] > 0]
            wd = [-r["amount"] for r in mrows if r["amount"] < 0]
            per_page = 40
            chunks = [mrows[i:i + per_page] for i in range(0, len(mrows), per_page)] or [[]]
            for ci, chunk in enumerate(chunks):
                p = doc.page()
                p.text(54, 750, bank_name.upper(), "F2", 11)
                p.text(54, 736, f"{product}  Account {masked}", "F1", 9)
                p.text(54, 724, COMPANY.upper(), "F1", 9)
                p.text(54, 712, "418 WHARF ST, PORTLAND ME 04101", "F1", 9)
                p.text(360, 736, f"Statement period {mdy(date(y, m, 1))} - {mdy(last_day(y, m))}", "F1", 9)
                p.text(360, 724, f"Page {ci + 1} of {len(chunks)}", "F1", 9)
                yy = 690
                if ci == 0:
                    for lab, v in (("Beginning balance", opening), (f"Deposits and other credits ({len(dep)})",
                                                                    sum(dep)),
                                   (f"Withdrawals and other debits ({len(wd)})", -sum(wd)),
                                   ("Ending balance", closing)):
                        p.text(54, yy, lab, "F1", 9)
                        p.right(300, yy, signed(v), 9)
                        yy -= 12
                    yy -= 8
                p.text(54, yy, "Date", "F2", 9)
                p.text(100, yy, "Description", "F2", 9)
                p.text(370, yy, "Withdrawals", "F2", 9)
                p.text(450, yy, "Deposits", "F2", 9)
                p.text(520, yy, "Balance", "F2", 9)
                yy -= 14
                for r in chunk:
                    p.text(54, yy, r["date"].strftime("%m/%d"), "F3", 8)
                    p.text(100, yy, r["desc"], "F1", 8)
                    if r["amount"] < 0:
                        p.right(430, yy, money(r["amount"]), 8)
                    else:
                        p.right(500, yy, money(r["amount"]), 8)
                    p.right(570, yy, signed(r["balance"]), 8)
                    yy -= 13
                if ci == len(chunks) - 1:
                    p.text(54, yy - 6, f"Ending balance on {mdy(last_day(y, m))}", "F2", 9)
                    p.right(570, yy - 6, signed(closing), 9)
            name = f"{pdf_stem}_{y}-{m:02d}.pdf"
            doc.save(out_dir / name)
            pdf_names.append(name)
            key_files[name] = {"doc_type": "bank_statement", "account": masked, "bank": bank_name,
                               "opening_balance": plain(opening), "opening_date": date(y, m, 1).isoformat(),
                               "closing_balance": plain(closing), "closing_date": last_day(y, m).isoformat(),
                               "lines": len(mrows), "twin": f"{stem}.csv"}
        key_files[f"{stem}.csv"] = {"doc_type": "bank_statement", "account": masked, "bank": bank_name,
                                    "opening_balance": plain(OPENING[acct]), "opening_date": START.isoformat(),
                                    "closing_balance": plain(final[acct]), "closing_date": END.isoformat(),
                                    "lines": len(kept), "twins": pdf_names}
        if acct == "1020" and missing:
            gone = [r for r in rows if skip(r)]
            before = [r for r in rows if r["date"] < date(missing[0], missing[1], 1)][-1]["balance"]
            after = gone[-1]["balance"]
            assert before != after
            key_files[f"{stem}.csv"]["missing_month"] = f"M{missing[0]}-{missing[1]:02d}"
            traps.append({"id": "missing_month", "file": f"{stem}.csv and the monthly {pdf_stem}_<yyyy-mm>.pdf",
                          "what": f"no statement and no download rows for {calendar.month_name[missing[1]]} "
                                  f"{missing[0]} ({len(gone)} lines, {money(sum(-r['amount'] for r in gone if r['amount'] < 0))} "
                                  f"out); {calendar.month_name[missing[1] - 1]} closes at {money(before)} and the next statement opens at "
                                  f"{money(after)}",
                          "expect": "a gap question for the missing month (switched off in the e2e profile)"})

    # ======================================================= card statement, March 2026
    card = "meridian_card_4417_statement_Mar2026.pdf"
    feb_end = bal_at(date(2026, 2, 28))["2100"]
    mar = [t for t in ordered if "card" in t and (t["date"].year, t["date"].month) == (2026, 3)]
    pay = [t for t in mar if t["type"] == "Credit Card Payment"]
    buys = [t for t in mar if t["type"] != "Credit Card Payment"]
    prev_bal, new_bal = -feb_end, -bal_at(date(2026, 3, 31))["2100"]
    pay_total = sum(t["lines"][0][1] for t in pay)
    buy_total = sum(t["lines"][0][1] for t in buys)
    assert prev_bal - pay_total + buy_total == new_bal
    doc = Document("Meridian Bank card statement March 2026")
    p = doc.page()
    p.text(54, 750, "MERIDIAN BANK (SYNTHETIC)  BUSINESS CARD", "F2", 11)
    p.text(54, 736, f"{COMPANY.upper()}", "F1", 9)
    p.text(54, 724, "Account ending in 4417", "F1", 9)
    p.text(360, 736, "Statement closing date 03/31/2026", "F1", 9)
    p.text(360, 724, "Billing period 03/01/2026 - 03/31/2026", "F1", 9)
    yy = 696
    for lab, v in (("Previous balance", prev_bal), ("Payments and credits", -pay_total), ("Purchases", buy_total),
                   ("New balance", new_bal)):
        p.text(54, yy, lab, "F1", 9)
        p.right(300, yy, signed(v), 9)
        yy -= 12
    p.text(360, 696, "Payment due date 04/18/2026", "F1", 9)
    yy -= 10
    for x, h in ((54, "Trans date"), (120, "Post date"), (190, "Description"), (520, "Amount")):
        p.text(x, yy, h, "F2", 9)
    yy -= 14
    card_rows = []
    for t in sorted(mar, key=lambda t: (t["post"], t["id"])):
        amt = t["lines"][0][1]
        shown = -amt if t["type"] == "Credit Card Payment" else amt
        p.text(54, yy, t["date"].strftime("%m/%d"), "F3", 8)
        p.text(120, yy, t["post"].strftime("%m/%d"), "F3", 8)
        p.text(190, yy, t["card"], "F1", 8)
        p.right(570, yy, signed(shown), 8)
        card_rows.append({"date": t["date"].isoformat(), "post": t["post"].isoformat(), "desc": t["card"],
                          "amount": plain(shown), "nature": NAME[t["lines"][0][0]] if shown > 0 else NAME["1000"]})
        yy -= 13
    doc.save(out_dir / card)
    key_files[card] = {"doc_type": "credit_card_statement", "card_last4": "4417", "previous_balance": plain(prev_bal),
                       "new_balance": plain(new_bal), "payments": plain(pay_total), "purchases": plain(buy_total),
                       "lines": card_rows}

    # ======================================================= loan statement
    loan = "harborline_term_loan_statement_Jan2023-Mar2026.pdf"
    doc = Document("Harborline Capital loan statement")
    rows = world["loan_rows"]
    per_page = 42
    for ci in range(0, len(rows), per_page):
        p = doc.page()
        p.text(54, 750, "HARBORLINE CAPITAL (SYNTHETIC)", "F2", 11)
        p.text(54, 736, "Commercial Term Loan - Loan Activity Statement", "F1", 9)
        p.text(54, 724, f"Borrower: {COMPANY}   Loan number 0042   Rate 6.75% fixed", "F1", 9)
        p.text(54, 712, "Statement period 01/01/2023 - 03/31/2026", "F1", 9)
        yy = 688
        for x, h in ((54, "Date"), (120, "Transaction"), (300, "Payment"), (380, "Interest"), (450, "Principal"),
                     (520, "Balance")):
            p.text(x, yy, h, "F2", 9)
        yy -= 14
        if ci == 0:
            p.text(54, yy, mdy(START), "F3", 8)
            p.text(120, yy, "Beginning principal balance", "F1", 8)
            p.right(570, yy, money(-OPENING["2300"]), 8)
            yy -= 13
        for r in rows[ci:ci + per_page]:
            p.text(54, yy, mdy(r["date"]), "F3", 8)
            p.text(120, yy, "Payment received - thank you", "F1", 8)
            p.right(350, yy, money(r["payment"]), 8)
            p.right(430, yy, money(r["interest"]), 8)
            p.right(500, yy, money(r["principal"]), 8)
            p.right(570, yy, money(r["balance"]), 8)
            yy -= 13
        if ci + per_page >= len(rows):
            p.text(54, yy - 6, f"Ending principal balance {mdy(END)}", "F2", 9)
            p.right(570, yy - 6, money(rows[-1]["balance"]), 9)
            p.text(54, yy - 22, "Totals for the period", "F2", 9)
            p.right(350, yy - 22, money(sum(r["payment"] for r in rows)), 8)
            p.right(430, yy - 22, money(sum(r["interest"] for r in rows)), 8)
            p.right(500, yy - 22, money(sum(r["principal"] for r in rows)), 8)
    doc.save(out_dir / loan)
    assert -final["2300"] == rows[-1]["balance"]
    key_files[loan] = {"doc_type": "account_ledger", "opening_principal": plain(-OPENING["2300"]),
                       "closing_principal": plain(rows[-1]["balance"]),
                       "total_payments": plain(sum(r["payment"] for r in rows)),
                       "total_interest": plain(sum(r["interest"] for r in rows)),
                       "total_principal": plain(sum(r["principal"] for r in rows)),
                       "interest_by_fy": {fy: plain(sum(r["interest"] for r in rows if r["date"].year == y))
                                          for fy, y in (("FY2023", 2023), ("FY2024", 2024), ("FY2025", 2025),
                                                        ("FY2026Q1", 2026))}}

    # ======================================================= sales register
    sr = "qb_sales_register_Jan2023-Mar2026.xlsx"
    entries = [{"date": i["date"], "type": "Invoice", "num": i["no"], "name": i["customer"],
                "due": i["date"] + timedelta(days=i["terms"]), "terms": f"Net {i['terms']}", "amount": i["amount"]}
               for i in world["invoices"]]
    entries += [{"date": c["date"], "type": "Credit Memo", "num": c["no"], "name": c["customer"], "due": None,
                 "terms": "", "amount": -c["amount"]} for c in world["credit_memos"]]
    entries.sort(key=lambda e: (e["date"], e["num"]))
    r2 = random.Random(SEED + 1)
    dup_at = r2.choice([i for i, e in enumerate(entries) if e["date"].year == 2025 and e["type"] == "Invoice"])
    dup = entries[dup_at]
    stray_after = r2.choice([i for i, e in enumerate(entries) if e["date"].year == 2024 and e["date"].month == 9])
    stray_amount = entries[stray_after]["amount"]   # a stray copy of the amount just above, in an empty row
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Invoice List"
    header(ws, "Invoices and Credit Memos by Date", "January 1, 2023 - March 31, 2026")
    for i, h in enumerate(["Date", "Transaction Type", "Num", "Customer", "Due Date", "Terms", "Amount"], 1):
        ws.cell(row=5, column=i, value=h).font = BOLD
    r = 6
    year_tot = defaultdict(int)
    printed_rows = 0
    for idx, e in enumerate(entries):
        reps = 2 if idx == dup_at else 1
        for _ in range(reps):
            ws.cell(row=r, column=1, value=datetime(e["date"].year, e["date"].month, e["date"].day)
                    ).number_format = "mm/dd/yyyy"
            ws.cell(row=r, column=2, value=e["type"])
            ws.cell(row=r, column=3, value=e["num"])
            ws.cell(row=r, column=4, value=e["name"])
            if e["due"]:
                ws.cell(row=r, column=5, value=datetime(e["due"].year, e["due"].month, e["due"].day)
                        ).number_format = "mm/dd/yyyy"
            ws.cell(row=r, column=6, value=e["terms"] or None)
            ws.cell(row=r, column=7, value=dec(e["amount"])).number_format = PAREN
            year_tot[e["date"].year] += e["amount"]
            printed_rows += 1
            r += 1
        if idx == stray_after:
            ws.cell(row=r, column=7, value=dec(stray_amount)).number_format = PAREN
            year_tot[e["date"].year] += stray_amount
            r += 1
        nxt = entries[idx + 1]["date"].year if idx + 1 < len(entries) else None
        if nxt != e["date"].year:
            ws.cell(row=r, column=1, value=f"Total {e['date'].year}").font = BOLD
            c = ws.cell(row=r, column=7, value=dec(year_tot[e["date"].year]))
            c.number_format = PAREN
            c.font = BOLD
            r += 2
    ws.cell(row=r, column=1, value="TOTAL").font = BOLD
    c = ws.cell(row=r, column=7, value=dec(sum(year_tot.values())))
    c.number_format = PAREN
    c.font = BOLD
    for col, wdt in (("B", 16), ("D", 28), ("G", 14)):
        ws.column_dimensions[col].width = wdt
    save_xlsx(wb, out_dir / sr)
    true_total = sum(e["amount"] for e in entries)
    key_files[sr] = {"doc_type": "sales_register", "records_true": len(entries), "rows_printed": printed_rows,
                     "true_total": plain(true_total), "printed_grand_total": plain(sum(year_tot.values())),
                     "printed_year_totals": {str(y): plain(v) for y, v in sorted(year_tot.items())},
                     "duplicate_invoice": dup["num"], "stray_value": plain(stray_amount)}
    traps.append({"id": "duplicated_invoice_row", "file": sr,
                  "what": f"invoice {dup['num']} ({mdy(dup['date'])}, {dup['name']}, {money(dup['amount'])}) is "
                          "printed twice in a row; the printed totals include both copies",
                  "expect": "found as a duplicate (same number, date, customer and amount); sales invoiced counts it "
                            "once. Footing alone cannot catch it because the printed totals include it"})
    traps.append({"id": "stray_value_in_sum_range", "file": sr,
                  "what": f"an empty row in September 2024 holds only an amount, {money(stray_amount)} (a copy of the "
                          "row above), and the Total 2024 and TOTAL figures include it",
                  "expect": "line footing fails on Total 2024 and TOTAL by exactly that amount "
                            "(flag stray_value_in_total); it is never read as an invoice"})

    # ======================================================= the answer key
    periods = {"FY2023": (date(2023, 1, 1), date(2023, 12, 31)), "FY2024": (date(2024, 1, 1), date(2024, 12, 31)),
               "FY2025": (date(2025, 1, 1), date(2025, 12, 31)), "FY2026Q1": (date(2026, 1, 1), date(2026, 3, 31))}
    for y in (2023, 2024, 2025):
        for q in range(1, 5):
            periods[f"FY{y}Q{q}"] = (date(y, 3 * q - 2, 1), last_day(y, 3 * q))

    def ratio(a: int, b: int) -> str:
        return str((Decimal(a) / Decimal(b)).quantize(Decimal("0.0000000001"), ROUND_HALF_EVEN))

    metrics = {}
    for pid, (a, b) in periods.items():
        rev = sum(e["amount"] for e in entries if a <= e["date"] <= b)
        idx = [i for i, (y, m) in enumerate(MONTHS) if a <= date(y, m, 1) <= b]
        pl_income = sum(inc[i] for i in idx)
        pl_cogs = sum(cogs[i] for i in idx)
        gprofit = pl_income - pl_cogs
        days = (b - a).days + 1
        cash = closing_by_month[("1000", b.year, b.month)] + closing_by_month[("1020", b.year, b.month)]
        row = {"revenue_invoiced": plain(rev), "pl_income": plain(pl_income), "cogs": plain(pl_cogs),
               "gross_profit": plain(gprofit), "gross_margin_pct": ratio(gprofit, pl_income),
               "cogs_pct_of_revenue": ratio(pl_cogs, pl_income), "pl_net_result": plain(sum(ni[i] for i in idx)),
               "closing_cash": plain(cash), "whole_period_days": str(days)}
        bs = BS_TOT.get(b)
        if bs is None:
            why = "no balance sheet dated on the period's last day"
            for k2 in ("bs_receivables", "bs_payables", "days_sales_outstanding", "days_payable"):
                row[k2] = {"not_measurable": why}
        else:
            rec = bs.get(NAME["1200"], bs.get("Accounts receivable"))
            payb = bs.get(NAME["2000"], bs.get("Accounts payable"))
            row["bs_receivables"], row["bs_payables"] = plain(rec), plain(payb)
            row["days_sales_outstanding"] = ratio(rec * days, rev)
            row["days_payable"] = ratio(payb * days, pl_cogs)
        metrics[pid] = row
    metrics["FY2026"] = {"note": "Only Q1 is in the files: every whole-year figure that needs the whole year "
                                 "(days to collect, days to pay) is not measurable part_period; see FY2026Q1."}

    parties = {}
    for acct in ("1000", "1020"):
        for ln in bank_lines[acct]:
            parties.setdefault(ln["desc"], set()).add(ln["nature"])
    key = {
        "set": "G-US", "profile": profile, "seed": SEED, "company": COMPANY, "country": "US", "currency": "USD",
        "fiscal_year": "calendar (FY2023 = Jan-Dec 2023)", "data_from": START.isoformat(), "data_to": END.isoformat(),
        "money": "strings in dollars, exact to the cent; ratios at scale 10, half-even (CLAUDE.md §9.2 items 1, 2)",
        "metrics": metrics,
        "files": key_files,
        "bank_names": {k3: sorted(v) for k3, v in sorted(parties.items())},
        "bank_lines": {banks[a][0]: [{"date": ln["date"].isoformat(), "description": ln["desc"],
                                      "amount": plain(ln["amount"]), "nature": ln["nature"]}
                                     for ln in bank_lines[a]
                                     if not (a == "1020" and missing == (ln["date"].year, ln["date"].month))]
                       for a in ("1000", "1020")},
        "not_keyed": ["money_in", "money_out", "cash_buffer_days", "operating_spend", "pl_after_interest",
                      "margin_after_interest_pct: these depend on step-7 labels (for example the card bill payment "
                      "and the loan payment that mixes principal and interest); bank_lines gives each line's nature"],
    }
    (out_dir / "key.json").write_text(json.dumps(key, indent=1, ensure_ascii=False, sort_keys=False) + "\n",
                                      encoding="utf-8", newline="\n")
    (out_dir / "traps.json").write_text(json.dumps({"set": "G-US", "profile": profile, "traps": traps}, indent=1,
                                                   ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    sums = [f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}"
            for f in sorted(out_dir.iterdir()) if f.is_file() and f.name != "SHA256SUMS"]
    (out_dir / "SHA256SUMS").write_text("\n".join(sums) + "\n", encoding="utf-8", newline="\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", choices=sorted(PROFILES))
    ap.add_argument("--out", help="write here instead of synthetic3y/<set>/ (one profile only)")
    args = ap.parse_args()
    profiles = [args.profile] if args.profile else sorted(PROFILES)
    if args.out and len(profiles) != 1:
        ap.error("--out needs --profile")
    for pr in profiles:
        target = Path(args.out) if args.out else HERE / PROFILES[pr]
        write_all(pr, target)
        print(f"{pr}: {target}")


if __name__ == "__main__":
    main()
