"""G1 'books' family generator: one double-entry ledger for 2023 -> 5 files + truth.

Run: $BASE/stress/.venv/bin/python $BASE/stress_private/gen/g1_books.py
"""
import calendar
import datetime as dt
import json
import os
import random
from collections import OrderedDict, defaultdict

BASE = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))  # development-and-testing/testdata/, from here
CORPUS = os.path.join(BASE, "synthetic", "corpus")
TRUTH = os.path.join(BASE, "synthetic", "truth")
SEED = 20230101
COMPANY = "Harbor & Pine Provisions LLC"

D = dt.date

# ---------------------------------------------------------------- chart
# (code, name, type, parent)
CHART = [
    ("1000", "Checking", "Bank", None),
    ("1010", "Savings", "Bank", None),
    ("1200", "Accounts Receivable (A/R)", "Accounts receivable (A/R)", None),
    ("1300", "Inventory Asset", "Other Current Assets", None),
    ("1500", "Equipment", "Fixed Assets", None),
    ("1510", "Accumulated Depreciation", "Fixed Assets", None),
    ("2000", "Accounts Payable (A/P)", "Accounts payable (A/P)", None),
    ("2100", "Meridian Card 4417", "Credit Card", None),
    ("2300", "Line of Credit", "Long Term Liabilities", None),
    ("3000", "Opening Balance Equity", "Equity", None),
    ("3100", "Retained Earnings", "Equity", None),
    ("4000", "Sales", "Income", None),
    ("5000", "Cost of Goods Sold", "Cost of Goods Sold", None),
    ("6000", "Bank Charges", "Expenses", None),
    ("6050", "Depreciation Expense", "Expenses", None),
    ("6100", "Payroll Expenses", "Expenses", "PARENT"),
    ("6110", "Taxes", "Expenses", "6100"),
    ("6120", "Wages", "Expenses", "6100"),
    ("6200", "Rent", "Expenses", None),
    ("6300", "Utilities", "Expenses", "PARENT"),
    ("6310", "Electric", "Expenses", "6300"),
    ("6320", "Water", "Expenses", "6300"),
    ("7000", "Interest Expense", "Other Expense", None),
]
NAME = {c: f"{c} {n}" for c, n, _, _ in CHART}
PARENTS = {"6100", "6300"}
LEAVES = [c for c, _, _, p in CHART if p != "PARENT"]
PL_CODES = ["4000", "5000", "6000", "6050", "6110", "6120", "6200", "6310", "6320", "7000"]
BS_CODES = [c for c in LEAVES if c not in PL_CODES]


def split_name(code):
    """QBO-style full name used in the Split column (children show parent path)."""
    for c, n, _, p in CHART:
        if c == code:
            if p and p != "PARENT":
                return f"{NAME[p]}:{NAME[c]}"
            return NAME[c]
    raise KeyError(code)


BEGIN = {
    "1000": 3962118, "1010": 2000000, "1200": 3145000, "1300": 2280000,
    "1500": 8500000, "1510": -1700000, "2000": -1432050, "2100": -321580,
    "2300": -4000000, "3000": -10000000,
}
BEGIN["3100"] = -sum(BEGIN.values())
for c in LEAVES:
    BEGIN.setdefault(c, 0)
assert sum(BEGIN.values()) == 0
assert BEGIN["3100"] == -2433488

rng = random.Random(SEED)

# ---------------------------------------------------------------- helpers
TXNS = []


def add(date, ttype, num, name, memo, dr, cr, amt, extra=None):
    assert amt > 0, (date, ttype, amt)
    t = {
        "id": len(TXNS) + 1, "date": date, "type": ttype, "num": num,
        "name": name, "memo": memo,
        "lines": [{"account": dr, "amount_cents": amt}, {"account": cr, "amount_cents": -amt}],
    }
    if extra:
        t.update(extra)
    TXNS.append(t)
    return t


def last_day(m):
    return D(2023, m, calendar.monthrange(2023, m)[1])


def biz_days(m):
    return [D(2023, m, d) for d in range(1, calendar.monthrange(2023, m)[1] + 1)
            if D(2023, m, d).weekday() < 5]


def cents(lo, hi):
    return rng.randint(int(lo * 100), int(hi * 100))


MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]

# ---------------------------------------------------------------- invoices
CUSTOMERS = ["Bayside Bistro", "Casco Bay Grill", "Old Port Oyster House", "Fore Street Market",
             "Pine State Catering", "Munjoy Hill Deli", "Harbor Fish Market LLC",
             "Back Cove Kitchen", "Commercial St Smokehouse", "Eastern Prom Provisions",
             "Falmouth Farm Stand", "Deering Oaks Cafe"]
ITEMS = [
    ("Dill Spears 12x32oz (case)", 5400),
    ("Bread & Butter Chips 12x16oz (case)", 4200),
    ("Spicy Garlic Dills 12x24oz (case)", 4950),
    ("Pickled Red Onions 12x16oz (case)", 3875),
    ("Bulk Dill Brine 5 gal pail", 2750),
    ("Half-Sour Pickles 5 gal pail", 9600),
    ("Wild Blueberry Preserves 12x10oz (case)", 5820),
    ("Pickled Beets 12x16oz (case)", 4440),
    ("Dilly Beans 12x16oz (case)", 4685),
]

invoices = []
inv_no = 1001
for m in range(1, 13):
    days = sorted(rng.sample(biz_days(m), 6))
    for d in days:
        nlines = rng.choice([1, 2, 2, 3, 3])
        items = rng.sample(ITEMS, nlines)
        lines = []
        for item, rate in items:
            qty = rng.randint(50, 130) if rate < 9000 else rng.randint(22, 58)
            lines.append({"item": item, "qty": qty, "rate_cents": rate, "amount_cents": qty * rate})
        amt = sum(l["amount_cents"] for l in lines)
        invoices.append({"no": inv_no, "date": d, "customer": rng.choice(CUSTOMERS),
                         "lines": lines, "amount_cents": amt})
        inv_no += 1
assert len(invoices) == 72

for inv in invoices:
    inv["txn"] = add(inv["date"], "Invoice", str(inv["no"]), inv["customer"], None,
                     "1200", "4000", inv["amount_cents"])

CM = {"no": "CM-1050", "date": D(2023, 6, 14), "customer": "Bayside Bistro", "amount_cents": 45000}
_bay = [i for i in invoices if i["customer"] == "Bayside Bistro" and i["date"] < CM["date"]]
assert _bay, "need a prior Bayside invoice"
CM["ref_inv"] = _bay[-1]["no"]
add(CM["date"], "Credit Memo", "CM-1050", "Bayside Bistro", f"Damaged cases - Inv {CM['ref_inv']}",
    "4000", "1200", 45000)

# opening A/R collected in January (balance forward)
open_ar = [("Casco Bay Grill", 1184000), ("Old Port Oyster House", 962500), ("Fore Street Market", 998500)]
assert sum(a for _, a in open_ar) == BEGIN["1200"]
for i, (cust, a) in enumerate(open_ar):
    add(D(2023, 1, 6 + 4 * i), "Payment", None, cust, "Bal fwd 12/31/2022", "1000", "1200", a)

# payments: 64 of 72
late = [inv for inv in invoices if inv["date"] > D(2023, 12, 16)]
cands = [inv for inv in invoices if D(2023, 10, 1) <= inv["date"] <= D(2023, 12, 16)]
unpaid = set(i["no"] for i in late) | set(i["no"] for i in rng.sample(cands, 8 - len(late)))
assert len(unpaid) == 8
for inv in invoices:
    if inv["no"] in unpaid:
        inv["paid"] = None
        continue
    room = (D(2023, 12, 31) - inv["date"]).days
    lag = rng.randint(15, min(32 if inv["date"].month <= 2 else 60, room))
    pd = inv["date"] + dt.timedelta(days=lag)
    inv["paid"] = pd
    add(pd, "Payment", None, inv["customer"], f"Inv {inv['no']}", "1000", "1200", inv["amount_cents"])

# ---------------------------------------------------------------- bills
VENDORS = ["Coastal Packaging Co.", "Atlantic Produce Supply", "Maine Brine & Spice",
           "Northeast Glass Jar Co.", "Kennebec Cucumber Farms", "Downeast Label & Print"]
bills = []
used_nums = set()
for m in range(1, 13):
    for d in sorted(rng.sample(biz_days(m), 3)):
        while True:
            n = rng.randint(7001, 9899)
            if n not in used_nums:
                used_nums.add(n)
                break
        amt = cents(5200, 9000)
        v = rng.choice(VENDORS)
        po = rng.randint(4100, 4899)
        b = {"num": f"INV-{n}", "date": d, "vendor": v, "amount_cents": amt, "po": po}
        add(d, "Bill", b["num"], v, f"PO {po}", "1300", "2000", amt)
        bills.append(b)
assert len(bills) == 36

# ---------------------------------------------------------------- payments out (checks numbered later)
check_txns = []  # txns needing a check number, assigned in date order
open_ap = [("Coastal Packaging Co.", 612000), ("Maine Brine & Spice", 820050)]
assert sum(a for _, a in open_ap) == -BEGIN["2000"]
for i, (v, a) in enumerate(open_ap):
    check_txns.append(add(D(2023, 1, 10 + 7 * i), "Bill Payment (Check)", None, v,
                          "Bal fwd 12/31/2022", "2000", "1000", a))
for b in bills:
    lag = rng.randint(10, 40)
    pd = b["date"] + dt.timedelta(days=lag)
    if pd > D(2023, 12, 31):
        b["paid"] = None
        continue
    b["paid"] = pd
    check_txns.append(add(pd, "Bill Payment (Check)", None, b["vendor"], b["num"], "2000", "1000",
                          b["amount_cents"]))

# ---------------------------------------------------------------- monthly entries
je_no = 1
for m in range(1, 13):
    mn = MONTHS[m - 1]
    ld = last_day(m)
    check_txns.append(add(D(2023, m, 1), "Check", None, "Wharf Street Properties LLC",
                          f"{mn} rent - 418 Wharf St", "6200", "1000", 425000))
    add(D(2023, m, rng.randint(19, 22)), "Expense", None, "ADP",
        f"Payroll taxes {m:02d}/2023", "6110", "1000", cents(1380, 1620))
    add(D(2023, m, rng.randint(10, 14)), "Expense", None, "Central Maine Power",
        f"Acct 4471-882-09 {mn[:3]}", "6310", "1000", cents(600, 1100))
    add(ld, "Expense", None, "Summit National Bank", "Monthly service charge", "6000", "1000",
        cents(15, 45))
    add(D(2023, m, 25), "Expense", None, "Summit National Bank", "LOC interest", "7000", "1000",
        cents(250, 330))
    add(D(2023, m, rng.randint(16, 19)), "Credit Card Payment", None, "Meridian Bank",
        "Payment - Card 4417", "2100", "1000", cents(300, 420))
    if m % 2 == 0:
        add(D(2023, m, rng.randint(6, 9)), "Expense", None, "Portland Water District",
            f"Water/sewer {mn[:3]} 2023", "6320", "2100", cents(180, 320))
    for pd in (D(2023, m, 15), ld):
        add(pd, "Expense", None, "ADP", f"Payroll {pd.strftime('%m/%d/%Y')}", "6120", "1000",
            cents(9000, 11000))
    month_sales = sum(i["amount_cents"] for i in invoices if i["date"].month == m)
    pct = rng.uniform(0.34, 0.38)
    add(ld, "Journal Entry", f"JE-{je_no:02d}", None, f"Monthly COGS - {mn} 2023",
        "5000", "1300", int(round(month_sales * pct)))
    je_no += 1
    add(ld, "Journal Entry", f"JE-{je_no:02d}", None, "Depreciation - equipment",
        "6050", "1510", 141667)
    je_no += 1

# one-offs
add(D(2023, 3, 10), "Transfer", None, None, "LOC draw", "1000", "2300", 1500000)
add(D(2023, 8, 15), "Transfer", None, None, "LOC repayment", "2300", "1000", 1000000)
add(D(2023, 11, 20), "Transfer", None, None, "LOC repayment", "2300", "1000", 500000)
add(D(2023, 5, 5), "Transfer", None, None, "Transfer to savings", "1010", "1000", 500000)
add(D(2023, 10, 5), "Transfer", None, None, "Transfer to savings", "1010", "1000", 500000)

# check numbers in date order
chk = 2101
for t in sorted(check_txns, key=lambda t: (t["date"], t["id"])):
    t["num"] = str(chk)
    chk += 1

# ---------------------------------------------------------------- post & verify
for t in TXNS:
    assert sum(l["amount_cents"] for l in t["lines"]) == 0
    assert len(t["lines"]) == 2
    assert D(2023, 1, 1) <= t["date"] <= D(2023, 12, 31)

ORDERED = sorted(TXNS, key=lambda t: (t["date"], t["id"]))
acct_rows = defaultdict(list)  # code -> list of (txn, amount, split)
for t in ORDERED:
    a, b = t["lines"]
    acct_rows[a["account"]].append((t, a["amount_cents"], b["account"]))
    acct_rows[b["account"]].append((t, b["amount_cents"], a["account"]))

END = {}
ACTIVITY = {}
for c in LEAVES:
    bal = BEGIN[c]
    rows = []
    for t, amt, sp in acct_rows[c]:
        bal += amt
        rows.append((t, amt, sp, bal))
    acct_rows[c] = rows
    ACTIVITY[c] = sum(r[1] for r in rows)
    END[c] = bal
    assert BEGIN[c] + ACTIVITY[c] == END[c]
assert sum(END.values()) == 0
assert sum(ACTIVITY.values()) == 0

# realism guards
chk_bal = BEGIN["1000"]
min_chk = chk_bal
for t, amt, sp, bal in acct_rows["1000"]:
    min_chk = min(min_chk, bal)
inv_min = min([BEGIN["1300"]] + [r[3] for r in acct_rows["1300"]])
print("min checking", min_chk / 100, "end", END["1000"] / 100)
_mm = {}
for t, amt, sp, bal in acct_rows["1000"]:
    _mm[t["date"].month] = min(_mm.get(t["date"].month, 10**12), bal)
print("monthly min chk", {k: v / 100 for k, v in _mm.items()})
print("min inventory", inv_min / 100, "end", END["1300"] / 100)
print("card end", END["2100"] / 100, "AR end", END["1200"] / 100, "AP end", END["2000"] / 100)
assert min_chk > 300000, min_chk
assert inv_min > 500000, inv_min
assert END["2100"] < 0 and all(r[3] <= 0 for r in acct_rows["2100"])

# monthly P&L activity (natural sign: income credit+, expense debit+)
MONTHLY = {c: [0] * 12 for c in PL_CODES}
for c in PL_CODES:
    for t, amt, sp, bal in acct_rows[c]:
        MONTHLY[c][t["date"].month - 1] += (-amt if c == "4000" else amt)
for c in PL_CODES:
    nat = -ACTIVITY[c] if c == "4000" else ACTIVITY[c]
    assert sum(MONTHLY[c]) == nat
NET_INCOME = -sum(END[c] for c in PL_CODES)  # credit - debit
inv_total = sum(i["amount_cents"] for i in invoices)
assert -ACTIVITY["4000"] == inv_total - CM["amount_cents"]
print("sales", inv_total / 100, "net income", NET_INCOME / 100)

if os.environ.get("LEDGER_ONLY"):
    raise SystemExit(0)

exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "g1_books_out.py")).read())
