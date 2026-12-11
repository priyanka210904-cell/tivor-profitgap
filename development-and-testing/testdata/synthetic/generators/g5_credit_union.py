"""G5 File B: credit_union_statement_feb2024.docx (credit union statement pasted into Word)."""
import json, random, datetime as dt
from docx import Document
from docx.shared import Pt, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn

import os  # noqa: E402
BASE = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))  # development-and-testing/testdata/, from here
DOC = "credit_union_statement_feb2024.docx"
OUT = f"{BASE}/synthetic/corpus/{DOC}"
TRUTH = f"{BASE}/synthetic/truth/{DOC}.json"
OPENING = 1245018
rnd = random.Random(240229)
D = lambda d: dt.date(2024, 2, d)

# (day, line1, line2, cents, check_number)
tx = []
def add(day, l1, l2, c, chk=None):
    tx.append([day, l1, l2, c, chk])

# deposits from customers (remote deposit / ACH credits)
custs = ["BAYSIDE BISTRO", "CASCO BAY GRILL", "OLD PORT OYSTER HOUSE", "FORE STREET MARKET", "PINE STATE CATERING",
         "MUNJOY HILL DELI", "HARBOR FISH MARKET LLC"]
for day in [1, 2, 5, 6, 7, 8, 9, 12, 13, 14, 16, 20, 21, 22, 23, 26, 27, 28, 29]:
    if rnd.random() < 0.5:
        add(day, "ACH CREDIT", f"{rnd.choice(custs)} PAYMENT", rnd.randint(850, 4200) * 100 + rnd.choice([0, 50, rnd.randint(1, 99)]))
    else:
        add(day, "REMOTE DEPOSIT", f"MOBILE CHECK DEP #{rnd.randint(100000, 999999)}", rnd.randint(600, 3800) * 100 + rnd.choice([0, 0, 25, rnd.randint(1, 99)]))
fixed = [
    (1, "ACH DEBIT", "WHARF STREET PROP RENT", -425000),
    (2, "ACH DEBIT", "INTUIT QUICKBOOKS ONLINE", -9000),
    (5, "ACH DEBIT", "CENTRAL MAINE POWER", -84317),
    (6, "SHARE DRAFT", "DRAFT #1043", -128650, "1043"),
    (9, "ACH DEBIT", "COASTAL PACKAGING CO", -341250),
    (13, "POS PURCHASE", "HANNAFORD #8211 PORTLAND ME", -18764),
    (15, "ACH DEBIT", "ADP WAGE PAY", -987540),
    (15, "ACH DEBIT", "ADP TAX", -151288),
    (16, "SHARE DRAFT", "DRAFT #1044", -64000, "1044"),
    (19, "ACH DEBIT", "ATLANTIC PRODUCE SUPPLY", -276400),
    (20, "TRANSFER TO", "SHARE 0001 SAVINGS", -200000),
    (21, "POS PURCHASE", "STAPLES 00412 S PORTLAND", -6421),
    (22, "ACH DEBIT", "PORTLAND WATER DISTRICT", -21437),
    (23, "SHARE DRAFT", "DRAFT #1045", -97500, "1045"),
    (26, "ACH DEBIT", "MAINE BRINE & SPICE", -188225),
    (27, "ACH DEBIT", "MERIDIAN CARD PAYMENT", -65000),
    (28, "TRANSFER FROM", "SHARE 0001 SAVINGS", 300000),
    (29, "ACH DEBIT", "ADP WAGE PAY", -1012475),
    (29, "ACH DEBIT", "ADP TAX", -154106),
    (29, "FEE", "MONTHLY SERVICE CHARGE", -1500),
    (29, "DIVIDEND", "SHARE DRAFT DIVIDEND", 61),
]
for f in fixed:
    add(*f)
# stable sort by day: within day deposits first
tx.sort(key=lambda t: (t[0], 0 if t[3] > 0 else 1))
bal = OPENING
for t in tx:
    bal += t[3]
    t.append(bal)
    assert bal > 0, t
CLOSE = bal
N = len(tx)
HEADER_REPEAT_AFTER = 22          # header row repeated before data row 23
BLANK_BAL = 13                    # 0-based index of the row whose Balance cell is blank


def money(c):
    s = f"${abs(c) // 100:,}.{abs(c) % 100:02d}"
    return f"({s})" if c < 0 else s


doc = Document()
sec = doc.sections[0]
sec.left_margin = sec.right_margin = Inches(0.8)
st = doc.styles["Normal"]; st.font.name = "Calibri"; st.font.size = Pt(10)
st.element.rPr.rFonts.set(qn("w:eastAsia"), "Calibri")
def para(text, bold=False, size=None, align=None, after=2):
    p = doc.add_paragraph(); r = p.add_run(text); r.bold = bold
    if size: r.font.size = Pt(size)
    if align is not None: p.alignment = align
    p.paragraph_format.space_after = Pt(after)
    return p
para("First Harbor Credit Union", bold=True, size=15)
para("Business Share Draft Statement", bold=True, size=12)
para("Harbor & Pine Provisions LLC")
para("418 Wharf St, Portland ME 04101")
para("Member Number: XXXX6612     Share Draft 0009")
para("Statement Period: 02/01/2024 - 02/29/2024")
para("Previous Balance: $12,450.18", after=8)

tb = doc.add_table(rows=1, cols=4)
tb.style = "Table Grid"
W = [Inches(0.95), Inches(3.3), Inches(1.15), Inches(1.25)]
def fill(row, vals, bold=False):
    for i, v in enumerate(vals):
        c = row.cells[i]; c.width = W[i]
        p = c.paragraphs[0]
        if i >= 2: p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        p.paragraph_format.space_after = Pt(0)
        if isinstance(v, tuple):
            r = p.add_run(v[0]); r.bold = bold; r.add_break(); r2 = p.add_run(v[1]); r2.bold = bold
        else:
            r = p.add_run(v); r.bold = bold
HDR = ["Date", "Description", "Amount", "Balance"]
fill(tb.rows[0], HDR, bold=True)
for i, t in enumerate(tx):
    if i == HEADER_REPEAT_AFTER:
        fill(tb.add_row(), HDR, bold=False)   # pasted page header, plain row
    day, l1, l2, c, chk, b = t
    fill(tb.add_row(), [D(day).strftime("%m/%d/%Y"), (l1, l2), money(c), "" if i == BLANK_BAL else money(b)])
for row in tb.rows:
    for i, c in enumerate(row.cells): c.width = W[i]

doc.add_paragraph().paragraph_format.space_after = Pt(2)
para(f"New Balance: {money(CLOSE)}", bold=True)
para("Dividends Paid YTD: $3.41")
para("Annual Percentage Yield Earned 0.05%")
para("Questions? Call Member Services at 207-555-0148 or visit any branch.", size=8)
doc.save(OUT)

# ---- truth ----
recs = []
for i, t in enumerate(tx):
    day, l1, l2, c, chk, b = t
    recs.append(dict(date=D(day).isoformat(), description=f"{l1} {l2}", amount_cents=c, group=None,
                     check_number=chk, balance_cents=None if i == BLANK_BAL else b))
s = OPENING
for r in recs:
    s += r["amount_cents"]
    if r["balance_cents"] is not None:
        assert r["balance_cents"] == s
assert s == CLOSE
assert all(r["date"].startswith("2024-02") for r in recs)
br = tx[BLANK_BAL]
truth = {
    "doc": DOC, "status": "extracted", "doc_type": "bank_statement",
    "records": recs,
    "controls": {"opening_balance_cents": OPENING, "closing_balance_cents": CLOSE, "group_totals": {}, "daily_balances": []},
    "flags": [
        {"code": "repeated_header_row", "detail": f"Header row 'Date | Description | Amount | Balance' repeated as a plain table row between {D(tx[HEADER_REPEAT_AFTER-1][0]).strftime('%m/%d/%Y')} and {D(tx[HEADER_REPEAT_AFTER][0]).strftime('%m/%d/%Y')} rows (table row {HEADER_REPEAT_AFTER + 1}, header=row 0); excluded."},
        {"code": "blank_balance", "detail": f"Balance cell blank on {D(br[0]).strftime('%m/%d/%Y')} {br[1]} {br[2]} {money(br[3])} (transaction {BLANK_BAL + 1}); balance_cents null; chain implies {money(br[5])}."},
        {"code": "not_a_transaction", "detail": "'Dividends Paid YTD: $3.41' is a year-to-date summary, not a February transaction; not included (February dividend is the $0.61 row on 02/29/2024)."},
    ],
    "expected_flags": [
        "Repeated header row mid-table (plain row 'Date | Description | Amount | Balance') must be excluded, not treated as a transaction",
        f"Blank Balance cell on {D(br[0]).strftime('%m/%d/%Y')} {br[1]} {br[2]} ({money(br[3])}); balance null",
        "'Dividends Paid YTD: $3.41' is a summary figure, not a transaction",
    ],
}
json.dump(truth, open(TRUTH, "w"), indent=2)
print("N", N, "open", OPENING, "close", CLOSE, "in", sum(t[3] for t in tx if t[3] > 0), "out", sum(t[3] for t in tx if t[3] < 0))
print("blank", br, "header before", tx[HEADER_REPEAT_AFTER][:4])
