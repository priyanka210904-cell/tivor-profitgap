import json, re, sys, datetime, calendar
from decimal import Decimal, ROUND_HALF_UP
import openpyxl

SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/stress/corpus/sales_register_2023.xlsx"
OUT = sys.argv[1] if len(sys.argv) > 1 else "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/stress/readers/B/sales_register_2023.xlsx.json"
MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}

def cents(v):
    return int((Decimal(str(v)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))

flags = []
def flag(code, detail): flags.append({"code": code, "detail": detail})

def parse_date(v, row, section_ym):
    if isinstance(v, datetime.datetime): return v.date().isoformat()
    s = str(v).strip()
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if not m:
        flag("unparseable_date", f"row {row}: date '{s}' not parseable; set null"); return None
    mo, d, y = map(int, m.groups())
    try:
        dt = datetime.date(y, mo, d)
    except ValueError:
        flag("invalid_date", f"row {row} cell B{row}: '{s}' is not a real calendar date; set null (listed in {section_ym} section)")
        return None
    if section_ym and (y, mo) != section_ym:
        # Year typo check: same month/day, section year differs
        if mo == section_ym[1] and y != section_ym[0]:
            fixed = datetime.date(section_ym[0], mo, d)
            flag("date_corrected", f"row {row} cell B{row}: printed '{s}' (year {y}) is outside FY{section_ym[0]} and sits in the {calendar.month_name[mo]} {section_ym[0]} section; corrected to {fixed.isoformat()}")
            return fixed.isoformat()
        flag("date_outside_section", f"row {row}: date {dt.isoformat()} not in its month section {section_ym}")
    return dt.isoformat()

wb = openpyxl.load_workbook(SRC, data_only=True)
ws = wb["Sales Register"]
hdr = [c.value for c in ws[3]]
assert hdr[:7] == ["Invoice No", "Date", "Customer", "Item", "Qty", "Rate", "Amount"], hdr

# Pre-scan to know which month section each row belongs to (section ends at "Total <Month> YYYY")
section_of = {}
pending = []
for r in range(4, ws.max_row + 1):
    a = ws.cell(r, 1).value
    m = re.fullmatch(r"Total (\w+) (\d{4})", str(a).strip()) if isinstance(a, str) else None
    if m and m.group(1).lower() in MONTHS:
        ym = (int(m.group(2)), MONTHS[m.group(1).lower()])
        for p in pending: section_of[p] = ym
        pending = []
    else:
        pending.append(r)

records, period_totals, quarter_totals = [], {}, {}
grand = None
cur = None
orphans = []
for r in range(4, ws.max_row + 1):
    a, b, c, d, e, f, g = [ws.cell(r, i).value for i in range(1, 8)]
    if all(v is None for v in (a, b, c, d, e, f, g)): continue
    if isinstance(a, str):
        s = a.strip()
        m = re.fullmatch(r"Total (\w+) (\d{4})", s)
        if m and m.group(1).lower() in MONTHS:
            period_totals[f"{m.group(2)}-{MONTHS[m.group(1).lower()]:02d}"] = cents(g); cur = None; continue
        m = re.fullmatch(r"TOTAL (Q\d) (\d{4})", s)
        if m: quarter_totals[f"{m.group(2)}-{m.group(1)}"] = cents(g); cur = None; continue
        if s.upper() == "GRAND TOTAL": grand = cents(g); cur = None; continue
    if a is not None:
        sec = section_of.get(r)
        cur = {"invoice_no": str(a).strip(), "date": parse_date(b, r, sec), "customer": c, "amount_cents": 0,
               "_rows": [], "_ym": sec}
        records.append(cur)
    if g is None: continue
    if cur is None:
        flag("orphan_amount", f"row {r}: amount {g} with no invoice context; excluded"); continue
    if d is None and e is None and f is None:
        # Amount with no item, qty or rate
        dup = [rr for rr in range(4, ws.max_row + 1) if rr != r and ws.cell(rr, 4).value is not None and ws.cell(rr, 7).value == g]
        orphans.append((r, cents(g), cur["_ym"]))
        flag("orphan_amount_line", f"row {r} cell G{r}: amount {g} has no invoice no, item, qty or rate; sits after invoice {cur['invoice_no']}'s lines. EXCLUDED from invoice {cur['invoice_no']} (record = sum of its item lines). Same amount appears as a full item line at row(s) {dup} - possible stray/duplicated line")
        continue
    if e is not None and f is not None and cents(Decimal(str(e)) * Decimal(str(f))) != cents(g):
        flag("line_math_mismatch", f"row {r}: qty {e} x rate {f} != amount {g}")
    cur["amount_cents"] += cents(g)
    cur["_rows"].append(r)

# ---- identity checks (computed, never forced) ----
by_month = {}
for rec in records:
    k = f"{rec['_ym'][0]}-{rec['_ym'][1]:02d}"
    by_month[k] = by_month.get(k, 0) + rec["amount_cents"]
for k, v in period_totals.items():
    if by_month.get(k, 0) != v:
        flag("period_total_mismatch", f"{k}: sum of records {by_month.get(k,0)} vs printed {v}, diff {by_month.get(k,0)-v} cents")
for qk, v in quarter_totals.items():
    y, q = qk.split("-Q"); q = int(q)
    ms = sum(period_totals.get(f"{y}-{m:02d}", 0) for m in range(3*q-2, 3*q+1))
    if ms != v: flag("quarter_total_mismatch", f"{qk}: sum of printed months {ms} vs printed {v}, diff {ms-v}")
rec_sum = sum(r_["amount_cents"] for r_ in records)
mon_sum = sum(period_totals.values()); q_sum = sum(quarter_totals.values())
if grand is not None and rec_sum != grand:
    orph = sum(o[1] for o in orphans)
    flag("grand_total_mismatch", f"printed GRAND TOTAL {grand} vs sum of records {rec_sum}, diff {grand-rec_sum} cents; sum of printed monthly totals {mon_sum} and of printed quarter totals {q_sum} both differ from GRAND TOTAL by {grand-mon_sum}. Excluded orphan amount(s) total {orph}: the printed GRAND TOTAL appears to include the orphan row while the December/Q4 totals do not. Not forced.")
out_records = [{k: v for k, v in rec.items() if not k.startswith("_")} for rec in records]
result = {"doc": "sales_register_2023.xlsx", "status": "extracted", "doc_type": "sales_register",
          "records": out_records,
          "controls": {"printed_grand_total_cents": grand, "period_totals": period_totals},
          "flags": flags}
json.dump(result, open(OUT, "w"), indent=2)
print("records", len(out_records), "flags", len(flags))
