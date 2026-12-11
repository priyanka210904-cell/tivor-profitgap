#!/usr/bin/env python
"""Recipe: Meridian Bank business Visa statement -> schema v1 credit_card_statement JSON."""
import json, os, re, sys
from collections import defaultdict
import pdfplumber

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "..", "corpus", "meridian_card_statement_may2024.pdf")
DOC = "meridian_card_statement_may2024.pdf"
OUT = os.path.join(HERE, DOC + ".json")
if len(sys.argv) > 1:
    OUT = sys.argv[1]

SECTIONS = {
    "payments and other credits": "payments_and_other_credits",
    "purchases and adjustments": "purchases_and_adjustments",
    "fees charged": "fees_charged",
    "interest charged": "interest_charged",
}
# column x0 boundaries (from header words "Reference" @432, "Account" @490, amount right-aligned @572)
X_DESC = 130
X_REF = 425
X_ACCT = 485
X_AMT = 530

MONEY = re.compile(r"^[-+=]?\$?-?[\d,]+\.\d{2}$")


def cents(s):
    s = s.strip().replace("$", "").replace(",", "").replace("=", "").replace("+", "")
    neg = s.startswith("-")
    s = s.lstrip("-")
    w, f = s.split(".")
    v = int(w) * 100 + int(f)
    return -v if neg else v


def lines_of(page):
    words = page.extract_words()
    rows = defaultdict(list)
    for w in words:
        key = round(w["top"] / 2)  # 2pt buckets
        rows[key].append(w)
    # merge neighbouring buckets
    out = []
    for k in sorted(rows):
        if out and abs(out[-1][0] - k) <= 1:
            out[-1][1].extend(rows[k])
        else:
            out.append([k, list(rows[k])])
    return [sorted(ws, key=lambda w: w["x0"]) for _, ws in out]


flags = []
pdf = pdfplumber.open(SRC)
all_text = "\n".join((p.extract_text() or "") for p in pdf.pages)
if len(all_text.strip()) < 200:
    json.dump({"doc": DOC, "status": "cannot_extract", "doc_type": "credit_card_statement",
               "records": [], "controls": {}, "flags": [{"code": "no_text_layer", "detail": "No usable text layer."}]},
              open(OUT, "w"), indent=2)
    sys.exit(0)

# --- statement year / closing date
m = re.search(r"Statement Closing Date\s+(\d\d)/(\d\d)/(\d{4})", all_text)
close_m, close_d, close_y = int(m.group(1)), int(m.group(2)), int(m.group(3))


def iso(mmdd):
    mm, dd = int(mmdd[:2]), int(mmdd[3:])
    y = close_y if mm <= close_m else close_y - 1
    import datetime
    try:
        return datetime.date(y, mm, dd).isoformat()
    except ValueError:
        flags.append({"code": "invalid_date", "detail": f"Date {mmdd} is impossible; set null."})
        return None


# --- summary controls (page 1)
def summary_amount(label):
    mm = re.search(re.escape(label) + r"\s+([-+=]?\$[\d,]+\.\d{2})", all_text)
    return cents(mm.group(1)) if mm else None

prev_bal = summary_amount("Previous Balance")
new_bal = summary_amount("New Balance Total")
summary_lines = {
    "payments_and_other_credits": summary_amount("Payments and Other Credits"),
    "purchases_and_adjustments": summary_amount("Purchases and Adjustments"),
    "fees_charged": summary_amount("Fees Charged"),
    "interest_charged": summary_amount("Interest Charged"),
    "balance_transfer_activity": summary_amount("Balance Transfer Activity"),
    "cash_advance_activity": summary_amount("Cash Advance Activity"),
}
# all New Balance Total occurrences must agree
nbs = {cents(x) for x in re.findall(r"New Balance Total\s+=?\$([\d,]+\.\d{2})", all_text)}
if len(nbs) > 1:
    flags.append({"code": "new_balance_inconsistent", "detail": f"New Balance Total printed with differing values: {sorted(nbs)}"})

# --- transactions
records, group_totals = [], {}
group = None
for pi, page in enumerate(pdf.pages, start=1):
    for ws in lines_of(page):
        text = " ".join(w["text"] for w in ws)
        low = text.lower().replace(" (continued)", "")
        if low in SECTIONS:
            group = SECTIONS[low]
            continue
        if group is None:
            continue
        tm = re.match(r"TOTAL (.+) FOR THIS PERIOD (-?\$[\d,]+\.\d{2})$", text)
        if tm:
            g = SECTIONS.get(tm.group(1).lower())
            if g != group:
                flags.append({"code": "total_label_mismatch", "detail": f"p{pi}: '{text}' under section {group}"})
            group_totals[g or group] = cents(tm.group(2))
            continue
        if not re.match(r"^\d\d/\d\d$", ws[0]["text"]) or ws[0]["x0"] > 60:
            if text.startswith(("2024 Totals", "Interest Charge Calculation")):
                group = None
            continue
        if len(ws) < 3 or not re.match(r"^\d\d/\d\d$", ws[1]["text"]):
            continue
        tdate, pdate = ws[0]["text"], ws[1]["text"]
        desc = [w["text"] for w in ws[2:] if X_DESC <= w["x0"] < X_REF]
        ref = [w["text"] for w in ws[2:] if X_REF <= w["x0"] < X_ACCT]
        acct = [w["text"] for w in ws[2:] if X_ACCT <= w["x0"] < X_AMT]
        amt = [w["text"] for w in ws[2:] if w["x0"] >= X_AMT]
        if len(amt) != 1 or not MONEY.match(amt[0]):
            flags.append({"code": "unparsed_row", "detail": f"p{pi}: '{text}'"})
            continue
        records.append({
            "date": iso(pdate),
            "transaction_date": iso(tdate),
            "description": " ".join(desc),
            "amount_cents": cents(amt[0]),
            "group": group,
            "reference": " ".join(ref) or None,
            "card_last4": " ".join(acct) or None,
        })

out = {
    "doc": DOC,
    "status": "extracted",
    "doc_type": "credit_card_statement",
    "records": records,
    "controls": {
        "previous_balance_cents": prev_bal,
        "new_balance_cents": new_bal,
        "group_totals": group_totals,
    },
    "flags": flags,
}

# ---------------- checks (only add flags; never alter numbers) ----------------
if "--nocheck" not in sys.argv:
    sums = defaultdict(int)
    for r in records:
        sums[r["group"]] += r["amount_cents"]
    for g, t in group_totals.items():
        if sums[g] != t:
            flags.append({"code": "group_total_mismatch", "detail": f"{g}: rows sum {sums[g]} vs printed total {t}, diff {sums[g]-t}"})
    for g, s in summary_lines.items():
        if g in group_totals and s is not None and s != group_totals[g]:
            flags.append({"code": "summary_vs_section_total", "detail": f"{g}: page-1 summary {s} vs section total {group_totals[g]}"})
    total = sum(r["amount_cents"] for r in records)
    if prev_bal + total != new_bal:
        flags.append({"code": "balance_rollforward_mismatch",
                      "detail": f"previous {prev_bal} + transactions {total} = {prev_bal+total} vs printed new balance {new_bal}, diff {prev_bal+total-new_bal}"})
    s_sum = sum(v for v in summary_lines.values() if v is not None)
    if prev_bal + s_sum != new_bal:
        flags.append({"code": "summary_rollforward_mismatch", "detail": f"page-1 summary: {prev_bal}+{s_sum} != {new_bal}"})
    # posting dates outside billing cycle
    pm = re.search(r"(\w+) (\d+) - (\w+) (\d+), (\d{4})", all_text)
    import datetime
    mon = {m: i for i, m in enumerate(["January","February","March","April","May","June","July","August","September","October","November","December"], 1)}
    start = datetime.date(int(pm.group(5)) if mon[pm.group(1)] <= mon[pm.group(3)] else int(pm.group(5)) - 1, mon[pm.group(1)], int(pm.group(2)))
    end = datetime.date(int(pm.group(5)), mon[pm.group(3)], int(pm.group(4)))
    for i, r in enumerate(records):
        if r["date"] and not (start.isoformat() <= r["date"] <= end.isoformat()):
            flags.append({"code": "posting_date_outside_cycle", "detail": f"record {i} ({r['description']}) posted {r['date']} outside {start}..{end}"})
        if r["date"] and r["transaction_date"] and r["transaction_date"] > r["date"]:
            flags.append({"code": "transaction_after_posting", "detail": f"record {i} ({r['description']})"})
    for i, r in enumerate(records):
        if r["group"] == "purchases_and_adjustments" and r["amount_cents"] < 0:
            flags.append({"code": "credit_in_purchases_group", "detail": f"record {i} '{r['description']}' ref {r['reference']} is a negative amount ({r['amount_cents']}) listed under Purchases and Adjustments; kept in that group as printed and included in its printed total"})
    cards = sorted({r["card_last4"] for r in records if r["card_last4"]})
    if len(cards) > 1 and "employee card" in all_text:
        flags.append({"code": "multiple_cards", "detail": f"card_last4 taken from the 'Account Number' column; values {cards}. Page 3 note says transactions under one of these were made on an employee card on this account"})

json.dump(out, open(OUT, "w"), indent=2)
print(f"{len(records)} records; groups {group_totals}; flags {len(flags)}")
