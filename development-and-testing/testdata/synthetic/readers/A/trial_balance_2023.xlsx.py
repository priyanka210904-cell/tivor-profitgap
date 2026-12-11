import json, sys, os
from decimal import Decimal, ROUND_HALF_UP
import openpyxl
SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/stress/corpus/trial_balance_2023.xlsx"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "trial_balance_2023.xlsx.json")
if len(sys.argv) > 1: OUT = sys.argv[1]
flags = []
def cents(cell):
    v = cell.value
    if v is None or (isinstance(v, str) and not v.strip()): return 0
    if isinstance(v, str):
        s = v.strip().replace(",", "").replace("$", "")
        neg = s.startswith("(") and s.endswith(")")
        s = s.strip("()")
        d = Decimal(s) * (-1 if neg else 1)
        flags.append({"code": "number_stored_as_text", "detail": f"cell {cell.coordinate} holds text {v!r}; parsed as {d}"})
    else:
        d = Decimal(repr(v))
    c = (d * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    if c != d * 100:
        flags.append({"code": "sub_cent_value", "detail": f"cell {cell.coordinate} value {v!r} rounded to cents"})
    return int(c)
wb = openpyxl.load_workbook(SRC)
ws = wb.worksheets[0]
if len(wb.worksheets) > 1:
    flags.append({"code": "extra_sheets", "detail": f"only first sheet read of {wb.sheetnames}"})
# locate header row
hdr = None
for r in ws.iter_rows():
    vals = [str(c.value).strip().lower() if c.value is not None else "" for c in r]
    if "debit" in vals and "credit" in vals:
        hdr = r[0].row; cols = {v: i + 1 for i, v in enumerate(vals) if v}; break
ca, cc, cd, ccr = cols["account"], cols["account code"], cols["debit"], cols["credit"]
records = []; tot_d = tot_c = None; section = None
for row in range(hdr + 1, ws.max_row + 1):
    a = ws.cell(row, ca).value; code = ws.cell(row, cc).value
    dc, cr = ws.cell(row, cd), ws.cell(row, ccr)
    if a is None and code is None and dc.value is None and cr.value is None: continue
    label = str(a).strip() if a is not None else ""
    if label.lower().startswith("total"):
        tot_d, tot_c = cents(dc), cents(cr); continue
    if code is None and dc.value is None and cr.value is None:
        section = label; continue
    if code is not None and isinstance(code, float) and code.is_integer(): code = int(code)
    records.append({"account": label, "code": str(code) if code is not None else None,
                    "debit_cents": cents(dc), "credit_cents": cents(cr)})
    if dc.value is not None and cr.value is not None:
        flags.append({"code": "both_sides_populated", "detail": f"row {row} has debit and credit"})
out = {"doc": os.path.basename(SRC), "status": "extracted", "doc_type": "trial_balance",
       "records": records, "controls": {"total_debit_cents": tot_d, "total_credit_cents": tot_c},
       "flags": flags}
json.dump(out, open(OUT, "w"), indent=2)
print(OUT)
