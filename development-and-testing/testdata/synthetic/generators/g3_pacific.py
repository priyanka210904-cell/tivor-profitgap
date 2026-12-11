"""G3 generator: pacific_business_checking_apr2024.pdf + scanned_statement_apr2024.pdf.

Truth is built from the data structures below, never by re-parsing the PDF.
"""
import datetime as dt
import io
import json
import os
import random

from reportlab.lib.pagesizes import letter
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

BASE = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))  # development-and-testing/testdata/, from here
CORPUS = os.path.join(BASE, "synthetic", "corpus")
TRUTH = os.path.join(BASE, "synthetic", "truth")
PDF_NAME = "pacific_business_checking_apr2024.pdf"
SCAN_NAME = "scanned_statement_apr2024.pdf"

OPENING = 2315742  # $23,157.42
YEAR = 2024
MONTH = 4

F = "Helvetica"
FB = "Helvetica-Bold"
FS = 8  # transaction font size
DESC_X = 115
DESC_W = 245  # description wraps before x=360 (deposit column right edge 430)
X_DATE, X_CHK, X_DEP, X_WD, X_BAL = 40, 70, 430, 500, 572
LINE_H = 9.6
ROW_GAP = 3.2
PAGE_W, PAGE_H = letter
BOTTOM = 72


def money(c):
    s = f"{abs(c) / 100:,.2f}"
    return s


def d_iso(d):
    return d.isoformat()


def d_short(d):
    return f"{d.month}/{d.day}"


# ----------------------------------------------------------------- data
VENDORS = [
    ("Restaurant Depot", "Portland ME"),
    ("Hannaford #8231", "Portland ME"),
    ("Uline *Shipping Supp", "800-295-5510 WI"),
    ("Staples 00412", "South Portland ME"),
    ("Home Depot #2402", "Portland ME"),
    ("Irving Oil 2316", "Westbrook ME"),
    ("Webstaurantstore", "717-392-7472 PA"),
    ("Sysco Northern New E", "Westbrook ME"),
    ("Paypal *Etsyinc", "402-935-7733 CA"),
    ("Shopify* 218839104", "Shopify.Com ON"),
    ("Google *Gsuite_Harbo", "650-253-0000 CA"),
    ("Intuit *Qbooks Onlin", "800-286-6800 CA"),
    ("USPS PO 2245210101", "Portland ME"),
    ("The Ups Store 4417", "Portland ME"),
    ("Aubuchon Hardware 118", "Windham ME"),
    ("Pemaquid Farms Produ", "Bristol ME"),
    ("Penske Truck Leasing", "Portland ME"),
    ("Tractor Supply #1871", "Brunswick ME"),
]
UTIL = [
    ("Central Maine Power Elec Bill", 41000, 68000),
    ("Unitil Gas Svc Payment", 18000, 32000),
    ("Portland Water Dist Water Bill", 9000, 16000),
    ("Verizon Wireless Payments", 21000, 26000),
    ("Spectrum Business Cable Pmt", 15999, 15999),
    ("Maine Mutual Ins Premium", 112000, 112000),
]
CUSTOMERS = [
    "Bayside Grocers Co-Op",
    "Old Port Fine Foods",
    "Kennebec Natural Mkt",
    "Rockland Harbor Deli",
    "Seacoast Gourmet Dist",
]


def business_days():
    d = dt.date(YEAR, MONTH, 1)
    out = []
    while d.month == MONTH:
        if d.weekday() < 5:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def digits(rng, n):
    return "".join(rng.choice("0123456789") for _ in range(n))


def alnum(rng, n):
    return "".join(rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz0123456789") for _ in range(n))


def yymmdd(d):
    return d.strftime("%y%m%d")


def build(seed):
    rng = random.Random(seed)
    days = business_days()
    per_day = {d: {"cr": [], "db": []} for d in days}

    def cr(d, desc, amt, chk=None):
        per_day[d]["cr"].append((desc, amt, chk))

    def db(d, desc, amt, chk=None):
        per_day[d]["db"].append((desc, amt, chk))

    # Square batch deposits, every business day
    for d in days:
        amt = rng.randint(55000, 235000)
        if d.weekday() == 0:  # Monday batch covers the weekend
            amt = rng.randint(210000, 360000)
        cr(d, f"Square Inc {yymmdd(d)}P2 L2{digits(rng, 13)} Harbor & Pine Provis", amt)

    # Mobile deposits
    for d in rng.sample(days, 8):
        cr(d, f"Mobile Deposit : Ref Number :4182{digits(rng, 8)}", rng.randint(62000, 465000))

    # wholesale customer ACH credits
    for name, d in zip(CUSTOMERS, sorted(rng.sample(days[2:], 5))):
        cr(d, f"{name} ACH Pmt {yymmdd(d)} Inv{rng.randint(4100, 4399)} Harbor & Pine Provisions",
           rng.randint(140000, 520000))

    # incoming wire
    dwin = days[11]
    cr(dwin, f"WT Fed#04417 Granite State Bank /Org=Seacoast Specialty Foods Inc Srf# 0000{digits(rng, 6)} "
             f"Trn#{yymmdd(dwin)}0{digits(rng, 5)} Rfb# PO 7781", rng.randint(950000, 1350000))

    # transfer from savings (credit that looks like the outgoing transfers)
    dxf = days[16]
    cr(dxf, f"Online Transfer From Harbor & Pine Savings Ref #Ib0{alnum(rng, 7)} Business Market Rate xxxxxx4471",
       300000)

    # card purchases (posting date later than the embedded authorization date)
    for _ in range(40):
        d = rng.choice(days)
        back = 3 if d.weekday() == 0 else 1
        if rng.random() < 0.3 and d.weekday() != 0:
            back = 2 if d.weekday() >= 2 else 1
        auth = d - dt.timedelta(days=rng.randint(1, back))
        v, loc = rng.choice(VENDORS)
        amt = rng.randint(1299, 64000)
        db(d, f"Purchase authorized on {auth.strftime('%m/%d')} {v} {loc} S{rng.choice('34')}{digits(rng, 14)} Card 2291",
           amt)

    # checks with gaps
    nums = [3301, 3302, 3303, 3305, 3306, 3307, 3309, 3310, 3311, 3312, 3314, 3316]
    for n, d in zip(nums, sorted(rng.choice(days[1:]) for _ in nums)):
        db(d, "Check", rng.randint(8500, 380000), str(n))

    # payroll + payroll tax
    for pd in (dt.date(2024, 4, 11), dt.date(2024, 4, 25)):
        db(pd, f"Business to Business ACH Debit - Cmp Payroll Payroll {yymmdd(pd)} 94650001 Harbor & Pine",
           rng.randint(860000, 940000))
        td = pd + dt.timedelta(days=1)
        db(td, f"Business to Business ACH Debit - Cmp Payroll Tax {yymmdd(td)} 94650001 Harbor & Pine",
           rng.randint(210000, 262000))

    # transfers to savings
    for d in (days[4], days[13], days[20]):
        db(d, f"Online Transfer to Harbor & Pine Savings Ref #Ib0{alnum(rng, 7)} Business Market Rate xxxxxx4471",
           rng.choice([150000, 200000, 250000, 300000]))

    # outgoing wires + wire fees
    for d, bnf in ((days[6], "Atlantic Glass Containers Inc"), (days[17], "Downeast Cucumber Growers LLC")):
        srf = f"Gw000000{digits(rng, 8)}"
        trn = f"{yymmdd(d)}0{digits(rng, 5)}"
        db(d, f"WT Fed#06321 Bank of Casco Bay /Ftr/Bnf={bnf} Srf# {srf} Trn#{trn} Rfb# Inv {rng.randint(88000, 88999)}",
           rng.randint(620000, 980000))
        db(d, f"Wire Trans Svc Charge - Sequence: {trn} Srf# {srf} Trn#{trn} Rfb# Inv", 3000)

    # utilities
    for (name, lo, hi), d in zip(UTIL, sorted(rng.sample(days[3:], len(UTIL)))):
        db(d, f"{name} {yymmdd(d)} {digits(rng, 10)} Harbor & Pine Provis", rng.randint(lo, hi))

    db(days[14], f"ME Revenue Svcs Sales Tax {yymmdd(days[14])} 0091{digits(rng, 6)} Harbor & Pine Provis",
       rng.randint(210000, 280000))
    db(days[15], f"Amex Epayment ACH Pmt {yymmdd(days[15])} W{digits(rng, 4)} Harbor & Pine Provis",
       rng.randint(260000, 340000))
    db(days[-1], "Monthly Service Fee", 1400)

    # order: credits first then debits (debits shuffled; fee last)
    recs = []
    for d in days:
        crs = per_day[d]["cr"]
        dbs = per_day[d]["db"]
        rng.shuffle(dbs)
        fee = [x for x in dbs if x[0] == "Monthly Service Fee"]
        dbs = [x for x in dbs if x[0] != "Monthly Service Fee"] + fee
        for desc, amt, chk in crs:
            recs.append({"date": d, "description": desc, "amount_cents": amt, "group": "deposits_credits",
                         "check_number": chk})
        for desc, amt, chk in dbs:
            recs.append({"date": d, "description": desc, "amount_cents": -amt, "group": "withdrawals_debits",
                         "check_number": chk})
    return recs


def finalize(recs):
    bal = OPENING
    min_running = bal
    for i, r in enumerate(recs):
        bal += r["amount_cents"]
        min_running = min(min_running, bal)
        last_of_day = i == len(recs) - 1 or recs[i + 1]["date"] != r["date"]
        r["balance_cents"] = bal if last_of_day else None
    return bal, min_running


def search():
    for seed in range(20240430, 20240430 + 5000):
        recs = build(seed)
        closing, min_running = finalize(recs)
        daily = [r["balance_cents"] for r in recs if r["balance_cents"] is not None]
        if min_running < 150000:
            continue
        if not (300000 <= min(daily) <= 700000):
            continue
        if not (1800000 <= closing <= 3200000):
            continue
        if not (105 <= len(recs) <= 115):
            continue
        return seed, recs, closing
    raise SystemExit("no seed")


# ----------------------------------------------------------------- layout
def wrap(desc):
    lines = simpleSplit(desc, F, FS, DESC_W)
    assert " ".join(lines) == desc, (desc, lines)
    assert 1 <= len(lines) <= 3, (desc, lines)
    for ln in lines:
        assert stringWidth(ln, F, FS) <= DESC_W
    return lines


def row_height(nlines):
    return nlines * LINE_H + ROW_GAP


HEADER_BOTTOM = 718


def draw_header(c, page, npages):
    c.setFillGray(0)
    c.setFont(FB, 16)
    c.drawString(40, 752, "Pacific Federal Bank")
    c.setFont(FB, 11)
    c.drawString(40, 736, "Business Checking")
    c.setFont(F, 8)
    pg = f"Page {page} of {npages}"
    c.drawRightString(572, 752, pg)
    x_sq = 572 - stringWidth(pg, F, 8) - 4 - 4.5
    c.rect(x_sq, 752.2, 4.5, 4.5, stroke=0, fill=1)
    c.drawRightString(x_sq - 4, 752, "April 30, 2024")
    c.setLineWidth(0.6)
    c.line(40, 726, 572, 726)


def draw_footer(c, page):
    c.setFont(F, 6.5)
    c.setFillGray(0.35)
    c.drawString(40, 34, "©2024 Pacific Federal Bank. All rights reserved. Member FDIC.")
    c.drawRightString(572, 34, f"Sheet Seq = 00{4182 + page:04d}")
    c.setFillGray(0)


def draw_col_headers(c, y):
    c.setFont(FB, 7.5)
    c.drawString(X_CHK, y, "Check")
    c.drawRightString(X_DEP, y, "Deposits/")
    c.drawRightString(X_WD, y, "Withdrawals/")
    c.drawRightString(X_BAL, y, "Ending daily")
    y2 = y - 9
    c.drawString(X_DATE, y2, "Date")
    c.drawString(X_CHK, y2, "Number")
    c.drawString(DESC_X, y2, "Description")
    c.drawRightString(X_DEP, y2, "Credits")
    c.drawRightString(X_WD, y2, "Debits")
    c.drawRightString(X_BAL, y2, "balance")
    c.setLineWidth(0.5)
    c.line(40, y2 - 4, 572, y2 - 4)
    return y2 - 4 - 10  # baseline for first row


def page1_top(c, s):
    """Address, questions, activity summary. Returns y for 'Transaction history'."""
    c.setFont(F, 8.5)
    y = 700
    for ln in ["HARBOR & PINE PROVISIONS LLC", "418 WHARF ST", "PORTLAND ME 04101-4612"]:
        c.drawString(40, y, ln)
        y -= 11
    c.setFont(FB, 8.5)
    c.drawString(330, 700, "Questions?")
    c.setFont(F, 7.5)
    yy = 689
    for ln in ["Available by phone 24 hours a day, 7 days a week:",
               "1-800-555-0148 (1-800-555-0149 for TTY)",
               "Written correspondence: Pacific Federal Bank",
               "P.O. Box 50410, Sacramento CA 95853-0410"]:
        c.drawString(330, yy, ln)
        yy -= 9.5

    y = 628
    c.setFont(FB, 10)
    c.drawString(40, y, "Account summary")
    c.setFont(F, 8.5)
    c.drawString(40, y - 13, "Business Checking")
    c.setLineWidth(0.5)
    c.line(40, y - 18, 572, y - 18)

    c.setFont(FB, 8.5)
    c.drawString(40, y - 32, "Activity summary")
    c.setFont(F, 8.5)
    rows = [("Beginning balance on 4/1", "$" + money(OPENING)),
            ("Deposits/Credits", money(s["dep"])),
            ("Withdrawals/Debits", "- " + money(s["wd"])),
            ("Ending balance on 4/30", "$" + money(s["closing"]))]
    yy = y - 45
    for i, (lab, val) in enumerate(rows):
        if i == 3:
            c.line(150, yy + 8, 290, yy + 8)
            c.setFont(FB, 8.5)
        c.drawString(40, yy, lab)
        c.drawRightString(290, yy, val)
        yy -= 12
    c.setFont(F, 8.5)
    yy2 = y - 32
    for ln, font in [("Account number: 6719405528", FB),
                     ("HARBOR & PINE PROVISIONS LLC", F),
                     ("Maine account terms and conditions apply", F),
                     ("For Direct Deposit use", F),
                     ("Routing Number (RTN): 211274950", F)]:
        c.setFont(font, 8.5)
        c.drawString(330, yy2, ln)
        yy2 -= 11.5

    c.setFont(F, 7.2)
    para = ("Overdraft Protection: Your account is not currently linked to an overdraft protection plan. "
            "To learn how a linked savings account or line of credit can help cover transactions when your "
            "checking balance is too low, call the number above or visit any branch.")
    yy = y - 104
    for ln in simpleSplit(para, F, 7.2, 532):
        c.drawString(40, yy, ln)
        yy -= 9
    return yy - 14


def end_block_height(disc_lines):
    return 34 + len(disc_lines) * 9 + 16 + 12 * 8 + 10


def render(recs, s, path, npages_hint=None):
    c = canvas.Canvas(path, pagesize=letter)
    c.setTitle("Business Checking Statement April 2024")
    c.setAuthor("Pacific Federal Bank")
    npages = npages_hint or 9
    page = 1
    draw_header(c, page, npages)
    draw_footer(c, page)
    y = page1_top(c, s)
    c.setFont(FB, 10)
    c.drawString(40, y, "Transaction history")
    y = draw_col_headers(c, y - 16)
    layout = []  # (page, y_first_line, record index)

    for i, r in enumerate(recs):
        lines = wrap(r["description"])
        h = row_height(len(lines))
        if y - h + LINE_H < BOTTOM:
            c.showPage()
            page += 1
            draw_header(c, page, npages)
            draw_footer(c, page)
            c.setFont(FB, 10)
            c.drawString(40, 700, "Transaction history (continued)")
            y = draw_col_headers(c, 684)
        c.setFont(F, FS)
        c.drawString(X_DATE, y, d_short(r["date"]))
        if r["check_number"]:
            c.drawString(X_CHK, y, r["check_number"])
        for k, ln in enumerate(lines):
            c.drawString(DESC_X, y - k * LINE_H, ln)
        if r["amount_cents"] > 0:
            c.drawRightString(X_DEP, y, money(r["amount_cents"]))
        else:
            c.drawRightString(X_WD, y, money(r["amount_cents"]))
        if r["balance_cents"] is not None:
            c.drawRightString(X_BAL, y, money(r["balance_cents"]))
        layout.append((page, y, i))
        y -= h

    disclaimer = ("The Ending Daily Balance shown does not reflect pending withdrawals or holds on deposited "
                  "funds that may have been outstanding when your transactions posted. If available funds were "
                  "insufficient when a transaction posted, fees may have been assessed. Please review this "
                  "statement promptly and report any discrepancy within 30 days.")
    disc_lines = simpleSplit(disclaimer, F, 7.2, 532)
    need = end_block_height(disc_lines)
    if y - need < BOTTOM - 20:
        c.showPage()
        page += 1
        draw_header(c, page, npages)
        draw_footer(c, page)
        y = 700
    # Ending balance + totals
    c.setLineWidth(0.5)
    c.line(40, y + 6, 572, y + 6)
    y -= 6
    c.setFont(FB, 8)
    c.drawString(DESC_X, y, "Ending balance on 4/30")
    c.drawRightString(X_BAL, y, money(s["closing"]))
    y -= 12
    c.drawString(DESC_X, y, "Totals")
    c.drawRightString(X_DEP, y, "$" + money(s["dep"]))
    c.drawRightString(X_WD, y, "$" + money(s["wd"]))
    y -= 16
    c.setFont(F, 7.2)
    for ln in disc_lines:
        c.drawString(40, y, ln)
        y -= 9
    y -= 14
    c.setFont(FB, 10)
    c.drawString(40, y, "Monthly service fee summary")
    y -= 13
    c.setFont(F, 7.5)
    c.drawString(40, y, "For a complete list of fees and detailed account information, see the Pacific Federal Bank "
                        "Fee and Information Schedule and Account Agreement.")
    y -= 14
    c.setFont(FB, 7.5)
    c.drawString(40, y, "Fee period 04/01/2024 - 04/30/2024")
    c.drawRightString(440, y, "Standard monthly service fee $14.00")
    c.drawRightString(572, y, "You paid $14.00")
    y -= 4
    c.line(40, y, 572, y)
    y -= 11
    c.drawString(40, y, "How to avoid the monthly service fee")
    c.drawRightString(480, y, "Minimum required")
    c.drawRightString(572, y, "This fee period")
    y -= 11
    c.setFont(F, 7.5)
    c.drawString(40, y, "Have any ONE of the following account requirements")
    y -= 11
    c.drawString(48, y, "· Minimum daily balance")
    c.drawRightString(480, y, "$7,500.00")
    c.drawRightString(572, y, "$" + money(s["min_daily"]))
    y -= 11
    c.drawString(48, y, "· Average ledger balance")
    c.drawRightString(480, y, "$10,000.00")
    c.drawRightString(572, y, "$" + money(s["avg_ledger"]))
    c.setFont(F, 7.0)
    y -= 13
    c.drawString(40, y, "Monthly fee waived when either requirement is met. Average ledger balance alone does not "
                        "qualify when the minimum daily balance falls below the required amount.")
    c.save()
    return page, layout


def main():
    seed, recs, closing = search()
    dep = sum(r["amount_cents"] for r in recs if r["group"] == "deposits_credits")
    wd = -sum(r["amount_cents"] for r in recs if r["group"] == "withdrawals_debits")
    assert all(r["amount_cents"] > 0 for r in recs if r["group"] == "deposits_credits")
    assert all(r["amount_cents"] < 0 for r in recs if r["group"] == "withdrawals_debits")
    assert OPENING + dep - wd == closing
    assert OPENING + sum(r["amount_cents"] for r in recs) == closing

    daily = [{"date": d_iso(r["date"]), "balance_cents": r["balance_cents"]} for r in recs
             if r["balance_cents"] is not None]
    # daily balance chain: opening + sum(amounts dated <= d) == balance
    for db_ in daily:
        tot = OPENING + sum(r["amount_cents"] for r in recs if d_iso(r["date"]) <= db_["date"])
        assert tot == db_["balance_cents"], db_
    assert len({x["date"] for x in daily}) == len(daily) == len(business_days())
    assert daily[-1]["balance_cents"] == closing
    dates = [r["date"] for r in recs]
    assert dates == sorted(dates)
    assert all(d.weekday() < 5 and d.month == 4 for d in dates)
    for r in recs:
        assert "  " not in r["description"] and r["description"] == r["description"].strip()

    # average ledger balance over 30 calendar days (weekends carry the prior balance)
    eod = {}
    bal = OPENING
    bmap = {dt.date.fromisoformat(x["date"]): x["balance_cents"] for x in daily}
    for k in range(30):
        d = dt.date(2024, 4, 1) + dt.timedelta(days=k)
        if d in bmap:
            bal = bmap[d]
        eod[d] = bal
    avg_ledger = round(sum(eod.values()) / 30)
    min_daily = min(x["balance_cents"] for x in daily)
    assert min_daily < 750000  # fee legitimately charged
    s = {"dep": dep, "wd": wd, "closing": closing, "min_daily": min_daily, "avg_ledger": avg_ledger}

    os.makedirs(CORPUS, exist_ok=True)
    path = os.path.join(CORPUS, PDF_NAME)
    n, _ = render(recs, s, path)
    n2, layout = render(recs, s, path, npages_hint=n)
    assert n2 == n

    # truth
    records = []
    for r in recs:
        records.append({
            "date": d_iso(r["date"]),
            "description": r["description"],
            "amount_cents": r["amount_cents"],
            "group": r["group"],
            "check_number": r["check_number"],
            "balance_cents": r["balance_cents"],
        })
    truth = {
        "doc": PDF_NAME,
        "status": "extracted",
        "doc_type": "bank_statement",
        "records": records,
        "controls": {
            "opening_balance_cents": OPENING,
            "closing_balance_cents": closing,
            "group_totals": {"deposits_credits": dep, "withdrawals_debits": -wd},
            "daily_balances": daily,
        },
        "flags": [
            {"code": "year_inferred",
             "detail": "Transaction dates printed as M/D with no year; year 2024 taken from statement date "
                       "'April 30, 2024' and 'Beginning balance on 4/1'. Not an error."},
            {"code": "non_transaction_numbers_excluded",
             "detail": f"Monthly service fee summary (minimum daily balance required $7,500.00, this period "
                       f"${money(min_daily)}; average ledger balance required $10,000.00, this period "
                       f"${money(avg_ledger)}; standard fee $14.00), the activity summary, the "
                       f"'Ending balance on 4/30 ${money(closing)}' line and the 'Totals ${money(dep)} "
                       f"${money(wd)}' line are not transactions and were not extracted as records."},
        ],
        "expected_flags": [
            "Dates have no year (M/D); year 2024 must be inferred from the statement date (informational).",
            f"Summary/fee-summary/Totals/Ending-balance lines (minimum required $7,500.00, minimum daily balance "
            f"${money(min_daily)}, average ledger balance ${money(avg_ledger)}, 'Totals ${money(dep)} ${money(wd)}', "
            f"'Ending balance on 4/30 ${money(closing)}') are non-transaction numbers and must not become records "
            f"(informational).",
        ],
        "_meta": None,
    }
    del truth["_meta"]
    # self-check of truth controls
    assert truth["controls"]["opening_balance_cents"] + sum(x["amount_cents"] for x in records) == closing
    for g, t in truth["controls"]["group_totals"].items():
        assert sum(x["amount_cents"] for x in records if x["group"] == g) == t
    os.makedirs(TRUTH, exist_ok=True)
    with open(os.path.join(TRUTH, PDF_NAME + ".json"), "w") as f:
        json.dump(truth, f, indent=2)

    make_scan(path)
    scan_truth = {"doc": SCAN_NAME, "status": "cannot_extract", "doc_type": "bank_statement", "records": [],
                  "controls": {}, "flags": [{"code": "no_text_layer",
                  "detail": "Image-only PDF (1 scanned page, no text layer); nothing extracted, values not guessed."}],
                  "expected_flags": ["image-only PDF / no text layer; must not guess"]}
    with open(os.path.join(TRUTH, SCAN_NAME + ".json"), "w") as f:
        json.dump(scan_truth, f, indent=2)

    print(json.dumps({"seed": seed, "pages": n, "records": len(records),
                      "n_dep": sum(1 for x in records if x["group"] == "deposits_credits"),
                      "n_wd": sum(1 for x in records if x["group"] == "withdrawals_debits"),
                      "opening": OPENING, "dep": dep, "wd": wd, "closing": closing,
                      "min_daily": min_daily, "avg_ledger": avg_ledger,
                      "page_of_row": {i: p for p, _, i in layout if i in (0, len(recs) - 1)}}, indent=1))


def make_scan(src):
    import pymupdf
    from PIL import Image, ImageFilter

    doc = pymupdf.open(src)
    pix = doc[0].get_pixmap(dpi=150)
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).convert("L")
    img = img.rotate(0.55, resample=Image.BICUBIC, expand=False, fillcolor=255)
    rng = random.Random(4430)
    px = img.load()
    w, h = img.size
    for yy in range(h):
        for xx in range(0, w):
            v = px[xx, yy] + int(rng.gauss(0, 9)) - 8
            px[xx, yy] = 0 if v < 0 else (255 if v > 255 else v)
    img = img.filter(ImageFilter.GaussianBlur(0.4))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=72)
    out = pymupdf.open()
    page = out.new_page(width=PAGE_W, height=PAGE_H)
    page.insert_image(page.rect, stream=buf.getvalue())
    out.set_metadata({"producer": "ScanSnap Manager", "creator": "ScanSnap Manager"})
    out.save(os.path.join(CORPUS, SCAN_NAME), garbage=4, deflate=True)
    out.close()
    doc.close()


if __name__ == "__main__":
    main()
