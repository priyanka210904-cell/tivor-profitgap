"""Recipe: Crown Crafts FY2024 10-K Financial Report (SEC XBRL R-file workbook).
Extracts balance sheet, income statement and cash flow sheets for every period column.
Usage: python <this> [out_path]
"""
import sys, re, json, datetime as dt
from decimal import Decimal, ROUND_HALF_UP
import openpyxl

SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/ustest/corpus/crown_crafts_FY2024_10K_Financial_Report.xlsx"
OUT = sys.argv[1] if len(sys.argv) > 1 else SRC.rsplit("/", 1)[0].replace("/corpus", "/readers/A") + "/crown_crafts_FY2024_10K_Financial_Report.xlsx.json"
DOC = SRC.rsplit("/", 1)[1]

wb = openpyxl.load_workbook(SRC, data_only=True)
flags = []

def find_sheet(pattern):
    for ws in wb.worksheets:
        t = str(ws["A1"].value or "")
        if re.match(pattern, t) and "Parenthetical" not in t:
            return ws
    raise SystemExit("sheet not found: " + pattern)

STATEMENTS = {
    "balance_sheet": find_sheet(r"Consolidated Balance Sheets"),
    "income_statement": find_sheet(r"Consolidated Statements of (Income|Operations)"),
    "cash_flow": find_sheet(r"Consolidated Statements of Cash Flows"),
}

SCALES = {"Thousands": 1000, "Millions": 1000000}
def scale_of(title):
    m = re.search(r"\$ in (Thousands|Millions)", title)
    return (SCALES[m.group(1)], m.group(1).lower()) if m else (1, "units")

def parse_date(s):
    s = re.sub(r"\s+", " ", str(s)).strip()
    for fmt in ("%b. %d, %Y", "%b %d, %Y", "%B %d, %Y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None

def header(ws):
    """Return (first data row, {col: (period_end, months)})."""
    cols = {}
    r1 = [c.value for c in ws[1]]
    r2 = [c.value for c in ws[2]]
    d1 = [parse_date(v) if v else None for v in r1]
    if any(d1[1:]):
        for j, d in enumerate(d1):
            if j and d:
                cols[j] = (d, None)
        return 2, cols
    months = None
    for j in range(1, len(r1)):
        if r1[j]:
            m = re.match(r"(\d+) Months Ended", str(r1[j]))
            months = int(m.group(1)) if m else None
        d = parse_date(r2[j]) if r2[j] else None
        if d:
            cols[j] = (d, months)
    return 3, cols

def to_cents(v, mult):
    return int((Decimal(str(v)) * mult * 100).to_integral_value(ROUND_HALF_UP))

# all dates printed anywhere in the workbook (for fiscal-year starts)
DATE_RE = re.compile(r"(January|February|March|April|May|June|July|August|September|October|November|December) \d{1,2}, \d{4}")
all_dates = set()
for ws in wb.worksheets:
    for row in ws.iter_rows(values_only=True):
        for v in row:
            if isinstance(v, str):
                for m in DATE_RE.finditer(v):
                    d = parse_date(m.group(0))
                    if d:
                        all_dates.add(d)

bs_ws = STATEMENTS["balance_sheet"]
_, bs_cols = header(bs_ws)
bs_dates = sorted(d for d, _ in bs_cols.values())

def period_start(end, months):
    # prior fiscal year end: balance-sheet date or a date printed in the document 357-371 days earlier
    if months != 12:
        cands = []
    else:
        in_win = lambda d: 357 <= (end - d).days <= 371
        # 1) prior balance-sheet date; 2) else a date printed in the notes, same weekday as period end (52/53-week year)
        cands = [d for d in bs_dates if in_win(d)] or \
                [d for d in all_dates if in_win(d) and d.weekday() == end.weekday()]
    if cands:
        prior = max(cands)
        if prior not in bs_dates:
            fl = {"code": "PERIOD_START_DERIVED",
                  "detail": f"period_start for period ending {end} derived as day after prior fiscal year end {prior}, a date printed in the notes (same weekday as period end; 52/53-week fiscal year). Not printed on the statement itself."}
            if fl not in flags:
                flags.append(fl)
        return prior + dt.timedelta(days=1)
    flags.append({"code": "PERIOD_START_UNKNOWN", "detail": f"no prior fiscal year end found for {end}"})
    return None

records = []
scale_names = set()
eps = {}
shares = []
for stmt, ws in STATEMENTS.items():
    title = str(ws["A1"].value)
    mult, sname = scale_of(title)
    scale_names.add(sname)
    start_row, cols = header(ws)
    starts = {j: (None if stmt == "balance_sheet" else period_start(d, m)) for j, (d, m) in cols.items()}
    section = None
    for row in ws.iter_rows(min_row=start_row):
        label = row[0].value
        if label is None:
            continue
        label = re.sub(r"\s+", " ", str(label)).strip()
        vals = {j: row[j].value for j in cols}
        if all(v is None or (isinstance(v, str) and not v.strip()) for v in vals.values()):
            section = label
            continue
        if "(in shares)" in label:
            for j, v in vals.items():
                shares.append((label, cols[j][0], v))
            continue
        if stmt == "income_statement" and re.search(r"(earnings|income|loss) per share|per share\)", label, re.I):
            for j, v in vals.items():
                cents = to_cents(v, 1)  # per-share amounts are in dollars, not scaled
                records.append({"statement": stmt, "label": label, "section": section,
                                "period_end": cols[j][0].isoformat(),
                                "period_start": starts[j].isoformat() if starts[j] else None,
                                "value_cents": cents, "unit": "cents_per_share"})
                eps[cols[j][0]] = (label, cents)
            continue
        for j, v in vals.items():
            if v is None or (isinstance(v, str) and not v.strip()):
                continue
            records.append({"statement": stmt, "label": label, "section": section,
                            "period_end": cols[j][0].isoformat(),
                            "period_start": starts[j].isoformat() if starts[j] else None,
                            "value_cents": to_cents(v, mult)})

if shares:
    flags.append({"code": "SHARE_COUNTS_EXCLUDED",
                  "detail": "Weighted-average share rows (shares in thousands) are not money and were not emitted as records: "
                            + "; ".join(f"{l} {d}: {v}" for l, d, v in shares)})

def get(stmt, pattern, end):
    rx = re.compile(pattern, re.I)
    hits = [r for r in records if r["statement"] == stmt and r["period_end"] == end and rx.search(r["label"])]
    return hits[0]["value_cents"] if hits else None

controls = {"balance_sheet": {}, "income_statement": {}, "cash_flow": {}}
for d in bs_dates:
    e = d.isoformat()
    controls["balance_sheet"][e] = {
        "total_assets": get("balance_sheet", r"^Total Assets$", e),
        "total_liabilities": get("balance_sheet", r"^Total Liabilities$", e),
        "total_equity": get("balance_sheet", r"^Total (shareholders|stockholders)'? equity$", e),
        "total_liabilities_and_equity": get("balance_sheet", r"^Total Liabilities and", e),
    }
inc_ends = sorted({r["period_end"] for r in records if r["statement"] == "income_statement"})
for e in inc_ends:
    lbl, c = eps.get(dt.date.fromisoformat(e), ("", None))
    both = "basic and diluted" in lbl.lower()
    controls["income_statement"][e] = {
        "revenue": get("income_statement", r"^(Net sales|Revenues?|Total revenues?)", e),
        "net_income": get("income_statement", r"^Net income$", e),
        "eps_basic": c if (both or "basic" in lbl.lower()) else None,
        "eps_diluted": c if (both or "diluted" in lbl.lower()) else None,
    }
cf_ends = sorted({r["period_end"] for r in records if r["statement"] == "cash_flow"})
for e in cf_ends:
    controls["cash_flow"][e] = {
        "net_cash_operating": get("cash_flow", r"^Net cash .*operating activities", e),
        "net_cash_investing": get("cash_flow", r"^Net cash .*investing activities", e),
        "net_cash_financing": get("cash_flow", r"^Net cash .*financing activities", e),
        "net_change_in_cash": get("cash_flow", r"^Net .*(increase|decrease).* in cash", e),
        "cash_beginning": get("cash_flow", r"beginning of (period|year)", e),
        "cash_ending": get("cash_flow", r"end of (period|year)", e),
    }

flags.append({"code": "TOTAL_LIABILITIES_NOT_PRINTED",
              "detail": "Balance sheet prints Total current liabilities and Total non-current liabilities but no Total liabilities line; control set to null (not computed)."})
flags.append({"code": "EPS_SINGLE_LINE",
              "detail": "Income statement prints one EPS line 'basic and diluted'; same value used for eps_basic and eps_diluted."})
flags.append({"code": "CF_SUPPLEMENTAL_INCLUDED",
              "detail": "Supplemental cash flow information and noncash activities rows printed below the cash flow statement are included as records (section label kept), with signs as presented in the source."})
flags.append({"code": "BS_CONTRA_SIGN_AS_PRESENTED",
              "detail": "'Less accumulated depreciation' and 'Less accumulated amortization' are stored positive as presented; they are subtracted in the printed subtotals."})

out = {"doc": DOC, "status": "extracted", "doc_type": "financial_statements",
       "scale_printed": scale_names.pop() if len(scale_names) == 1 else "mixed",
       "records": records, "controls": controls, "flags": flags}
with open(OUT, "w") as f:
    json.dump(out, f, indent=1)
print(OUT, len(records))
