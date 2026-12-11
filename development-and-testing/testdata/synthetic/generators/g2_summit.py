"""G2: summit_checking_statement_dec2023.pdf generator + truth."""
import json, random, io, datetime as dt
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import letter
from reportlab.pdfbase.pdfmetrics import stringWidth

import os  # noqa: E402
BASE = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))  # development-and-testing/testdata/, from here
OUT = BASE + "/synthetic/corpus/summit_checking_statement_dec2023.pdf"
TRUTH = BASE + "/synthetic/truth/summit_checking_statement_dec2023.pdf.json"
DOC = "summit_checking_statement_dec2023.pdf"

rng = random.Random(20231215)
START, END = dt.date(2023, 12, 15), dt.date(2024, 1, 16)
HOLIDAYS = {dt.date(2023, 12, 25), dt.date(2024, 1, 1), dt.date(2024, 1, 15)}
BDAYS = [START + dt.timedelta(d) for d in range((END - START).days + 1)]
BDAYS = [d for d in BDAYS if d.weekday() < 5 and d not in HOLIDAYS]


def c(lo, hi):
    return rng.randint(int(lo * 100), int(hi * 100))


def money(cents):
    s = f"{abs(cents) / 100:,.2f}"
    return ("-" if cents < 0 else "") + s


def md(d):
    return d.strftime("%m/%d")


def yymmdd(d):
    return d.strftime("%y%m%d")


def trace():
    return "".join(rng.choice("0123456789") for _ in range(15))


# ---------------- deposits ----------------
deposits = []  # (date, desc, cents>0)
for d in BDAYS:
    # Square settlement nearly every business day
    if rng.random() < 0.9:
        prev = d - dt.timedelta(days=1 if d.weekday() > 0 else 3)
        t = trace()
        desc = (f"Orig CO Name:Square Inc Orig ID:9424300002 Desc Date:{yymmdd(prev)} "
                f"CO Entry Descr:Sq{yymmdd(prev)}Sec:CCD Trace#:{t} Eed:{yymmdd(d)} "
                f"Ind ID:L2Q9Xk7Rr04Hb Ind Name:Harbor & Pine Provisions Trn: {t[-10:]}Tc")
        deposits.append((d, desc, c(380, 2650)))
wholesale = [("Casco Bay Grocers Coop", "1010923311"), ("Granite State Market LLC", "2026441190"),
             ("Old Port Deli Supply", "1847722035"), ("Kennebec Natural Foods", "3301958824")]
for d in rng.sample(BDAYS, 7):
    nm, oid = rng.choice(wholesale)
    t = trace()
    desc = (f"Orig CO Name:{nm} Orig ID:{oid} Desc Date:{yymmdd(d)} CO Entry Descr:Ach Pmt "
            f"Sec:CCD Trace#:{t} Eed:{yymmdd(d)} Ind ID:Inv{rng.randint(23300, 24030)} "
            f"Ind Name:Harbor and Pine Provisi Trn: {t[-10:]}Tc")
    deposits.append((d, desc, c(1450, 6200)))
for d in rng.sample(BDAYS, 3):
    deposits.append((d, f"Remote Online Deposit {rng.randint(1, 9)}", c(240, 1900)))
deposits.append((dt.date(2023, 12, 28),
                 f"Fedwire Credit Via: Northeast Coastal Bank/011302591 B/O: Lobster Shack Restaurant Group "
                 f"Portland ME 04101 Ref: Summit Nyc/Ctr/Bnf=Harbor & Pine Provisions LLC Portland ME "
                 f"Imad: 1228Mmqfmp2N004417 Trn: 2208771362Ff", 875000))
deposits.sort(key=lambda r: r[0])
while len(deposits) > 31:
    k = rng.randrange(len(deposits))
    if not deposits[k][1].startswith("Fedwire"):
        deposits.pop(k)

# ---------------- checks ----------------
check_nos = []
n = 1042
while len(check_nos) < 14:
    check_nos.append(n)
    n += 1 if rng.random() < 0.72 else rng.choice([2, 3])
checks = []  # (no, date, cents>0, gap_before)
for i, no in enumerate(check_nos):
    d = rng.choice(BDAYS)
    gap = i > 0 and no != check_nos[i - 1] + 1
    checks.append((no, d, c(85, 3900), gap))
missing = [x for x in range(check_nos[0], check_nos[-1] + 1) if x not in check_nos]

# ---------------- electronic withdrawals ----------------
wd = []  # (date, desc, cents>0)
merchants = [("Restaurant Depot", "207-883-3300", "ME"), ("Hannaford #8123", "Portland", "ME"),
             ("Uline *Shipping Supply", "800-295-5510", "WI"), ("Staples 00117", "South Portland", "ME"),
             ("Paypal *Mainejarco", "402-935-7733", "CA"), ("Sunoco 0412 3301", "Falmouth", "ME"),
             ("Home Depot #2402", "Portland", "ME"), ("Ups*1Z8842Rw03", "800-742-5877", "GA"),
             ("Webstaurantstore", "717-392-7472", "PA"), ("Amzn Mktp US*R72Hk1", "Amzn.Com/Bill", "WA"),
             ("Coastal Spice Traders", "207-761-4420", "ME"), ("Usps PO 2246800101", "Portland", "ME")]
card_days = [d for d in BDAYS]
for _ in range(25):
    d = rng.choice(card_days)
    back = rng.choice([0, 1, 1, 2, 3])
    pd = d - dt.timedelta(days=back)
    if pd < dt.date(2023, 12, 13):
        pd = d
    m, loc, st = rng.choice(merchants)
    pin = "With Pin " if m.startswith("Hannaford") and rng.random() < 0.6 else ""
    wd.append((d, f"Card Purchase {pin}{md(pd)} {m} {loc} {st} Card 4417", c(18, 880)))
# year-crossing card purchases (purchase in 2023, posted 2024)
wd.append((dt.date(2024, 1, 2), "Card Purchase 12/30 Restaurant Depot 207-883-3300 ME Card 4417", 61248))
wd.append((dt.date(2024, 1, 2), "Card Purchase 12/31 Sunoco 0412 3301 Falmouth ME Card 4417", 6837))
# online bill pay
wd.append((dt.date(2023, 12, 19), "12/19 Online Payment 11223344556 To Central Maine Power", 48817))
wd.append((dt.date(2024, 1, 3), "01/03 Online Payment 11223349021 To Portland Water District", 21460))
wd.append((dt.date(2023, 12, 27), "12/27 Online Payment 11223347310 To Unitil Gas Maine", 37205))
wd.append((dt.date(2024, 1, 10), "01/10 Online Payment 11223351187 To Consolidated Communications", 18999))
# payroll / taxes / rent / transfers
for pdte, tot in [(dt.date(2023, 12, 21), c(7800, 8600)), (dt.date(2024, 1, 4), c(7800, 8600))]:
    t = trace()
    wd.append((pdte, f"Orig CO Name:Gusto Orig ID:9138864001 Desc Date:{yymmdd(pdte)} CO Entry "
                     f"Descr:Net Pay Sec:CCD Trace#:{t} Eed:{yymmdd(pdte)} Ind ID:7Hx2K1Pq "
                     f"Ind Name:Harbor & Pine Provisions Trn: {t[-10:]}Tc", tot))
    t = trace()
    wd.append((pdte, f"Orig CO Name:Gusto Orig ID:9138864002 Desc Date:{yymmdd(pdte)} CO Entry "
                     f"Descr:Tax 551029 Sec:CCD Trace#:{t} Eed:{yymmdd(pdte)} Ind ID:7Hx2K1Pq "
                     f"Ind Name:Harbor & Pine Provisions Trn: {t[-10:]}Tc", c(2400, 2900)))
t = trace()
wd.append((dt.date(2024, 1, 2), f"Orig CO Name:Wharf Street Holdings Orig ID:1462209915 Desc Date:240101 "
                                f"CO Entry Descr:Rent Sec:PPD Trace#:{t} Eed:240102 Ind ID:Unit 3B "
                                f"Ind Name:Harbor & Pine Provisions Trn: {t[-10:]}Tc", 345000))
t = trace()
wd.append((dt.date(2024, 1, 16), f"Orig CO Name:Me Revenue Svcs Orig ID:1016000081 Desc Date:240116 "
                                 f"CO Entry Descr:Sales Tax Sec:CCD Trace#:{t} Eed:240116 Ind ID:22781146 "
                                 f"Ind Name:Harbor and Pine Provisions Trn: {t[-10:]}Tc", c(1500, 2300)))
t = trace()
wd.append((dt.date(2023, 12, 18), f"Orig CO Name:Acadia Mutual Ins Orig ID:3041287760 Desc Date:231218 "
                                  f"CO Entry Descr:Premium Sec:PPD Trace#:{t} Eed:231218 Ind ID:Pol88213 "
                                  f"Ind Name:Harbor & Pine Provisions Trn: {t[-10:]}Tc", 64212))
wd.append((dt.date(2023, 12, 29), "Online Transfer To Sav ...4410 Transaction#: 19283746501 12/29", 250000))
wd.append((dt.date(2024, 1, 12), "Online Transfer To Chk ...7726 Transaction#: 19402266718 01/12", 120000))
wd.append((dt.date(2024, 1, 9), "Online Domestic Wire Transfer Via: Pinecrest Bk Nyc/026014471 A/C: "
                                "Midcoast Glass Container Co Biddeford ME 04005 Ref: Inv 7781 Jar Lids "
                                "Imad: 0109B1Qgc06C011284 Trn: 3319004009Es", c(3100, 4200)))
wd.sort(key=lambda r: r[0])
assert all(r[0] in BDAYS for r in wd + deposits)

# ---------------- fees ----------------
fees = [(dt.date(2023, 12, 28), "Domestic Incoming Wire Fee", 1500),
        (dt.date(2024, 1, 16), "Monthly Service Fee", 1500)]

# ---------------- balances ----------------
events = ([(d, +a) for d, _, a in deposits] + [(d, -a) for _, d, a, _ in checks] +
          [(d, -a) for d, _, a in wd] + [(d, -a) for d, _, a in fees])
days = sorted({d for d, _ in events})
net = {d: sum(a for e, a in events if e == d) for d in days}
cum, run = {}, 0
for d in days:
    run += net[d]
    cum[d] = run
TARGET_MIN = 118437
opening = TARGET_MIN - min(cum.values())
assert opening > 300000, opening
daily = [(d, opening + cum[d]) for d in days]
closing = daily[-1][1]
min_bal = min(b for _, b in daily)
assert min_bal == TARGET_MIN and min_bal < 150000  # justifies the monthly service fee
# average ledger balance over calendar days
bal, tot, i = opening, 0, 0
dmap = dict(daily)
for k in range((END - START).days + 1):
    day = START + dt.timedelta(k)
    if day in dmap:
        bal = dmap[day]
    tot += bal
avg_ledger = round(tot / ((END - START).days + 1))

dep_tot = sum(a for _, _, a in deposits)
chk_tot = sum(a for _, _, a, _ in checks)
wd_tot = sum(a for _, _, a in wd)
fee_tot = sum(a for _, _, a in fees)
assert opening + dep_tot - chk_tot - wd_tot - fee_tot == closing
assert dt.date(2023, 12, 25) not in days and dt.date(2024, 1, 1) not in days


def full(d):
    return d.isoformat()


# ---------------- PDF ----------------
W, H = letter
L, R = 40, W - 40
FONT, BOLD = "Helvetica", "Helvetica-Bold"
FS, LEAD = 7.6, 9.4
TOP_Y, BOT_Y = H - 118, 62


def wrap(text, width, font=FONT, size=FS):
    words, lines, cur = text.split(" "), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if stringWidth(t, font, size) <= width:
            cur = t
        else:
            if cur:
                lines.append(cur)
            cur = w
    lines.append(cur)
    return lines


class Doc:
    def __init__(self, total):
        self.buf = io.BytesIO()
        self.cv = canvas.Canvas(self.buf, pagesize=letter)
        self.cv.setTitle("Summit National Bank Statement")
        self.cv.setAuthor("Summit National Bank, N.A.")
        self.total = total
        self.page = 0
        self.new_page()

    def header(self):
        cv = self.cv
        cv.setFont(BOLD, 15)
        cv.drawString(L, H - 52, "SUMMIT NATIONAL BANK")
        cv.setFont(FONT, 7.5)
        cv.drawString(L, H - 63, "P O Box 182051")
        cv.drawString(L, H - 72, "Columbus, OH 43218-2051")
        cv.setFont(FONT, 8.5)
        cv.drawRightString(R, H - 48, "December 15, 2023 through January 16, 2024")
        cv.drawRightString(R, H - 60, "Account Number: 000000839104472")
        cv.setLineWidth(0.8)
        cv.line(L, H - 84, R, H - 84)

    def footer(self):
        cv = self.cv
        cv.setLineWidth(0.4)
        cv.line(L, 46, R, 46)
        cv.setFont(FONT, 7)
        cv.drawString(L, 36, "Summit National Bank, N.A. Member FDIC")
        cv.drawRightString(R, 36, f"Page {self.page} of {self.total}")

    def new_page(self):
        if self.page:
            self.footer()
            self.cv.showPage()
        self.page += 1
        self.header()
        self.y = H - 100

    def finish(self):
        self.footer()
        self.cv.save()
        return self.page


def section_title(doc, title, cont=False):
    cv = doc.cv
    cv.setFillGray(0.86)
    cv.rect(L, doc.y - 4, R - L, 14, stroke=0, fill=1)
    cv.setFillGray(0)
    cv.setFont(BOLD, 9)
    cv.drawString(L + 4, doc.y, title + (" (continued)" if cont else ""))
    doc.y -= 18


def col_headers(doc, cols):
    cv = doc.cv
    cv.setFont(BOLD, 7.2)
    for x, txt, align in cols:
        (cv.drawRightString if align == "r" else cv.drawString)(x, doc.y, txt)
    cv.setLineWidth(0.4)
    cv.line(L, doc.y - 3, R, doc.y - 3)
    doc.y -= 13


DESC_X, AMT_X, DESC_W = 88, R - 4, 360
STD_COLS = [(L + 4, "DATE", "l"), (DESC_X, "DESCRIPTION", "l"), (AMT_X, "AMOUNT", "r")]


def ensure(doc, need, title, cols):
    if doc.y - need < BOT_Y:
        doc.new_page()
        section_title(doc, title, cont=True)
        col_headers(doc, cols)


def std_section(doc, title, rows, total_label):
    if doc.y - 60 < BOT_Y:
        doc.new_page()
    section_title(doc, title)
    col_headers(doc, STD_COLS)
    for d, desc, amt in rows:
        lines = wrap(desc, DESC_W)
        assert len(lines) <= 3, desc
        ensure(doc, LEAD * len(lines) + 2, title, STD_COLS)
        cv = doc.cv
        cv.setFont(FONT, FS)
        cv.drawString(L + 4, doc.y, md(d))
        cv.drawRightString(AMT_X, doc.y, f"{amt / 100:,.2f}")
        for ln in lines:
            cv.drawString(DESC_X, doc.y, ln)
            doc.y -= LEAD
        doc.y -= 2
    ensure(doc, 20, title, STD_COLS)
    cv = doc.cv
    cv.setLineWidth(0.6)
    cv.line(L, doc.y + 6, R, doc.y + 6)
    cv.setFont(BOLD, 8)
    cv.drawString(L + 4, doc.y - 4, total_label)
    cv.drawRightString(AMT_X, doc.y - 4, "$" + f"{sum(r[2] for r in rows) / 100:,.2f}")
    doc.y -= 30


def render(total):
    doc = Doc(total)
    cv = doc.cv
    # address block
    cv.setFont(FONT, 8.5)
    y = H - 112
    for ln in ["00002841 DRE 703 219 35024 NNNNNNNNNNN   1 000000000 64 0000",
               "HARBOR & PINE PROVISIONS LLC", "418 WHARF ST", "PORTLAND ME 04101-4612"]:
        cv.drawString(L + 30, y, ln)
        y -= 11
    # customer service box
    bx = 360
    cv.setLineWidth(0.5)
    cv.rect(bx, H - 165, R - bx, 62, stroke=1, fill=0)
    cv.setFont(BOLD, 8)
    cv.drawString(bx + 8, H - 115, "CUSTOMER SERVICE INFORMATION")
    cv.setFont(FONT, 7.5)
    for i, (a, b) in enumerate([("Web site:", "summitnational.example"),
                                ("Service Center:", "1-800-555-0144"),
                                ("Deaf and Hard of Hearing:", "1-800-555-0177"),
                                ("Para Espanol:", "1-888-555-0122")]):
        cv.drawString(bx + 8, H - 127 - i * 9.5, a)
        cv.drawRightString(R - 8, H - 127 - i * 9.5, b)
    doc.y = H - 190
    # checking summary
    cv.setFont(BOLD, 10)
    cv.drawString(L, doc.y, "Summit Business Complete Checking")
    doc.y -= 18
    section_title(doc, "CHECKING SUMMARY")
    IX, AX = 400, R - 4
    cv.setFont(BOLD, 7.2)
    cv.drawRightString(IX, doc.y, "INSTANCES")
    cv.drawRightString(AX, doc.y, "AMOUNT")
    doc.y -= 12
    summ = [("Beginning Balance", "", "$" + money(opening)),
            ("Deposits and Additions", str(len(deposits)), money(dep_tot)),
            ("Checks Paid", str(len(checks)), money(-chk_tot)),
            ("Electronic Withdrawals", str(len(wd)), money(-wd_tot)),
            ("Fees", str(len(fees)), money(-fee_tot)),
            ("Ending Balance", str(len(deposits) + len(checks) + len(wd) + len(fees)), "$" + money(closing))]
    for i, (a, b, amt) in enumerate(summ):
        f = BOLD if i in (0, 5) else FONT
        cv.setFont(f, 8)
        cv.drawString(L + 4, doc.y, a)
        cv.drawRightString(IX, doc.y, b)
        cv.drawRightString(AX, doc.y, amt)
        if i == 4:
            cv.setLineWidth(0.4)
            cv.line(L, doc.y - 3, R, doc.y - 3)
        doc.y -= 12
    doc.y -= 4
    cv.setFont(FONT, 7)
    for ln in wrap("Your Summit Business Complete Checking account's monthly service fee is waived when you keep a "
                   "minimum daily balance of $1,500.00 or more. See the SERVICE CHARGE SUMMARY at the end of this "
                   "statement for details.", R - L - 8, FONT, 7):
        cv.drawString(L + 4, doc.y, ln)
        doc.y -= 9
    doc.y -= 14

    std_section(doc, "DEPOSITS AND ADDITIONS", deposits, "Total Deposits and Additions")

    # checks paid
    CN_X, CD_X, DP_X = L + 4, 120, 330
    ccols = [(CN_X, "CHECK NO.", "l"), (CD_X, "DESCRIPTION", "l"), (DP_X, "DATE PAID", "l"), (AMT_X, "AMOUNT", "r")]
    if doc.y - 60 < BOT_Y:
        doc.new_page()
    section_title(doc, "CHECKS PAID")
    col_headers(doc, ccols)
    for no, d, amt, gap in checks:
        ensure(doc, LEAD + 2, "CHECKS PAID", ccols)
        cv = doc.cv
        cv.setFont(FONT, FS)
        cv.drawString(CN_X, doc.y, f"{no} {'* ' if gap else ''}^")
        cv.drawString(DP_X, doc.y, md(d))
        cv.drawRightString(AMT_X, doc.y, f"{amt / 100:,.2f}")
        doc.y -= LEAD + 1
    ensure(doc, 50, "CHECKS PAID", ccols)
    cv = doc.cv
    cv.setLineWidth(0.6)
    cv.line(L, doc.y + 6, R, doc.y + 6)
    cv.setFont(BOLD, 8)
    cv.drawString(L + 4, doc.y - 4, "Total Checks Paid")
    cv.drawRightString(AMT_X, doc.y - 4, "$" + f"{chk_tot / 100:,.2f}")
    doc.y -= 18
    cv.setFont(FONT, 6.8)
    for ln in ["* All of your recent checks may not be on this statement, either because they haven't cleared yet "
               "or they were listed on one of your previous statements.",
               "^ An image of this check may be available for you to view on summitnational.example."]:
        for l2 in wrap(ln, R - L - 8, FONT, 6.8):
            cv.drawString(L + 4, doc.y, l2)
            doc.y -= 8.5
    doc.y -= 16

    std_section(doc, "ELECTRONIC WITHDRAWALS", wd, "Total Electronic Withdrawals")
    std_section(doc, "FEES", fees, "Total Fees")

    # daily ending balance
    need = 18 + 13 + LEAD * ((len(daily) + 2) // 3) + 10
    if doc.y - need < BOT_Y:
        doc.new_page()
    section_title(doc, "DAILY ENDING BALANCE")
    xs = [(L + 4, 170), (L + 190, 356), (L + 376, R - 4)]
    cv = doc.cv
    cv.setFont(BOLD, 7.2)
    for dx, ax in xs:
        cv.drawString(dx, doc.y, "DATE")
        cv.drawRightString(ax, doc.y, "AMOUNT")
    cv.line(L, doc.y - 3, R, doc.y - 3)
    doc.y -= 13
    cv.setFont(FONT, FS)
    for i in range(0, len(daily), 3):
        for j, (d, b) in enumerate(daily[i:i + 3]):
            dx, ax = xs[j]
            cv.drawString(dx, doc.y, md(d))
            cv.drawRightString(ax, doc.y, "$" + money(b))
        doc.y -= LEAD + 1
    doc.y -= 16

    # service charge summary
    need = 18 + 12 * 7 + 30
    if doc.y - need < BOT_Y:
        doc.new_page()
    section_title(doc, "SERVICE CHARGE SUMMARY")
    cv = doc.cv
    rows = [("Minimum Daily Balance Requirement", "$1,500.00"),
            ("Your Minimum Daily Balance", "$" + money(min_bal)),
            ("Average Ledger Balance", "$" + money(avg_ledger)),
            ("Transactions Included Without Charge", "100"),
            ("Transactions This Period", str(len(deposits) + len(checks) + len(wd))),
            ("Cash Deposited This Period", "$0.00"),
            ("Monthly Service Fee (requirement not met)", "$15.00")]
    for a, b in rows:
        cv.setFont(FONT, 8)
        cv.drawString(L + 4, doc.y, a)
        cv.drawRightString(330, doc.y, b)
        doc.y -= 12
    doc.y -= 8
    cv.setFont(FONT, 6.8)
    for ln in wrap("IN CASE OF ERRORS OR QUESTIONS ABOUT YOUR ELECTRONIC FUNDS TRANSFERS: Call us at 1-800-555-0144 "
                   "or write us at the address on the front of this statement immediately if you think your statement "
                   "or receipt is incorrect or if you need more information about a transfer listed on the statement "
                   "or receipt. We must hear from you no later than 60 days after we sent you the FIRST statement on "
                   "which the problem or error appeared.", R - L - 8, FONT, 6.8):
        if doc.y < BOT_Y:
            doc.new_page()
        cv = doc.cv
        cv.setFont(FONT, 6.8)
        cv.drawString(L + 4, doc.y, ln)
        doc.y -= 8.5
    pages = doc.finish()
    return pages, doc.buf.getvalue()


n1, _ = render(0)
n2, data = render(n1)
assert n1 == n2 and 3 <= n2 <= 4, (n1, n2)
open(OUT, "wb").write(data)

# ---------------- truth ----------------
records = []
for d, desc, a in deposits:
    records.append(dict(date=full(d), description=desc, amount_cents=a, group="deposits_and_additions",
                        check_number=None, balance_cents=None))
for no, d, a, gap in checks:
    records.append(dict(date=full(d), description="", amount_cents=-a, group="checks_paid",
                        check_number=str(no), balance_cents=None))
for d, desc, a in wd:
    records.append(dict(date=full(d), description=desc, amount_cents=-a, group="electronic_withdrawals",
                        check_number=None, balance_cents=None))
for d, desc, a in fees:
    records.append(dict(date=full(d), description=desc, amount_cents=-a, group="fees",
                        check_number=None, balance_cents=None))
gt = {"deposits_and_additions": dep_tot, "checks_paid": -chk_tot, "electronic_withdrawals": -wd_tot,
      "fees": -fee_tot}
for g, v in gt.items():
    assert sum(r["amount_cents"] for r in records if r["group"] == g) == v
assert opening + sum(r["amount_cents"] for r in records) == closing
# daily chain
b = opening
for d, bal in daily:
    b += sum(r["amount_cents"] for r in records if r["date"] == full(d))
    assert b == bal
assert len(records) == len(deposits) + len(checks) + len(wd) + len(fees)

gap_rows = [f"{no}" for no, _, _, g in checks if g]
truth = {
    "doc": DOC, "status": "extracted", "doc_type": "bank_statement",
    "records": records,
    "controls": {"opening_balance_cents": opening, "closing_balance_cents": closing, "group_totals": gt,
                 "daily_balances": [{"date": full(d), "balance_cents": v} for d, v in daily]},
    "flags": [
        {"code": "check_sequence_gap",
         "detail": f"Checks Paid: check numbers {check_nos[0]}-{check_nos[-1]} have gaps; missing "
                   f"{', '.join(map(str, missing))} (rows marked '*': {', '.join(gap_rows)})"},
        {"code": "monthly_service_fee",
         "detail": f"Fees 01/16 Monthly Service Fee $15.00 charged because minimum daily balance "
                   f"${money(min_bal)} < $1,500.00 requirement (Service Charge Summary)"},
        {"code": "sign_from_section",
         "detail": f"Section amounts are printed positive; sign taken from the section: Deposits and Additions "
                   f"+${money(dep_tot)}; Checks Paid -${money(chk_tot)}, Electronic Withdrawals "
                   f"-${money(wd_tot)} and Fees -${money(fee_tot)} are money out (negative)."},
        {"code": "year_inferred",
         "detail": "Dates printed MM/DD with no year; statement period December 15, 2023 through January 16, "
                   "2024, so 12/xx rows are 2023 and 01/xx rows are 2024."},
        {"code": "embedded_purchase_date",
         "detail": "Electronic Withdrawals posted 01/02 carry 2023 purchase dates in the description: "
                   "'Card Purchase 12/30 Restaurant Depot ...' $612.48 and 'Card Purchase 12/31 Sunoco ...' $68.37; "
                   "record date is the posting date 2024-01-02."},
        {"code": "numbers_in_descriptions",
         "detail": "Descriptions contain embedded dates, phone numbers, card number 4417, trace/transaction "
                   "numbers (ACH Trace#, Transaction#); these are text, not amounts or dates of record."},
        {"code": "non_transaction_numbers",
         "detail": f"Daily Ending Balance table and Service Charge Summary ($1,500.00 requirement, minimum daily "
                   f"balance ${money(min_bal)}, average ledger balance ${money(avg_ledger)}) are not transactions."},
    ],
    "expected_flags": [
        "Section amounts are printed positive; sign must come from the section (checks, electronic withdrawals, fees are money out).",
        "Statement crosses the year: 12/xx rows are 2023, 01/xx rows are 2024.",
        "Card purchases '12/30 Restaurant Depot' ($612.48) and '12/31 Sunoco' ($68.37) posted 01/02/2024: embedded purchase date is 2023 but posting date is 2024-01-02.",
        "Descriptions contain embedded dates, phone numbers, card number 4417, trace/transaction numbers; these are not amounts or dates of record.",
        f"Check number gaps: missing {', '.join(map(str, missing))}; '*' and '^' are markers, not part of check numbers.",
        "Daily Ending Balance and Service Charge Summary figures ($1,500.00 requirement, minimum daily balance, average ledger balance) are not transactions.",
        "Monthly Service Fee charged because minimum daily balance fell below $1,500.00.",
    ],
}
json.dump(truth, open(TRUTH, "w"), indent=1)

print("pages", n2, "deposits", len(deposits), "checks", len(checks), "wd", len(wd), "fees", len(fees))
print("opening", money(opening), "closing", money(closing), "dep", money(dep_tot), "chk", money(chk_tot),
      "wd", money(wd_tot), "fees", money(fee_tot), "min", money(min_bal), "avg", money(avg_ledger))
print("checks", check_nos, "missing", missing, "gaps at", gap_rows)
print("min day", [d for d, v in daily if v == min_bal], "daily n", len(daily))
