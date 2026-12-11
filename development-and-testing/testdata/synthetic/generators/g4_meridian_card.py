"""G4: meridian_card_statement_may2024.pdf (US credit card statement style) + truth."""
import json
import random
from datetime import date, timedelta

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from reportlab.lib.colors import Color, black, white

import os  # noqa: E402
BASE = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))  # development-and-testing/testdata/, from here
OUT = f"{BASE}/synthetic/corpus/meridian_card_statement_may2024.pdf"
TRUTH = f"{BASE}/synthetic/truth/meridian_card_statement_may2024.pdf.json"
DOC = "meridian_card_statement_may2024.pdf"

rng = random.Random(4417)

P_START = date(2024, 4, 23)
P_END = date(2024, 5, 22)
DUE = date(2024, 6, 17)
CREDIT_LINE = 2_500_000
PREV = 321_580
FEE = 9_500
INTEREST = 4_137
RETURN_AMT = -21_240
YTD_FEES = 9_500
YTD_INT = 18_722
APR = 0.2499
ADB_PURCH = 391_244  # interest calc table "balance subject to interest rate"


def money(c, sign=False, dollar=True):
    neg = c < 0
    s = f"{abs(c) // 100:,}.{abs(c) % 100:02d}"
    if dollar:
        s = "$" + s
    if neg:
        return "-" + s
    if sign:
        return "+" + s
    return s


def md(d):
    return d.strftime("%m/%d")


# ---------------------------------------------------------------- data
MERCHANTS = [
    ("CASCO FUEL STOP #112 PORTLAND ME", 3800, 9500, "4417"),
    ("CASCO FUEL STOP #118 SCARBOROUGH ME", 4000, 9000, "2291"),
    ("BACK COVE OFFICE SUPPLY PORTLAND ME", 2500, 18000, "4417"),
    ("SHIPRIGHT POSTAGE ONLINE 800-555-0144 CA", 4500, 26000, "4417"),
    ("CLOUDLEDGER SOFTWARE 888-555-0190 WA", 9000, 9000, "4417"),
    ("NORTHEAST RESTAURANT SUPPLY S PORTLAND ME", 15000, 68000, "4417"),
    ("GRANITE STATE LABEL CO MANCHESTER NH", 18000, 52000, "4417"),
    ("FORE RIVER HARDWARE PORTLAND ME", 1800, 14000, "2291"),
    ("COMMERCIAL ST DINER PORTLAND ME", 1600, 7800, "2291"),
    ("PINE TREE TOLLWAY EZPASS ME", 2500, 5000, "4417"),
    ("ATLANTIC WEB HOSTING 877-555-0123 TX", 2499, 2499, "4417"),
    ("MAINE FARMERS COOP WINDHAM ME", 6000, 42000, "2291"),
    ("BAYVIEW PARKING GARAGE PORTLAND ME", 1200, 3600, "2291"),
    ("HARBORLINE MOBILE WIRELESS 866-555-0170", 18435, 18435, "4417"),
    ("TRADESHOW EXPO BOOTH SVCS BOSTON MA", 45000, 85000, "4417"),
    ("SEACOAST INN & SUITES PORTSMOUTH NH", 15900, 24900, "4417"),
    ("NEW ENGLAND JAR & LID SUPPLY WORCESTER MA", 22000, 61000, "4417"),
    ("QUICKPRINT GRAPHICS PORTLAND ME", 3500, 21000, "2291"),
]


def build():
    # posting dates spread across the period
    rows = []
    # forced: transaction dates before period start that post in period
    forced = [
        (date(2024, 4, 20), date(2024, 4, 23), 0),
        (date(2024, 4, 21), date(2024, 4, 23), 1),
        (date(2024, 4, 22), date(2024, 4, 24), 2),
    ]
    used_refs = set()

    def ref():
        while True:
            r = f"{rng.randint(1000, 9999)}"
            if r not in used_refs:
                used_refs.add(r)
                return r

    def amt(m):
        lo, hi = m[1], m[2]
        if lo == hi:
            return lo
        return rng.randint(lo, hi)

    for td, pd, mi in forced:
        m = MERCHANTS[mi]
        rows.append(dict(transaction_date=td, date=pd, description=m[0],
                         amount_cents=amt(m), card_last4=m[3]))
    n_regular = 44 - len(forced)  # 44 purchases + 1 return = 45 rows
    span = (P_END - P_START).days
    used_fixed = set()
    for i in range(n_regular):
        while True:
            m = rng.choice(MERCHANTS)
            if m[1] != m[2]:
                break
            if m[0] not in used_fixed:
                used_fixed.add(m[0])
                break
        pd = P_START + timedelta(days=rng.randint(1, span - 1))
        td = pd - timedelta(days=rng.choice([0, 0, 1, 1, 1, 2, 3]))
        if td < P_START:
            td = P_START
        rows.append(dict(transaction_date=td, date=pd, description=m[0],
                         amount_cents=amt(m), card_last4=m[3]))
    # merchant return
    rows.append(dict(transaction_date=date(2024, 5, 9), date=date(2024, 5, 10),
                     description="NORTHEAST RESTAURANT SUPPLY S PORTLAND ME RETURN",
                     amount_cents=RETURN_AMT, card_last4="4417"))
    rows.sort(key=lambda r: (r["date"], r["transaction_date"]))
    for r in rows:
        r["reference"] = ref()
        r["group"] = "purchases_and_adjustments"
    assert len(rows) == 45
    keys = [(r["date"], r["amount_cents"]) for r in rows]
    assert len(set(keys)) == len(keys)
    amts = [r["amount_cents"] for r in rows]
    assert len(set(amts)) == len(amts), "no repeated amounts (avoid duplicate-looking rows)"
    assert sum(1 for r in rows if r["amount_cents"] < 0) == 1

    payments = [
        dict(transaction_date=date(2024, 5, 3), date=date(2024, 5, 3),
             description="PAYMENT - THANK YOU", amount_cents=-PREV, card_last4="4417"),
        dict(transaction_date=date(2024, 5, 17), date=date(2024, 5, 17),
             description="PAYMENT - THANK YOU", amount_cents=-100_000, card_last4="4417"),
    ]
    for r in payments:
        r["reference"] = ref()
        r["group"] = "payments_and_other_credits"
    fees = [dict(transaction_date=date(2024, 5, 1), date=date(2024, 5, 1),
                 description="ANNUAL MEMBERSHIP FEE", amount_cents=FEE, card_last4="4417",
                 reference=None, group="fees_charged")]
    interest = [dict(transaction_date=P_END, date=P_END,
                     description="INTEREST CHARGED ON PURCHASES", amount_cents=INTEREST,
                     card_last4="4417", reference=None, group="interest_charged")]
    return payments, rows, fees, interest


payments, purchases, fees, interest = build()
G_PAY = sum(r["amount_cents"] for r in payments)
G_PUR = sum(r["amount_cents"] for r in purchases)
G_FEE = sum(r["amount_cents"] for r in fees)
G_INT = sum(r["amount_cents"] for r in interest)
assert G_PAY == -421_580
NEW = PREV + G_PAY + G_PUR + G_FEE + G_INT
all_recs = payments + purchases + fees + interest
assert PREV + sum(r["amount_cents"] for r in all_recs) == NEW
for r in all_recs:
    assert P_START <= r["date"] <= P_END
AVAIL = CREDIT_LINE - NEW
MIN_DUE = max(3_500, round(NEW * 0.01) + INTEREST + FEE)
MIN_DUE = min(MIN_DUE, NEW)


# minimum-payment warning: simulate
def sim_min(bal):
    r = APR / 12
    months = 0
    total = 0
    while bal > 0:
        i = round(bal * r)
        pay = max(3_500, round(bal * 0.01) + i)
        pay = min(pay, bal + i)
        bal = bal + i - pay
        total += pay
        months += 1
    return months, total


mm, mtot = sim_min(NEW)
MIN_YEARS = round(mm / 12)
rr = APR / 12
P36 = round(NEW * rr / (1 - (1 + rr) ** -36))
TOT36 = P36 * 36
SAVINGS = mtot - TOT36
assert SAVINGS > 0
POINTS = G_PUR // 100

# ---------------------------------------------------------------- PDF
W, H = letter
NAVY = Color(0.05, 0.18, 0.36)
LIGHT = Color(0.90, 0.93, 0.97)
GREY = Color(0.45, 0.45, 0.45)
N_PAGES = 3
CARD = "Meridian Business Rewards Visa Signature"
ACCT = "Account # XXXX XXXX XXXX 4417"
PERIOD = "April 23 - May 22, 2024"


def header(c, pno):
    c.setFillColor(NAVY)
    c.rect(36, H - 62, W - 72, 30, fill=1, stroke=0)
    c.setFillColor(white)
    c.setFont("Helvetica-Bold", 13)
    c.drawString(46, H - 52, "MERIDIAN BANK")
    c.setFont("Helvetica", 9)
    c.drawRightString(W - 46, H - 51, CARD)
    c.setFillColor(black)
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(40, H - 78, "HARBOR & PINE PROVISIONS LLC")
    c.setFont("Helvetica", 9)
    c.drawRightString(W - 40, H - 78, f"{PERIOD}    {ACCT}")
    c.setStrokeColor(GREY)
    c.setLineWidth(0.5)
    c.line(36, H - 84, W - 36, H - 84)


def footer(c, pno):
    c.setStrokeColor(GREY)
    c.setLineWidth(0.5)
    c.line(36, 40, W - 36, 40)
    c.setFont("Helvetica", 7)
    c.setFillColor(GREY)
    c.drawString(40, 30, "Meridian Bank, N.A.  Member FDIC.  Customer Service 1-800-555-0187  |  meridianbank.example")
    c.drawRightString(W - 40, 30, f"Page {pno} of {N_PAGES}")
    c.setFillColor(black)


def box_title(c, x, y, w, title):
    c.setFillColor(NAVY)
    c.rect(x, y - 15, w, 15, fill=1, stroke=0)
    c.setFillColor(white)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(x + 6, y - 11, title)
    c.setFillColor(black)


# ---- page 1
c = canvas.Canvas(OUT, pagesize=letter)
c.setTitle("Meridian Business Rewards Visa Signature Statement")
c.setAuthor("Meridian Bank")
header(c, 1)
y = H - 104
c.setFont("Helvetica", 9)
for line in ["HARBOR & PINE PROVISIONS LLC", "ATTN: ACCOUNTS PAYABLE", "418 WHARF ST", "PORTLAND ME 04101"]:
    c.drawString(40, y, line)
    y -= 11
c.setFont("Helvetica", 8)
c.drawRightString(W - 40, H - 104, "Statement Closing Date 05/22/2024")
c.drawRightString(W - 40, H - 115, "Days in Billing Cycle 30")
c.drawRightString(W - 40, H - 126, "Customer Service 1-800-555-0187")

# Account summary box (left)
bx, by, bw = 40, H - 160, 268
box_title(c, bx, by, bw, "Account Summary")
summary = [
    ("Previous Balance", money(PREV)),
    ("Payments and Other Credits", money(G_PAY)),
    ("Balance Transfer Activity", money(0, sign=True)),
    ("Cash Advance Activity", money(0, sign=True)),
    ("Purchases and Adjustments", money(G_PUR, sign=True)),
    ("Fees Charged", money(G_FEE, sign=True)),
    ("Interest Charged", money(G_INT, sign=True)),
]
yy = by - 30
c.setFont("Helvetica", 9)
for lab, val in summary:
    c.drawString(bx + 6, yy, lab)
    c.drawRightString(bx + bw - 6, yy, val)
    yy -= 14
c.setLineWidth(0.6)
c.setStrokeColor(black)
c.line(bx + 6, yy + 9, bx + bw - 6, yy + 9)
c.setFont("Helvetica-Bold", 10)
c.drawString(bx + 6, yy - 4, "New Balance Total")
c.drawRightString(bx + bw - 6, yy - 4, "=" + money(NEW))
yy -= 24
c.setFont("Helvetica", 9)
for lab, val in [("Total Credit Line", money(CREDIT_LINE)),
                 ("Total Credit Available", money(AVAIL)),
                 ("Statement Closing Date", "05/22/2024")]:
    c.drawString(bx + 6, yy, lab)
    c.drawRightString(bx + bw - 6, yy, val)
    yy -= 14
box_bottom = yy + 4
c.setStrokeColor(NAVY)
c.rect(bx, box_bottom, bw, by - box_bottom, fill=0, stroke=1)

# Payment information box (right)
px, pw = 322, W - 40 - 322
box_title(c, px, by, pw, "Payment Information")
yy = by - 30
c.setFont("Helvetica-Bold", 10)
c.drawString(px + 6, yy, "New Balance Total")
c.drawRightString(px + pw - 6, yy, money(NEW))
yy -= 15
c.setFont("Helvetica", 9)
c.drawString(px + 6, yy, "Minimum Payment Due")
c.drawRightString(px + pw - 6, yy, money(MIN_DUE))
yy -= 14
c.drawString(px + 6, yy, "Payment Due Date")
c.drawRightString(px + pw - 6, yy, "06/17/2024")
yy -= 18
c.setFont("Helvetica-Bold", 7.5)
c.drawString(px + 6, yy, "Late Payment Warning:")
c.setFont("Helvetica", 7.5)
warn = ["If we do not receive your minimum payment by the date",
        "listed above, you may have to pay a late fee of up to $40.00",
        "and your APRs may be increased up to the Penalty APR of",
        "29.99%V."]
yy -= 10
for ln in warn:
    c.drawString(px + 6, yy, ln)
    yy -= 9
c.setStrokeColor(NAVY)
c.rect(px, box_bottom, pw, by - box_bottom, fill=0, stroke=1)

# Minimum payment warning table
ty = box_bottom - 20
box_title(c, 40, ty, W - 80, "Minimum Payment Warning")
c.setFont("Helvetica", 7.8)
ty2 = ty - 27
for ln in ["If you make only the minimum payment each period, you will pay more in interest and it will take you longer to pay off",
           "your balance. For example:"]:
    c.drawString(46, ty2, ln)
    ty2 -= 10
ty2 -= 6
cols = [46, 230, 370, 470]
c.setFont("Helvetica-Bold", 7.8)
heads = [("If you make no additional charges", "using this card and each month you pay..."),
         ("You will pay off the balance", "shown on this statement in about..."),
         ("And you will end up paying", "an estimated total of..."), ("", "")]
for (a, b), x in zip(heads, cols):
    c.drawString(x, ty2, a)
    c.drawString(x, ty2 - 9, b)
ty2 -= 24
c.setLineWidth(0.4)
c.setStrokeColor(GREY)
c.line(46, ty2 + 10, W - 46, ty2 + 10)
c.setFont("Helvetica", 8.5)
c.drawString(cols[0], ty2, "Only the minimum payment")
c.drawString(cols[1], ty2, f"{MIN_YEARS} years")
c.drawString(cols[2], ty2, money(mtot))
ty2 -= 14
c.drawString(cols[0], ty2, money(P36))
c.drawString(cols[1], ty2, "3 years")
c.drawString(cols[2], ty2, money(TOT36))
c.drawString(cols[3], ty2, f"(Savings = {money(SAVINGS)})")
ty2 -= 16
c.setFont("Helvetica", 7.2)
c.drawString(46, ty2, "If you would like information about credit counseling services, call 1-800-555-0166.")
mpw_bottom = ty2 - 8
c.setStrokeColor(NAVY)
c.rect(40, mpw_bottom, W - 80, ty - mpw_bottom, fill=0, stroke=1)

# Rewards summary
ry = mpw_bottom - 20
box_title(c, 40, ry, W - 80, "Rewards Summary")
c.setFont("Helvetica", 8.5)
c.drawString(46, ry - 30, "Points earned on purchases this period")
c.drawRightString(W - 46, ry - 30, f"{POINTS:,} pts")
c.drawString(46, ry - 43, "1 point per $1 on net purchases. Redeem online at meridianbank.example/rewards.")
c.setStrokeColor(NAVY)
c.rect(40, ry - 50, W - 80, 50, fill=0, stroke=1)

# Payment coupon
cy = 190
c.setDash(3, 3)
c.setStrokeColor(GREY)
c.line(36, cy, W - 36, cy)
c.setDash()
c.setFont("Helvetica", 6.5)
c.setFillColor(GREY)
c.drawCentredString(W / 2, cy + 3, "Detach and return this portion with your payment. Make check payable to Meridian Bank.")
c.setFillColor(black)
c.setFont("Helvetica-Bold", 10)
c.drawString(40, cy - 20, "MERIDIAN BANK")
c.setFont("Helvetica", 8)
c.drawString(40, cy - 32, CARD)
c.drawString(40, cy - 43, ACCT)
c.setFont("Helvetica", 8.5)
coup = [("New Balance Total", money(NEW)), ("Minimum Payment Due", money(MIN_DUE)),
        ("Payment Due Date", "06/17/2024"), ("Amount Enclosed", "$ ______________")]
yc = cy - 20
for lab, val in coup:
    c.drawString(330, yc, lab)
    c.drawRightString(W - 40, yc, val)
    yc -= 14
c.setFont("Helvetica", 8.5)
yc2 = cy - 80
for ln in ["HARBOR & PINE PROVISIONS LLC", "418 WHARF ST", "PORTLAND ME 04101"]:
    c.drawString(60, yc2, ln)
    yc2 -= 11
yc2 = cy - 80
for ln in ["MERIDIAN BANK", "PO BOX 15019", "WILMINGTON DE 19850-5019"]:
    c.drawString(330, yc2, ln)
    yc2 -= 11
footer(c, 1)
c.showPage()

# ---- transaction pages
X_TD, X_PD, X_DESC, X_REF, X_ACCT, X_AMT = 40, 88, 140, 432, 490, W - 40
ROW_H = 12.5
BOTTOM = 60
pno = 2


def col_heads(c, y):
    c.setFillColor(LIGHT)
    c.rect(36, y - 4, W - 72, 22, fill=1, stroke=0)
    c.setFillColor(black)
    c.setFont("Helvetica-Bold", 7.5)
    c.drawString(X_TD, y + 8, "Transaction")
    c.drawString(X_TD, y - 1, "Date")
    c.drawString(X_PD, y + 8, "Posting")
    c.drawString(X_PD, y - 1, "Date")
    c.drawString(X_DESC, y + 3, "Description")
    c.drawString(X_REF, y + 8, "Reference")
    c.drawString(X_REF, y - 1, "Number")
    c.drawString(X_ACCT, y + 8, "Account")
    c.drawString(X_ACCT, y - 1, "Number")
    c.drawRightString(X_AMT, y + 3, "Amount")
    return y - 18


def new_page():
    global pno, y
    footer(c, pno)
    c.showPage()
    pno += 1
    header(c, pno)
    y = H - 108


header(c, pno)
y = H - 104
c.setFont("Helvetica-Bold", 12)
c.setFillColor(NAVY)
c.drawString(40, y, "Transactions")
c.setFillColor(black)
y -= 24


def section(title, recs, total_label, total_val, neg_style=True):
    global y
    if y - 60 < BOTTOM:
        new_page()
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(40, y, title)
    y -= 22
    y = col_heads(c, y)
    for r in recs:
        if y < BOTTOM + 14:
            new_page()
            c.setFont("Helvetica-Bold", 9.5)
            c.drawString(40, y, f"{title} (continued)")
            y -= 22
            y = col_heads(c, y)
        c.setFont("Helvetica", 8.3)
        c.drawString(X_TD, y, md(r["transaction_date"]))
        c.drawString(X_PD, y, md(r["date"]))
        c.drawString(X_DESC, y, r["description"])
        if r["reference"]:
            c.drawString(X_REF, y, r["reference"])
        c.drawString(X_ACCT, y, r["card_last4"])
        c.drawRightString(X_AMT, y, money(r["amount_cents"], dollar=False))
        y -= ROW_H
    c.setLineWidth(0.5)
    c.setStrokeColor(GREY)
    c.line(X_DESC, y + 8, W - 36, y + 8)
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(X_DESC, y - 3, total_label)
    c.drawRightString(X_AMT, y - 3, money(total_val))
    y -= 30


section("Payments and Other Credits", payments,
        "TOTAL PAYMENTS AND OTHER CREDITS FOR THIS PERIOD", G_PAY)
section("Purchases and Adjustments", purchases,
        "TOTAL PURCHASES AND ADJUSTMENTS FOR THIS PERIOD", G_PUR)
section("Fees Charged", fees, "TOTAL FEES CHARGED FOR THIS PERIOD", G_FEE)
section("Interest Charged", interest, "TOTAL INTEREST CHARGED FOR THIS PERIOD", G_INT)

# YTD totals
if y - 70 < BOTTOM:
    new_page()
box_title(c, 40, y, 300, "2024 Totals Year-to-Date")
c.setFont("Helvetica", 8.5)
c.drawString(46, y - 30, "Total fees charged in 2024")
c.drawRightString(334, y - 30, money(YTD_FEES))
c.drawString(46, y - 43, "Total interest charged in 2024")
c.drawRightString(334, y - 43, money(YTD_INT))
c.setStrokeColor(NAVY)
c.rect(40, y - 50, 300, 50, fill=0, stroke=1)
y -= 70

# Interest charge calculation
if y - 120 < BOTTOM:
    new_page()
box_title(c, 40, y, W - 80, "Interest Charge Calculation")
c.setFont("Helvetica", 7.8)
c.drawString(46, y - 27, "Your Annual Percentage Rate (APR) is the annual interest rate on your account.")
yh = y - 44
ICX = [46, 200, 340, W - 46]
c.setFont("Helvetica-Bold", 7.8)
c.drawString(ICX[0], yh, "Type of Balance")
c.drawString(ICX[1], yh + 4, "Annual Percentage")
c.drawString(ICX[1], yh - 5, "Rate (APR)")
c.drawRightString(ICX[2] + 110, yh + 4, "Balance Subject")
c.drawRightString(ICX[2] + 110, yh - 5, "to Interest Rate")
c.drawRightString(ICX[3], yh, "Interest Charge")
c.setLineWidth(0.4)
c.setStrokeColor(GREY)
c.line(46, yh - 9, W - 46, yh - 9)
yr = yh - 21
c.setFont("Helvetica", 8.5)
for typ, apr, bal, ic in [("Purchases", "24.99%V", ADB_PURCH, INTEREST),
                          ("Balance Transfers", "24.99%V", 0, 0),
                          ("Cash Advances", "29.99%V", 0, 0)]:
    c.drawString(ICX[0], yr, typ)
    c.drawString(ICX[1], yr, apr)
    c.drawRightString(ICX[2] + 110, yr, money(bal))
    c.drawRightString(ICX[3], yr, money(ic))
    yr -= 13
c.setFont("Helvetica", 7)
c.drawString(46, yr - 2, "V = Variable Rate. Days in Billing Cycle: 30. Balance subject to interest rate is the average daily balance.")
ib = yr - 10
c.setStrokeColor(NAVY)
c.rect(40, ib, W - 80, y - ib, fill=0, stroke=1)
y = ib - 20
c.setFont("Helvetica", 7)
c.setFillColor(GREY)
c.drawString(40, y, "Transactions listed under Account Number 2291 were made on an employee card issued on this account.")
c.setFillColor(black)
footer(c, pno)
c.showPage()
assert pno == N_PAGES, pno
c.save()

# ---------------------------------------------------------------- truth
def rec(r):
    return {
        "date": r["date"].isoformat(),
        "transaction_date": r["transaction_date"].isoformat(),
        "description": r["description"],
        "amount_cents": r["amount_cents"],
        "group": r["group"],
        "reference": r["reference"],
        "card_last4": r["card_last4"],
    }


records = [rec(r) for r in all_recs]
group_totals = {
    "payments_and_other_credits": G_PAY,
    "purchases_and_adjustments": G_PUR,
    "fees_charged": G_FEE,
    "interest_charged": G_INT,
}
for g, t in group_totals.items():
    assert sum(r["amount_cents"] for r in records if r["group"] == g) == t
assert PREV + sum(group_totals.values()) == NEW

ret = [r for r in purchases if r["amount_cents"] < 0][0]
early = [r for r in purchases if r["transaction_date"] < P_START]
emp = [r for r in all_recs if r["card_last4"] == "2291"]
early_txt = "; ".join(f"{md(r['transaction_date'])}->{md(r['date'])} {r['description']} {money(r['amount_cents'], dollar=False)}" for r in early)

flags = [
    {"code": "credit_in_purchases_group",
     "detail": f"Purchases and Adjustments contains a negative merchant return: posting {md(ret['date'])}, trans {md(ret['transaction_date'])}, ref {ret['reference']}, '{ret['description']}' -212.40; kept as a -21240 record in purchases_and_adjustments (it is included in the printed group total {money(G_PUR)})."},
    {"code": "transaction_date_before_period",
     "detail": f"{len(early)} purchases have transaction dates before the 04/23/2024 period start but post inside the period (record date = posting date): {early_txt}."},
    {"code": "non_transaction_amounts_excluded",
     "detail": "2024 Totals Year-to-Date box (page 3): Total fees charged in 2024 $95.00, Total interest charged in 2024 $187.22 -- not transactions, excluded."},
    {"code": "non_transaction_amounts_excluded",
     "detail": "Interest Charge Calculation table (page 3): Purchases 24.99%V $3,912.44 $41.37; Balance Transfers 24.99%V $0.00 $0.00; Cash Advances 29.99%V $0.00 $0.00 -- table values, not transactions; the $41.37 is already the INTEREST CHARGED ON PURCHASES record, not counted twice."},
    {"code": "non_transaction_amounts_excluded",
     "detail": f"Minimum Payment Warning table (page 1): only minimum payment -> {MIN_YEARS} years, {money(mtot)}; {money(P36)} -> 3 years, {money(TOT36)} (Savings = {money(SAVINGS)}) -- not transactions, excluded. Also page-1 summary/coupon figures (Minimum Payment Due {money(MIN_DUE)}, Total Credit Line $25,000.00, Total Credit Available {money(AVAIL)}, rewards {POINTS:,} pts) are not transactions."},
    {"code": "employee_card_transactions",
     "detail": f"{len(emp)} transactions are on employee card account number 2291 (rest on 4417); card_last4 recorded per row."},
]
expected_flags = [
    "Negative merchant return -212.40 inside Purchases and Adjustments group (credit within a debit group), kept as negative record",
    "Purchases with transaction dates before the period start (04/20, 04/21, 04/22) that post in-period; record date is posting date",
    "2024 Totals Year-to-Date figures ($95.00 fees, $187.22 interest) are not transactions and must be excluded",
    "Interest Charge Calculation table ($3,912.44 balance subject to interest, $41.37) is not a transaction; interest not double counted",
    f"Minimum Payment Warning table amounts ({money(mtot)}, {money(P36)}, {money(TOT36)}, savings {money(SAVINGS)}) are not transactions",
]
truth = {
    "doc": DOC,
    "status": "extracted",
    "doc_type": "credit_card_statement",
    "records": records,
    "controls": {
        "previous_balance_cents": PREV,
        "new_balance_cents": NEW,
        "group_totals": group_totals,
    },
    "flags": flags,
    "expected_flags": expected_flags,
}
with open(TRUTH, "w") as f:
    json.dump(truth, f, indent=2)

print("records", len(records), "purchases rows", len(purchases))
print("prev", money(PREV), "pay", money(G_PAY), "purch", money(G_PUR), "fees", money(G_FEE),
      "int", money(G_INT), "new", money(NEW))
print("avail", money(AVAIL), "min", money(MIN_DUE), "minpay sim", mm, "months", money(mtot),
      "p36", money(P36), money(TOT36), "sav", money(SAVINGS), "pts", POINTS)
print("early", early_txt)
print("return", ret["reference"], md(ret["date"]))
print("emp", len(emp))
