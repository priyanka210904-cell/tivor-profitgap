"""Recipe: Crown Crafts FY2024 10-K financial report (SEC XBRL viewer Excel export).
Reads the three primary statements and writes the schema JSON."""
import json, re, sys, os
from datetime import datetime, timedelta
from decimal import Decimal
import openpyxl

SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/ustest/corpus/crown_crafts_FY2024_10K_Financial_Report.xlsx"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "crown_crafts_FY2024_10K_Financial_Report.xlsx.json")
if len(sys.argv) > 1: OUT = sys.argv[1]

SCALES = {"thousands": 1000, "millions": 1000000, "units": 1}

def pdate(s):
    s = re.sub(r"\s+", " ", str(s)).strip()
    return datetime.strptime(s, "%b. %d, %Y").date() if "." in s.split()[0] else datetime.strptime(s, "%b %d, %Y").date()

def find_date(s):
    m = re.search(r"([A-Z][a-z]{2}\.? \d{1,2}, \d{4})", str(s))
    return pdate(m.group(1)) if m else None

def scale_of(title):
    t = title.lower()
    m = re.search(r"\$ in (thousands|millions)", t)
    return m.group(1) if m else "units"

def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)

wb = openpyxl.load_workbook(SRC, data_only=True)
flags = []

def sheet_by_title(prefix):
    for ws in wb.worksheets:
        a1 = str(ws["A1"].value or "")
        if a1.startswith(prefix) and "Parenthetical" not in a1:
            return ws
    raise SystemExit("missing sheet " + prefix)

STMTS = [("balance_sheet", "Consolidated Balance Sheets"),
         ("income_statement", "Consolidated Statements of Income"),
         ("cash_flow", "Consolidated Statements of Cash Flows")]

# Prior fiscal year-end (for the earliest period_start) from the equity statement's opening balance date.
eq = sheet_by_title("Consolidated Statements of Changes In Shareholders' Equity")
opening_dates = sorted(d for d in (find_date(r[0]) for r in eq.iter_rows(values_only=True) if r[0] and str(r[0]).startswith("Balances at")) if d)

records, sheet_meta = [], {}
for stmt, prefix in STMTS:
    ws = sheet_by_title(prefix)
    rows = list(ws.iter_rows(values_only=True))
    title = str(rows[0][0])
    scale = scale_of(title)
    mult = SCALES[scale]
    # header: find row with dates in columns B..
    hdr_idx = None
    for i, r in enumerate(rows[:3]):
        ds = [find_date(c) if c else None for c in r[1:]]
        if any(ds):
            hdr_idx, dates = i, ds
            break
    cols = [(j + 1, d) for j, d in enumerate(dates) if d]
    sheet_meta[stmt] = {"sheet": ws.title, "title": title, "scale": scale, "periods": [d.isoformat() for _, d in cols]}
    ends_sorted = sorted(d for _, d in cols)
    def pstart(d):
        if stmt == "balance_sheet": return None
        prior = [e for e in ends_sorted if e < d]
        if prior: return (prior[-1] + timedelta(days=1)).isoformat()
        prior = [e for e in opening_dates if e < d]
        return (prior[-1] + timedelta(days=1)).isoformat() if prior else None
    section = None
    for ri, r in enumerate(rows[hdr_idx + 1:], start=hdr_idx + 2):
        label = r[0]
        if label is None: continue
        label = re.sub(r"\s+", " ", str(label)).strip()
        vals = [r[c] for c, _ in cols]
        if not any(is_num(v) for v in vals):
            section = label.rstrip(":")
            continue
        low = label.lower()
        if "(in shares)" in low:
            flags.append({"code": "excluded_share_count", "detail": f"{stmt} row {ri} '{label}' is a share count (thousands of shares), not money; excluded from records."})
            continue
        per_share = "(in dollars per share)" in low or low.startswith(("earnings per share", "net income per share", "basic earnings", "diluted earnings"))
        for (c, d), v in zip(cols, vals):
            if not is_num(v): continue
            if per_share:
                cents = int((Decimal(str(v)) * 100).to_integral_value())
            else:
                cents = int((Decimal(str(v)) * mult * 100).to_integral_value())
            records.append({"statement": stmt, "label": label, "section": section, "row": ri,
                            "period_end": d.isoformat(), "period_start": pstart(d), "value_cents": cents,
                            **({"unit": "cents_per_share"} if per_share else {})})

def get(stmt, pe, pred):
    hits = [x for x in records if x["statement"] == stmt and x["period_end"] == pe and pred(x["label"].lower(), x)]
    return hits[0]["value_cents"] if hits else None

controls = {"balance_sheet": {}, "income_statement": {}, "cash_flow": {}}
for pe in sheet_meta["balance_sheet"]["periods"]:
    controls["balance_sheet"][pe] = {
        "total_assets": get("balance_sheet", pe, lambda l, x: l == "total assets"),
        "total_liabilities": get("balance_sheet", pe, lambda l, x: l == "total liabilities"),
        "total_equity": get("balance_sheet", pe, lambda l, x: l.startswith("total shareholders") or l.startswith("total stockholders") or l == "total equity"),
        "total_liabilities_and_equity": get("balance_sheet", pe, lambda l, x: l.startswith("total liabilities and")),
    }
for pe in sheet_meta["income_statement"]["periods"]:
    eps = get("income_statement", pe, lambda l, x: x.get("unit") == "cents_per_share" and "basic" in l)
    epsd = get("income_statement", pe, lambda l, x: x.get("unit") == "cents_per_share" and "diluted" in l)
    controls["income_statement"][pe] = {
        "revenue": get("income_statement", pe, lambda l, x: l in ("net sales", "revenue", "revenues", "total revenue", "total net sales")),
        "net_income": get("income_statement", pe, lambda l, x: l == "net income"),
        "eps_basic": eps, "eps_diluted": epsd,
    }
for pe in sheet_meta["cash_flow"]["periods"]:
    controls["cash_flow"][pe] = {
        "net_cash_operating": get("cash_flow", pe, lambda l, x: l.startswith("net cash") and "operating" in l),
        "net_cash_investing": get("cash_flow", pe, lambda l, x: l.startswith("net cash") and "investing" in l),
        "net_cash_financing": get("cash_flow", pe, lambda l, x: l.startswith("net cash") and "financing" in l),
        "net_change_in_cash": get("cash_flow", pe, lambda l, x: "in cash and cash equivalents" in l and l.startswith("net")),
        "cash_beginning": get("cash_flow", pe, lambda l, x: "beginning of period" in l),
        "cash_ending": get("cash_flow", pe, lambda l, x: "end of period" in l),
    }

flags.append({"code": "total_liabilities_not_printed", "detail": "Balance sheet prints total current and total non-current liabilities but no total liabilities line; control total_liabilities = null."})
flags.append({"code": "eps_basic_and_diluted_combined", "detail": "Income statement prints one line 'Earnings per share - basic and diluted'; same value used for eps_basic and eps_diluted. EPS stored as cents per share (not scaled by thousands)."})
flags.append({"code": "period_start_derived", "detail": "period_start is the day after the prior fiscal year-end (52/53-week fiscal year). For the earliest year the prior year-end (Apr. 03, 2022) is read from the equity statement's opening balance date; the statement itself only prints '12 Months Ended'."})
flags.append({"code": "supplemental_included", "detail": "Cash flow 'Supplemental cash flow information' and 'Noncash activities' rows printed on the face of the statement are included (section field identifies them); they are not part of the cash identities."})

out = {"doc": os.path.basename(SRC), "status": "extracted", "doc_type": "financial_statements",
       "scale_printed": "thousands", "records": records, "controls": controls, "flags": flags,
       "meta": sheet_meta}
json.dump(out, open(OUT, "w"), indent=1)
print(len(records), "records ->", OUT)
