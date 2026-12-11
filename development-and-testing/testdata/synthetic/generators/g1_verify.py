"""Verify G1 truth: internal identities, cross-doc identities, and that files show what truth says."""
import json, os, re, datetime as dt
from collections import defaultdict
import openpyxl, pdfplumber

BASE = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))  # development-and-testing/testdata/, from here
C = BASE + "/synthetic/corpus/"
T = BASE + "/synthetic/truth/"
ld = lambda f: json.load(open(T + f + ".json"))
gl, tb, bs, pl, sr = (ld(f) for f in ["qb_general_ledger_2023.xlsx", "trial_balance_2023.xlsx",
                                      "balance_sheet_2023.pdf", "profit_and_loss_by_month_2023.xlsx",
                                      "sales_register_2023.xlsx"])
led = ld("_ledger")


def cents(v):
    if isinstance(v, str):
        neg = v.startswith("(")
        v = float(v.strip("()").replace(",", ""))
        v = -v if neg else v
    return int(round(v * 100))


# --- GL internal
by = defaultdict(list)
for r in gl["records"]:
    by[r["account"]].append(r)
for a in gl["controls"]["accounts"]:
    rs = by[a["account"]]
    assert sum(r["amount_cents"] for r in rs) == a["total_cents"]
    assert a["beginning_balance_cents"] + a["total_cents"] == a["ending_balance_cents"]
    b = a["beginning_balance_cents"]
    for r in rs:
        b += r["amount_cents"]
        assert b == r["balance_cents"]
assert sum(r["amount_cents"] for r in gl["records"]) == gl["controls"]["grand_total_cents"] == 0
end = {a["account"][:4]: a["ending_balance_cents"] for a in gl["controls"]["accounts"]}
# GL file vs truth
ws = openpyxl.load_workbook(C + "qb_general_ledger_2023.xlsx").active
recs = []
cur = None
for row in ws.iter_rows(min_row=6, values_only=True):
    a = row[0]
    if a and re.match(r"^\s*\d{4} ", a) and not a.strip().startswith("Total"):
        cur = a.strip()
    if a is None and row[1] is not None:
        d = row[1]
        d = d.date().isoformat() if isinstance(d, dt.datetime) else dt.datetime.strptime(d, "%m/%d/%Y").date().isoformat()
        recs.append({"account": cur, "date": d, "type": row[2], "num": None if row[3] is None else str(row[3]),
                     "name": row[4], "memo": row[5], "amount_cents": cents(row[7]), "balance_cents": cents(row[8])})
assert recs == gl["records"], "GL file mismatch"
# --- TB
assert sum(r["debit_cents"] for r in tb["records"]) == tb["controls"]["total_debit_cents"] == tb["controls"]["total_credit_cents"] == sum(r["credit_cents"] for r in tb["records"])
for r in tb["records"]:
    assert r["debit_cents"] - r["credit_cents"] == end[r["code"]]
ws = openpyxl.load_workbook(C + "trial_balance_2023.xlsx").active
f = [{"account": r[0], "code": str(r[1]), "debit_cents": cents(r[2]) if r[2] is not None else 0,
      "credit_cents": cents(r[3]) if r[3] is not None else 0}
     for r in ws.iter_rows(min_row=6, values_only=True) if r[1] is not None]
assert f == tb["records"]
# --- BS
c = bs["controls"]
s = lambda sec: sum(r["amount_cents"] for r in bs["records"] if r["section"] == sec)
assert s("assets") == c["total_assets_cents"] == c["total_liabilities_and_equity_cents"]
assert s("liabilities") == c["total_liabilities_cents"] and s("equity") == c["total_equity_cents"]
assert c["total_liabilities_cents"] + c["total_equity_cents"] == c["total_liabilities_and_equity_cents"]
for r in bs["records"]:
    if r["label"] == "Net Income":
        assert r["amount_cents"] == pl["controls"]["net_income_total_cents"]
    else:
        code = r["label"][:4]
        assert r["amount_cents"] == (end[code] if r["section"] == "assets" else -end[code])
txt = pdfplumber.open(C + "balance_sheet_2023.pdf").pages[0].extract_text()
for r in bs["records"]:
    a = r["amount_cents"]
    s_ = f"{abs(a)/100:,.2f}"
    s_ = f"({s_})" if a < 0 else s_
    assert f"{r['label']} {s_}" in txt, r
# --- P&L
pc = pl["controls"]
for r in pl["records"]:
    assert sum(r["period_cents"]) == r["total_cents"]
    nat = r["total_cents"] if r["section"] != "income" else -r["total_cents"]
    assert nat == end[r["label"][:4]]
    assert r["period_cents"] == led["monthly_pl_natural"][[k for k in led["monthly_pl_natural"] if k.startswith(r["label"][:4])][0]]
for k, v in pc["section_totals"].items():
    assert sum(r["total_cents"] for r in pl["records"] if r["section"] == k) == v
for m in range(12):
    g = lambda k: sum(r["period_cents"][m] for r in pl["records"] if r["section"] == k)
    assert g("income") - g("cogs") - g("expenses") - g("other_expenses") == pc["net_income_period_cents"][m]
assert sum(pc["net_income_period_cents"]) == pc["net_income_total_cents"] == -sum(end[k] for k in end if k >= "4000")
ws = openpyxl.load_workbook(C + "profit_and_loss_by_month_2023.xlsx").active
fr = {}
for row in ws.iter_rows(min_row=6, values_only=True):
    if row[0] and re.match(r"^\s+\d{4} ", row[0]) and any(v is not None for v in row[1:]):
        fr[row[0].strip()] = [0 if v is None else cents(v) for v in row[1:]]
    if row[0] == "Net Income":
        assert [cents(v) for v in row[1:13]] == pc["net_income_period_cents"]
for r in pl["records"]:
    assert fr[r["label"]] == r["period_cents"] + [r["total_cents"]], r["label"]
# --- Sales
sc = sr["controls"]
assert sum(r["amount_cents"] for r in sr["records"]) == sum(sc["period_totals"].values()) == -(end["4000"])
diff = sc["printed_grand_total_cents"] - sum(sc["period_totals"].values())
ws = openpyxl.load_workbook(C + "sales_register_2023.xlsx").active
cur = None; tot = defaultdict(int); mt = {}
for i, row in enumerate(ws.iter_rows(min_row=4, values_only=True), 4):
    if row[0] is not None and not str(row[0]).startswith(("Total", "TOTAL", "GRAND")):
        cur = str(row[0])
    if isinstance(row[0], str) and row[0].startswith(("Total", "TOTAL", "GRAND")):
        cur = None
        if row[0].startswith("Total "):
            mt[row[0]] = cents(row[6])
        if row[0] == "GRAND TOTAL":
            assert cents(row[6]) == sc["printed_grand_total_cents"]
        continue
    if row[0] is None and row[3] is None and row[6] is not None:
        assert cents(row[6]) == diff, "stray"
        print("stray row", i, row[6])
        continue
    if cur and row[6] is not None:
        tot[cur] += cents(row[6])
assert dict(tot) == {r["invoice_no"]: r["amount_cents"] for r in sr["records"]}
assert list(mt.values()) == list(sc["period_totals"].values())
inv_led = {i["no"]: i["amount_cents"] for i in led["invoices"]}
for r in sr["records"]:
    if r["invoice_no"] in inv_led:
        assert inv_led[r["invoice_no"]] == r["amount_cents"]
gl_inv = {r["num"]: -r["amount_cents"] for r in gl["records"] if r["account"] == "4000 Sales"}
for r in sr["records"]:
    assert gl_inv[r["invoice_no"]] == r["amount_cents"]
print("ALL G1 CHECKS PASS; stray diff", diff, "records", len(gl["records"]), len(tb["records"]),
      len(bs["records"]), len(pl["records"]), len(sr["records"]))
