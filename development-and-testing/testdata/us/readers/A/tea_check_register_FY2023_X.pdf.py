import json, re, sys, os
from collections import defaultdict
import pdfplumber
SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/ustest/corpus/tea_check_register_FY2023_X.pdf"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tea_check_register_FY2023_X.pdf.json")
if len(sys.argv) > 1: OUT = sys.argv[1]
DATE = re.compile(r"^(\d{2})/(\d{2})/(\d{2})$")
AMT = re.compile(r"^-?\(?[\d,]+\.\d{2}\)?$")
def cents(s):
    neg = s.startswith("-") or s.startswith("(")
    v = int(s.strip("-()").replace(",", "").replace(".", ""))
    return -v if neg else v
records, totals, flags = [], {}, []
order = []
cur = None
with pdfplumber.open(SRC) as pdf:
    for pno, pg in enumerate(pdf.pages, 1):
        rows = defaultdict(list)
        for w in pg.extract_words(keep_blank_chars=False):
            rows[round(w["top"])].append(w)
        for top in sorted(rows):
            ws = sorted(rows[top], key=lambda w: w["x0"])
            txt = " ".join(w["text"] for w in ws)
            if txt.startswith("TEA FY2023 Payments"): continue
            name = " ".join(w["text"] for w in ws if w["x1"] < 315)
            date = [w["text"] for w in ws if 315 <= w["x0"] < 390]
            amt = [w["text"] for w in ws if w["x0"] >= 390]
            if name.endswith(" - Total"):
                payee = name[:-len(" - Total")]
                if len(amt) != 1 or not AMT.match(amt[0]):
                    flags.append({"code": "unparsed_total", "detail": f"p{pno}: {txt}"}); continue
                totals[payee] = cents(amt[0]); cur = None; continue
            if name:
                cur = name
                if cur not in order: order.append(cur)
            if len(date) == 1 and DATE.match(date[0]) and len(amt) == 1 and AMT.match(amt[0]):
                if cur is None:
                    flags.append({"code": "orphan_line", "detail": f"p{pno}: {txt}"}); continue
                m, d, y = DATE.match(date[0]).groups()
                records.append({"payee": cur, "date": f"20{y}-{m}-{d}", "amount_cents": cents(amt[0]),
                                "reference": None, "other": {"page": pno, "date_printed": date[0]}})
            elif not name:
                flags.append({"code": "unparsed_line", "detail": f"p{pno}: {txt}"})
            elif name and not date and not amt:
                pass
            else:
                flags.append({"code": "unparsed_line", "detail": f"p{pno}: {txt}"})
out = {"doc": os.path.basename(SRC), "status": "extracted", "doc_type": "payment_register",
       "scale_printed": "units", "records": records,
       "controls": {"per_payee_totals": totals}, "flags": flags}
# consistency checks (do not alter data)
if "--nocheck" not in sys.argv:
    sums = defaultdict(int)
    for r in records: sums[r["payee"]] += r["amount_cents"]
    for p in sorted(set(sums) | set(totals)):
        if sums.get(p) != totals.get(p):
            flags.append({"code": "payee_total_mismatch", "detail": f"{p}: lines {sums.get(p)} vs printed {totals.get(p)}"})
    flags.append({"code": "no_grand_total", "detail": "Document prints only per-payee totals; no grand total. Sum of lines = %d cents (computed, not printed)." % sum(r["amount_cents"] for r in records)})
    flags.append({"code": "no_reference", "detail": "No check/warrant number column printed; reference null for all lines."})
    flags.append({"code": "date_century_assumed", "detail": "Dates printed MM/DD/YY; century 20xx assumed (FY2023)."})
json.dump(out, open(OUT, "w"), indent=1)
print(len(records), "records;", len(totals), "payee totals;", len(flags), "flags")
