"""Recipe: QuickBooks-style Profit and Loss by Month (xlsx) -> schema v1 profit_and_loss JSON."""
import json, os, re, sys
from decimal import Decimal, ROUND_HALF_UP
import openpyxl

SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/stress/corpus/profit_and_loss_by_month_2023.xlsx"
OUT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(OUT_DIR, "profit_and_loss_by_month_2023.xlsx.json")
if len(sys.argv) > 1:
    OUT = sys.argv[1]

SECTION_HEADERS = {
    "income": "income",
    "cost of goods sold": "cogs",
    "expenses": "expenses",
    "other income": "other_income",
    "other expenses": "other_expenses",
}
SECTION_TOTALS = {"total " + k: v for k, v in SECTION_HEADERS.items()}

flags = []


def to_cents(v, coord):
    """Return (cents, was_text). Blank -> (None, False)."""
    if v is None or (isinstance(v, str) and v.strip() == ""):
        return None, False
    if isinstance(v, (int, float)):
        d = Decimal(repr(v)) if isinstance(v, float) else Decimal(v)
        return int((d * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)), False
    s = str(v).strip()
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg, s = True, s[1:-1]
    if s.startswith("-"):
        neg, s = (not neg), s[1:]
    s = s.replace(",", "").replace("$", "")
    if not re.fullmatch(r"\d+(\.\d+)?", s):
        raise ValueError(f"Unparseable amount {v!r} at {coord}")
    c = int((Decimal(s) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return (-c if neg else c), True


wb = openpyxl.load_workbook(SRC)
ws = wb.active

# locate header row (contains 'Total' in a later column)
hdr_row = None
for r in range(1, ws.max_row + 1):
    vals = [ws.cell(r, c).value for c in range(2, ws.max_column + 1)]
    if any(isinstance(v, str) and v.strip().lower() == "total" for v in vals):
        hdr_row = r
        break
cols = [c for c in range(2, ws.max_column + 1) if ws.cell(hdr_row, c).value is not None]
headers = [str(ws.cell(hdr_row, c).value).strip() for c in cols]
total_col = cols[headers.index("Total")]
period_cols = [c for c in cols if c != total_col]
periods = [str(ws.cell(hdr_row, c).value).strip() for c in period_cols]

records = []
section_totals = {}
subtotals = []  # (label, row, period_cents, total_cents)
named_rows = {}
text_cells = []
section = None
parents = []  # stack of (indent, label)

for r in range(hdr_row + 1, ws.max_row + 1):
    raw = ws.cell(r, 1).value
    if raw is None:
        if any(ws.cell(r, c).value is not None for c in cols):
            flags.append({"code": "values_without_label", "detail": f"row {r} has amounts but no label"})
        continue
    label_raw = str(raw)
    label = label_raw.strip()
    indent = len(label_raw) - len(label_raw.lstrip(" "))
    vals = []
    has_any = False
    for c in period_cols + [total_col]:
        coord = ws.cell(r, c).coordinate
        cents, was_text = to_cents(ws.cell(r, c).value, coord)
        if was_text:
            text_cells.append((coord, ws.cell(r, c).value))
        if cents is not None:
            has_any = True
        vals.append(cents)
    low = label.lower()
    if not has_any:
        if low in SECTION_HEADERS and indent == 0:
            section = SECTION_HEADERS[low]
            parents = []
        elif indent > 0:
            parents = [p for p in parents if p[0] < indent] + [(indent, label)]
        else:
            # footer / unrelated text
            if r > hdr_row + 1:
                flags.append({"code": "non_table_text", "detail": f"row {r} A: {label!r} (report footer, not extracted)"})
        continue
    pc = [v if v is not None else 0 for v in vals[:-1]]
    tc = vals[-1] if vals[-1] is not None else 0
    if low in SECTION_TOTALS and indent == 0:
        section_totals[SECTION_TOTALS[low]] = {"row": r, "period": pc, "total": tc}
        continue
    if indent == 0:
        named_rows[low] = {"row": r, "period": pc, "total": tc, "label": label}
        continue
    if low.startswith("total "):
        subtotals.append({"label": label, "row": r, "period": pc, "total": tc, "indent": indent})
        continue
    if section is None:
        flags.append({"code": "row_outside_section", "detail": f"row {r} {label!r}"})
    rec = {"section": section, "label": label, "period_cents": pc, "total_cents": tc}
    blanks = [periods[i] for i, v in enumerate(vals[:-1]) if v is None]
    records.append((r, indent, rec, blanks))

from collections import OrderedDict
by_row = OrderedDict()
for coord, v in text_cells:
    by_row.setdefault(int(re.sub(r"[A-Z]+", "", coord)), []).append((coord, v))
for rr, items in by_row.items():
    if len(items) >= len(cols) - 1:
        flags.append({"code": "number_stored_as_text", "detail": f"row {rr} {str(ws.cell(rr,1).value).strip()!r}: all {len(items)} amount cells are text (e.g. {items[0][0]}={items[0][1]!r}); parsed as numbers, parentheses = negative"})
    else:
        for coord, v in items:
            flags.append({"code": "number_stored_as_text", "detail": f"cell {coord} holds text {v!r}; parsed as number"})
for st in subtotals:
    flags.append({"code": "subtotal_excluded", "detail": f"row {st['row']} {st['label']!r} is a group subtotal; not a leaf record (verified against its leaves)"})

for r, indent, rec, blanks in records:
    if blanks:
        flags.append({"code": "blank_cells_as_zero", "detail": f"row {r} {rec['label']!r}: blank in {', '.join(blanks)}; recorded as 0"})

ni = named_rows.get("net income")
out = {
    "doc": os.path.basename(SRC),
    "status": "extracted",
    "doc_type": "profit_and_loss",
    "records": [x[2] for x in records],
    "controls": {
        "periods": periods,
        "net_income_period_cents": ni["period"] if ni else None,
        "net_income_total_cents": ni["total"] if ni else None,
        "section_totals": {k: v["total"] for k, v in section_totals.items()},
    },
    "flags": flags,
}

# ---------------- checks (appended as flags only when something doesn't tie) -------------
CHECK = os.environ.get("NOCHECK") is None
if CHECK:
    n = len(periods)
    recs = [x[2] for x in records]
    # 1. row cross-foot: months sum to Total column
    for r, indent, rec, _ in records:
        s = sum(rec["period_cents"])
        if s != rec["total_cents"]:
            flags.append({"code": "row_crossfoot_mismatch", "detail": f"row {r} {rec['label']!r}: months sum {s} vs Total {rec['total_cents']} (diff {rec['total_cents']-s})"})
    def chk(name, row, period, total, expect_p, expect_t):
        for i in range(n):
            if period[i] != expect_p[i]:
                flags.append({"code": "total_mismatch", "detail": f"{name} row {row} {periods[i]}: printed {period[i]} vs computed {expect_p[i]} (diff {period[i]-expect_p[i]})"})
        if total != expect_t:
            flags.append({"code": "total_mismatch", "detail": f"{name} row {row} Total: printed {total} vs computed {expect_t} (diff {total-expect_t})"})
    # 2. subtotals: leaves between parent header and subtotal row
    for st in subtotals:
        parent = st["label"][len("Total "):]
        # find parent header row
        hr = None
        for rr in range(st["row"] - 1, hdr_row, -1):
            v = ws.cell(rr, 1).value
            if v is not None and str(v).strip() == parent:
                hr = rr
                break
        kids = [x for x in records if hr is not None and hr < x[0] < st["row"] and x[1] > st["indent"]]
        ep = [sum(k[2]["period_cents"][i] for k in kids) for i in range(n)]
        et = sum(k[2]["total_cents"] for k in kids)
        chk(st["label"], st["row"], st["period"], st["total"], ep, et)
    # 3. section totals
    sec_comp = {}
    for sec, st in section_totals.items():
        kids = [x[2] for x in records if x[2]["section"] == sec]
        ep = [sum(k["period_cents"][i] for k in kids) for i in range(n)]
        et = sum(k["total_cents"] for k in kids)
        sec_comp[sec] = st
        chk("Total " + sec, st["row"], st["period"], st["total"], ep, et)
    z = {"period": [0] * n, "total": 0}
    g = lambda s: section_totals.get(s, z)
    def comb(a, b, sign):
        return [a["period"][i] + sign * b["period"][i] for i in range(n)], a["total"] + sign * b["total"]
    gp = named_rows.get("gross profit")
    if gp:
        ep, et = comb(g("income"), g("cogs"), -1)
        chk("Gross Profit", gp["row"], gp["period"], gp["total"], ep, et)
    noi = named_rows.get("net operating income")
    if noi and gp:
        ep = [gp["period"][i] - g("expenses")["period"][i] for i in range(n)]
        et = gp["total"] - g("expenses")["total"]
        chk("Net Operating Income", noi["row"], noi["period"], noi["total"], ep, et)
    noth = named_rows.get("net other income")
    if noth:
        ep, et = comb(g("other_income"), g("other_expenses"), -1)
        chk("Net Other Income", noth["row"], noth["period"], noth["total"], ep, et)
    if ni and noi and noth:
        ep = [noi["period"][i] + noth["period"][i] for i in range(n)]
        et = noi["total"] + noth["total"]
        chk("Net Income", ni["row"], ni["period"], ni["total"], ep, et)
    # Net income from leaves
    sign = {"income": 1, "other_income": 1, "cogs": -1, "expenses": -1, "other_expenses": -1}
    if ni:
        ep = [sum(sign[x["section"]] * x["period_cents"][i] for x in recs) for i in range(n)]
        et = sum(sign[x["section"]] * x["total_cents"] for x in recs)
        chk("Net Income (from leaves)", ni["row"], ni["period"], ni["total"], ep, et)

with open(OUT, "w") as f:
    json.dump(out, f, indent=2)
print(f"wrote {OUT}: {len(out['records'])} records, {len(flags)} flags")
