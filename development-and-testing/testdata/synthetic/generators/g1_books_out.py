# Output half of g1_books.py (exec'd in the same namespace after the ledger is built).
import openpyxl
from openpyxl.styles import Font, Alignment
from openpyxl.utils import get_column_letter
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.lib.pagesizes import letter

orng = random.Random(SEED + 7)
os.makedirs(CORPUS, exist_ok=True)
os.makedirs(TRUTH, exist_ok=True)
BOLD = Font(bold=True)
AMT_FMT = "#,##0.00;-#,##0.00"
PL_FMT = "#,##0.00;(#,##0.00)"


def iso(d):
    return d.isoformat() if d else None


def money(c):
    return f"{abs(c) / 100:,.2f}"


def paren(c):
    return f"({money(c)})" if c < 0 else money(c)


def xnum(c):
    return round(c / 100, 2)


def write_truth(fname, obj):
    with open(os.path.join(TRUTH, fname + ".json"), "w") as f:
        json.dump(obj, f, indent=1)


def dt_of(d):
    return dt.datetime(d.year, d.month, d.day)


SUMMARY = {}

# ======================================================================
# File 1: QuickBooks General Ledger
# ======================================================================
GL_FILE = "qb_general_ledger_2023.xlsx"
wb = openpyxl.Workbook()
ws = wb.active
ws.title = "General Ledger"
ws["A1"] = COMPANY
ws["A2"] = "General Ledger"
ws["A3"] = "January - December 2023"
for c in ("A1", "A2", "A3"):
    ws[c].font = BOLD
hdr = [None, "Date", "Transaction Type", "Num", "Name", "Memo/Description", "Split", "Amount", "Balance"]
for i, h in enumerate(hdr, 1):
    if h:
        ws.cell(row=5, column=i, value=h).font = BOLD
r = 6
gl_records, gl_accounts = [], []
text_date_rows = 0
total_rows = 0


def gl_leaf(code, indent):
    global r, text_date_rows, total_rows
    pre = "   " if indent else ""
    ws.cell(row=r, column=1, value=pre + NAME[code]).font = BOLD
    r += 1
    ws.cell(row=r, column=3, value="Beginning Balance")
    c = ws.cell(row=r, column=9, value=xnum(BEGIN[code]))
    c.number_format = AMT_FMT
    r += 1
    run = BEGIN[code]
    for t, amt, sp, bal in acct_rows[code]:
        run += amt
        assert run == bal
        if orng.random() < 0.15:
            ws.cell(row=r, column=2, value=t["date"].strftime("%m/%d/%Y"))
            text_date_rows += 1
        else:
            dc = ws.cell(row=r, column=2, value=dt_of(t["date"]))
            dc.number_format = "mm/dd/yyyy"
        ws.cell(row=r, column=3, value=t["type"])
        num = t["num"]
        if num is not None:
            ws.cell(row=r, column=4, value=int(num) if num.isdigit() else num)
        ws.cell(row=r, column=5, value=t["name"])
        ws.cell(row=r, column=6, value=t["memo"])
        ws.cell(row=r, column=7, value=split_name(sp))
        ws.cell(row=r, column=8, value=xnum(amt)).number_format = AMT_FMT
        ws.cell(row=r, column=9, value=xnum(bal)).number_format = AMT_FMT
        gl_records.append({"account": NAME[code], "date": iso(t["date"]), "type": t["type"],
                           "num": num, "name": t["name"], "memo": t["memo"],
                           "amount_cents": amt, "balance_cents": bal})
        total_rows += 1
        r += 1
    ws.cell(row=r, column=1, value=f"{pre}Total for {NAME[code]}").font = BOLD
    ws.cell(row=r, column=8, value=xnum(ACTIVITY[code])).number_format = AMT_FMT
    ws.cell(row=r, column=9, value=xnum(END[code])).number_format = AMT_FMT
    for col in (8, 9):
        ws.cell(row=r, column=col).font = BOLD
    r += 2
    gl_accounts.append({"account": NAME[code], "beginning_balance_cents": BEGIN[code],
                        "total_cents": ACTIVITY[code], "ending_balance_cents": END[code]})


for code, name, typ, parent in CHART:
    if parent == "PARENT":
        ws.cell(row=r, column=1, value=NAME[code]).font = BOLD
        r += 1
        kids = [c for c, _, _, p in CHART if p == code]
        for k in kids:
            gl_leaf(k, True)
        ws.cell(row=r, column=1, value=f"Total for {NAME[code]}").font = BOLD
        ws.cell(row=r, column=8, value=xnum(sum(ACTIVITY[k] for k in kids))).number_format = AMT_FMT
        ws.cell(row=r, column=9, value=xnum(sum(END[k] for k in kids))).number_format = AMT_FMT
        r += 2
    elif parent is None:
        gl_leaf(code, False)
    # children handled by parent
grand = sum(rec["amount_cents"] for rec in gl_records)
assert grand == 0
ws.cell(row=r, column=1, value="TOTAL").font = BOLD
ws.cell(row=r, column=8, value=xnum(grand)).number_format = AMT_FMT
ws.cell(row=r, column=8).font = BOLD
r += 2
ws.cell(row=r, column=1, value="Accrual Basis Friday, January 12, 2024 09:41 AM GMT-08:00")
for col, w in zip("ABCDEFGHI", (30, 12, 22, 10, 28, 30, 38, 14, 14)):
    ws.column_dimensions[col].width = w
wb.save(os.path.join(CORPUS, GL_FILE))

assert len(gl_records) == 2 * len(TXNS)
for a in gl_accounts:
    assert a["beginning_balance_cents"] + a["total_cents"] == a["ending_balance_cents"]
write_truth(GL_FILE, {
    "doc": GL_FILE, "status": "extracted", "doc_type": "general_ledger",
    "records": gl_records,
    "controls": {"accounts": gl_accounts, "grand_total_cents": 0},
    "flags": [], "expected_flags": [],
})
SUMMARY[GL_FILE] = {"records": len(gl_records), "text_dates": text_date_rows, "rows_used": r}

# ======================================================================
# File 2: Xero Trial Balance
# ======================================================================
TB_FILE = "trial_balance_2023.xlsx"
XERO = {
    "1000": "Business Checking Account", "1010": "Business Savings Account",
    "1200": "Accounts Receivable", "1300": "Inventory", "1500": "Plant and Equipment",
    "1510": "Less Accumulated Depreciation on Equipment", "2000": "Accounts Payable",
    "2100": "Meridian Business Card", "2300": "Line of Credit", "3000": "Opening Balance Equity",
    "3100": "Retained Earnings", "4000": "Sales", "5000": "Cost of Goods Sold",
    "6000": "Bank Fees", "6050": "Depreciation", "6110": "Payroll Tax Expense",
    "6120": "Wages and Salaries", "6200": "Rent", "6310": "Electricity", "6320": "Water",
    "7000": "Interest Expense",
}
TB_SECTIONS = [
    ("Revenue", ["4000"]), ("Direct Costs", ["5000"]),
    ("Expenses", ["6000", "6050", "6110", "6120", "6200", "6310", "6320", "7000"]),
    ("Assets", ["1000", "1010", "1200", "1300", "1500", "1510"]),
    ("Liabilities", ["2000", "2100", "2300"]),
    ("Equity", ["3000", "3100"]),
]
assert sorted(c for _, cs in TB_SECTIONS for c in cs) == sorted(LEAVES)
wb = openpyxl.Workbook()
ws = wb.active
ws.title = "Trial Balance"
ws["A1"] = "Trial Balance"
ws["A1"].font = Font(bold=True, size=14)
ws["A2"] = COMPANY
ws["A3"] = "As at 31 December 2023"
for i, h in enumerate(["Account", "Account Code", "Debit", "Credit"], 1):
    ws.cell(row=5, column=i, value=h).font = BOLD
r = 6
tb_records = []
cells = []  # (row, col, cents)
for sec, codes in TB_SECTIONS:
    ws.cell(row=r, column=1, value=sec).font = BOLD
    r += 1
    for code in codes:
        e = END[code]
        if e == 0:
            continue
        dr, cr = (e, 0) if e > 0 else (0, -e)
        ws.cell(row=r, column=1, value=XERO[code])
        ws.cell(row=r, column=2, value=int(code))
        if dr:
            cells.append((r, 3, dr))
        else:
            cells.append((r, 4, cr))
        tb_records.append({"account": XERO[code], "code": code, "debit_cents": dr, "credit_cents": cr})
        r += 1
    r += 1
text_cells = orng.sample(cells, 4)
tb_text = []
for (row, col, c) in cells:
    if (row, col, c) in text_cells:
        ws.cell(row=row, column=col, value=money(c)).alignment = Alignment(horizontal="right")
        tb_text.append(f"{get_column_letter(col)}{row}")
    else:
        ws.cell(row=row, column=col, value=xnum(c)).number_format = "#,##0.00"
tdr = sum(x["debit_cents"] for x in tb_records)
tcr = sum(x["credit_cents"] for x in tb_records)
assert tdr == tcr
ws.cell(row=r, column=1, value="Total").font = BOLD
for col, v in ((3, tdr), (4, tcr)):
    c = ws.cell(row=r, column=col, value=xnum(v))
    c.number_format = "#,##0.00"
    c.font = BOLD
for col, w in zip("ABCD", (44, 14, 16, 16)):
    ws.column_dimensions[col].width = w
wb.save(os.path.join(CORPUS, TB_FILE))
write_truth(TB_FILE, {
    "doc": TB_FILE, "status": "extracted", "doc_type": "trial_balance",
    "records": tb_records,
    "controls": {"total_debit_cents": tdr, "total_credit_cents": tcr},
    "flags": [], "expected_flags": [],
})
SUMMARY[TB_FILE] = {"records": len(tb_records), "total": tdr, "text_cells": tb_text, "total_row": r}

# ======================================================================
# File 3: Balance Sheet PDF
# ======================================================================
BS_FILE = "balance_sheet_2023.pdf"
nat = {c: (END[c] if c < "2000" else -END[c]) for c in BS_CODES}
bank = nat["1000"] + nat["1010"]
ar = nat["1200"]
oca = nat["1300"]
tca = bank + ar + oca
tfa = nat["1500"] + nat["1510"]
ta = tca + tfa
tap = nat["2000"]
tcc = nat["2100"]
tcl = tap + tcc
tltl = nat["2300"]
tl = tcl + tltl
teq = nat["3000"] + nat["3100"] + NET_INCOME
tle = tl + teq
assert ta == tle, (ta, tle)
assert nat["1510"] < 0
# (level, label, amount or None, kind) kind: head/leaf/total/grand
L = [
    (0, "ASSETS", None, "head"),
    (1, "Current Assets", None, "head"),
    (2, "Bank Accounts", None, "head"),
    (3, NAME["1000"], nat["1000"], "leaf"),
    (3, NAME["1010"], nat["1010"], "leaf"),
    (2, "Total Bank Accounts", bank, "total"),
    (2, "Accounts Receivable", None, "head"),
    (3, NAME["1200"], nat["1200"], "leaf"),
    (2, "Total Accounts Receivable", ar, "total"),
    (2, "Other Current Assets", None, "head"),
    (3, NAME["1300"], nat["1300"], "leaf"),
    (2, "Total Other Current Assets", oca, "total"),
    (1, "Total Current Assets", tca, "total"),
    (1, "Fixed Assets", None, "head"),
    (2, NAME["1500"], nat["1500"], "leaf"),
    (2, NAME["1510"], nat["1510"], "leaf"),
    (1, "Total Fixed Assets", tfa, "total"),
    (0, "TOTAL ASSETS", ta, "grand"),
    (0, "LIABILITIES AND EQUITY", None, "head"),
    (1, "Liabilities", None, "head"),
    (2, "Current Liabilities", None, "head"),
    (3, "Accounts Payable", None, "head"),
    (4, NAME["2000"], nat["2000"], "leaf"),
    (3, "Total Accounts Payable", tap, "total"),
    (3, "Credit Cards", None, "head"),
    (4, NAME["2100"], nat["2100"], "leaf"),
    (3, "Total Credit Cards", tcc, "total"),
    (2, "Total Current Liabilities", tcl, "total"),
    (2, "Long-Term Liabilities", None, "head"),
    (3, NAME["2300"], nat["2300"], "leaf"),
    (2, "Total Long-Term Liabilities", tltl, "total"),
    (1, "Total Liabilities", tl, "total"),
    (1, "Equity", None, "head"),
    (2, NAME["3000"], nat["3000"], "leaf"),
    (2, NAME["3100"], nat["3100"], "leaf"),
    (2, "Net Income", NET_INCOME, "leaf"),
    (1, "Total Equity", teq, "total"),
    (0, "TOTAL LIABILITIES AND EQUITY", tle, "grand"),
]
bs_records = []
section = "assets"
for lvl, lab, amt, kind in L:
    if lab == "LIABILITIES AND EQUITY":
        section = "liabilities"
    if lab == "Equity":
        section = "equity"
    if kind == "leaf":
        bs_records.append({"section": section, "label": lab, "amount_cents": amt})
assert sum(x["amount_cents"] for x in bs_records if x["section"] == "assets") == ta
assert sum(x["amount_cents"] for x in bs_records if x["section"] == "liabilities") == tl
assert sum(x["amount_cents"] for x in bs_records if x["section"] == "equity") == teq

W, H = letter
pdf = rl_canvas.Canvas(os.path.join(CORPUS, BS_FILE), pagesize=letter)
pdf.setTitle("Balance Sheet")
pdf.setAuthor(COMPANY)
LEFT, RIGHT = 54, W - 54
LINE = 14


def bs_header(pg):
    pdf.setFont("Helvetica-Bold", 13)
    pdf.drawCentredString(W / 2, H - 60, COMPANY)
    pdf.setFont("Helvetica-Bold", 16)
    pdf.drawCentredString(W / 2, H - 80, "Balance Sheet")
    pdf.setFont("Helvetica", 10)
    pdf.drawCentredString(W / 2, H - 96, "As of December 31, 2023")
    pdf.setFont("Helvetica-Bold", 8.5)
    pdf.drawRightString(RIGHT, H - 128, "TOTAL")
    pdf.setLineWidth(0.6)
    pdf.line(LEFT, H - 133, RIGHT, H - 133)
    return H - 152


def bs_footer(pg, n):
    pdf.setFont("Helvetica", 7.5)
    pdf.drawCentredString(W / 2, 40, "Accrual Basis Friday, January 12, 2024 09:44 AM GMT-08:00")
    pdf.drawRightString(RIGHT, 40, f"Page {pg} of {n}")


NPAGES = 1
y = bs_header(1)
for lvl, lab, amt, kind in L:
    x = LEFT + 12 * lvl
    bold = kind in ("head", "total", "grand") and not (kind == "head" and lvl >= 2)
    if kind == "grand":
        y -= 4
    pdf.setFont("Helvetica-Bold" if bold else "Helvetica", 9)
    pdf.drawString(x, y, lab)
    if amt is not None:
        s = paren(amt)
        if kind == "grand":
            s = ("$" + money(amt)) if amt >= 0 else "$(" + money(amt) + ")"
        pdf.drawRightString(RIGHT, y, s)
        if kind in ("total", "grand"):
            pdf.setLineWidth(0.4)
            pdf.line(RIGHT - 80, y + 10.5, RIGHT, y + 10.5)
        if kind == "grand":
            pdf.line(RIGHT - 80, y - 3, RIGHT, y - 3)
            pdf.line(RIGHT - 80, y - 5, RIGHT, y - 5)
    y -= LINE
    if kind == "grand":
        y -= 8
    assert y > 60, "balance sheet overflow"
bs_footer(1, NPAGES)
pdf.showPage()
pdf.save()
write_truth(BS_FILE, {
    "doc": BS_FILE, "status": "extracted", "doc_type": "balance_sheet",
    "records": bs_records,
    "controls": {"total_assets_cents": ta, "total_liabilities_cents": tl,
                 "total_equity_cents": teq, "total_liabilities_and_equity_cents": tle},
    "flags": [], "expected_flags": [],
})
SUMMARY[BS_FILE] = {"records": len(bs_records), "total_assets": ta, "total_liab": tl,
                    "total_equity": teq, "net_income": NET_INCOME}

# ======================================================================
# File 4: P&L by month
# ======================================================================
PL_FILE = "profit_and_loss_by_month_2023.xlsx"
PERIODS = [f"{MONTHS[m][:3]} 2023" for m in range(12)]


def vec(codes):
    return [sum(MONTHLY[c][m] for c in codes) for m in range(12)]


inc = vec(["4000"])
cogs = vec(["5000"])
gp = [a - b for a, b in zip(inc, cogs)]
EXP = ["6000", "6050", "6110", "6120", "6200", "6310", "6320"]
exp = vec(EXP)
noi = [a - b for a, b in zip(gp, exp)]
oexp = vec(["7000"])
noth = [-x for x in oexp]
ni = [a + b for a, b in zip(noi, noth)]
assert sum(ni) == NET_INCOME
pay = vec(["6110", "6120"])
utl = vec(["6310", "6320"])
PL = [  # (label, vector or None, kind, section, is_leaf)
    ("Income", None, "head", None, False),
    ("   4000 Sales", MONTHLY["4000"], "leaf", "income", True),
    ("Total Income", inc, "total", None, False),
    ("Cost of Goods Sold", None, "head", None, False),
    ("   5000 Cost of Goods Sold", MONTHLY["5000"], "leaf", "cogs", True),
    ("Total Cost of Goods Sold", cogs, "total", None, False),
    ("Gross Profit", gp, "total", None, False),
    ("Expenses", None, "head", None, False),
    ("   6000 Bank Charges", MONTHLY["6000"], "leaf", "expenses", True),
    ("   6050 Depreciation Expense", MONTHLY["6050"], "leaf", "expenses", True),
    ("   6100 Payroll Expenses", None, "head", None, False),
    ("      6110 Taxes", MONTHLY["6110"], "leaf", "expenses", True),
    ("      6120 Wages", MONTHLY["6120"], "leaf", "expenses", True),
    ("   Total 6100 Payroll Expenses", pay, "total", None, False),
    ("   6200 Rent", MONTHLY["6200"], "leaf", "expenses", True),
    ("   6300 Utilities", None, "head", None, False),
    ("      6310 Electric", MONTHLY["6310"], "leaf", "expenses", True),
    ("      6320 Water", MONTHLY["6320"], "leaf", "expenses", True),
    ("   Total 6300 Utilities", utl, "total", None, False),
    ("Total Expenses", exp, "total", None, False),
    ("Net Operating Income", noi, "total", None, False),
    ("Other Expenses", None, "head", None, False),
    ("   7000 Interest Expense", MONTHLY["7000"], "leaf", "other_expenses", True),
    ("Total Other Expenses", oexp, "total", None, False),
    ("Net Other Income", noth, "total", None, False),
    ("Net Income", ni, "total", None, False),
]
wb = openpyxl.Workbook()
ws = wb.active
ws.title = "Profit and Loss"
ws["A1"] = COMPANY
ws["A2"] = "Profit and Loss"
ws["A3"] = "January - December 2023"
for c in ("A1", "A2", "A3"):
    ws[c].font = BOLD
for i, h in enumerate(PERIODS + ["Total"], 2):
    c = ws.cell(row=5, column=i, value=h)
    c.font = BOLD
    c.alignment = Alignment(horizontal="right")
r = 6
pl_records = []
num_cells = []
row_of = {}
for lab, v, kind, sec, leaf in PL:
    ws.cell(row=r, column=1, value=lab).font = Font(bold=(kind != "leaf"))
    row_of[lab] = r
    if v is not None:
        full = list(v) + [sum(v)]
        for i, c in enumerate(full):
            if c == 0:
                continue  # blank cell
            num_cells.append((r, i + 2, c, lab))
        if leaf:
            pl_records.append({"section": sec, "label": lab.strip(), "period_cents": list(v),
                               "total_cents": sum(v)})
    r += 1
# text cells: all of Net Other Income + 6 random others
noi_row = row_of["Net Other Income"]
pool = [x for x in num_cells if x[0] != noi_row]
extra_text = orng.sample(pool, 6)
pl_text = []
for (row, col, c, lab) in num_cells:
    if row == noi_row or (row, col, c, lab) in extra_text:
        ws.cell(row=row, column=col, value=paren(c)).alignment = Alignment(horizontal="right")
        pl_text.append(f"{get_column_letter(col)}{row}={paren(c)}")
    else:
        ws.cell(row=row, column=col, value=xnum(c)).number_format = PL_FMT
    if PL[row - 6][2] == "total":
        ws.cell(row=row, column=col).font = BOLD
ws.column_dimensions["A"].width = 34
for i in range(2, 15):
    ws.column_dimensions[get_column_letter(i)].width = 13
r += 1
ws.cell(row=r, column=1, value="Accrual Basis Friday, January 12, 2024 09:47 AM GMT-08:00")
wb.save(os.path.join(CORPUS, PL_FILE))
for rec in pl_records:
    assert sum(rec["period_cents"]) == rec["total_cents"]
sect = {"income": sum(inc), "cogs": sum(cogs), "expenses": sum(exp), "other_expenses": sum(oexp)}
for k, tot in sect.items():
    assert sum(x["total_cents"] for x in pl_records if x["section"] == k) == tot
for m in range(12):
    assert inc[m] - cogs[m] - exp[m] - oexp[m] == ni[m]
assert sect["income"] - sect["cogs"] - sect["expenses"] - sect["other_expenses"] == NET_INCOME
write_truth(PL_FILE, {
    "doc": PL_FILE, "status": "extracted", "doc_type": "profit_and_loss",
    "records": pl_records,
    "controls": {"periods": PERIODS, "net_income_period_cents": ni, "net_income_total_cents": sum(ni),
                 "section_totals": sect},
    "flags": [], "expected_flags": [],
})
SUMMARY[PL_FILE] = {"records": len(pl_records), "net_income": sum(ni), "sections": sect,
                    "text_cells": pl_text}

# ======================================================================
# File 5: Sales register (hand-edited)
# ======================================================================
SR_FILE = "sales_register_2023.xlsx"
docs = [dict(kind="inv", no=str(i["no"]), date=i["date"], customer=i["customer"], lines=i["lines"],
             amount_cents=i["amount_cents"]) for i in invoices]
docs.append(dict(kind="cm", no=CM["no"], date=CM["date"], customer=CM["customer"],
                 lines=[{"item": f"Credit memo - damaged cases (Inv {CM['ref_inv']})", "qty": 1,
                         "rate_cents": -45000, "amount_cents": -45000}],
                 amount_cents=-45000))
docs.sort(key=lambda d: (d["date"], d["no"]))
feb = [d for d in docs if d["date"].month == 2]
bad_date_doc = feb[-1]  # last Feb invoice printed as 2/30/2023
nov = [d for d in docs if d["date"].month == 11]
typo_doc = nov[1]
for d in docs:
    d["print"] = None
    d["date_issue"] = False
bad_date_doc["print"] = "2/30/2023"
bad_date_doc["date_issue"] = True
typo_doc["print"] = typo_doc["date"].strftime("%m/%d/") + "2203"
typo_doc["date_issue"] = True
others = [d for d in docs if not d["date_issue"]]
for d in orng.sample(others, round(0.10 * len(docs))):
    d["print"] = d["date"].strftime("%m/%d/%Y")

wb = openpyxl.Workbook()
ws = wb.active
ws.title = "Sales Register"
ws["A1"] = f"{COMPANY} — Sales Register FY2023"
ws["A1"].font = Font(bold=True, size=13)
for i, h in enumerate(["Invoice No", "Date", "Customer", "Item", "Qty", "Rate", "Amount"], 1):
    ws.cell(row=3, column=i, value=h).font = BOLD
r = 4
sr_records = []
period_totals = {}
qsum = 0
all_lines = []  # (row, amount, doc no) for stray choice
stray = None
for m in range(1, 13):
    mdocs = [d for d in docs if d["date"].month == m]
    msum = 0
    for d in mdocs:
        for li, ln in enumerate(d["lines"]):
            if li == 0:
                ws.cell(row=r, column=1, value=int(d["no"]) if d["no"].isdigit() else d["no"])
                if d["print"]:
                    ws.cell(row=r, column=2, value=d["print"])
                else:
                    ws.cell(row=r, column=2, value=dt_of(d["date"])).number_format = "mm/dd/yyyy"
                ws.cell(row=r, column=3, value=d["customer"])
                d["row"] = r
            ws.cell(row=r, column=4, value=ln["item"])
            ws.cell(row=r, column=5, value=ln["qty"])
            ws.cell(row=r, column=6, value=xnum(ln["rate_cents"])).number_format = "#,##0.00"
            ws.cell(row=r, column=7, value=xnum(ln["amount_cents"])).number_format = "#,##0.00"
            assert ln["qty"] * ln["rate_cents"] == ln["amount_cents"]
            all_lines.append((r, ln["amount_cents"], d["no"], m))
            r += 1
        assert sum(ln["amount_cents"] for ln in d["lines"]) == d["amount_cents"]
        msum += d["amount_cents"]
        sr_records.append({"invoice_no": d["no"],
                           "date": None if d is bad_date_doc else iso(d["date"]),
                           "customer": d["customer"], "amount_cents": d["amount_cents"]})
        if d["date_issue"]:
            sr_records[-1]["date_issue"] = True
    if m == 12:
        _inv_amts = {d["amount_cents"] for d in docs}
        _cnt = defaultdict(int)
        for x in all_lines:
            _cnt[x[1]] += 1
        cands = [x for x in all_lines if x[3] in (9, 10) and x[1] > 0
                 and _cnt[x[1]] == 1 and x[1] not in _inv_amts]
        src = orng.choice(cands)
        ws.cell(row=r, column=7, value=xnum(src[1])).number_format = "#,##0.00"
        stray = {"row": r, "amount_cents": src[1], "dup_of_row": src[0], "dup_of_invoice": src[2]}
        r += 1
    ws.cell(row=r, column=1, value=f"Total {MONTHS[m - 1]} 2023").font = BOLD
    c = ws.cell(row=r, column=7, value=xnum(msum))
    c.number_format = "#,##0.00"
    c.font = BOLD
    period_totals[f"2023-{m:02d}"] = msum
    qsum += msum
    r += 1
    if m % 3 == 0:
        ws.cell(row=r, column=1, value=f"TOTAL Q{m // 3} 2023").font = BOLD
        c = ws.cell(row=r, column=7, value=xnum(qsum))
        c.number_format = "#,##0.00"
        c.font = BOLD
        qsum = 0
        r += 1
inv_sum = sum(x["amount_cents"] for x in sr_records)
assert inv_sum == sum(period_totals.values())
assert inv_sum == -ACTIVITY["4000"]
grand_printed = inv_sum + stray["amount_cents"]
r += 1
ws.cell(row=r, column=1, value="GRAND TOTAL").font = BOLD
c = ws.cell(row=r, column=7, value=xnum(grand_printed))
c.number_format = "#,##0.00"
c.font = BOLD
grand_row = r
for col, w in zip("ABCDEFG", (14, 12, 26, 40, 7, 10, 13)):
    ws.column_dimensions[col].width = w
wb.save(os.path.join(CORPUS, SR_FILE))
assert grand_printed - inv_sum == stray["amount_cents"]
# ledger invoice amounts match register
led_amt = {t["num"]: t["lines"][0]["amount_cents"] for t in TXNS if t["type"] == "Invoice"}
for rec in sr_records:
    if rec["invoice_no"] != "CM-1050":
        assert led_amt[rec["invoice_no"]] == rec["amount_cents"]
assert len(sr_records) == 73
bd, ty = bad_date_doc, typo_doc
sr_flags = [
    {"code": "stray_value_row",
     "detail": f"Row {stray['row']}: value {money(stray['amount_cents'])} in column G only (A-F blank) after the last "
               f"December invoice line, before 'Total December 2023'; duplicates the line amount in row "
               f"{stray['dup_of_row']} (invoice {stray['dup_of_invoice']}). Not an invoice line; excluded."},
    {"code": "grand_total_mismatch",
     "detail": f"GRAND TOTAL (row {grand_row}) printed {money(grand_printed)} but sum of invoices = sum of monthly "
               f"totals = {money(inv_sum)}; difference {money(stray['amount_cents'])} equals the stray value in row "
               f"{stray['row']}."},
    {"code": "invalid_date",
     "detail": f"Invoice {bd['no']} (row {bd['row']}, {bd['customer']}): date printed '2/30/2023' does not exist; "
               f"date set to null (listed under February)."},
    {"code": "year_typo",
     "detail": f"Invoice {ty['no']} (row {ty['row']}, {ty['customer']}): date printed '{ty['print']}'; year 2203 is a "
               f"typo, read as {iso(ty['date'])} (listed under November)."},
]
write_truth(SR_FILE, {
    "doc": SR_FILE, "status": "extracted", "doc_type": "sales_register",
    "records": sr_records,
    "controls": {"printed_grand_total_cents": grand_printed, "period_totals": period_totals},
    "flags": sr_flags,
    "expected_flags": [
        f"Stray value {money(stray['amount_cents'])} in row {stray['row']} (column G only, before 'Total December 2023'), "
        f"duplicate of row {stray['dup_of_row']}; GRAND TOTAL {money(grand_printed)} exceeds the sum of invoices "
        f"{money(inv_sum)} by exactly that amount",
        f"Invalid date '2/30/2023' on invoice {bd['no']} (row {bd['row']})",
        f"Year typo '{ty['print']}' on invoice {ty['no']} (row {ty['row']}), should be 2023",
    ],
})
SUMMARY[SR_FILE] = {"records": len(sr_records), "inv_sum": inv_sum, "grand_printed": grand_printed,
                    "stray": stray, "bad_date": (bd["no"], bd["row"], iso(bd["date"])),
                    "typo": (ty["no"], ty["row"], ty["print"]), "grand_row": grand_row,
                    "text_dates": sum(1 for d in docs if d["print"] and not d["date_issue"])}

# ======================================================================
# _ledger.json
# ======================================================================
ledger = {
    "company": COMPANY, "period": ["2023-01-01", "2023-12-31"],
    "sign_convention": "debit +, cents",
    "chart": [{"code": c, "name": n, "full_name": NAME[c], "type": t,
               "parent": (p if p not in (None, "PARENT") else None), "is_parent": p == "PARENT",
               "xero_name": XERO.get(c)} for c, n, t, p in CHART],
    "beginning_balances": {NAME[c]: BEGIN[c] for c in LEAVES},
    "ending_balances": {NAME[c]: END[c] for c in LEAVES},
    "activity": {NAME[c]: ACTIVITY[c] for c in LEAVES},
    "monthly_pl_natural": {NAME[c]: MONTHLY[c] for c in PL_CODES},
    "net_income_cents": NET_INCOME,
    "transactions": [{"id": t["id"], "date": iso(t["date"]), "type": t["type"], "num": t["num"],
                      "name": t["name"], "memo": t["memo"],
                      "lines": [{"account": NAME[l["account"]], "amount_cents": l["amount_cents"]}
                                for l in t["lines"]]} for t in ORDERED],
    "invoices": [{"no": str(i["no"]), "date": iso(i["date"]), "customer": i["customer"],
                  "amount_cents": i["amount_cents"], "paid": iso(i["paid"]), "lines": i["lines"]}
                 for i in invoices],
    "credit_memo": {"no": CM["no"], "date": iso(CM["date"]), "customer": CM["customer"],
                    "amount_cents": -CM["amount_cents"]},
    "bills": [{"num": b["num"], "date": iso(b["date"]), "vendor": b["vendor"],
               "amount_cents": b["amount_cents"], "paid": iso(b["paid"])} for b in bills],
}
write_truth("_ledger", ledger)
print(json.dumps(SUMMARY, indent=1, default=str))
