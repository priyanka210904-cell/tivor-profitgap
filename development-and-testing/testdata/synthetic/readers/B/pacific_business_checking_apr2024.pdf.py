#!/usr/bin/env python
"""Recipe: Pacific Federal Bank Business Checking statement (layout: Date | Check Number | Description | Credits | Debits | Ending daily balance)."""
import json, re, sys, os
import pdfplumber

SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/stress/corpus/pacific_business_checking_apr2024.pdf"
OUTDIR = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(OUTDIR, os.path.basename(SRC) + ".json")
if len(sys.argv) > 1:
    OUT = sys.argv[1]

AMT = re.compile(r"^-?\$?[\d,]+\.\d\d$")
DATE = re.compile(r"^(\d{1,2})/(\d{1,2})$")


def cents(s):
    s = s.replace("$", "").replace(",", "").strip()
    neg = s.startswith("-")
    s = s.lstrip("-").strip()
    w, f = s.split(".")
    v = int(w) * 100 + int(f)
    return -v if neg else v


def lines_of(words, tol=2.0):
    rows = []
    for w in sorted(words, key=lambda w: (round(w["top"]), w["x0"])):
        if rows and abs(rows[-1][0] - w["top"]) <= tol:
            rows[-1][1].append(w)
        else:
            rows.append([w["top"], [w]])
    return [sorted(r[1], key=lambda w: w["x0"]) for r in rows]


def main():
    flags = []
    pdf = pdfplumber.open(SRC)
    full = "\n".join((pg.extract_text() or "") for pg in pdf.pages)
    if len(full.strip()) < 200:
        json.dump({"doc": os.path.basename(SRC), "status": "cannot_extract", "doc_type": "bank_statement",
                   "records": [], "controls": {}, "flags": [{"code": "no_text_layer", "detail": "no extractable text"}]},
                  open(OUT, "w"), indent=2)
        return
    m = re.search(r"([A-Z][a-z]+) (\d{1,2}), (\d{4})", full)
    year = int(m.group(3))

    # Summary
    def grab(pat):
        mm = re.search(pat, full)
        return cents(mm.group(1)) if mm else None
    opening = grab(r"Beginning balance on \d+/\d+ (\$?[\d,]+\.\d\d)")
    sum_credits = grab(r"Deposits/Credits (\$?[\d,]+\.\d\d)")
    sum_debits = grab(r"Withdrawals/Debits - ?(\$?[\d,]+\.\d\d)")
    closing = grab(r"Ending balance on \d+/\d+ (\$?[\d,]+\.\d\d)")
    closing2 = re.findall(r"Ending balance on \d+/\d+ (\$?[\d,]+\.\d\d)", full)
    tm = re.search(r"Totals (\$?[\d,]+\.\d\d) (\$?[\d,]+\.\d\d)", full)
    tot_cr, tot_dr = (cents(tm.group(1)), cents(tm.group(2))) if tm else (None, None)

    # Column geometry from header line
    records = []
    cur = None
    done = False
    for pi, pg in enumerate(pdf.pages):
        if done:
            break
        words = pg.extract_words(keep_blank_chars=False, use_text_flow=False)
        hdr = [w for w in words if w["text"] == "Credits"]
        if not hdr:
            continue
        htop = hdr[0]["top"]
        cr_x1 = hdr[0]["x1"]
        dr_x1 = [w for w in words if w["text"] == "Debits" and abs(w["top"] - htop) < 2][0]["x1"]
        bal_x1 = [w for w in words if w["text"] == "balance" and abs(w["top"] - htop) < 2][0]["x1"]
        num_x0 = [w for w in words if w["text"] == "Number" and abs(w["top"] - htop) < 2][0]["x0"]
        body = [w for w in words if w["top"] > htop + 5]
        for ln in lines_of(body):
            txt = " ".join(w["text"] for w in ln)
            if txt.startswith("©") or txt.startswith("Ending balance on") or txt.startswith("Totals"):
                if txt.startswith("Ending balance on") or txt.startswith("Totals"):
                    done = True
                break
            amts = {"cr": None, "dr": None, "bal": None}
            desc_words = []
            first = ln[0]
            is_new = DATE.match(first["text"]) and first["x0"] < num_x0 - 5
            check_no = None
            for j, w in enumerate(ln):
                if is_new and j == 0:
                    continue
                if AMT.match(w["text"]) and w["x1"] > cr_x1 - 40:
                    if abs(w["x1"] - cr_x1) < 3:
                        amts["cr"] = w["text"]
                    elif abs(w["x1"] - dr_x1) < 3:
                        amts["dr"] = w["text"]
                    elif abs(w["x1"] - bal_x1) < 3:
                        amts["bal"] = w["text"]
                    else:
                        flags.append({"code": "unplaced_amount", "detail": f"page {pi+1}: '{w['text']}' x1={w['x1']:.1f}"})
                    continue
                if is_new and j == 1 and re.fullmatch(r"\d{3,6}", w["text"]) and abs(w["x0"] - num_x0) < 5:
                    check_no = w["text"]
                    continue
                desc_words.append(w["text"])
            if is_new:
                mo, dy = map(int, DATE.match(first["text"]).groups())
                try:
                    import datetime
                    d = datetime.date(year, mo, dy).isoformat()
                except ValueError:
                    d = None
                    flags.append({"code": "invalid_date", "detail": f"page {pi+1}: {first['text']}"})
                cur = {"date": d, "description": " ".join(desc_words), "amount_cents": None,
                       "group": None, "check_number": check_no, "balance_cents": None, "_page": pi + 1}
                records.append(cur)
            else:
                if cur is None:
                    flags.append({"code": "orphan_line", "detail": f"page {pi+1}: {txt}"})
                    continue
                if desc_words:
                    cur["description"] += " " + " ".join(desc_words)
            if amts["cr"] is not None or amts["dr"] is not None:
                if cur["amount_cents"] is not None:
                    flags.append({"code": "double_amount", "detail": f"page {pi+1}: {txt}"})
                if amts["cr"] is not None:
                    cur["amount_cents"] = cents(amts["cr"]); cur["group"] = "deposits_credits"
                else:
                    cur["amount_cents"] = -cents(amts["dr"]); cur["group"] = "withdrawals_debits"
            if amts["bal"] is not None:
                cur["balance_cents"] = cents(amts["bal"])

    for r in records:
        if r["amount_cents"] is None:
            flags.append({"code": "missing_amount", "detail": f"page {r['_page']}: {r['date']} {r['description']}"})
        r.pop("_page")

    daily = [{"date": r["date"], "balance_cents": r["balance_cents"]} for r in records if r["balance_cents"] is not None]

    group_totals = {}
    if tot_cr is not None:
        group_totals = {"deposits_credits": tot_cr, "withdrawals_debits": -tot_dr}
    elif sum_credits is not None:
        group_totals = {"deposits_credits": sum_credits, "withdrawals_debits": -sum_debits}
    if tot_cr is not None and sum_credits is not None and (tot_cr != sum_credits or tot_dr != sum_debits):
        flags.append({"code": "summary_vs_totals_mismatch", "detail": f"summary credits {sum_credits} debits {sum_debits} vs table totals {tot_cr} {tot_dr}"})
    if len(set(cents(c) for c in closing2)) > 1:
        flags.append({"code": "closing_balance_conflict", "detail": f"ending balance printed differently: {closing2}"})

    # ---- consistency checks (added after v1) ----
    if os.environ.get("NO_CHECKS") != "1":
        s = sum(r["amount_cents"] or 0 for r in records)
        if opening + s != closing:
            flags.append({"code": "opening_plus_activity_ne_closing", "detail": f"opening {opening} + sum {s} = {opening+s} vs closing {closing}; diff {closing-(opening+s)}"})
        for g, t in group_totals.items():
            gs = sum(r["amount_cents"] for r in records if r["group"] == g)
            if gs != t:
                flags.append({"code": "group_total_mismatch", "detail": f"{g}: records sum {gs} vs printed {t}; diff {t-gs}"})
        run = opening
        for r in records:
            run += r["amount_cents"] or 0
            if r["balance_cents"] is not None and r["balance_cents"] != run:
                flags.append({"code": "daily_balance_mismatch", "detail": f"{r['date']}: computed {run} vs printed {r['balance_cents']}; diff {r['balance_cents']-run}"})
                run = r["balance_cents"]
        if daily and daily[-1]["balance_cents"] != closing:
            flags.append({"code": "last_daily_ne_closing", "detail": f"{daily[-1]} vs {closing}"})
        dates = [d["date"] for d in daily]
        if len(dates) != len(set(dates)):
            flags.append({"code": "duplicate_daily_balance_date", "detail": str(dates)})
        # minimum daily balance stated in fee summary
        mm = re.search(r"Minimum daily balance \$[\d,]+\.\d\d (\$?[\d,]+\.\d\d)", full)
        if mm and daily:
            mn = min(d["balance_cents"] for d in daily)
            if cents(mm.group(1)) != mn:
                flags.append({"code": "fee_summary_min_balance_mismatch", "detail": f"printed {mm.group(1)} vs min ending daily {mn}"})
        # average ledger balance stated in fee summary (calendar-day average, carry forward)
        ma = re.search(r"Average ledger balance \$[\d,]+\.\d\d (\$?[\d,]+\.\d\d)", full)
        mp = re.search(r"Fee period (\d\d)/(\d\d)/(\d{4}) - (\d\d)/(\d\d)/(\d{4})", full)
        if ma and mp and daily:
            import datetime
            d0 = datetime.date(int(mp.group(3)), int(mp.group(1)), int(mp.group(2)))
            d1 = datetime.date(int(mp.group(6)), int(mp.group(4)), int(mp.group(5)))
            db = {x["date"]: x["balance_cents"] for x in daily}
            bal, tot, n, day = opening, 0, 0, d0
            while day <= d1:
                bal = db.get(day.isoformat(), bal); tot += bal; n += 1
                day += datetime.timedelta(days=1)
            if round(tot / n) != cents(ma.group(1)):
                flags.append({"code": "fee_summary_avg_balance_mismatch", "detail": f"printed {ma.group(1)} vs computed {tot/n/100:.2f}"})
        if re.search(r"waived when either requirement is met", full) and re.search(r"alone does not qualify", full):
            flags.append({"code": "fee_waiver_wording_contradictory", "detail": "page 5 fee summary: says fee waived when EITHER requirement is met, then says average ledger balance alone does not qualify when minimum daily balance is below requirement; average ledger requirement was met yet $14.00 fee charged 4/30. Amount extracted as printed; informational only."})
        # check-number sequence gaps (informational)
        cks = sorted(int(r["check_number"]) for r in records if r["check_number"])
        if cks:
            gaps = [n for n in range(cks[0], cks[-1] + 1) if n not in cks]
            if gaps:
                flags.append({"code": "check_sequence_gaps", "detail": f"checks {cks[0]}-{cks[-1]} cleared; numbers not on this statement: {gaps} (informational, likely outstanding/void)"})

    out = {"doc": os.path.basename(SRC), "status": "extracted", "doc_type": "bank_statement",
           "records": records,
           "controls": {"opening_balance_cents": opening, "closing_balance_cents": closing,
                        "group_totals": group_totals, "daily_balances": daily},
           "flags": flags}
    with open(OUT, "w") as f:
        json.dump(out, f, indent=2)


if __name__ == "__main__":
    main()
