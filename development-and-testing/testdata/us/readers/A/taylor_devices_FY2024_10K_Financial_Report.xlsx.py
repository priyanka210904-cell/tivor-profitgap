import openpyxl, json, re, sys, os, datetime, calendar
from decimal import Decimal, ROUND_HALF_UP
SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/ustest/corpus/taylor_devices_FY2024_10K_Financial_Report.xlsx"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "taylor_devices_FY2024_10K_Financial_Report.xlsx.json")
if len(sys.argv) > 1: OUT = sys.argv[1]
wb = openpyxl.load_workbook(SRC, data_only=True)
flags = []

def title(ws): return str(ws["A1"].value or "")
def pick(pred):
    for ws in wb.worksheets:
        t = title(ws).lower()
        if pred(t): return ws
    return None
bs = pick(lambda t: "balance sheet" in t and "parenthetical" not in t)
inc = pick(lambda t: ("statements of income" in t or "statements of operations" in t) and "parenthetical" not in t and "comprehensive" not in t)
cf = pick(lambda t: "cash flow" in t and "parenthetical" not in t)

def scale_of(ws):
    t = title(ws)
    m = re.search(r"\b(USD|\$)\b.*?(in thousands|in millions|thousands|millions)?", t, re.I)
    tl = t.lower()
    if "millions" in tl: return 1_000_000, "millions"
    if "thousands" in tl: return 1_000, "thousands"
    return 1, "units"

MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m}
MONTHS.update({m.lower(): i for i, m in enumerate(calendar.month_name) if m})
def parse_date(s):
    if isinstance(s, datetime.datetime): return s.date()
    m = re.match(r"\s*([A-Za-z]+)\.?\s+(\d{1,2}),\s*(\d{4})", str(s or ""))
    if not m: return None
    return datetime.date(int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2)))

def header(ws):
    """returns {col_index: (period_end, months)}"""
    cols = {}
    months_by_col = {}
    for r in range(1, 4):
        for c in range(2, ws.max_column + 1):
            v = ws.cell(r, c).value
            mm = re.search(r"(\d+)\s+Months Ended", str(v or ""), re.I)
            if mm:
                # spread over merged range
                span = [c]
                for rng in ws.merged_cells.ranges:
                    if rng.min_row <= r <= rng.max_row and rng.min_col <= c <= rng.max_col:
                        span = list(range(rng.min_col, rng.max_col + 1))
                for cc in span: months_by_col[cc] = int(mm.group(1))
            d = parse_date(v)
            if d: cols[c] = d
    return {c: (d, months_by_col.get(c)) for c, d in cols.items()}, max(r for r in range(1, 4) if any(parse_date(ws.cell(r, c).value) for c in range(2, ws.max_column + 1)))

def period_start(end, months):
    if not months: return None
    y, m = end.year, end.month - months
    while m <= 0: m += 12; y -= 1
    # start = day after the same day `months` earlier (month-end aware)
    last = calendar.monthrange(y, m)[1]
    d = datetime.date(y, m, min(end.day, last))
    if end.day == calendar.monthrange(end.year, end.month)[1]:
        d = datetime.date(y, m, last)
    return (d + datetime.timedelta(days=1))

def num(v):
    if isinstance(v, bool) or v is None: return None
    if isinstance(v, (int, float)): return v
    s = str(v).strip().replace("$", "").replace(",", "")
    if s in ("", "\xa0", "-", "—"): return None
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    try: x = Decimal(s)
    except Exception: return None
    return -x if neg else x

def cents(v, scale):
    return int((Decimal(str(v)) * scale * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))

records = []
scales = set()
rows_by_stmt = {}
def extract(ws, stmt):
    scale, sname = scale_of(ws); scales.add(sname)
    cols, hdr_row = header(ws)
    rows = []
    for r in range(hdr_row + 1, ws.max_row + 1):
        label = ws.cell(r, 1).value
        if label is None: continue
        label = re.sub(r"\s+", " ", str(label)).strip()
        if label.startswith("[") : continue  # footnote legend row
        vals = {}
        for c, (end, months) in cols.items():
            n = num(ws.cell(r, c).value)
            if n is not None: vals[c] = n
        if not vals: continue
        for c, n in vals.items():
            end, months = cols[c]
            is_eps = "per common share" in label.lower() or "per share" in label.lower()
            rec = {"statement": stmt, "label": label, "period_end": end.isoformat(),
                   "period_start": None if stmt == "balance_sheet" else (period_start(end, months).isoformat() if months else None),
                   "value_cents": cents(n, 1) if is_eps else cents(n, scale)}
            if is_eps: rec["unit"] = "cents_per_share"
            records.append(rec)
        rows.append((label, {cols[c][0].isoformat(): cents(n, 1 if ("per share" in label.lower() or "per common share" in label.lower()) else scale) for c, n in vals.items()}))
    rows_by_stmt[stmt] = rows
    return cols

for ws, st in ((bs, "balance_sheet"), (inc, "income_statement"), (cf, "cash_flow")):
    if ws is None:
        flags.append({"code": "statement_missing", "detail": st}); continue
    extract(ws, st)

def find(stmt, pats, first=True):
    hits = [v for l, v in rows_by_stmt.get(stmt, []) if any(re.search(p, l, re.I) for p in pats)]
    return (hits[0] if first else hits[-1]) if hits else {}

controls = {"balance_sheet": {}, "income_statement": {}, "cash_flow": {}}
ta = find("balance_sheet", [r"^total assets$", r"^assets$"])
tl = find("balance_sheet", [r"^total liabilities$", r"^liabilities$"])
te = find("balance_sheet", [r"^total stockholders'? equity$", r"^total (shareholders'?|stockholders'?) equity$", r"^total equity$"])
tle = find("balance_sheet", [r"^total liabilities and", r"^liabilities and"])
for pe in ta:
    controls["balance_sheet"][pe] = {"total_assets": ta.get(pe), "total_liabilities": tl.get(pe),
        "total_equity": te.get(pe), "total_liabilities_and_equity": tle.get(pe)}
rev = rows_by_stmt["income_statement"][0][1] if rows_by_stmt.get("income_statement") else {}
ni = find("income_statement", [r"^net income$", r"^net (loss|income \(loss\))"])
eb = find("income_statement", [r"^basic earnings per"])
ed = find("income_statement", [r"^diluted earnings per"])
for pe in rev:
    controls["income_statement"][pe] = {"revenue": rev.get(pe), "net_income": ni.get(pe),
        "eps_basic": eb.get(pe), "eps_diluted": ed.get(pe)}
op = find("cash_flow", [r"^net (cash .*)?operating activities"])
iv = find("cash_flow", [r"^net (cash .*)?investing activities"])
fi = find("cash_flow", [r"^net (cash .*)?financing activities"])
ch = find("cash_flow", [r"^net (change|increase|decrease).* in cash"])
cb = find("cash_flow", [r"cash.*beginning"])
ce = find("cash_flow", [r"cash.*ending|cash.*end of"])
for pe in op:
    controls["cash_flow"][pe] = {"net_cash_operating": op.get(pe), "net_cash_investing": iv.get(pe),
        "net_cash_financing": fi.get(pe), "net_change_in_cash": ch.get(pe), "cash_beginning": cb.get(pe), "cash_ending": ce.get(pe)}

out = {"doc": os.path.basename(SRC), "status": "extracted", "doc_type": "financial_statements",
       "scale_printed": scales.pop() if len(scales) == 1 else "mixed",
       "records": records, "controls": controls, "flags": flags}

# ---- consistency checks (only flag; never adjust) ----
def chk(name, a, b, pe):
    if a is None or b is None: return
    if a != b: flags.append({"code": "identity_mismatch", "detail": f"{name} {pe}: {a} vs {b} diff {a-b} cents"})
    else: checks.append(f"{name} {pe}")
checks = []
def rowv(stmt, label, pe):
    for l, v in rows_by_stmt[stmt]:
        if l == label: return v.get(pe)
bsr = rows_by_stmt["balance_sheet"]
labels = [l for l, _ in bsr]
for pe, c in controls["balance_sheet"].items():
    chk("A=L+E(printed totals)", c["total_assets"], c["total_liabilities_and_equity"], pe)
    vals = [(l, v.get(pe)) for l, v in bsr]
    i_tca = labels.index("Total current assets"); i_ta = labels.index("Assets")
    chk("total current assets", sum(v for _, v in vals[:i_tca]), vals[i_tca][1], pe)
    chk("total assets", sum(v for _, v in vals[:i_ta] if True) - vals[i_tca][1], vals[i_ta][1], pe)
    i_tcl = labels.index("Total current liabilities"); i_te = labels.index("Total stockholders' equity"); i_le = labels.index("Liabilities and Equity")
    chk("total current liabilities", sum(v for _, v in vals[i_ta+1:i_tcl]), vals[i_tcl][1], pe)
    chk("total equity", sum(v for _, v in vals[i_tcl+1:i_te]), vals[i_te][1], pe)
    chk("L&E = TCL + equity", vals[i_tcl][1] + vals[i_te][1], vals[i_le][1], pe)
for pe in controls["income_statement"]:
    g = lambda l: rowv("income_statement", l, pe)
    chk("gross profit", g("Sales, net (Note 9)") - g("Cost of goods sold"), g("Gross profit"), pe)
    chk("operating income", g("Gross profit") - g("Research and development costs") - g("Selling, general and administrative expenses"), g("Operating income"), pe)
    chk("other income", g("Interest, net") + g("Miscellaneous"), g("Total other income, net"), pe)
    chk("pretax", g("Operating income") + g("Total other income, net"), g("Income before provision for income taxes"), pe)
    chk("net income", g("Income before provision for income taxes") - g("Provision for income taxes (Note 10)"), g("Net income"), pe)
    chk("NI links to CF", controls["income_statement"][pe]["net_income"], rowv("cash_flow", "Net income", pe), pe)
cfr = rows_by_stmt["cash_flow"]; cl = [l for l, _ in cfr]
for pe, c in controls["cash_flow"].items():
    vals = [v.get(pe) for _, v in cfr]
    io = cl.index("Net operating activities"); ii = cl.index("Net investing activities"); iff = cl.index("Net financing activities")
    chk("CFO sum", sum(vals[:io]), vals[io], pe)
    chk("CFI sum", sum(vals[io+1:ii]), vals[ii], pe)
    chk("CFF sum", sum(vals[ii+1:iff]), vals[iff], pe)
    chk("net change", c["net_cash_operating"] + c["net_cash_investing"] + c["net_cash_financing"], c["net_change_in_cash"], pe)
    chk("beg+change=end", c["cash_beginning"] + c["net_change_in_cash"], c["cash_ending"], pe)
    chk("CF end cash = BS cash", c["cash_ending"], rowv("balance_sheet", "Cash and cash equivalents", pe), pe)
# prior-year BS cash vs current-year beginning
out["checks_passed"] = checks
flags.append({"code": "total_liabilities_not_printed", "detail": "Balance sheet prints only 'Total current liabilities' (no non-current liabilities, no 'Total liabilities' line); controls.total_liabilities left null."})
flags.append({"code": "labels_xbrl_rendered", "detail": "Source is an SEC XBRL 'Financial Report' rendering; some labels are XBRL element names (e.g. 'Assets', 'Liabilities and Equity', 'Common Stock, Value') rather than the printed 10-K captions. Labels kept as in file."})
flags.append({"code": "scale_units", "detail": "Sheet headers say 'USD ($)' with no thousands/millions scale; values are whole dollars. EPS stored as cents per share (unit field)."})
flags.append({"code": "excluded", "detail": "Excluded: Document and Entity Information, balance sheet parenthetical, statement of stockholders' equity, all notes/detail sheets; footnote marker column [n] and footnote legend rows ignored."})
json.dump(out, open(OUT, "w"), indent=1)
print(len(records), "records;", len(checks), "checks passed;", [f for f in flags if f["code"] == "identity_mismatch"])
