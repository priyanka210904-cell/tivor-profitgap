"""Recipe: SEFA (Schedule 2) from Town of Lowell VT FY2024 audit. Position-based parse."""
import json, re, sys, os
import pymupdf

SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/ustest/corpus/town_of_lowell_VT_single_audit_FY2024.pdf"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "town_of_lowell_VT_single_audit_FY2024.pdf.json")
if len(sys.argv) > 1: OUT = sys.argv[1]

doc = pymupdf.open(SRC)
page_idx = None
for i, p in enumerate(doc):
    t = p.get_text()
    if "SCHEDULE OF EXPENDITURES OF FEDERAL AWARDS" in t and re.search(r"Assistance\s+Listing", t):
        page_idx = i; break
assert page_idx is not None, "SEFA page not found"
page = doc[page_idx]
text = page.get_text()
scale = "thousands" if re.search(r"in thousands", text, re.I) else "units"
mult = 1000 if scale == "thousands" else 1

# header positions -> column boundaries
words = page.get_text("words")
y_hdr = min(w[1] for w in words if w[4] == "Subrecipients")
def hx(token):  # header-band words only
    return [w for w in words if w[4] == token and abs(w[1] - y_hdr) < 20]
x_aln = min(w[0] for w in hx("Assistance")) - 15
x_pte = min(w[0] for w in hx("Entity")) - 25
x_sub = min(w[0] for w in hx("Subrecipients")) - 20
x_tot = min(w[0] for w in hx("Expenditures")) - 20
note_y = min(w[1] for w in words if w[4] == "Note" and w[1] > y_hdr)

rows = {}
for w in words:
    if y_hdr + 5 < w[1] < note_y:
        rows.setdefault(round(w[1]), []).append(w)
lines = []
for y in sorted(rows):
    ws = sorted(rows[y], key=lambda w: w[0])
    def col(lo, hi): return " ".join(w[4] for w in ws if lo <= w[0] < hi and w[4] != "$")
    lines.append(dict(y=y, x0=ws[0][0], label=col(0, x_aln), aln=col(x_aln, x_pte),
                      pte=col(x_pte, x_sub), sub=col(x_sub, x_tot), tot=col(x_tot, 9999)))

def money(s):
    s = s.replace("$", "").replace(",", "").strip()
    if not s: return None
    neg = s.startswith("(") or s.startswith("-")
    v = int(s.strip("()-")) * 100 * mult
    return -v if neg else v

records, flags = [], []
controls = {"total_federal_expenditures_cents": None, "total_passed_to_subrecipients_cents": None,
            "agency_subtotals": {}}
agency = None; pt = None; pt_cont = False
for ln in lines:
    lab = ln["label"]
    if lab.startswith("Total Federal Awards"):
        controls["total_federal_expenditures_cents"] = money(ln["tot"])
        controls["total_passed_to_subrecipients_cents"] = money(ln["sub"])
    elif lab.startswith("Total "):
        controls["agency_subtotals"][lab[len("Total "):]] = {
            "total_federal_expenditures_cents": money(ln["tot"]),
            "passed_to_subrecipients_cents": money(ln["sub"])}
    elif re.fullmatch(r"\d{2}\.[\dA-Z]{3}", ln["aln"].strip()):
        rec = {"aln": ln["aln"], "program": lab, "federal_agency": agency,
               "pass_through": pt, "amount_cents": money(ln["tot"]),
               "other": {"pass_through_entity_identifying_number": ln["pte"] or None,
                         "passed_to_subrecipients_cents": money(ln["sub"])}}
        records.append(rec)
        pt_cont = False
    elif ln["x0"] < 55 and not ln["tot"]:
        agency = lab; pt = None; pt_cont = False
    elif re.match(r"Pass\s+Through", lab, re.I):
        pt = re.sub(r"^Pass\s+Through\s+(the\s+)?", "", lab, flags=re.I); pt_cont = True
    elif re.match(r"Direct", lab, re.I):
        pt = None; pt_cont = False
    elif pt_cont and ln["x0"] > 60:
        pt = pt + " - " + lab
    else:
        flags.append({"code": "unparsed_line", "detail": lab})

# identities
s = sum(r["amount_cents"] for r in records)
tot = controls["total_federal_expenditures_cents"]
if tot is None:
    flags.append({"code": "total_missing", "detail": "Total Federal Awards line not found"})
elif s != tot:
    flags.append({"code": "total_mismatch", "detail": f"sum of lines {s} != printed total {tot}, diff {tot-s}"})
for ag, v in controls["agency_subtotals"].items():
    ss = sum(r["amount_cents"] for r in records if r["federal_agency"] == ag)
    if ss != v["total_federal_expenditures_cents"]:
        flags.append({"code": "subtotal_mismatch", "detail": f"{ag}: lines {ss} != printed {v['total_federal_expenditures_cents']}"})
if sum(v["total_federal_expenditures_cents"] for v in controls["agency_subtotals"].values()) != tot:
    flags.append({"code": "subtotals_vs_total_mismatch", "detail": "agency subtotals do not sum to total"})

# doubts about content (detected from text, not amounts)
alltext = "\n".join(pg.get_text() for pg in doc)
m = re.search(r"ARPA Reserve Expenses\s*\n\s*\(?([\d,]+)\)?", alltext)
arpa = int(m.group(1).replace(",", "")) * 100 * mult if m else None
for r in records:
    if r["aln"] == "21.019":
        d = "21.019 (Coronavirus Relief Fund) shown as a direct Treasury program; ALN kept as printed."
        if arpa is not None and arpa == r["amount_cents"]:
            d += " Its amount equals 'ARPA Reserve Expenses' in Schedule 1, suggesting ARPA Coronavirus State and Local Fiscal Recovery Funds (ALN 21.027) may be the correct listing."
        flags.append({"code": "aln_doubt", "detail": d})
flags.append({"code": "scope", "detail": f"Only SEFA (Schedule 2, PDF page {page_idx+1}) extracted per client instruction; rest of audit report ignored. Scale: whole dollars."})
flags.append({"code": "basis", "detail": "Note B: SEFA expenditures reported on the cash basis."})

controls["identities_checked"] = {
    "lines_sum_to_total": s == tot,
    "lines_sum_to_each_agency_subtotal": not any(f["code"] == "subtotal_mismatch" for f in flags),
    "agency_subtotals_sum_to_total": not any(f["code"] == "subtotals_vs_total_mismatch" for f in flags)}
out = {"doc": os.path.basename(SRC), "status": "extracted", "doc_type": "sefa",
       "scale_printed": scale, "period_end": "2024-12-31", "records": records,
       "controls": controls, "flags": flags}
json.dump(out, open(OUT, "w"), indent=1)
print(json.dumps(out, indent=1))
