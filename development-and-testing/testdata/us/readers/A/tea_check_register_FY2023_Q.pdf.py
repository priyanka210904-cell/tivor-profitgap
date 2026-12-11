import json, re, sys, os
import pdfplumber
SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/ustest/corpus/tea_check_register_FY2023_Q.pdf"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tea_check_register_FY2023_Q.pdf.json")
if len(sys.argv) > 1: OUT = sys.argv[1]

AMT = r"(\(?-?[\d,]+\.\d\d\)?)"
PAY = re.compile(r"^(.*?)\s*(\d\d)/(\d\d)/(\d\d) " + AMT + r"$")
TOT = re.compile(r"^(.*) - Total " + AMT + r"$")

def cents(s):
    neg = s.startswith("(") or s.startswith("-")
    v = int(s.strip("()-").replace(",", "").replace(".", ""))
    return -v if neg else v

records, per_payee, flags, unparsed = [], {}, [], []
title = None
cur = None
with pdfplumber.open(SRC) as pdf:
    for pno, page in enumerate(pdf.pages, 1):
        for line in (page.extract_text() or "").split("\n"):
            line = line.strip()
            if not line: continue
            if line.startswith("TEA FY") and line.endswith("Payment Date Amount"):
                title = line[: -len("Payment Date Amount")].strip(); continue
            m = TOT.match(line)
            if m:
                name = m.group(1).strip()
                if name in per_payee:
                    flags.append({"code": "duplicate_payee_total", "detail": f"{name} total printed twice (page {pno})"})
                per_payee[name] = cents(m.group(2))
                if cur != name:
                    flags.append({"code": "total_name_mismatch", "detail": f"total for '{name}' while current payee '{cur}' (page {pno})"})
                cur = None
                continue
            m = PAY.match(line)
            if m:
                name = m.group(1).strip()
                if name: cur = name
                elif cur is None:
                    flags.append({"code": "orphan_line", "detail": f"payment line with no payee on page {pno}: {line}"})
                mm, dd, yy = m.group(2), m.group(3), m.group(4)
                records.append({"payee": cur, "date": f"20{yy}-{mm}-{dd}", "amount_cents": cents(m.group(5)),
                                "reference": None, "other": {"page": pno}})
                continue
            unparsed.append((pno, line))

for p, l in unparsed:
    flags.append({"code": "unparsed_line", "detail": f"page {p}: {l}"})
flags.append({"code": "no_reference_printed", "detail": "Register prints only payee, payment date and amount; no check/warrant numbers, so reference is null."})
flags.append({"code": "no_grand_total_printed", "detail": "Only per-payee totals are printed; no overall register total."})

# identity checks
sums = {}
for r in records: sums[r["payee"]] = sums.get(r["payee"], 0) + r["amount_cents"]
for name in sorted(set(sums) | set(per_payee)):
    a, b = sums.get(name), per_payee.get(name)
    if b is None: flags.append({"code": "payee_without_total", "detail": f"{name}: lines sum {a}, no printed total"})
    elif a != b: flags.append({"code": "payee_total_mismatch", "detail": f"{name}: lines sum {a} cents vs printed {b} cents, diff {(a or 0)-b}"})

out = {"doc": os.path.basename(SRC), "status": "extracted", "doc_type": "payment_register",
       "scale_printed": "units", "records": records,
       "controls": {"per_payee_totals": per_payee,
                    "sum_of_printed_payee_totals_cents_computed": sum(per_payee.values()),
                    "title": title},
       "flags": flags}
json.dump(out, open(OUT, "w"), indent=1)
print(len(records), "records;", len(per_payee), "payee totals;", "lines sum", sum(r["amount_cents"] for r in records), "totals sum", sum(per_payee.values()))
print([f for f in flags if f["code"] not in ("no_reference_printed","no_grand_total_printed")])
