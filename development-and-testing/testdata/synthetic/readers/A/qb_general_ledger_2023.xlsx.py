#!/usr/bin/env python
"""Recipe: QuickBooks General Ledger export (xlsx) -> schema v1 general_ledger JSON."""
import datetime
import json
import os
import re
import sys
from decimal import Decimal, ROUND_HALF_UP

import openpyxl

SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/stress/corpus/qb_general_ledger_2023.xlsx"
OUT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(OUT_DIR, "qb_general_ledger_2023.xlsx.json")

ACCT_RE = re.compile(r"^\d{4}\s+\S")
DATE_STR_RE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")


def cents(v):
    if v is None or v == "":
        return None
    if isinstance(v, str):
        s = v.strip().replace(",", "").replace("$", "")
        neg = s.startswith("(") and s.endswith(")")
        s = s.strip("()")
        d = Decimal(s)
        if neg:
            d = -d
    else:
        d = Decimal(repr(v)) if isinstance(v, float) else Decimal(v)
    return int((d * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def txt(v):
    if v is None:
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v).strip()
    return s if s else None


def parse_date(v, cell, flags):
    if isinstance(v, datetime.datetime):
        return v.date().isoformat(), True
    if isinstance(v, datetime.date):
        return v.isoformat(), True
    if isinstance(v, str):
        m = DATE_STR_RE.match(v.strip())
        if m:
            mo, dy, yr = map(int, m.groups())
            try:
                return datetime.date(yr, mo, dy).isoformat(), True
            except ValueError:
                flags.append({"code": "invalid_date",
                              "detail": f"{cell}: date text '{v}' is not a real calendar date; set to null"})
                return None, True
    return None, False


def main():
    flags = []
    wb = openpyxl.load_workbook(SRC, data_only=True)
    if len(wb.sheetnames) != 1:
        flags.append({"code": "multiple_sheets", "detail": f"sheets: {wb.sheetnames}; only first read"})
    ws = wb.worksheets[0]

    # Header row: locate columns by header text
    hdr_row = None
    cols = {}
    for row in ws.iter_rows(min_row=1, max_row=20):
        vals = {c.column: (str(c.value).strip() if c.value is not None else "") for c in row}
        if "Date" in vals.values() and "Amount" in vals.values():
            hdr_row = row[0].row
            for col, v in vals.items():
                cols[v] = col
            break
    if hdr_row is None:
        raise SystemExit("header row not found")
    cD = cols["Date"]; cT = cols["Transaction Type"]; cN = cols["Num"]; cNm = cols["Name"]
    cM = cols["Memo/Description"]; cS = cols.get("Split"); cA = cols["Amount"]; cB = cols["Balance"]
    cLabel = 1  # column A holds account headers / totals

    records = []
    accounts = []          # leaf account controls
    parent_totals = []     # parent (non-leaf) total rows, for checks
    stack = []             # open account headers: dicts
    grand_total = None
    string_dates = 0

    def g(row, c):
        return ws.cell(row=row, column=c).value

    for r in range(hdr_row + 1, ws.max_row + 1):
        a = g(r, cLabel)
        a_s = a.strip() if isinstance(a, str) else None
        ctype = g(r, cT)
        dval = g(r, cD)

        if a_s and a_s.startswith("Total for "):
            name = a_s[len("Total for "):].strip()
            if not stack or stack[-1]["account"] != name:
                flags.append({"code": "unmatched_total", "detail": f"row {r}: '{a_s}' does not close open account"})
                continue
            acc = stack.pop()
            tot = cents(g(r, cA)); end = cents(g(r, cB))
            if acc["has_children"]:
                parent_totals.append({"account": name, "row": r, "children": acc["children"], "total_cents": tot, "ending_balance_cents": end})
            else:
                accounts.append({"account": name, "beginning_balance_cents": acc["beg"],
                                 "total_cents": tot, "ending_balance_cents": end,
                                 "_row": r, "_lines": acc["lines"]})
            continue
        if a_s and a_s.upper() == "TOTAL":
            grand_total = cents(g(r, cA))
            continue
        if a_s and ACCT_RE.match(a_s):
            if stack:
                stack[-1]["has_children"] = True
                stack[-1]["children"].append(a_s)
            stack.append({"account": a_s, "beg": None, "has_children": False, "children": [], "lines": [], "row": r})
            continue
        if isinstance(ctype, str) and ctype.strip() == "Beginning Balance":
            if stack:
                stack[-1]["beg"] = cents(g(r, cB))
            continue

        date_iso, is_date = parse_date(dval, f"B{r}", flags)
        if is_date and ctype is not None:
            if isinstance(dval, str):
                string_dates += 1
            if not stack:
                flags.append({"code": "orphan_line", "detail": f"row {r}: transaction outside any account"})
                continue
            rec = {
                "account": stack[-1]["account"],
                "date": date_iso,
                "type": txt(ctype),
                "num": txt(g(r, cN)),
                "name": txt(g(r, cNm)),
                "memo": txt(g(r, cM)),
                "amount_cents": cents(g(r, cA)),
                "balance_cents": cents(g(r, cB)),
            }
            records.append(rec)
            stack[-1]["lines"].append((r, rec))
            continue

        vals = [c.value for c in ws[r] if c.value is not None]
        if vals:
            text = " ".join(str(v) for v in vals)
            if text.startswith("Accrual Basis") or text.startswith("Cash Basis"):
                continue
            flags.append({"code": "unparsed_row", "detail": f"row {r}: {vals}"})

    if stack:
        flags.append({"code": "unclosed_account", "detail": f"accounts without Total row: {[s['account'] for s in stack]}"})
    if string_dates:
        flags.append({"code": "mixed_date_cell_types",
                      "detail": f"{string_dates} Date cells are text 'MM/DD/YYYY' rather than Excel dates; parsed as US month/day/year"})

    # ---- Consistency checks (flag only, never adjust) ----
    run_checks = not os.environ.get("NO_CHECKS")
    for acc in accounts:
        if not run_checks:
            acc.pop("_lines"); acc.pop("_row"); continue
        name = acc["account"]; lines = acc.pop("_lines"); trow = acc.pop("_row")
        s = sum(rec["amount_cents"] for _, rec in lines)
        if acc["total_cents"] != s:
            flags.append({"code": "account_total_mismatch",
                          "detail": f"{name} (row {trow}): printed total {acc['total_cents']} vs sum of lines {s}; diff {acc['total_cents'] - s}"})
        if acc["beginning_balance_cents"] is not None and acc["beginning_balance_cents"] + acc["total_cents"] != acc["ending_balance_cents"]:
            flags.append({"code": "ending_balance_mismatch",
                          "detail": f"{name} (row {trow}): beginning {acc['beginning_balance_cents']} + printed total {acc['total_cents']} = {acc['beginning_balance_cents'] + acc['total_cents']} vs printed ending {acc['ending_balance_cents']}"})
        bal = acc["beginning_balance_cents"]
        for r, rec in lines:
            bal += rec["amount_cents"]
            if rec["balance_cents"] is not None and rec["balance_cents"] != bal:
                flags.append({"code": "running_balance_break",
                              "detail": f"{name} row {r}: printed balance {rec['balance_cents']} vs prior balance + amount {bal}; diff {rec['balance_cents'] - bal}"})
                bal = rec["balance_cents"]
        if lines and lines[-1][1]["balance_cents"] != acc["ending_balance_cents"]:
            flags.append({"code": "last_balance_vs_ending",
                          "detail": f"{name}: last running balance {lines[-1][1]['balance_cents']} vs printed ending {acc['ending_balance_cents']}"})

    leaf_sum = sum(a["total_cents"] for a in accounts)
    if run_checks and grand_total is not None and leaf_sum != grand_total:
        flags.append({"code": "grand_total_mismatch",
                      "detail": f"sum of leaf account totals {leaf_sum} vs printed TOTAL {grand_total}; diff {grand_total - leaf_sum}"})
    ending_sum = sum(a["ending_balance_cents"] for a in accounts)
    if run_checks and ending_sum != 0:
        flags.append({"code": "ending_balances_not_zero",
                      "detail": f"sum of all leaf ending balances = {ending_sum} (should be 0 for a full GL)"})
    beg_sum = sum(a["beginning_balance_cents"] or 0 for a in accounts)
    if run_checks and beg_sum != 0:
        flags.append({"code": "beginning_balances_not_zero",
                      "detail": f"sum of all leaf beginning balances = {beg_sum} (should be 0)"})

    # Parent totals vs their child leaf accounts
    for p in parent_totals if run_checks else []:
        kids = [a for a in accounts if a["account"] in p["children"]]
        ks = sum(a["total_cents"] for a in kids); ke = sum(a["ending_balance_cents"] for a in kids)
        if ks != p["total_cents"] or ke != p["ending_balance_cents"]:
            flags.append({"code": "parent_total_mismatch",
                          "detail": f"{p['account']} (row {p['row']}): printed total {p['total_cents']}/ending {p['ending_balance_cents']} vs children {ks}/{ke}"})

    out = {
        "doc": os.path.basename(SRC),
        "status": "extracted",
        "doc_type": "general_ledger",
        "records": records,
        "controls": {
            "accounts": accounts,
            "grand_total_cents": grand_total,
        },
        "flags": flags,
    }
    path = sys.argv[1] if len(sys.argv) > 1 else OUT
    with open(path, "w") as f:
        json.dump(out, f, indent=1)
    print(f"wrote {path}: {len(records)} records, {len(accounts)} leaf accounts, {len(flags)} flags")


if __name__ == "__main__":
    main()
