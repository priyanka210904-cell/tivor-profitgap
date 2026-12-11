import json, os, sys
from decimal import Decimal, ROUND_HALF_UP
import openpyxl

SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/stress/corpus/trial_balance_2023.xlsx"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "trial_balance_2023.xlsx.json")
CHECK = "--no-check" not in sys.argv

flags = []

def cents(v, coord):
    if v is None or (isinstance(v, str) and not v.strip()):
        return 0
    if isinstance(v, str):
        s = v.strip().replace(",", "").replace("$", "")
        neg = s.startswith("(") and s.endswith(")")
        s = s.strip("()")
        d = Decimal(s)
        if neg: d = -d
        flags.append({"code": "number_stored_as_text",
                      "detail": f"Cell {coord} holds amount as text '{v}' (not numeric); parsed as {d}"})
    else:
        d = Decimal(repr(v))
    return int((d * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))

wb = openpyxl.load_workbook(SRC, data_only=True)
ws = wb.worksheets[0]
if len(wb.worksheets) > 1:
    flags.append({"code": "extra_sheets", "detail": f"Only first sheet read; others: {wb.sheetnames[1:]}"})

# locate header row
hdr = None
for r in ws.iter_rows():
    vals = [str(c.value).strip().lower() if c.value is not None else "" for c in r]
    if "debit" in vals and "credit" in vals:
        hdr = r[0].row
        col = {v: i + 1 for i, v in enumerate(vals) if v}
        break
ca = col.get("account", 1); cc = col.get("account code", 2); cd = col["debit"]; ccr = col["credit"]

records = []; controls = {}; section = None
for row in range(hdr + 1, ws.max_row + 1):
    a = ws.cell(row, ca).value; code = ws.cell(row, cc).value
    d = ws.cell(row, cd).value; c = ws.cell(row, ccr).value
    if a is None and code is None and d is None and c is None:
        continue
    label = str(a).strip() if a is not None else ""
    if label.lower().startswith("total"):
        controls["total_debit_cents"] = cents(d, ws.cell(row, cd).coordinate)
        controls["total_credit_cents"] = cents(c, ws.cell(row, ccr).coordinate)
        continue
    if code is None and d is None and c is None:
        section = label  # heading row
        continue
    records.append({
        "account": label,
        "code": str(code).strip() if code is not None else None,
        "debit_cents": cents(d, ws.cell(row, cd).coordinate),
        "credit_cents": cents(c, ws.cell(row, ccr).coordinate),
    })

if CHECK:
    sd = sum(r["debit_cents"] for r in records); sc = sum(r["credit_cents"] for r in records)
    if sd != controls.get("total_debit_cents"):
        flags.append({"code": "debit_total_mismatch", "detail": f"Sum of debits {sd} vs printed {controls.get('total_debit_cents')} (diff {sd - controls.get('total_debit_cents', 0)} cents)"})
    if sc != controls.get("total_credit_cents"):
        flags.append({"code": "credit_total_mismatch", "detail": f"Sum of credits {sc} vs printed {controls.get('total_credit_cents')} (diff {sc - controls.get('total_credit_cents', 0)} cents)"})
    if sd != sc:
        flags.append({"code": "debits_not_equal_credits", "detail": f"Sum debits {sd} vs sum credits {sc}, diff {sd - sc} cents"})

# Info: printed Total row is a typed constant, not a formula; a numeric-only SUM in Excel would skip text cells.
wbf = openpyxl.load_workbook(SRC, data_only=False).worksheets[0]
for row in range(hdr + 1, ws.max_row + 1):
    lab = wbf.cell(row, ca).value
    if isinstance(lab, str) and lab.strip().lower().startswith("total"):
        for colx, side in ((cd, "debit"), (ccr, "credit")):
            cell = wbf.cell(row, colx)
            if not (isinstance(cell.value, str) and cell.value.startswith("=")):
                numeric_only = sum(int((Decimal(repr(wbf.cell(r, colx).value)) * 100).quantize(Decimal(1)))
                                   for r in range(hdr + 1, row) if isinstance(wbf.cell(r, colx).value, (int, float)))
                flags.append({"code": "total_hardcoded_text_cells_excluded_by_sum",
                              "detail": f"{cell.coordinate} {side} total is a typed value, not a formula. It ties only when text-stored amounts are included; a numeric-only Excel SUM would give {numeric_only} cents (short by {cents(cell.value, cell.coordinate) - numeric_only} cents)."})

out = {"doc": os.path.basename(SRC), "status": "extracted", "doc_type": "trial_balance",
       "records": records, "controls": controls, "flags": flags}
dest = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else OUT
with open(dest, "w") as f:
    json.dump(out, f, indent=2)
print(len(records), controls, len(flags))
