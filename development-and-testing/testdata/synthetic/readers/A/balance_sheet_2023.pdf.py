import json, re, sys, os
import pdfplumber
SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/stress/corpus/balance_sheet_2023.pdf"
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "balance_sheet_2023.pdf.json")
AMT = re.compile(r"^(.*?)\s+(\(?)\$?([\d,]+\.\d{2})\)?$")

def cents(neg, s):
    v = int(s.replace(",", "").replace(".", ""))
    return -v if neg else v

records, controls, flags = [], {}, []
lines = []
with pdfplumber.open(SRC) as pdf:
    for pi, pg in enumerate(pdf.pages, 1):
        for ln in (pg.extract_text() or "").splitlines():
            lines.append((pi, ln.strip()))
if not any(l for _, l in lines):
    out = {"doc": os.path.basename(SRC), "status": "cannot_extract", "doc_type": "balance_sheet",
           "records": [], "controls": {}, "flags": [{"code": "no_text_layer", "detail": "no extractable text"}]}
else:
    section = None
    ctrl_map = {"TOTAL ASSETS": "total_assets_cents", "TOTAL LIABILITIES": "total_liabilities_cents",
                "TOTAL EQUITY": "total_equity_cents",
                "TOTAL LIABILITIES AND EQUITY": "total_liabilities_and_equity_cents"}
    subtotals = []
    stack = []  # open headings: [name, running_sum]
    def add(v):
        for g in stack: g[1] += v
    for pi, ln in lines:
        up = ln.upper()
        if up == "ASSETS": section = "assets"; stack.append([ln, 0]); continue
        if up == "LIABILITIES": section = "liabilities"; stack.append([ln, 0]); continue
        if up == "EQUITY": section = "equity"; stack.append([ln, 0]); continue
        m = AMT.match(ln)
        if not m:
            if section is not None and not ln.startswith("Accrual Basis"):
                stack.append([ln, 0])
            continue
        label, neg, num = m.group(1).strip(), m.group(2) == "(", m.group(3)
        val = cents(neg, num)
        if label.upper().startswith("TOTAL"):
            name = label[5:].strip()
            idx = next((i for i in range(len(stack)-1, -1, -1) if stack[i][0].upper() == name.upper()), None)
            if idx is None:
                flags.append({"code": "unmatched_total", "detail": f"page {pi}: '{label}' has no matching heading"})
            else:
                comp = stack[idx][1]
                if comp != val:
                    flags.append({"code": "subtotal_mismatch", "detail": f"page {pi}: '{label}' printed {val} cents, sum of lines {comp} cents, diff {val-comp}"})
                del stack[idx:]
            key = ctrl_map.get(label.upper())
            if key: controls[key] = val
            else: subtotals.append({"label": label, "amount_cents": val, "page": pi})
            continue
        if section is None:
            flags.append({"code": "value_outside_section", "detail": f"page {pi}: {ln}"}); continue
        records.append({"section": section, "label": label, "amount_cents": val})
        add(val)
    for k in ctrl_map.values():
        controls.setdefault(k, None)
    for k, sec in [("total_assets_cents", "assets"), ("total_liabilities_cents", "liabilities"), ("total_equity_cents", "equity")]:
        ssum = sum(r["amount_cents"] for r in records if r["section"] == sec)
        if controls[k] is not None and ssum != controls[k]:
            flags.append({"code": "section_total_mismatch", "detail": f"{sec}: printed {controls[k]}, sum of leaves {ssum}, diff {controls[k]-ssum}"})
    ta, tl, te, tle = (controls[k] for k in ["total_assets_cents", "total_liabilities_cents", "total_equity_cents", "total_liabilities_and_equity_cents"])
    if None not in (tl, te, tle) and tl + te != tle:
        flags.append({"code": "l_plus_e_mismatch", "detail": f"L {tl} + E {te} = {tl+te} vs printed {tle}, diff {tle-tl-te}"})
    if None not in (ta, tle) and ta != tle:
        flags.append({"code": "balance_sheet_out_of_balance", "detail": f"assets {ta} vs L+E {tle}, diff {ta-tle}"})
    out = {"doc": os.path.basename(SRC), "status": "extracted", "doc_type": "balance_sheet",
           "records": records, "controls": controls, "flags": flags}
json.dump(out, open(OUT, "w"), indent=2)
