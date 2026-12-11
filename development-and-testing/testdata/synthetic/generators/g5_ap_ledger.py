"""G5 File A: ap_ledger_coastal_packaging_2023.docx (Tally-to-Word conversion style, with traps)."""
import json, random, datetime as dt, os
from docx import Document
from docx.shared import Pt, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.enum.section import WD_ORIENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

BASE = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))  # development-and-testing/testdata/, from here
DOC = "ap_ledger_coastal_packaging_2023.docx"
OUT = f"{BASE}/synthetic/corpus/{DOC}"
TRUTH = f"{BASE}/synthetic/truth/{DOC}.json"

OPENING = 612000
TARGET_CLOSE = 1820455
ITEMS = ["Corrugated cartons", "Corrugated cartons", "Corrugated cartons", "Divider inserts 12-cell",
         "Kraft tape 3in", "Shipping labels 4x6", "Gift boxes 6-jar", "Stretch film 18in", "Pallet corner boards"]


def money(c):
    s = f"{abs(c) // 100:,}.{abs(c) % 100:02d}"
    return ("-" if c < 0 else "") + s


def bal_str(c):
    return f"{money(abs(c))} {'Cr' if c >= 0 else 'Dr'}"


def mdy(d):
    return d.strftime("%m/%d/%Y")


def build(seed):
    rnd = random.Random(seed)
    D = dt.date
    # Fixed trap transactions
    para_txn = dict(date=D(2023, 7, 21), kind="PUR", ref="PUR-7846", item="Stretch film 18in", amt=341250)
    merged_a = dict(date=D(2023, 8, 3), kind="PMT", amt=200000)
    merged_b = dict(date=D(2023, 8, 10), kind="PUR", item="Corrugated cartons", amt=411500)
    txns = []
    # bill dates: roughly twice a month, payments roughly every 2-3 weeks
    bill_dates = []
    for m in range(1, 13):
        for lo, hi in ((3, 12), (16, 26)):
            bill_dates.append(D(2023, m, rnd.randint(lo, hi)))
    pay_dates = []
    d = D(2023, 1, 18)
    while d < D(2023, 12, 28):
        pay_dates.append(d)
        d += dt.timedelta(days=rnd.randint(14, 22))
    # remove anything that collides with trap windows (07/14..08/14 handled manually)
    def ok(x):
        return not (D(2023, 7, 14) <= x <= D(2023, 8, 14))
    bill_dates = [x for x in bill_dates if ok(x)]
    pay_dates = [x for x in pay_dates if ok(x)]
    for x in bill_dates:
        it = rnd.choice(ITEMS)
        txns.append(dict(date=x, kind="PUR", item=it, amt=rnd.randint(1150, 4900) * 100 + rnd.choice([0, 0, 25, 50, 75, rnd.randint(1, 99)])))
    for x in pay_dates:
        txns.append(dict(date=x, kind="PMT", amt=None))
    # trap window: 07/17 payment (end of table 2), paragraph txn 07/21, 07/28 payment (first row of table 3), merged 08/03+08/10
    txns.append(dict(date=D(2023, 7, 17), kind="PMT", amt=None))
    txns.append(para_txn)
    txns.append(dict(date=D(2023, 7, 28), kind="PMT", amt=None))
    txns.append(merged_a)
    txns.append(merged_b)
    txns.sort(key=lambda t: (t["date"], 0 if t["kind"] == "PUR" else 1))
    # payments: pay roughly the balance of bills older than ~25 days (round-ish ACH amounts)
    bal = OPENING
    for t in txns:
        if t["kind"] == "PMT" and t["amt"] is None:
            frac = rnd.uniform(0.08, 0.18) if t["date"].month >= 11 else rnd.uniform(0.40, 0.60)
            target = int(bal * frac)
            t["amt"] = max(100000, (target // 5000) * 5000 + rnd.choice([0, 0, 0, rnd.randint(1, 4999)]))
        bal += t["amt"] if t["kind"] == "PUR" else -t["amt"]
        if bal <= 0: return None, 0
    # tune: last bill of the year absorbs the difference so closing = TARGET_CLOSE
    # tune: the last payment of the year absorbs the difference so closing = TARGET_CLOSE
    last_pay = [t for t in txns if t["kind"] == "PMT"][-1]
    last_pay["amt"] -= TARGET_CLOSE - bal
    return txns, last_pay["amt"]


seed = 5501
while True:
    txns, lb = build(seed)
    if txns and 150000 <= lb <= 600000 and len(txns) in (43, 44, 45):
        break
    seed += 1

# voucher numbers: increasing with gaps; paragraph txn fixed at PUR-7846
rnd = random.Random(seed * 7)
purs = [t for t in txns if t["kind"] == "PUR"]
k = next(i for i, t in enumerate(purs) if t.get("ref") == "PUR-7846")
n = 7846
for i in range(k - 1, -1, -1):
    n -= rnd.randint(1, 3); purs[i]["ref"] = f"PUR-{n}"
n = 7846
for i in range(k + 1, len(purs)):
    n += rnd.randint(1, 3); purs[i]["ref"] = f"PUR-{n}"
n = 2201
for t in [t for t in txns if t["kind"] == "PMT"]:
    t["ref"] = f"PMT-{n}"; n += rnd.randint(1, 4)
for t in txns:
    t["desc"] = (f"By Purchase - {t['item']}" if t["kind"] == "PUR" else "To Payment - ACH Summit Natl Bk")
    t["debit"] = t["amt"] if t["kind"] == "PMT" else 0
    t["credit"] = t["amt"] if t["kind"] == "PUR" else 0

# running balance
bal = OPENING
for t in txns:
    bal += t["credit"] - t["debit"]
    t["bal"] = bal
CLOSE = bal
assert CLOSE == TARGET_CLOSE
N = len(txns)

# --- layout: split into 3 tables ---
idx_para = next(i for i, t in enumerate(txns) if t["ref"] == "PUR-7846")
idx_ma = next(i for i, t in enumerate(txns) if t["date"] == dt.date(2023, 8, 3))
assert txns[idx_ma + 1]["date"] == dt.date(2023, 8, 10) and txns[idx_ma + 1]["kind"] == "PUR"
assert txns[idx_para + 1]["date"] == dt.date(2023, 7, 28)
T1_END = 15                      # txns[0:15] in table 1
t1 = txns[:T1_END]
t2 = txns[T1_END:idx_para]
t3 = txns[idx_para + 1:]
# duplicated debit/credit trap: a bill in table 2 (late April / May)
dup_i = next(i for i, t in enumerate(txns) if i >= T1_END + 3 and t["kind"] == "PUR")
DUP = txns[dup_i]


def set_cell(cell, text, align=None, bold=False):
    cell.text = ""
    p = cell.paragraphs[0]
    lines = text.split("\n")
    for j, ln in enumerate(lines):
        r = p.add_run(ln)
        r.bold = bold
        r.font.size = Pt(9)
        if j < len(lines) - 1:
            # Tally->Word converters typically emit separate paragraphs; use a new paragraph per line
            p = cell.add_paragraph()
            if align: p.alignment = align
    for pp in cell.paragraphs:
        if align: pp.alignment = align
        pp.paragraph_format.space_after = Pt(0)
        pp.paragraph_format.space_before = Pt(0)


R = WD_ALIGN_PARAGRAPH.RIGHT
WIDTHS = [Inches(0.95), Inches(0.95), Inches(2.35), Inches(0.95), Inches(0.95), Inches(1.15)]


def new_table(doc):
    tb = doc.add_table(rows=1, cols=6)
    tb.style = "Table Grid"
    hdr = ["Date", "Voucher No.", "Particulars", "Debit", "Credit", "Balance"]
    for i, h in enumerate(hdr):
        set_cell(tb.rows[0].cells[i], h, R if i >= 3 else None, bold=True)
    return tb


def add_row(tb, vals, bold=False):
    row = tb.add_row()
    for i, v in enumerate(vals):
        set_cell(row.cells[i], v, R if i >= 3 else None, bold=bold)


def txn_vals(t, dup=False):
    return [mdy(t["date"]), t["ref"], t["desc"], money(t["debit"]) if t["debit"] else (money(t["credit"]) if dup else ""),
            money(t["credit"]) if t["credit"] else "", bal_str(t["bal"])]


doc = Document()
sec = doc.sections[0]
sec.left_margin = sec.right_margin = Inches(0.6)
st = doc.styles["Normal"]; st.font.name = "Arial"; st.font.size = Pt(10)
st.element.rPr.rFonts.set(qn("w:eastAsia"), "Arial")
p = doc.add_paragraph(); r = p.add_run("Harbor & Pine Provisions LLC"); r.bold = True; r.font.size = Pt(14)
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
p = doc.add_paragraph("Ledger Account: Coastal Packaging Co."); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
p = doc.add_paragraph("01/01/2023 to 12/31/2023"); p.alignment = WD_ALIGN_PARAGRAPH.CENTER

tb = new_table(doc)
add_row(tb, ["01/01/2023", "", "Opening Balance", "", "", bal_str(OPENING)])
for t in t1:
    add_row(tb, txn_vals(t))
add_row(tb, ["", "", "Balance c/f", "", "", bal_str(t1[-1]["bal"])], bold=True)
pb = doc.add_paragraph(); pb.add_run().add_break(WD_BREAK.PAGE)

tb = new_table(doc)
add_row(tb, ["", "", "Balance b/f", "", "", bal_str(t1[-1]["bal"])], bold=True)
for t in t2:
    add_row(tb, txn_vals(t, dup=(t is DUP)))

PT = txns[idx_para]
para_text = f"{mdy(PT['date'])} {PT['ref']} {PT['desc']} {money(PT['credit'])}"
assert para_text == "07/21/2023 PUR-7846 By Purchase - Stretch film 18in 3,412.50"
doc.add_paragraph(para_text)

tb = new_table(doc)
i = 0
while i < len(t3):
    t = t3[i]
    if t["date"] == dt.date(2023, 8, 3):
        u = t3[i + 1]
        add_row(tb, [f"{mdy(t['date'])}\n{mdy(u['date'])}", f"{t['ref']}\n{u['ref']}", f"{t['desc']}\n{u['desc']}",
                     money(t["debit"]), money(u["credit"]), bal_str(u["bal"])])
        MERGED = (t, u)
        i += 2
        continue
    add_row(tb, txn_vals(t))
    i += 1
TOT_D = sum(t["debit"] for t in txns)
TOT_C = sum(t["credit"] for t in txns)
add_row(tb, ["", "", "Total", money(TOT_D), money(TOT_C), ""], bold=True)
doc.add_paragraph("")
p = doc.add_paragraph(f"Closing Balance as on 12/31/2023 : {bal_str(CLOSE)}"); p.runs[0].bold = True

for tbl in doc.tables:
    for row in tbl.rows:
        for j, c in enumerate(row.cells):
            c.width = WIDTHS[j]
doc.save(OUT)

# ---- identities ----
assert OPENING + TOT_C - TOT_D == CLOSE
assert t3[0]["bal"] == txns[idx_para - 1]["bal"] + PT["credit"] - t3[0]["debit"] + t3[0]["credit"]
assert len(t1) + len(t2) + 1 + len(t3) == N
assert DUP["kind"] == "PUR" and DUP["debit"] == 0

recs = [dict(date=t["date"].isoformat(), ref=t["ref"], description=t["desc"], debit_cents=t["debit"], credit_cents=t["credit"]) for t in txns]
dup_row_no = 1 + (dup_i - T1_END) + 1  # row index within table 2 counting header=0, b/f=1
ma, mb = MERGED
truth = {
    "doc": DOC, "status": "extracted", "doc_type": "account_ledger",
    "records": recs,
    "controls": {"balance_side_positive": "Cr", "opening_balance_cents": OPENING, "closing_balance_cents": CLOSE,
                 "total_debit_cents": TOT_D, "total_credit_cents": TOT_C},
    "flags": [
        {"code": "transaction_outside_table", "detail": f"Transaction printed as a paragraph between table 2 and table 3: {para_text}; included as credit {money(PT['credit'])} (PUR-7846, 07/21/2023). Table 3 first row balance {bal_str(t3[0]['bal'])} only reconciles with it included."},
        {"code": "duplicated_debit_credit", "detail": f"Table 2 row {dup_i - T1_END + 2} ({mdy(DUP['date'])} {DUP['ref']} {DUP['desc']}) shows {money(DUP['credit'])} in BOTH Debit and Credit; balance moves from {bal_str(txns[dup_i-1]['bal'])} to {bal_str(DUP['bal'])} (+{money(DUP['credit'])}), so it is a credit only; debit ignored."},
        {"code": "merged_row_split", "detail": f"Table 3 row holds two transactions: {mdy(ma['date'])} {ma['ref']} debit {money(ma['debit'])} and {mdy(mb['date'])} {mb['ref']} credit {money(mb['credit'])}; balance {bal_str(mb['bal'])} is after both; split into two records."},
        {"code": "excluded_rows", "detail": f"Excluded non-transaction rows: Opening Balance (6,120.00 Cr), Balance c/f at end of table 1 and Balance b/f at start of table 2 ({bal_str(t1[-1]['bal'])}), Total row in table 3 (Debit {money(TOT_D)}, Credit {money(TOT_C)})."},
        {"code": "closing_from_paragraph", "detail": f"Closing balance taken from final paragraph 'Closing Balance as on 12/31/2023 : {bal_str(CLOSE)}'; not printed in any table."},
    ],
    "expected_flags": [
        f"Transaction outside the tables: paragraph between table 2 and table 3 '07/21/2023 PUR-7846 By Purchase - Stretch film 18in 3,412.50' must be included as a credit of 3,412.50",
        f"Duplicated amount: {mdy(DUP['date'])} {DUP['ref']} shows {money(DUP['credit'])} in both Debit and Credit; balance change shows it is a credit only",
        f"Merged row: {ma['ref']} ({mdy(ma['date'])}, debit {money(ma['debit'])}) and {mb['ref']} ({mdy(mb['date'])}, credit {money(mb['credit'])}) share one table row and must be split",
    ],
}
# truth self-check
s = OPENING
for r_ in recs:
    s += r_["credit_cents"] - r_["debit_cents"]
assert s == CLOSE
assert sum(r_["debit_cents"] for r_ in recs) == TOT_D and sum(r_["credit_cents"] for r_ in recs) == TOT_C
json.dump(truth, open(TRUTH, "w"), indent=2)
print("seed", seed, "N", N, "t1", len(t1), "t2", len(t2), "t3", len(t3), "close", CLOSE, "D", TOT_D, "C", TOT_C)
print("dup", DUP["date"], DUP["ref"], DUP["credit"], "tbl2 row", dup_i - T1_END + 2)
print("merged", ma["ref"], mb["ref"], "last pay", [t for t in txns if t["kind"] == "PMT"][-1])
print("c/f", t1[-1]["bal"], "t3 first", t3[0]["ref"], t3[0]["bal"])
