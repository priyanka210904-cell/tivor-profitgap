import re, json, sys, os
import pdfplumber
SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/stress/corpus/summit_checking_statement_dec2023.pdf"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "summit_checking_statement_dec2023.pdf.json")
if len(sys.argv) > 1: OUT = sys.argv[1]

AMT = r"-?\$?[\d,]+\.\d{2}"
def cents(s):
    s = s.replace("$", "").replace(",", "")
    neg = s.startswith("-"); s = s.lstrip("-")
    w, f = s.split(".")
    v = int(w) * 100 + int(f)
    return -v if neg else v

flags = []
lines = []
with pdfplumber.open(SRC) as pdf:
    for pno, pg in enumerate(pdf.pages, 1):
        for ln in (pg.extract_text() or "").split("\n"):
            lines.append((pno, ln.strip()))
full = "\n".join(l for _, l in lines)

# period -> year mapping
m = re.search(r"(\w+) (\d+), (\d{4}) through (\w+) (\d+), (\d{4})", full)
y_start, y_end = int(m.group(3)), int(m.group(6))
MONTHS = {n: i for i, n in enumerate(["January","February","March","April","May","June","July","August","September","October","November","December"], 1)}
m_start, m_end = MONTHS[m.group(1)], MONTHS[m.group(4)]
def iso(md):
    mm, dd = map(int, md.split("/"))
    yr = y_start if (y_start == y_end or mm >= m_start) else y_end
    import datetime
    try:
        return datetime.date(yr, mm, dd).isoformat()
    except ValueError:
        flags.append({"code": "invalid_date", "detail": f"date {md} invalid"}); return None

# summary
def summ(label):
    mm = re.search(re.escape(label) + r"\s+(?:(\d+)\s+)?(" + AMT + r")", full)
    return (int(mm.group(1)) if mm.group(1) else None), cents(mm.group(2))
_, opening = summ("Beginning Balance")
_, closing = summ("Ending Balance")
summary = {}
for lab, key in [("Deposits and Additions", "deposits_and_additions"), ("Checks Paid", "checks_paid"),
                 ("Electronic Withdrawals", "electronic_withdrawals"), ("Fees", "fees")]:
    mm = re.search(r"^" + lab + r"\s+(\d+)\s+(" + AMT + r")$", full, re.M)
    summary[key] = (int(mm.group(1)), cents(mm.group(2)))
end_count = re.search(r"^Ending Balance\s+(\d+)", full, re.M)

SECTIONS = {"DEPOSITS AND ADDITIONS": ("deposits_and_additions", 1),
            "CHECKS PAID": ("checks_paid", -1),
            "ELECTRONIC WITHDRAWALS": ("electronic_withdrawals", -1),
            "FEES": ("fees", -1),
            "DAILY ENDING BALANCE": ("daily", 0),
            "SERVICE CHARGE SUMMARY": ("svc", 0)}
TOTALS = {"Total Deposits and Additions": "deposits_and_additions", "Total Checks Paid": "checks_paid",
          "Total Electronic Withdrawals": "electronic_withdrawals", "Total Fees": "fees"}
skip_re = re.compile(r"^(SUMMIT NATIONAL BANK|Account Number:|P O Box|Columbus, OH|Summit National Bank, N\.A\.|DATE DESCRIPTION|CHECK NO\. DESCRIPTION|DATE AMOUNT|\* All of your|\^ An image)")
records, group_totals, daily = [], {}, []
sec, sign = None, 0
cur = None
for pno, ln in lines:
    head = re.sub(r"\s*\(continued\)$", "", ln)
    if head in SECTIONS:
        sec, sign = SECTIONS[head]; cur = None; continue
    if sec is None or not ln or skip_re.match(ln):
        continue
    tm = re.match(r"^(Total [A-Za-z ]+?)\s+(" + AMT + r")$", ln)
    if tm and tm.group(1) in TOTALS:
        group_totals[TOTALS[tm.group(1)]] = sign * cents(tm.group(2)); cur = None; continue
    if sec == "checks_paid":
        cm = re.match(r"^(\d+)\s+(.*?)\s*(\d{2}/\d{2})\s+(" + AMT + r")$", ln)
        if cm:
            records.append({"date": iso(cm.group(3)), "description": ("Check " + cm.group(1) + " " + cm.group(2)).strip(),
                            "amount_cents": -cents(cm.group(4)), "group": sec, "check_number": cm.group(1),
                            "balance_cents": None, "_page": pno})
        else:
            flags.append({"code": "unparsed_line", "detail": f"p{pno} checks: {ln}"})
        continue
    if sec == "daily":
        for d, a in re.findall(r"(\d{2}/\d{2})\s+(" + AMT + r")", ln):
            daily.append({"date": iso(d), "balance_cents": cents(a)})
        continue
    if sec == "svc":
        continue
    rm = re.match(r"^(\d{2}/\d{2})\s+(.*?)\s+(" + AMT + r")$", ln)
    if rm:
        cur = {"date": iso(rm.group(1)), "description": rm.group(2), "amount_cents": sign * cents(rm.group(3)),
               "group": sec, "check_number": None, "balance_cents": None, "_page": pno}
        records.append(cur)
    elif cur is not None:
        cur["description"] += " " + ln
    else:
        flags.append({"code": "unparsed_line", "detail": f"p{pno} {sec}: {ln}"})

for r in records: r.pop("_page", None)

svc = {}
for lab in ["Your Minimum Daily Balance", "Average Ledger Balance", "Transactions This Period", "Transactions Included Without Charge"]:
    mm = re.search(re.escape(lab) + r"\s+(\$?[\d,\.]+)", full)
    if mm: svc[lab] = mm.group(1)

out = {"doc": os.path.basename(SRC), "status": "extracted", "doc_type": "bank_statement",
       "records": records,
       "controls": {"opening_balance_cents": opening, "closing_balance_cents": closing,
                    "group_totals": group_totals, "daily_balances": daily},
       "flags": flags}

if "--no-checks" not in sys.argv:
    # consistency checks (do not alter numbers; only flag)
    tot = sum(r["amount_cents"] for r in records)
    if opening + tot != closing:
        flags.append({"code": "opening_plus_sum_ne_closing", "detail": f"opening {opening} + sum {tot} = {opening+tot} vs closing {closing}; diff {opening+tot-closing}"})
    for g, (cnt, amt) in summary.items():
        rs = [r for r in records if r["group"] == g]
        s = sum(r["amount_cents"] for r in rs)
        if s != group_totals.get(g):
            flags.append({"code": "group_total_mismatch", "detail": f"{g}: records sum {s} vs printed total {group_totals.get(g)}; diff {s-(group_totals.get(g) or 0)}"})
        if amt != group_totals.get(g) and -amt != -group_totals.get(g):
            flags.append({"code": "summary_vs_section_total", "detail": f"{g}: summary {amt} vs section {group_totals.get(g)}"})
        if cnt != len(rs):
            flags.append({"code": "summary_count_mismatch", "detail": f"{g}: summary instances {cnt} vs {len(rs)} rows"})
    # daily balances
    bal = opening; dates = []
    for r in records:
        if r["date"] not in dates: dates.append(r["date"])
    by = {}
    for r in records: by[r["date"]] = by.get(r["date"], 0) + r["amount_cents"]
    for d in sorted(by):
        bal += by[d]
        pr = next((x["balance_cents"] for x in daily if x["date"] == d), None)
        if pr is None:
            flags.append({"code": "daily_balance_missing", "detail": f"no printed daily balance for {d}"})
        elif pr != bal:
            flags.append({"code": "daily_balance_mismatch", "detail": f"{d}: computed {bal} vs printed {pr}; diff {bal-pr}"})
            bal = pr  # continue from printed to localize further breaks
    for x in daily:
        if x["date"] not in by:
            flags.append({"code": "daily_balance_without_activity", "detail": f"printed balance {x['date']} with no transactions"})
    if daily and daily[-1]["balance_cents"] != closing:
        flags.append({"code": "last_daily_ne_closing", "detail": f"{daily[-1]} vs {closing}"})
    if "Your Minimum Daily Balance" in svc and daily:
        mn = min(x["balance_cents"] for x in daily)
        if cents(svc["Your Minimum Daily Balance"]) != mn:
            flags.append({"code": "min_daily_balance_mismatch", "detail": f"printed {svc['Your Minimum Daily Balance']} vs min of daily {mn}"})
    if end_count:
        n = int(end_count.group(1))
        if n != len(records):
            flags.append({"code": "instance_count_mismatch", "detail": f"Ending Balance instances {n} vs {len(records)} records"})
    if "Transactions This Period" in svc and int(svc["Transactions This Period"]) != len(records):
        flags.append({"code": "service_charge_txn_count_differs", "detail": f"SERVICE CHARGE SUMMARY 'Transactions This Period' {svc['Transactions This Period']} vs {len(records)} posted records (bank's fee-count basis may exclude some items; informational)"})
    # check number gaps
    nums = sorted(int(r["check_number"]) for r in records if r["check_number"])
    gaps = [n for n in range(nums[0], nums[-1] + 1) if n not in nums] if nums else []
    if gaps:
        flags.append({"code": "check_sequence_gaps", "detail": f"check numbers missing from sequence {nums[0]}-{nums[-1]}: {gaps} (statement marks breaks with *)"})

json.dump(out, open(OUT, "w"), indent=2)
print(len(records), "records;", json.dumps(flags, indent=1))
