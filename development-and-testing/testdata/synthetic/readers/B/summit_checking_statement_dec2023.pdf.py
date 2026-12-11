import re, json, sys, os, datetime
import pdfplumber
SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/stress/corpus/summit_checking_statement_dec2023.pdf"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "summit_checking_statement_dec2023.pdf.json")
if len(sys.argv) > 1: OUT = sys.argv[1]

def cents(s):
    s = s.replace("$", "").replace(",", "").strip()
    neg = s.startswith("-") or (s.startswith("(") and s.endswith(")"))
    s = s.strip("-()")
    w, f = s.split(".")
    v = int(w) * 100 + int(f)
    return -v if neg else v

AMT = r"-?\$?[\d,]+\.\d{2}"
lines = []
with pdfplumber.open(SRC) as pdf:
    for pg in pdf.pages:
        for ln in pg.extract_text().split("\n"):
            lines.append((pg.page_number, ln.strip()))

flags = []
full = "\n".join(l for _, l in lines)
m = re.search(r"(\w+ \d+, (\d{4})) through (\w+ \d+, (\d{4}))", full)
start = datetime.datetime.strptime(m.group(1), "%B %d, %Y").date()
end = datetime.datetime.strptime(m.group(3), "%B %d, %Y").date()

def mkdate(md, pageno):
    mo, d = map(int, md.split("/"))
    for y in (start.year, end.year):
        try:
            dt = datetime.date(y, mo, d)
        except ValueError:
            continue
        if start <= dt <= end:
            return dt.isoformat()
    flags.append({"code": "date_outside_period", "detail": f"date {md} on page {pageno} not within statement period"})
    return None

# summary
summary = {}
for _, l in lines:
    mm = re.match(r"^(Beginning Balance|Deposits and Additions|Checks Paid|Electronic Withdrawals|Fees|Ending Balance)\s+(?:(\d+)\s+)?(" + AMT + r")$", l)
    if mm and mm.group(1) not in summary:
        summary[mm.group(1)] = (int(mm.group(2)) if mm.group(2) else None, cents(mm.group(3)))

SECTIONS = {"DEPOSITS AND ADDITIONS": ("deposits_and_additions", 1),
            "CHECKS PAID": ("checks_paid", -1),
            "ELECTRONIC WITHDRAWALS": ("electronic_withdrawals", -1),
            "FEES": ("fees", -1)}
TOTALS = {"Total Deposits and Additions": "deposits_and_additions", "Total Checks Paid": "checks_paid",
          "Total Electronic Withdrawals": "electronic_withdrawals", "Total Fees": "fees"}
records, group_totals, daily = [], {}, []
cur, sign, last = None, 0, None
in_daily = False
STOP = re.compile(r"^(Summit National Bank, N\.A\.|SUMMIT NATIONAL|P O Box|Columbus, OH|Account Number|DATE DESCRIPTION|CHECK NO\.|\* All of your|\^ An image|DATE AMOUNT)")
for pno, l in lines:
    key = re.sub(r"\s*\(continued\)$", "", l)
    if key in SECTIONS:
        cur, sign = SECTIONS[key]; last = None; in_daily = False; continue
    if l == "DAILY ENDING BALANCE":
        cur = None; in_daily = True; last = None; continue
    if l.startswith("SERVICE CHARGE SUMMARY"):
        in_daily = False; cur = None; continue
    tm = re.match(r"^(Total [A-Za-z ]+?)\s+(" + AMT + r")$", l)
    if tm and tm.group(1) in TOTALS:
        g = TOTALS[tm.group(1)]
        group_totals[g] = SECTIONS[[k for k, v in SECTIONS.items() if v[0] == g][0]][1] * abs(cents(tm.group(2)))
        cur = None; last = None; continue
    if in_daily:
        for d, a in re.findall(r"(\d{2}/\d{2})\s+(" + AMT + r")", l):
            daily.append({"date": mkdate(d, pno), "balance_cents": cents(a)})
        continue
    if cur is None or STOP.match(l) or not l:
        if STOP.match(l): last = None if l.startswith("Summit National Bank") else last
        continue
    if cur == "checks_paid":
        cm = re.match(r"^(\d+)\s*(.*?)\s*(\d{2}/\d{2})\s+(" + AMT + r")$", l)
        if cm:
            records.append({"date": mkdate(cm.group(3), pno), "description": (cm.group(1) + (" " + cm.group(2) if cm.group(2) else "")).strip(),
                            "amount_cents": sign * abs(cents(cm.group(4))), "group": cur, "check_number": cm.group(1), "balance_cents": None})
        else:
            flags.append({"code": "unparsed_line", "detail": f"page {pno} checks: {l!r}"})
        continue
    tm2 = re.match(r"^(\d{2}/\d{2})\s+(.*\S)\s+(" + AMT + r")$", l)
    if tm2:
        last = {"date": mkdate(tm2.group(1), pno), "description": tm2.group(2), "amount_cents": sign * abs(cents(tm2.group(3))),
                "group": cur, "check_number": None, "balance_cents": None}
        records.append(last)
    elif last is not None:
        last["description"] += " " + l
    else:
        flags.append({"code": "unparsed_line", "detail": f"page {pno} {cur}: {l!r}"})

# Checks: flag '*' gap markers are informational; record printed check sequence gaps
nums = [int(r["check_number"]) for r in records if r["check_number"]]
gaps = [n for n in range(min(nums), max(nums) + 1) if n not in nums] if nums else []
if gaps:
    flags.append({"code": "check_sequence_gaps", "detail": f"check numbers missing from sequence {min(nums)}-{max(nums)}: {gaps} (statement marks breaks with '*')"})

controls = {"opening_balance_cents": summary["Beginning Balance"][1],
            "closing_balance_cents": summary["Ending Balance"][1],
            "group_totals": group_totals, "daily_balances": daily}
out = {"doc": os.path.basename(SRC), "status": "extracted", "doc_type": "bank_statement",
       "records": records, "controls": controls, "flags": flags}

# ---- consistency checks (append flags only, never change numbers) ----
if os.environ.get("NOCHECK") != "1":
    tot = sum(r["amount_cents"] for r in records)
    if controls["opening_balance_cents"] + tot != controls["closing_balance_cents"]:
        flags.append({"code": "opening_plus_sum_ne_closing", "detail": f"opening+sum={controls['opening_balance_cents']+tot} vs closing {controls['closing_balance_cents']}, diff {controls['closing_balance_cents']-controls['opening_balance_cents']-tot}"})
    sname = {"deposits_and_additions": "Deposits and Additions", "checks_paid": "Checks Paid", "electronic_withdrawals": "Electronic Withdrawals", "fees": "Fees"}
    for g, t in group_totals.items():
        s = sum(r["amount_cents"] for r in records if r["group"] == g)
        n = sum(1 for r in records if r["group"] == g)
        if s != t:
            flags.append({"code": "group_total_mismatch", "detail": f"{g}: records sum {s} vs printed total {t}, diff {t-s}"})
        cnt, amt = summary.get(sname[g], (None, None))
        if amt is not None and amt != t:
            flags.append({"code": "summary_vs_section_total", "detail": f"{g}: summary {amt} vs section total {t}"})
        if cnt is not None and cnt != n:
            flags.append({"code": "summary_count_mismatch", "detail": f"{g}: summary instances {cnt} vs records {n}"})
    if summary["Ending Balance"][0] is not None and summary["Ending Balance"][0] != len(records):
        flags.append({"code": "summary_count_mismatch", "detail": f"total instances {summary['Ending Balance'][0]} vs records {len(records)}"})
    bal = controls["opening_balance_cents"]
    bydate = {}
    for r in records:
        bydate[r["date"]] = bydate.get(r["date"], 0) + r["amount_cents"]
    printed = {d["date"]: d["balance_cents"] for d in daily}
    for d in sorted(set(bydate) | set(printed)):
        bal += bydate.get(d, 0)
        if d in printed and printed[d] != bal:
            flags.append({"code": "daily_balance_mismatch", "detail": f"{d}: computed {bal} vs printed {printed[d]}, diff {printed[d]-bal}"})
            bal = printed[d]
        elif d not in printed:
            flags.append({"code": "daily_balance_missing", "detail": f"{d}: activity but no printed daily balance"})
    if daily and daily[-1]["balance_cents"] != controls["closing_balance_cents"]:
        flags.append({"code": "last_daily_ne_closing", "detail": "last daily balance differs from ending balance"})
    m2 = re.search(r"Your Minimum Daily Balance\s+(" + AMT + ")", full)
    if m2 and daily and min(d["balance_cents"] for d in daily) != cents(m2.group(1)):
        flags.append({"code": "min_balance_mismatch", "detail": f"printed min {cents(m2.group(1))} vs min daily {min(d['balance_cents'] for d in daily)}"})
    m3 = re.search(r"Transactions This Period\s+(\d+)", full)
    nonfee = sum(1 for r in records if r["group"] != "fees")
    if m3 and int(m3.group(1)) != len(records):
        flags.append({"code": "service_summary_txn_count", "detail": f"Service Charge Summary says 'Transactions This Period {m3.group(1)}' but {len(records)} transactions are listed (checking summary says {summary['Ending Balance'][0]}); difference {len(records)-int(m3.group(1))}; excluding the fee rows gives {nonfee}, so the bank likely does not count fees as transactions. Informational, no amounts affected"})

with open(OUT, "w") as f:
    json.dump(out, f, indent=1)
print(len(records), "records ->", OUT)
