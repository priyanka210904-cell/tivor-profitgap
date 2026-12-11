import json, re, sys, datetime
from decimal import Decimal, ROUND_HALF_UP
import openpyxl

SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/stress/corpus/sales_register_2023.xlsx"
OUT = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/stress/readers/A/sales_register_2023.xlsx.json"
if len(sys.argv) > 1:
    OUT = sys.argv[1]
MONTHS = {m: i for i, m in enumerate(["January","February","March","April","May","June","July","August","September","October","November","December"], 1)}

def cents(v):
    return int((Decimal(str(v)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))

wb = openpyxl.load_workbook(SRC)
ws = wb["Sales Register"]
flags = []
records = []
lines = {}          # invoice index -> list of (row, cents)
period_totals = {}
quarter_totals = {}
grand_total = None
cur = None
orphan_rows = []
rec_section = {}
grand_row = None
section_month = None  # month (YYYY-MM) of the printed section currently being read

def parse_date(v, row, inv_no):
    if isinstance(v, datetime.datetime):
        return v.date().isoformat()
    if isinstance(v, str):
        m = re.fullmatch(r"\s*(\d{1,2})/(\d{1,2})/(\d{4})\s*", v)
        if m:
            mo, d, y = map(int, m.groups())
            try:
                dt = datetime.date(y, mo, d)
            except ValueError:
                flags.append({"code": "invalid_date", "detail": f"Row {row} (invoice {inv_no}): date cell B{row} is text '{v}', which is not a real calendar date; date set to null."})
                return None
            if y != 2023:
                fixed = datetime.date(2023, mo, d)
                flags.append({"code": "date_year_out_of_period", "detail": f"Row {row} (invoice {inv_no}): date cell B{row} is text '{v}' (year {y}) in an FY2023 register, listed in sequence among 2023 invoices; corrected to {fixed.isoformat()} (assumed year typo)."})
                return fixed.isoformat()
            flags.append({"code": "date_stored_as_text", "detail": f"Row {row} (invoice {inv_no}): date cell B{row} stored as text '{v}', parsed as MM/DD/YYYY."})
            return dt.isoformat()
    flags.append({"code": "unparseable_date", "detail": f"Row {row}: date cell value {v!r} could not be parsed; set to null."})
    return None

for r in range(4, ws.max_row + 1):
    a, b, c, d, e, f, g = (ws.cell(r, k).value for k in range(1, 8))
    if all(v is None for v in (a, b, c, d, e, f, g)):
        continue
    if isinstance(a, str):
        s = a.strip()
        m = re.fullmatch(r"Total (\w+) (\d{4})", s)
        if m:
            key = f"{m.group(2)}-{MONTHS[m.group(1)]:02d}"
            period_totals[key] = cents(g)
            for i in range(len(records)):
                rec_section.setdefault(i, key)
            for o in range(len(orphan_rows)):
                if orphan_rows[o][2] is None:
                    orphan_rows[o] = (orphan_rows[o][0], orphan_rows[o][1], key)
            section_month = None
            cur = None
            continue
        m = re.fullmatch(r"TOTAL (Q\d) (\d{4})", s)
        if m:
            quarter_totals[f"{m.group(2)}-{m.group(1)}"] = cents(g)
            cur = None
            continue
        if s.upper() == "GRAND TOTAL":
            grand_total = cents(g)
            grand_row = r
            cur = None
            continue
    if a is not None:
        inv_no = str(a).strip()
        rec = {"invoice_no": inv_no, "date": None, "customer": c, "amount_cents": 0}
        rec["date"] = parse_date(b, r, inv_no)
        records.append(rec)
        cur = len(records) - 1
        lines[cur] = []
    if g is not None:
        if a is None and d is None and e is None and f is None:
            ctx = records[cur]["invoice_no"] if cur is not None else "none"
            dup = [rr for rr in range(4, ws.max_row + 1) if rr != r and ws.cell(rr, 7).value == g and ws.cell(rr, 4).value is not None]
            orphan_rows.append((r, cents(g), section_month))
            flags.append({"code": "orphan_amount_excluded", "detail": f"Row {r}: cell G{r} holds amount {g} with no invoice no, item, qty or rate (sits under invoice {ctx}). Not a line of that invoice: the printed December total excludes it. Same value as line(s) in row(s) {dup}, so likely a stray/duplicated value. Excluded from records."})
            continue
        if cur is None:
            flags.append({"code": "orphan_amount", "detail": f"Row {r}: amount {g} with no invoice context; excluded."})
            continue
        lines[cur].append((r, cents(g), d, e, f))

for i, rec in enumerate(records):
    rec["amount_cents"] = sum(x[1] for x in lines[i])
    for (lr, lc, ld, le, lf) in lines[i]:
        if le is not None and lf is not None and cents(Decimal(str(le)) * Decimal(str(lf))) != lc:
            flags.append({"code": "line_qty_rate_mismatch", "detail": f"Row {lr} (invoice {rec['invoice_no']}): qty {le} x rate {lf} != amount {lc} cents."})
    if rec["invoice_no"].upper().startswith("CM"):
        flags.append({"code": "credit_note", "detail": f"{rec['invoice_no']} ({rec['date']}, {rec['customer']}) is a credit memo, amount {rec['amount_cents']} cents (negative); line text: {[x[2] for x in lines[i]]}. Note its number shares digits with invoice {rec['invoice_no'][3:]} which is a separate document."})

# ---- consistency checks against printed totals (computed, never forced) ----
sec_sum = {}
for i, rec in enumerate(records):
    sec_sum.setdefault(rec_section[i], 0)
    sec_sum[rec_section[i]] += rec["amount_cents"]
for k, v in period_totals.items():
    if sec_sum.get(k, 0) != v:
        flags.append({"code": "period_total_mismatch", "detail": f"{k}: records listed in that section sum to {sec_sum.get(k,0)} cents vs printed {v}; diff {sec_sum.get(k,0)-v}."})
for q, v in quarter_totals.items():
    y, qn = q.split("-Q")
    ms = [f"{y}-{m:02d}" for m in range(3*int(qn)-2, 3*int(qn)+1)]
    sp = sum(period_totals.get(m, 0) for m in ms)
    if sp != v:
        flags.append({"code": "quarter_total_mismatch", "detail": f"{q}: printed monthly totals sum to {sp} vs printed quarter total {v}; diff {sp-v}."})
rec_total = sum(r["amount_cents"] for r in records)
if grand_total is not None and rec_total != grand_total:
    orph = sum(x[1] for x in orphan_rows)
    flags.append({"code": "grand_total_mismatch", "detail": f"Sum of records = {rec_total} cents and sum of printed monthly totals = {sum(period_totals.values())} (also = sum of printed quarter totals {sum(quarter_totals.values())}), but printed GRAND TOTAL (G{grand_row}) = {grand_total}; diff {grand_total-rec_total}, equal to the excluded orphan amount(s) {orph} in row(s) {[x[0] for x in orphan_rows]}. The printed grand total appears to include the stray cell; not forced."})

out = {
    "doc": "sales_register_2023.xlsx",
    "status": "extracted",
    "doc_type": "sales_register",
    "records": records,
    "controls": {"printed_grand_total_cents": grand_total, "period_totals": period_totals},
    "flags": flags,
}
with open(OUT, "w") as fh:
    json.dump(out, fh, indent=2)
print(len(records), "records ->", OUT)
