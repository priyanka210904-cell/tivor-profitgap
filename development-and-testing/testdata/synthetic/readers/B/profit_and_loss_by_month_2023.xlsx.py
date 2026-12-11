import json, os, re, sys
from decimal import Decimal, ROUND_HALF_UP
import openpyxl

SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/stress/corpus/profit_and_loss_by_month_2023.xlsx"
OUT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(OUT_DIR, "profit_and_loss_by_month_2023.xlsx.json")
if len(sys.argv) > 1:
    OUT = sys.argv[1]

flags = []

def to_cents(v, coord):
    if v is None or (isinstance(v, str) and v.strip() == ""):
        return 0
    if isinstance(v, (int, float)):
        return int((Decimal(repr(v)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    s = str(v).strip()
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg, s = True, s[1:-1]
    if s.startswith("-"):
        neg, s = (not neg), s[1:]
    s = s.replace(",", "").replace("$", "")
    if not re.fullmatch(r"\d+(\.\d+)?", s):
        flags.append({"code": "unparseable_cell", "detail": f"{coord}: {v!r}"})
        return None
    c = int((Decimal(s) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    flags.append({"code": "number_stored_as_text", "detail": f"cell {coord} holds text {v!r}; parsed as {'-' if neg else ''}{c} cents"})
    return -c if neg else c

wb = openpyxl.load_workbook(SRC, data_only=True)
ws = wb.worksheets[0]
if len(wb.worksheets) > 1:
    flags.append({"code": "extra_sheets", "detail": f"only first sheet read; others: {[w.title for w in wb.worksheets[1:]]}"})

# header row: find the row whose last used col says Total
hdr_row = None
for r in range(1, ws.max_row + 1):
    vals = [ws.cell(r, c).value for c in range(2, ws.max_column + 1)]
    if any(isinstance(v, str) and v.strip().lower() == "total" for v in vals):
        hdr_row = r
        break
cols = [c for c in range(2, ws.max_column + 1) if ws.cell(hdr_row, c).value is not None]
total_col = [c for c in cols if str(ws.cell(hdr_row, c).value).strip().lower() == "total"][0]
period_cols = [c for c in cols if c != total_col]
periods = [str(ws.cell(hdr_row, c).value).strip() for c in period_cols]

SECTION_HEAD = {"income": "income", "cost of goods sold": "cogs", "expenses": "expenses",
                "other income": "other_income", "other expenses": "other_expenses"}

records, section_totals = [], {}
net_income_periods = net_income_total = None
section = None
rows = []
for r in range(hdr_row + 1, ws.max_row + 1):
    raw = ws.cell(r, 1).value
    if raw is None:
        continue
    label = str(raw)
    vals = [ws.cell(r, c).value for c in period_cols + [total_col]]
    has_vals = any(v is not None for v in vals)
    rows.append((r, label, has_vals, vals))

for idx, (r, label, has_vals, vals) in enumerate(rows):
    key = label.strip().lower()
    if key in SECTION_HEAD and not has_vals:
        section = SECTION_HEAD[key]
        continue
    if not has_vals:
        continue  # parent heading or footer
    cents = [to_cents(v, f"{openpyxl.utils.get_column_letter(c)}{r}") for v, c in zip(vals, period_cols + [total_col])]
    if key.startswith("total "):
        name = key[6:]
        if name in SECTION_HEAD:
            section_totals[SECTION_HEAD[name]] = cents[-1]
            section_totals.setdefault("_periods", {})[SECTION_HEAD[name]] = cents[:-1]
        continue
    if key == "net income":
        net_income_periods, net_income_total = cents[:-1], cents[-1]
        continue
    if key in ("gross profit", "net operating income", "net other income"):
        section_totals.setdefault("_derived", {})[key] = cents
        continue
    if section is None:
        flags.append({"code": "row_outside_section", "detail": f"row {r} {label!r}"})
        continue
    records.append({"section": section, "label": label.strip(), "period_cents": cents[:-1],
                    "total_cents": cents[-1], "_row": r, "_indent": len(label) - len(label.lstrip())})

extra = {"section_period_totals": section_totals.pop("_periods", {}),
         "subtotal_rows": section_totals.pop("_derived", {})}

out = {
    "doc": os.path.basename(SRC),
    "status": "extracted",
    "doc_type": "profit_and_loss",
    "records": [{k: v for k, v in rec.items() if not k.startswith("_")} for rec in records],
    "controls": {
        "periods": periods,
        "net_income_period_cents": net_income_periods,
        "net_income_total_cents": net_income_total,
        "section_totals": section_totals,
    },
    "flags": flags,
}

# ---- consistency checks (added after v1) ----
CHECK = os.environ.get("NO_CHECKS") != "1"
if CHECK:
    n = len(periods)
    def secsum(s):
        return [sum(rec["period_cents"][i] for rec in records if rec["section"] == s) for i in range(n)] + \
               [sum(rec["total_cents"] for rec in records if rec["section"] == s)]
    # row: periods sum to total
    for rec in records:
        d = sum(rec["period_cents"]) - rec["total_cents"]
        if d:
            out["flags"].append({"code": "row_total_mismatch", "detail": f"{rec['label']}: sum of months - Total = {d} cents"})
    # section leaf sums vs printed section totals (each period + total col)
    for s, pt in extra["section_period_totals"].items():
        ss = secsum(s)
        printed = pt + [section_totals[s]]
        for i, (a, b) in enumerate(zip(ss, printed)):
            if a != b:
                col = periods[i] if i < n else "Total"
                out["flags"].append({"code": "section_total_mismatch", "detail": f"{s} {col}: leaf sum {a} vs printed {b}, diff {a-b} cents"})
    # parent subtotals (Total 6100 / Total 6300) vs children
    for idx, (r, label, has_vals, vals) in enumerate(rows):
        m = re.match(r"\s*Total (\d+ .*)", label)
        if m and m.group(1).strip().lower() not in SECTION_HEAD:
            parent = m.group(1).strip()
            ind = len(label) - len(label.lstrip())
            # children: records with greater indent directly above, after parent heading row
            head_r = next(rr for rr, ll, hv, vv in rows if ll.strip() == parent and not hv)
            kids = [rec for rec in records if head_r < rec["_row"] < r and rec["_indent"] > ind]
            printed = [to_cents(v, f"row{r}") for v in vals]
            calc = [sum(k["period_cents"][i] for k in kids) for i in range(n)] + [sum(k["total_cents"] for k in kids)]
            for i, (a, b) in enumerate(zip(calc, printed)):
                if a != b:
                    out["flags"].append({"code": "subtotal_mismatch", "detail": f"Total {parent} {(periods+['Total'])[i]}: children {a} vs printed {b}, diff {a-b}"})
    # gross profit, NOI, net other income, net income
    sub = extra["subtotal_rows"]
    inc, cogs, exp = secsum("income"), secsum("cogs"), secsum("expenses")
    oi = secsum("other_income"); oe = secsum("other_expenses")
    tests = {
        "gross profit": [a - b for a, b in zip(inc, cogs)],
        "net operating income": [a - b - c for a, b, c in zip(inc, cogs, exp)],
        "net other income": [a - b for a, b in zip(oi, oe)],
    }
    for k, calc in tests.items():
        if k in sub:
            for i, (a, b) in enumerate(zip(calc, sub[k])):
                if a != b:
                    out["flags"].append({"code": "subtotal_mismatch", "detail": f"{k} {(periods+['Total'])[i]}: computed {a} vs printed {b}, diff {a-b}"})
    ni = [a - b - c + d - e for a, b, c, d, e in zip(inc, cogs, exp, oi, oe)]
    for i, (a, b) in enumerate(zip(ni, net_income_periods + [net_income_total])):
        if a != b:
            out["flags"].append({"code": "net_income_mismatch", "detail": f"{(periods+['Total'])[i]}: computed {a} vs printed {b}, diff {a-b}"})
    d = sum(net_income_periods) - net_income_total
    if d:
        out["flags"].append({"code": "net_income_row_mismatch", "detail": f"sum of monthly Net Income - Total = {d}"})

with open(OUT, "w") as f:
    json.dump(out, f, indent=2)
print(OUT, len(records), "records,", len(out["flags"]), "flags")
