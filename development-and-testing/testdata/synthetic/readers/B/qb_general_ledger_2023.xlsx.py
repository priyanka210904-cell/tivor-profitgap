"""Recipe: QuickBooks General Ledger export (xlsx) -> schema v1 general_ledger JSON.
Usage: python this.py [out.json] [--nochecks]
"""
import json, re, sys, datetime
from decimal import Decimal, ROUND_HALF_UP
import openpyxl

SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/stress/corpus/qb_general_ledger_2023.xlsx"
args = [a for a in sys.argv[1:] if not a.startswith("--")]
OUT = args[0] if args else "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/stress/readers/B/qb_general_ledger_2023.xlsx.json"
CHECKS = "--nochecks" not in sys.argv

flags = []
def flag(code, detail): flags.append({"code": code, "detail": detail})

def cents(v, where):
    if v is None: return None
    if isinstance(v, bool): flag("unparseable_amount", f"{where}: {v!r}"); return None
    if isinstance(v, (int, float)):
        return int((Decimal(repr(v)) * 100).quantize(Decimal(1), ROUND_HALF_UP))
    s = str(v).strip().replace(",", "").replace("$", "")
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    try:
        c = int((Decimal(s) * 100).quantize(Decimal(1), ROUND_HALF_UP))
    except Exception:
        flag("unparseable_amount", f"{where}: {v!r}"); return None
    flag("text_amount", f"{where}: amount stored as text {v!r}, parsed")
    return -c if neg else c

def pdate(v, where):
    if v is None: return None
    if isinstance(v, datetime.datetime): return v.date().isoformat()
    if isinstance(v, datetime.date): return v.isoformat()
    s = str(v).strip()
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m:
        mo, d, y = map(int, m.groups())
        try:
            return datetime.date(y, mo, d).isoformat()
        except ValueError:
            flag("invalid_date", f"{where}: {s!r} is not a valid calendar date; set null"); return None
    flag("unparseable_date", f"{where}: {s!r}; set null"); return None

def txt(v):
    if v is None: return None
    s = str(v).strip()
    return s or None

wb = openpyxl.load_workbook(SRC)
if len(wb.sheetnames) > 1:
    flag("extra_sheets", f"sheets {wb.sheetnames}; only first parsed")
ws = wb[wb.sheetnames[0]]

hdr_row = None
for r in ws.iter_rows(min_row=1, max_row=30):
    vals = [c.value for c in r]
    if "Date" in vals and "Amount" in vals and "Balance" in vals:
        hdr_row = r[0].row; cols = {v: i for i, v in enumerate(vals) if v}; break
if hdr_row is None:
    raise SystemExit("header row not found")
iD, iT, iN, iNm, iM, iA, iB = (cols[k] for k in ("Date", "Transaction Type", "Num", "Name", "Memo/Description", "Amount", "Balance"))
period = [ws.cell(row=i, column=1).value for i in range(1, hdr_row)]

records, leaves, parents = [], {}, {}
leaf_order = []
pending_header = None   # header seen, waiting to know if leaf (Beginning Balance) or parent
cur = None
open_parents = []
grand = None
grand_row = None
text_date_rows = []
for r in ws.iter_rows(min_row=hdr_row + 1):
    vals = [c.value for c in r]
    row = r[0].row
    a = vals[0]
    if all(v is None or (isinstance(v, str) and not v.strip()) for v in vals): continue
    if isinstance(a, str) and a.strip():
        s = a.strip()
        if s == "TOTAL":
            grand = cents(vals[iA], f"row {row} TOTAL amount"); grand_row = row
            if vals[iB] is not None: flag("total_balance", f"row {row}: TOTAL balance cell {vals[iB]!r}")
            continue
        if s.startswith("Total for "):
            name = s[len("Total for "):]
            if cur is not None and cur["account"] == name:
                cur["total_cents"] = cents(vals[iA], f"row {row} total")
                cur["ending_balance_cents"] = cents(vals[iB], f"row {row} ending balance")
                cur = None
            else:
                if open_parents and open_parents[-1] == name: open_parents.pop()
                else: flag("unmatched_total", f"row {row}: 'Total for {name}' without matching header")
                parents[name] = {"total_cents": cents(vals[iA], f"row {row}"),
                                 "ending_balance_cents": cents(vals[iB], f"row {row}"), "row": row}
            continue
        if re.match(r"^(Accrual|Cash) Basis", s):
            continue
        if any(v is not None for v in vals[1:]):
            flag("unexpected_row", f"row {row}: col A text with other values {vals}")
            continue
        if pending_header is not None:
            parents.setdefault(pending_header, {}); open_parents.append(pending_header)
        pending_header = s
        continue
    if vals[iT] == "Beginning Balance":
        if pending_header is None:
            flag("orphan_beginning_balance", f"row {row}"); continue
        cur = {"account": pending_header, "beginning_balance_cents": cents(vals[iB], f"row {row} beginning balance"),
               "total_cents": None, "ending_balance_cents": None, "_rows": [], "_parents": list(open_parents)}
        leaves[pending_header] = cur; leaf_order.append(pending_header)
        pending_header = None
        if vals[iA] is not None: flag("beginning_balance_amount", f"row {row}: amount cell {vals[iA]!r} on Beginning Balance row")
        continue
    if cur is None:
        flag("orphan_row", f"row {row}: transaction row outside an account: {vals}"); continue
    if isinstance(vals[iD], str): text_date_rows.append(row)
    num = vals[iN]
    rec = {
        "account": cur["account"],
        "date": pdate(vals[iD], f"row {row} date"),
        "type": txt(vals[iT]),
        "num": None if num is None else str(num).strip(),
        "name": txt(vals[iNm]),
        "memo": txt(vals[iM]),
        "amount_cents": cents(vals[iA], f"row {row} amount"),
        "balance_cents": cents(vals[iB], f"row {row} balance"),
    }
    if vals[iA] is None: flag("missing_amount", f"row {row}: no amount")
    records.append(rec); cur["_rows"].append((row, rec))

for name, acc in leaves.items():
    if acc["total_cents"] is None:
        flag("missing_account_total", f"{name}: no 'Total for' row found")

if text_date_rows:
    flag("text_dates", f"{len(text_date_rows)} date cells stored as text 'mm/dd/yyyy' (e.g. rows {text_date_rows[:5]}); parsed as month/day/year")

accounts_out = [{k: leaves[n][k] for k in ("account", "beginning_balance_cents", "total_cents", "ending_balance_cents")} for n in leaf_order]

out = {
    "doc": "qb_general_ledger_2023.xlsx",
    "status": "extracted",
    "doc_type": "general_ledger",
    "records": records,
    "controls": {"accounts": accounts_out, "grand_total_cents": grand},
    "flags": flags,
}

if CHECKS:
    def fmt(c): return f"{c/100:,.2f}"
    for n in leaf_order:
        acc = leaves[n]; rows = acc["_rows"]
        beg = acc["beginning_balance_cents"] or 0
        s = sum(r["amount_cents"] or 0 for _, r in rows)
        if acc["total_cents"] is not None and s != acc["total_cents"]:
            flag("account_total_mismatch", f"{n}: sum of {len(rows)} lines = {fmt(s)} vs printed Total {fmt(acc['total_cents'])}; diff {fmt(s-acc['total_cents'])}")
        if acc["ending_balance_cents"] is not None and acc["total_cents"] is not None and beg + acc["total_cents"] != acc["ending_balance_cents"]:
            flag("ending_balance_mismatch", f"{n}: beginning {fmt(beg)} + printed total {fmt(acc['total_cents'])} = {fmt(beg+acc['total_cents'])} vs printed ending {fmt(acc['ending_balance_cents'])}; diff {fmt(beg+acc['total_cents']-acc['ending_balance_cents'])}")
        run = beg
        for row, r in rows:
            run += r["amount_cents"] or 0
            if r["balance_cents"] is not None and r["balance_cents"] != run:
                flag("running_balance_break", f"{n} row {row}: expected running balance {fmt(run)} but printed {fmt(r['balance_cents'])}; diff {fmt(r['balance_cents']-run)} (re-based on printed)")
                run = r["balance_cents"]
        if rows and rows[-1][1]["balance_cents"] is not None and acc["ending_balance_cents"] is not None and rows[-1][1]["balance_cents"] != acc["ending_balance_cents"]:
            flag("last_balance_vs_ending", f"{n}: last row balance {fmt(rows[-1][1]['balance_cents'])} vs ending {fmt(acc['ending_balance_cents'])}")
        dates = [r["date"] for _, r in rows if r["date"]]
        for i in range(1, len(dates)):
            if dates[i] < dates[i-1]:
                flag("date_out_of_order", f"{n}: {dates[i]} follows {dates[i-1]}")
        for d in dates:
            if not d.startswith("2023"):
                flag("date_outside_period", f"{n}: {d} outside Jan-Dec 2023")
    # parent totals = sum of children (children listed between parent header and parent total)
    for p, info in parents.items():
        kids = [n for n in leaf_order if p in leaves[n]["_parents"]]
        for k in ("total_cents", "ending_balance_cents"):
            sk = sum(leaves[n][k] or 0 for n in kids)
            if info.get(k) is not None and sk != info[k]:
                flag("parent_total_mismatch", f"{p} {k}: children {kids} sum {fmt(sk)} vs printed {fmt(info[k])}; diff {fmt(sk-info[k])}")
    # grand total = sum of leaf totals (debits = credits)
    tot = sum(leaves[n]["total_cents"] or 0 for n in leaf_order)
    lines = sum(r["amount_cents"] or 0 for r in records)
    if grand is not None and tot != grand:
        flag("grand_total_mismatch", f"sum of leaf account totals {fmt(tot)} vs printed TOTAL {fmt(grand)}; diff {fmt(tot-grand)}")
    if lines != tot:
        flag("lines_vs_totals", f"sum of all lines {fmt(lines)} vs sum of account totals {fmt(tot)}")
    beg_sum = sum(leaves[n]["beginning_balance_cents"] or 0 for n in leaf_order)
    end_sum = sum(leaves[n]["ending_balance_cents"] or 0 for n in leaf_order)
    if beg_sum != 0: flag("beginning_balances_not_zero_sum", f"sum of beginning balances = {fmt(beg_sum)}")
    if end_sum != 0: flag("ending_balances_not_zero_sum", f"sum of ending balances = {fmt(end_sum)}")

with open(OUT, "w") as f:
    json.dump(out, f, indent=1)
print(f"records={len(records)} accounts={len(accounts_out)} flags={len(flags)}")
for fl in flags: print(fl)
