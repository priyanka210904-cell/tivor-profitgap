"""Recipe: Taylor Devices FY2024 10-K Financial Report (SEC XBRL viewer export, .xlsx).
Reads balance sheet, income statement and cash flow sheets; emits SCHEMA_US financial_statements JSON."""
import json, re, sys, datetime, os
from decimal import Decimal, ROUND_HALF_UP
import openpyxl

SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/ustest/corpus/taylor_devices_FY2024_10K_Financial_Report.xlsx"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "taylor_devices_FY2024_10K_Financial_Report.xlsx.json")
if len(sys.argv) > 1:
    OUT = sys.argv[1]

MONTHS = {m: i for i, m in enumerate(["jan","feb","mar","apr","may","jun","jul","aug","sep","oct","nov","dec"], 1)}
def parse_date(s):
    if not isinstance(s, str): return None
    m = re.match(r"\s*([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2}),\s*(\d{4})\s*$", s)
    if not m or m.group(1).lower() not in MONTHS: return None
    return datetime.date(int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2)))

def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)

def to_cents(v, scale):
    return int((Decimal(str(v)) * scale * 100).quantize(Decimal(1), ROUND_HALF_UP))

def scale_of(title):
    t = title.lower()
    if "in thousands" in t: return "thousands", 1000
    if "in millions" in t: return "millions", 1000000
    return "units", 1

def months_back(d, n):
    # period start = day after (period_end minus n months)
    y, m = d.year, d.month - n
    while m <= 0: m += 12; y -= 1
    import calendar
    last = calendar.monthrange(y, m)[1]
    day = min(d.day, last)
    # if period end is month end, the prior anchor is that month's end
    if d.day == calendar.monthrange(d.year, d.month)[1]: day = last
    return datetime.date(y, m, day) + datetime.timedelta(days=1)

wb = openpyxl.load_workbook(SRC, data_only=True)
flags, records, scales = [], [], set()

def find_sheet(prefix_re):
    for ws in wb.worksheets:
        a1 = ws.cell(1, 1).value
        if isinstance(a1, str) and re.match(prefix_re, a1, re.I) and "parenthetical" not in a1.lower():
            return ws
    return None

def read_statement(ws, statement):
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    title = rows[0][0]
    sname, sc = scale_of(title)
    scales.add(sname)
    # locate date header columns and duration header
    date_cols, months = {}, None
    hdr_end = 0
    for i, r in enumerate(rows[:3]):
        for j, c in enumerate(r):
            if isinstance(c, str):
                mm = re.match(r"\s*(\d+)\s+Months Ended", c)
                if mm: months = int(mm.group(1))
            d = parse_date(c)
            if d: date_cols[j] = d; hdr_end = i
    out = []
    for r in rows[hdr_end + 1:]:
        label = r[0]
        if not isinstance(label, str) or not label.strip(): continue
        if label.startswith("["): continue  # footnote legend row
        for j, d in date_cols.items():
            v = r[j] if j < len(r) else None
            if not is_num(v): continue
            rec = {"statement": statement, "label": label.strip(), "period_end": d.isoformat(),
                   "period_start": None, "value_cents": to_cents(v, sc)}
            if statement != "balance_sheet":
                rec["period_start"] = months_back(d, months).isoformat() if months else None
            out.append(rec)
    return title, months, date_cols, out

bs = find_sheet(r"Consolidated Balance Sheets")
inc = find_sheet(r"Consolidated Statements of (Income|Operations)")
cf = find_sheet(r"Consolidated Statements of Cash Flows")
def val0(st, d, label):
    for r in records:
        if r["statement"] == st and r["period_end"] == d and r["label"] == label: return r["value_cents"]
    return None
controls = {"balance_sheet": {}, "income_statement": {}, "cash_flow": {}}

def pick(recs, d, pats, exact=False):
    for p in pats:
        for r in recs:
            if r["period_end"] == d and (r["label"].lower() == p.lower() if exact else re.search(p, r["label"], re.I)):
                return r["value_cents"]
    return None

for ws, st in ((bs, "balance_sheet"), (inc, "income_statement"), (cf, "cash_flow")):
    if ws is None:
        flags.append({"code": "missing_statement", "detail": st}); continue
    title, months, dcols, recs = read_statement(ws, st)
    if st != "balance_sheet":
        flags.append({"code": "period_start_derived", "detail": f"{st}: period_start derived from header '{months} Months Ended' and period_end (not printed as a date)."})
    if st == "income_statement":
        # EPS rows are per-share dollars, not money totals: store as cents per share in controls, and in records as printed*100
        for r in recs:
            if re.search(r"per (common )?share", r["label"], re.I):
                r["unit"] = "cents_per_share"
    records.extend(recs)
    for d in sorted({dd.isoformat() for dd in dcols.values()}):
        c = {}
        if st == "balance_sheet":
            c["total_assets"] = pick(recs, d, ["Total assets", "Assets"], exact=True)
            c["total_liabilities"] = pick(recs, d, ["Total liabilities", "Liabilities"], exact=True)
            c["total_equity"] = pick(recs, d, [r"^Total stockholders'? equity$", r"^Total shareholders'? equity$", r"^Total equity$"])
            c["total_liabilities_and_equity"] = pick(recs, d, [r"^Total liabilities and (stockholders'? )?equity$", r"^Liabilities and Equity$"])
        elif st == "income_statement":
            c["revenue"] = pick(recs, d, [r"^(Total )?(net )?(sales|revenues?)", r"^Sales, net"])
            c["net_income"] = pick(recs, d, [r"^Net income$", r"^Net (income|earnings)"])
            c["eps_basic"] = pick(recs, d, [r"^Basic earnings per"])
            c["eps_diluted"] = pick(recs, d, [r"^Diluted earnings per"])
        else:
            c["net_cash_operating"] = pick(recs, d, [r"^Net (cash (provided by|from) )?operating activities"])
            c["net_cash_investing"] = pick(recs, d, [r"^Net (cash (used in|from) )?investing activities"])
            c["net_cash_financing"] = pick(recs, d, [r"^Net (cash (provided by|used in|from) )?financing activities"])
            c["net_change_in_cash"] = pick(recs, d, [r"^Net (change|increase|decrease).* in cash"])
            c["cash_beginning"] = pick(recs, d, [r"beginning"])
            c["cash_ending"] = pick(recs, d, [r"ending"])
        controls[st][d] = c

for d, c in controls["balance_sheet"].items():
    if c["total_liabilities"] is None:
        flags.append({"code": "total_liabilities_not_printed", "detail": f"{d}: no 'Total liabilities' line; only 'Total current liabilities' ({val0('balance_sheet', d, 'Total current liabilities')}) is printed and there are no non-current liability lines. Left null."})
flags.append({"code": "xbrl_total_labels", "detail": "Balance sheet totals are printed with XBRL renderer labels 'Assets' (total assets) and 'Liabilities and Equity' (total liabilities and equity); labels kept as printed."})
flags.append({"code": "excluded", "detail": "Excluded per instruction: Document and Entity Information, Balance Sheets - Parenthetical, Statement of Stockholders' Equity, all note sheets; footnote reference column ([1]..[7]) and footnote legend rows ignored."})
flags.append({"code": "eps_units", "detail": "EPS records (Basic/Diluted earnings per common share) are per-share amounts: value_cents = cents per share (2.68 -> 268), tagged unit=cents_per_share; not dollar totals."})
flags.append({"code": "scale", "detail": "Sheet headers read 'USD ($)' with no 'in thousands'; amounts treated as whole dollars."})

doc = {"doc": os.path.basename(SRC), "status": "extracted", "doc_type": "financial_statements",
       "scale_printed": scales.pop() if len(scales) == 1 else "mixed",
       "records": records, "controls": controls, "flags": flags}

# ---------------- consistency checks (identities offered by the document) ----------------
def val(st, d, label):
    for r in records:
        if r["statement"] == st and r["period_end"] == d and r["label"] == label: return r["value_cents"]
    return None
def rng(st, d, start_label, end_label):
    seq = [r for r in records if r["statement"] == st and r["period_end"] == d]
    labs = [r["label"] for r in seq]
    i, j = labs.index(start_label), labs.index(end_label)
    return seq[i:j]
checks = []
def chk(name, a, b):
    ok = a is not None and b is not None and a == b
    checks.append((name, ok, a, b))
    if not ok: flags.append({"code": "identity_mismatch", "detail": f"{name}: {a} vs {b} (diff {None if a is None or b is None else a-b})"})

for d, c in controls["balance_sheet"].items():
    ca = rng("balance_sheet", d, "Cash and cash equivalents", "Total current assets")
    chk(f"BS {d} current assets sum", sum(r["value_cents"] for r in ca), val("balance_sheet", d, "Total current assets"))
    nca = rng("balance_sheet", d, "Maintenance and other inventory, net (Note 5)", "Assets")
    chk(f"BS {d} total assets = current + noncurrent", val("balance_sheet", d, "Total current assets") + sum(r["value_cents"] for r in nca), c["total_assets"])
    cl = rng("balance_sheet", d, "Accounts payable", "Total current liabilities")
    chk(f"BS {d} current liabilities sum", sum(r["value_cents"] for r in cl), val("balance_sheet", d, "Total current liabilities"))
    eq = rng("balance_sheet", d, "Common Stock, Value", "Total stockholders' equity")
    chk(f"BS {d} equity sum", sum(r["value_cents"] for r in eq), c["total_equity"])
    chk(f"BS {d} assets = current liabilities + equity", c["total_assets"], val("balance_sheet", d, "Total current liabilities") + c["total_equity"])
    chk(f"BS {d} assets = L&E", c["total_assets"], c["total_liabilities_and_equity"])
for d, c in controls["income_statement"].items():
    v = lambda l: val("income_statement", d, l)
    chk(f"IS {d} gross profit", v("Sales, net (Note 9)") - v("Cost of goods sold"), v("Gross profit"))
    chk(f"IS {d} operating income", v("Gross profit") - v("Research and development costs") - v("Selling, general and administrative expenses"), v("Operating income"))
    chk(f"IS {d} other income", v("Interest, net") + v("Miscellaneous"), v("Total other income, net"))
    chk(f"IS {d} pretax", v("Operating income") + v("Total other income, net"), v("Income before provision for income taxes"))
    chk(f"IS {d} net income", v("Income before provision for income taxes") - v("Provision for income taxes (Note 10)"), c["net_income"])
    if d in controls["cash_flow"]:
        chk(f"IS {d} net income = CF net income", c["net_income"], val("cash_flow", d, "Net income"))
for d, c in controls["cash_flow"].items():
    op = rng("cash_flow", d, "Net income", "Net operating activities")
    chk(f"CF {d} operating sum", sum(r["value_cents"] for r in op), c["net_cash_operating"])
    inv = rng("cash_flow", d, "Acquisition of property and equipment", "Net investing activities")
    chk(f"CF {d} investing sum", sum(r["value_cents"] for r in inv), c["net_cash_investing"])
    fin = rng("cash_flow", d, "Proceeds from issuance of common stock", "Net financing activities")
    chk(f"CF {d} financing sum", sum(r["value_cents"] for r in fin), c["net_cash_financing"])
    chk(f"CF {d} op+inv+fin = change", c["net_cash_operating"] + c["net_cash_investing"] + c["net_cash_financing"], c["net_change_in_cash"])
    chk(f"CF {d} begin + change = end", c["cash_beginning"] + c["net_change_in_cash"], c["cash_ending"])
    if d in controls["balance_sheet"]:
        chk(f"CF {d} ending cash = BS cash", c["cash_ending"], val("balance_sheet", d, "Cash and cash equivalents"))
    prior = [p for p in controls["balance_sheet"] if p < d]
    if prior:
        chk(f"CF {d} beginning cash = prior BS cash", c["cash_beginning"], val("balance_sheet", max(prior), "Cash and cash equivalents"))
for d, c in controls["income_statement"].items():
    if d in controls["balance_sheet"]:
        prior = [p for p in controls["balance_sheet"] if p < d]
        if prior:
            # retained earnings roll (no dividends printed on face statements)
            re_now = val("balance_sheet", d, "Retained earnings"); re_prev = val("balance_sheet", max(prior), "Retained earnings")
            chk(f"RE roll {d}: prior RE + NI = RE", re_prev + c["net_income"], re_now)

for d in controls["cash_flow"]:
    if not [p for p in controls["balance_sheet"] if p < d]:
        flags.append({"code": "not_verifiable", "detail": f"CF {d} beginning cash {controls['cash_flow'][d]['cash_beginning']} cents has no prior balance sheet column to tie to (only the CF begin+change=end identity is checked)."})
doc["identity_checks"] = [{"check": n, "ties": ok} for n, ok, a, b in checks]
json.dump(doc, open(OUT, "w"), indent=1)
print(f"records={len(records)} checks={len(checks)} failing={sum(1 for x in checks if not x[1])}")
for n, ok, a, b in checks:
    print(("OK  " if ok else "FAIL"), n, a, b)
