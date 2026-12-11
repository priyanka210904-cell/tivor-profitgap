import json, re, sys, os
import pdfplumber
SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/stress/corpus/balance_sheet_2023.pdf"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "balance_sheet_2023.pdf.json")
AMT = re.compile(r"^(.*?)\s+(\(?\$?-?[\d,]+\.\d{2}\)?)$")

def cents(s):
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()").replace("$", "").replace(",", "")
    if s.startswith("-"):
        neg = not neg; s = s[1:]
    w, f = s.split(".")
    v = int(w) * 100 + int(f)
    return -v if neg else v

records, controls, flags = [], {}, []
subtotals = []
groups = {}
section = None
with pdfplumber.open(SRC) as pdf:
    lines = []
    for pi, pg in enumerate(pdf.pages, 1):
        for ln in (pg.extract_text() or "").splitlines():
            lines.append((pi, ln.strip()))
if not any(l for _, l in lines):
    out = {"doc": os.path.basename(SRC), "status": "cannot_extract", "doc_type": "balance_sheet",
           "records": [], "controls": {}, "flags": [{"code": "no_text_layer", "detail": "no extractable text"}]}
else:
    for pi, ln in lines:
        u = ln.upper()
        if u == "ASSETS": section = "assets"; continue
        if u == "LIABILITIES AND EQUITY" or u == "LIABILITIES": section = "liabilities"; continue
        if u == "EQUITY": section = "equity"; continue
        m = AMT.match(ln)
        if not m:
            if section is not None:
                groups[ln.upper()] = len(records)  # heading opens a group at this record index
            continue
        label, amt = m.group(1).strip(), cents(m.group(2))
        if u.startswith("TOTAL LIABILITIES AND EQUITY"):
            controls["total_liabilities_and_equity_cents"] = amt
        elif u.startswith("TOTAL ASSETS"):
            controls["total_assets_cents"] = amt
        elif u.startswith("TOTAL LIABILITIES"):
            controls["total_liabilities_cents"] = amt
        elif u.startswith("TOTAL EQUITY"):
            controls["total_equity_cents"] = amt
        elif u.startswith("TOTAL "):
            subtotals.append({"section": section, "label": label, "amount_cents": amt, "page": pi})
            name = label.upper()[len("TOTAL "):]
            if name in groups:
                calc = sum(r["amount_cents"] for r in records[groups[name]:])
                if calc != amt:
                    flags.append({"code": "subtotal_mismatch", "detail": f"p{pi} '{label}': printed {amt}, leaf sum {calc}, diff {amt-calc}"})
            else:
                flags.append({"code": "subtotal_unverified", "detail": f"p{pi} '{label}': no matching heading"})
        else:
            if section is None:
                flags.append({"code": "amount_outside_section", "detail": f"p{pi}: {ln}"})
            records.append({"section": section, "label": label, "amount_cents": amt})
    for k in ["total_assets_cents", "total_liabilities_cents", "total_equity_cents", "total_liabilities_and_equity_cents"]:
        if k not in controls:
            controls[k] = None
            flags.append({"code": "missing_printed_total", "detail": k})
    def sec(k): return sum(r["amount_cents"] for r in records if r["section"] == k)
    for k, key in [("assets", "total_assets_cents"), ("liabilities", "total_liabilities_cents"), ("equity", "total_equity_cents")]:
        if controls[key] is not None and sec(k) != controls[key]:
            flags.append({"code": "section_total_mismatch", "detail": f"{k}: printed {controls[key]}, leaf sum {sec(k)}, diff {controls[key]-sec(k)}"})
    if None not in controls.values():
        le = controls["total_liabilities_cents"] + controls["total_equity_cents"]
        if le != controls["total_liabilities_and_equity_cents"]:
            flags.append({"code": "l_plus_e_mismatch", "detail": f"L+E {le} vs printed {controls['total_liabilities_and_equity_cents']}"})
        if controls["total_assets_cents"] != controls["total_liabilities_and_equity_cents"]:
            flags.append({"code": "balance_sheet_out_of_balance", "detail": f"assets {controls['total_assets_cents']} vs L+E {controls['total_liabilities_and_equity_cents']}, diff {controls['total_assets_cents']-controls['total_liabilities_and_equity_cents']}"})
    out = {"doc": os.path.basename(SRC), "status": "extracted", "doc_type": "balance_sheet",
           "records": records, "controls": controls, "flags": flags}
    if "--checks" in sys.argv:
        print(json.dumps(subtotals, indent=1))
json.dump(out, open(sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else OUT, "w"), indent=2)
