#!/usr/bin/env python3
"""make_fixtures.py -- build small schema-conformant fixtures for the harness self-test.

    make_fixtures.py [--dir fixtures]

fixtures/good/            one consistent doc per type: a mini books family (GL, TB, BS, P&L, sales register,
                          all from one 2-month double-entry ledger), two bank statements (sectioned with daily
                          balances across a year end; credit-union style with row balances and a blank balance),
                          a card statement, an AP account ledger, and a cannot_extract scan. Truth-style extras
                          (date_issue, expected_flags, perfect-reader flags) are included.
fixtures/broken/<case>/   a full copy of good/ with ONE deliberate break; _expect.json lists the checks that
                          must fail ({"doc": ..., "checks": [...], "crosscheck": [...], "exact": bool}).
"""
import argparse
import copy
import os
import shutil
from collections import OrderedDict, defaultdict

from common import dump_json

HERE = os.path.dirname(os.path.abspath(__file__))

CHART = [  # code, QB name, type, Xero name
    ("1000", "1000 Checking", "A", "Business Checking"),
    ("1200", "1200 Accounts Receivable (A/R)", "A", "Accounts Receivable"),
    ("1300", "1300 Inventory Asset", "A", "Inventory"),
    ("1510", "1510 Accumulated Depreciation", "A", "Less Accumulated Depreciation"),
    ("2000", "2000 Accounts Payable (A/P)", "L", "Accounts Payable"),
    ("3000", "3000 Opening Balance Equity", "E", "Opening Balance Equity"),
    ("3100", "3100 Retained Earnings", "E", "Retained Earnings"),
    ("4000", "4000 Sales", "I", "Sales"),
    ("5000", "5000 Cost of Goods Sold", "C", "Cost of Goods Sold"),
    ("6120", "6120 Wages", "X", "Wages and Salaries"),
    ("6320", "6320 Water", "X", "Water"),
    ("7000", "7000 Interest Expense", "OX", "Interest Expense"),
]
NAME = {c: n for c, n, _, _ in CHART}
BEGIN = {"1000": 1000000, "1200": 250000, "1300": 300000, "1510": -50000, "2000": -120000, "3000": -500000}
BEGIN["3100"] = -sum(BEGIN.values())

# date, type, num, name, memo, debit code, credit code, cents
TXNS = [
    ("2023-01-05", "Invoice", "1001", "Bayside Bistro", "Pickles 12 cs", "1200", "4000", 123450),
    ("2023-01-10", "Invoice", "1002", "Casco Bay Grill", "Brine", "1200", "4000", 87500),
    ("2023-01-15", "Check", "2101", "ADP", "Wages", "6120", "1000", 300000),
    ("2023-01-20", "Payment", None, "Bayside Bistro", "Inv 1001", "1000", "1200", 123450),
    ("2023-01-31", "Journal Entry", "JE-01", None, "COGS January", "5000", "1300", 60000),
    ("2023-01-31", "Expense", None, "Seacoast Bank", "LOC interest", "7000", "1000", 2750),
    ("2023-02-03", "Invoice", "1003", "Fore Street Market", "Relish 4 cs", "1200", "4000", 45678),
    ("2023-02-14", "Credit Memo", "CM-1004", "Bayside Bistro", "Return", "4000", "1200", 4500),
    ("2023-02-15", "Bill", "INV-7781", "Coastal Packaging Co.", "PO 7781", "1300", "2000", 52000),
    ("2023-02-20", "Expense", None, "Portland Water District", "Water", "6320", "1000", 1899),
    ("2023-02-28", "Check", "2102", "ADP", "Wages", "6120", "1000", 310000),
    ("2023-02-28", "Journal Entry", "JE-02", None, "COGS February", "5000", "1300", 25000),
]


def books():
    lines = defaultdict(list)
    for d, t, num, nm, memo, dr, cr, amt in TXNS:
        lines[dr].append((d, t, num, nm, memo, NAME[cr], amt))
        lines[cr].append((d, t, num, nm, memo, NAME[dr], -amt))
    recs, accts, ending = [], [], {}
    for code, name, _, _ in CHART:
        bal = BEGIN.get(code, 0)
        beg = bal
        tot = 0
        for d, t, num, nm, memo, split, amt in sorted(lines[code], key=lambda x: x[0]):
            bal += amt
            tot += amt
            recs.append(OrderedDict(account=name, date=d, type=t, num=num, name=nm, memo=memo, amount_cents=amt,
                                    balance_cents=bal))
        accts.append(OrderedDict(account=name, beginning_balance_cents=beg, total_cents=tot, ending_balance_cents=bal))
        ending[code] = bal
    assert sum(r["amount_cents"] for r in recs) == 0
    gl = OrderedDict(doc="fx_general_ledger.xlsx", status="extracted", doc_type="general_ledger", records=recs,
                     controls=OrderedDict(accounts=accts, grand_total_cents=0), flags=[], expected_flags=[])

    tbr = []
    for code, name, typ, xname in CHART:
        e = ending[code]
        if e:
            tbr.append(OrderedDict(account=xname, code=code, debit_cents=e if e > 0 else 0, credit_cents=-e if e < 0 else 0))
    td, tc = sum(r["debit_cents"] for r in tbr), sum(r["credit_cents"] for r in tbr)
    assert td == tc
    tb = OrderedDict(doc="fx_trial_balance.xlsx", status="extracted", doc_type="trial_balance", records=tbr,
                     controls=OrderedDict(total_debit_cents=td, total_credit_cents=tc), flags=[], expected_flags=[])

    ni = -sum(ending[c] for c, _, t, _ in CHART if t in ("I", "C", "X", "OX"))
    bsr = []
    for code, name, typ, _ in CHART:
        if typ == "A":
            bsr.append(OrderedDict(section="assets", label=name, amount_cents=ending[code]))
        elif typ == "L":
            bsr.append(OrderedDict(section="liabilities", label=name, amount_cents=-ending[code]))
        elif typ == "E":
            bsr.append(OrderedDict(section="equity", label=name, amount_cents=-ending[code]))
    bsr.append(OrderedDict(section="equity", label="Net Income", amount_cents=ni))
    ta = sum(r["amount_cents"] for r in bsr if r["section"] == "assets")
    tl = sum(r["amount_cents"] for r in bsr if r["section"] == "liabilities")
    te = sum(r["amount_cents"] for r in bsr if r["section"] == "equity")
    assert ta == tl + te
    bs = OrderedDict(doc="fx_balance_sheet.pdf", status="extracted", doc_type="balance_sheet", records=bsr,
                     controls=OrderedDict(total_assets_cents=ta, total_liabilities_cents=tl, total_equity_cents=te,
                                          total_liabilities_and_equity_cents=tl + te), flags=[], expected_flags=[])

    months = ["2023-01", "2023-02"]
    sec = {"I": "income", "C": "cogs", "X": "expenses", "OX": "other_expenses"}
    plr = []
    for code, name, typ, _ in CHART:
        if typ not in sec:
            continue
        sign = -1 if typ == "I" else 1
        per = [sign * sum(r["amount_cents"] for r in recs if r["account"] == name and r["date"].startswith(m)) for m in months]
        plr.append(OrderedDict(section=sec[typ], label=name, period_cents=per, total_cents=sum(per)))
    st = OrderedDict()
    for r in plr:
        st[r["section"]] = st.get(r["section"], 0) + r["total_cents"]
    sg = {"income": 1, "cogs": -1, "expenses": -1, "other_expenses": -1}
    nip = [sum(sg[r["section"]] * r["period_cents"][i] for r in plr) for i in range(2)]
    assert sum(nip) == ni
    pl = OrderedDict(doc="fx_profit_and_loss.xlsx", status="extracted", doc_type="profit_and_loss", records=plr,
                     controls=OrderedDict(periods=["Jan 2023", "Feb 2023"], net_income_period_cents=nip,
                                          net_income_total_cents=ni, section_totals=st),
                     flags=[{"code": "text_cells", "detail": "Net Other Income cells stored as text; converted"}],
                     expected_flags=[])

    sales = []
    for d, t, num, nm, memo, dr, cr, amt in TXNS:
        if "4000" in (dr, cr):
            sales.append(OrderedDict(invoice_no=num, date=d, customer=nm, amount_cents=amt if cr == "4000" else -amt))
    # invoice 1003 is printed with an impossible date (2/30/2023) -> null + date_issue
    sales[2]["date"] = None
    sales[2]["date_issue"] = True
    pt = OrderedDict([("2023-01", 123450 + 87500), ("2023-02", 45678 - 4500)])
    stray = 87500
    sr = OrderedDict(doc="fx_sales_register.xlsx", status="extracted", doc_type="sales_register", records=sales,
                     controls=OrderedDict(printed_grand_total_cents=sum(pt.values()) + stray, period_totals=pt),
                     flags=[{"code": "stray_value_excluded",
                             "detail": "Row 14 holds only Amount $875.00 (duplicate of invoice 1002 line) with no "
                                       "invoice no/date; excluded. GRAND TOTAL exceeds the sum of invoices by $875.00"},
                            {"code": "invalid_date", "detail": "Invoice 1003 printed date 2/30/2023 is impossible; date set null"}],
                     expected_flags=["Stray value 875.00 in row 14 (only column G) inflates GRAND TOTAL by 875.00",
                                     "Invalid date 2/30/2023 on invoice 1003"])
    return [gl, tb, bs, pl, sr]


def bank_sectioned():
    op = 500000
    rows = [
        ("2023-12-28", "Deposit Orig CO Name:Square Inc Trace#:021000021", 152000, "deposits_and_additions", None),
        ("2023-12-28", "Card Purchase 12/27 Restaurant Depot 207-883-3300 ME Card 4417", -23455, "electronic_withdrawals", None),
        ("2023-12-29", "Check", -100000, "checks_paid", "1042"),
        ("2023-12-29", "12/29 Online Payment 11223344556 To Central Maine Power", -81234, "electronic_withdrawals", None),
        ("2024-01-02", "Deposit Orig CO Name:Square Inc", 99999, "deposits_and_additions", None),
        ("2024-01-03", "Check", -45000, "checks_paid", "1044"),
        ("2024-01-03", "Monthly Service Fee", -1500, "fees", None),
        ("2024-01-05", "Wire Fee", -2500, "fees", None),
    ]
    recs = [OrderedDict(date=d, description=ds, amount_cents=a, group=g, check_number=c, balance_cents=None)
            for d, ds, a, g, c in rows]
    gt = OrderedDict()
    for r in recs:
        gt[r["group"]] = gt.get(r["group"], 0) + r["amount_cents"]
    daily, bal = [], op
    for d in sorted({r["date"] for r in recs}):
        bal = op + sum(r["amount_cents"] for r in recs if r["date"] <= d)
        daily.append(OrderedDict(date=d, balance_cents=bal))
    return OrderedDict(doc="fx_bank_sectioned.pdf", status="extracted", doc_type="bank_statement", records=recs,
                       controls=OrderedDict(opening_balance_cents=op, closing_balance_cents=bal, group_totals=gt,
                                            daily_balances=daily),
                       flags=[{"code": "check_gap", "detail": "check 1043 not on statement (gap marked *)"}],
                       expected_flags=[])


def bank_rows():
    op = 1245018
    rows = [("2024-02-01", "ACH DEBIT INTUIT QUICKBOOKS ONLINE", -9000), ("2024-02-02", "DEPOSIT SHARED BRANCH", 125000),
            ("2024-02-05", "SHARE DRAFT 1189", -40050), ("2024-02-09", "ACH CREDIT SQUARE INC", 33312),
            ("2024-02-12", "POS WD HANNAFORD", -6789)]
    recs, bal = [], op
    for i, (d, ds, a) in enumerate(rows):
        bal += a
        recs.append(OrderedDict(date=d, description=ds, amount_cents=a, group=None, check_number=None,
                                balance_cents=None if i == 2 else bal))
    return OrderedDict(doc="fx_bank_rows.docx", status="extracted", doc_type="bank_statement", records=recs,
                       controls=OrderedDict(opening_balance_cents=op, closing_balance_cents=bal, group_totals={},
                                            daily_balances=[]),
                       flags=[{"code": "blank_balance", "detail": "row 3 (02/05 SHARE DRAFT 1189) has a blank Balance cell"},
                              {"code": "non_transaction_value", "detail": "Dividends Paid YTD $3.41 is not a transaction"}],
                       expected_flags=["blank balance cell on 02/05 row"])


def card():
    rows = [("2024-04-24", "2024-04-24", "PAYMENT - THANK YOU", -321580, "payments_and_other_credits", "1001", "4417"),
            ("2024-04-24", "2024-04-21", "RESTAURANT DEPOT PORTLAND ME", 45612, "purchases_and_adjustments", "2231", "4417"),
            ("2024-05-02", "2024-05-01", "ULINE *SHIP SUPPLIES", 98000, "purchases_and_adjustments", "3310", "2291"),
            ("2024-05-09", "2024-05-08", "RETURN NORTHEAST GLASS JAR", -21240, "purchases_and_adjustments", "4120", "4417"),
            ("2024-05-22", "2024-05-22", "ANNUAL MEMBERSHIP FEE", 9500, "fees_charged", "5501", None),
            ("2024-05-22", "2024-05-22", "INTEREST CHARGED ON PURCHASES", 4137, "interest_charged", None, None)]
    recs = [OrderedDict(date=d, transaction_date=t, description=ds, amount_cents=a, group=g, reference=r, card_last4=c)
            for d, t, ds, a, g, r, c in rows]
    gt = OrderedDict()
    for r in recs:
        gt[r["group"]] = gt.get(r["group"], 0) + r["amount_cents"]
    pv = 321580
    return OrderedDict(doc="fx_card.pdf", status="extracted", doc_type="credit_card_statement", records=recs,
                       controls=OrderedDict(previous_balance_cents=pv, new_balance_cents=pv + sum(gt.values()),
                                            group_totals=gt),
                       flags=[], expected_flags=[])


def ledger():
    rows = [("2023-01-12", "PUR-7801", "By Purchase - Corrugated cartons", 0, 412000),
            ("2023-02-10", "PMT-2201", "To Payment - ACH Summit Natl Bk", 612000, 0),
            ("2023-03-03", "PUR-7802", "By Purchase - Stretch film 18in", 0, 341250),
            ("2023-04-01", "PMT-2202", "To Payment - ACH Summit Natl Bk", 200000, 0)]
    recs = [OrderedDict(date=d, ref=r, description=ds, debit_cents=dr, credit_cents=cr) for d, r, ds, dr, cr in rows]
    op = 612000
    td, tc = sum(r["debit_cents"] for r in recs), sum(r["credit_cents"] for r in recs)
    return OrderedDict(doc="fx_ap_ledger.docx", status="extracted", doc_type="account_ledger", records=recs,
                       controls=OrderedDict(balance_side_positive="Cr", opening_balance_cents=op,
                                            closing_balance_cents=op + tc - td, total_debit_cents=td, total_credit_cents=tc),
                       flags=[{"code": "paragraph_transaction", "detail": "03/03/2023 PUR-7802 3,412.50 found in a paragraph between tables"}],
                       expected_flags=["transaction PUR-7802 3,412.50 in a paragraph outside the tables"])


def scan():
    return OrderedDict(doc="fx_scan.pdf", status="cannot_extract", doc_type="bank_statement", records=[], controls={},
                       flags=[{"code": "no_text_layer", "detail": "image-only PDF"}],
                       expected_flags=["image-only PDF / no text layer; must not guess"])


def good_docs():
    return [*books(), bank_sectioned(), bank_rows(), card(), ledger(), scan()]


def _by_doc(docs):
    return OrderedDict((d["doc"], d) for d in docs)


def broken_cases():
    """name -> (mutator(docs dict), expect dict)."""
    C = OrderedDict()

    def case(name, doc=None, checks=(), cross=(), exact=False):
        def deco(fn):
            C[name] = (fn, {"doc": doc, "checks": list(checks), "crosscheck": list(cross), "exact": exact})
            return fn
        return deco

    B, R, K, G = "fx_bank_sectioned.pdf", "fx_bank_rows.docx", "fx_card.pdf", "fx_general_ledger.xlsx"
    T, S, P, SR, L = "fx_trial_balance.xlsx", "fx_balance_sheet.pdf", "fx_profit_and_loss.xlsx", "fx_sales_register.xlsx", "fx_ap_ledger.docx"

    @case("bank_closing", B, ["opening_plus_sum_eq_closing", "last_daily_balance_eq_closing"], exact=True)
    def _(d): d[B]["controls"]["closing_balance_cents"] += 100

    @case("bank_group_move", B, ["group_totals"], exact=True)
    def _(d): d[B]["records"][1]["group"] = "fees"

    @case("bank_daily_shift", B, ["daily_balances_chain"], exact=True)
    def _(d): d[B]["records"][4]["date"] = "2024-01-03"  # 01/02 deposit moved to 01/03: daily 01/02 breaks

    @case("bank_daily_uncovered", B, ["daily_balance_dates_cover_records"], exact=True)
    def _(d): d[B]["records"][7]["date"] = "2024-01-04"  # moved to a date that has no daily balance; chain still ok

    @case("bank_year_trap", B, ["dates_within_period", "daily_balances_chain", "daily_balance_dates_cover_records"])
    def _(d): d[B]["records"][5]["date"] = "2023-01-03"

    @case("bank_dup_check", B, ["check_numbers_unique"], exact=True)
    def _(d): d[B]["records"][5]["check_number"] = "1042"

    @case("bank_sign_flip", B, ["opening_plus_sum_eq_closing", "group_totals", "daily_balances_chain"])
    def _(d): d[B]["records"][0]["amount_cents"] *= -1

    @case("bank_row_chain", R, ["row_balance_chain"], exact=True)
    def _(d):
        d[R]["records"][1]["amount_cents"] += 1000
        d[R]["records"][3]["amount_cents"] -= 1000  # sum preserved; printed row balances disagree

    @case("bank_float_amount", R, ["schema_valid"])
    def _(d): d[R]["records"][0]["amount_cents"] = -90.0

    @case("card_new_balance", K, ["previous_plus_sum_eq_new"], exact=True)
    def _(d): d[K]["controls"]["new_balance_cents"] -= 1

    @case("card_group_move", K, ["group_totals"], exact=True)
    def _(d): d[K]["records"][2]["group"] = "fees_charged"

    @case("gl_total_for", G, ["account_totals"], exact=True)
    def _(d): d[G]["controls"]["accounts"][0]["total_cents"] += 5

    @case("gl_ending", G, ["account_beginning_plus_sum_eq_ending"], cross=["tb_vs_gl_ending", "bs_vs_gl_ending"], exact=True)
    def _(d): d[G]["controls"]["accounts"][1]["ending_balance_cents"] += 5

    @case("gl_running_swap", G, ["running_balance_chain"], cross=[], exact=True)
    def _(d):
        rs = [r for r in d[G]["records"] if r["account"] == "1000 Checking"]
        rs[0]["amount_cents"], rs[1]["amount_cents"] = rs[1]["amount_cents"], rs[0]["amount_cents"]

    @case("gl_grand_total", G, ["grand_total"], exact=True)
    def _(d): d[G]["controls"]["grand_total_cents"] = 100

    @case("gl_unknown_account", G, ["accounts_complete"])
    def _(d): d[G]["records"][0]["account"] = "1999 Suspense"

    @case("gl_year", G, ["dates_in_year"], exact=True)
    def _(d): d[G]["records"][0]["date"] = "2022-01-05"

    @case("tb_total", T, ["sum_debit_eq_printed", "debits_eq_credits"], exact=True)
    def _(d): d[T]["controls"]["total_debit_cents"] += 10

    @case("tb_both_sides", T, ["single_sided_rows", "sum_credit_eq_printed", "debits_eq_credits"])
    def _(d): d[T]["records"][0]["credit_cents"] = d[T]["records"][0]["debit_cents"]

    @case("bs_equity_total", S, ["section_equity", "liabilities_plus_equity_eq_total"], exact=True)
    def _(d): d[S]["controls"]["total_equity_cents"] += 1

    @case("bs_assets_vs_le", S, ["section_assets", "assets_eq_liabilities_and_equity"], exact=True)
    def _(d): d[S]["controls"]["total_assets_cents"] += 1

    @case("pl_leaf_cell", P, ["leaf_periods_sum_to_total", "net_income_per_period"], cross=["pl_vs_gl_by_month"], exact=True)
    def _(d): d[P]["records"][0]["period_cents"][0] += 100

    @case("pl_net_income", P, ["net_income_total"], cross=["bs_net_income_vs_pl"], exact=True)
    def _(d): d[P]["controls"]["net_income_total_cents"] += 100

    @case("pl_section_total", P, ["section_totals"], exact=True)
    def _(d): d[P]["controls"]["section_totals"]["expenses"] += 100

    @case("sales_no_flag", SR, ["grand_total_vs_records"], exact=True)
    def _(d): d[SR]["flags"] = [f for f in d[SR]["flags"] if f["code"] != "stray_value_excluded"]

    @case("sales_wrong_flag_amount", SR, ["grand_total_vs_records"], exact=True)
    def _(d):
        d[SR]["flags"][0]["detail"] = "Row 14 holds a stray Amount; GRAND TOTAL is off by $870.00"

    @case("sales_month_total", SR, ["period_totals", "months_sum_to_records"])
    def _(d): d[SR]["controls"]["period_totals"]["2023-01"] += 1

    @case("sales_dup_invoice", SR, ["invoice_numbers_unique", "period_totals"])
    def _(d): d[SR]["records"].insert(1, copy.deepcopy(d[SR]["records"][0]))

    @case("ledger_closing", L, ["opening_movements_eq_closing"], exact=True)
    def _(d): d[L]["controls"]["closing_balance_cents"] += 1

    @case("ledger_both_sides", L, ["single_sided_rows", "sum_debit_eq_printed", "opening_movements_eq_closing"])
    def _(d): d[L]["records"][0]["debit_cents"] = d[L]["records"][0]["credit_cents"]

    @case("scan_with_records", "fx_scan.pdf", ["cannot_extract_is_empty"])
    def _(d): d["fx_scan.pdf"]["records"] = [{"date": "2024-04-01", "description": "guess", "amount_cents": 1}]

    # ---- cross-document breaks (each doc stays internally consistent)
    @case("x_tb_swap", T, [], cross=["tb_vs_gl_ending"], exact=True)
    def _(d):
        rs = [r for r in d[T]["records"] if r["debit_cents"]]
        rs[0]["debit_cents"], rs[1]["debit_cents"] = rs[1]["debit_cents"], rs[0]["debit_cents"]

    @case("x_bs_swap", S, [], cross=["bs_vs_gl_ending"], exact=True)
    def _(d):
        rs = d[S]["records"]
        rs[0]["amount_cents"], rs[1]["amount_cents"] = rs[1]["amount_cents"], rs[0]["amount_cents"]

    @case("x_bs_net_income", S, [], cross=["bs_vs_gl_ending", "bs_net_income_vs_pl", "bs_net_income_vs_gl"], exact=True)
    def _(d):
        for r in d[S]["records"]:
            if r["label"] == "Net Income":
                r["amount_cents"] += 100
            if r["label"].startswith("3100"):
                r["amount_cents"] -= 100

    @case("x_pl_month_shift", P, [], cross=["pl_vs_gl_by_month"], exact=True)
    def _(d):
        r = d[P]["records"][2]  # 6120 Wages
        r["period_cents"][0] -= 500
        r["period_cents"][1] += 500
        nip = d[P]["controls"]["net_income_period_cents"]
        nip[0] += 500
        nip[1] -= 500

    @case("x_sales_swap", SR, [], cross=["sales_vs_gl_invoices"], exact=True)
    def _(d):
        rs = d[SR]["records"]
        rs[0]["amount_cents"], rs[1]["amount_cents"] = rs[1]["amount_cents"], rs[0]["amount_cents"]

    @case("x_sales_date", SR, [], cross=["sales_vs_gl_dates"], exact=True)
    def _(d): d[SR]["records"][0]["date"] = "2023-01-06"

    @case("x_gl_account_move", G, ["account_totals", "account_beginning_plus_sum_eq_ending", "running_balance_chain"],
          cross=["pl_vs_gl_by_month"])  # TB/BS compare against GL control endings, which are unchanged
    def _(d): d[G]["records"][-1]["account"] = "6320 Water"  # last 7000 interest line booked to water

    return C


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=os.path.join(HERE, "fixtures"))
    a = ap.parse_args()
    if os.path.isdir(a.dir):
        shutil.rmtree(a.dir)
    good = _by_doc(good_docs())
    for name, d in good.items():
        dump_json(d, os.path.join(a.dir, "good", name + ".json"))
    for case, (fn, expect) in broken_cases().items():
        docs = copy.deepcopy(good)
        fn(docs)
        for name, d in docs.items():
            dump_json(d, os.path.join(a.dir, "broken", case, name + ".json"))
        dump_json(expect, os.path.join(a.dir, "broken", case, "_expect.json"))
    print("fixtures written to", a.dir, "(%d good docs, %d broken cases)" % (len(good), len(broken_cases())))


if __name__ == "__main__":
    main()
