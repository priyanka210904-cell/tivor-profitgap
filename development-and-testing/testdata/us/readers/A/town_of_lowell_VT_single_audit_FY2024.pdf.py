"""Recipe: SEFA (Schedule 2) from Town of Lowell VT single audit FY2024.
Locates the SEFA page by its title, reads words with positions, assigns columns by x."""
import json, re, sys, os
import pymupdf

SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/ustest/corpus/town_of_lowell_VT_single_audit_FY2024.pdf"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "town_of_lowell_VT_single_audit_FY2024.pdf.json")
if len(sys.argv) > 1: OUT = sys.argv[1]

def cents(s):
    s = s.replace("$", "").replace(",", "").strip()
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    v = int(round(float(s) * 100))
    return -v if neg else v

doc = pymupdf.open(SRC)
pages = [i for i, p in enumerate(doc) if "SCHEDULE OF EXPENDITURES OF FEDERAL AWARDS" in p.get_text()]
flags = []
if len(pages) != 1:
    flags.append({"code": "sefa_page_count", "detail": f"SEFA title found on pages {pages}"})
pg = doc[pages[0]]
text = pg.get_text()
scale = "thousands" if "in thousands" in text.lower() else "units"
mult = 1000 if scale == "thousands" else 1

words = pg.get_text("words")
# header row: find column x positions from header words
sub_hdr = [w for w in words if w[4] == "Subrecipients"][0]
def hx(word):  # header-band words only (title also contains "Expenditures")
    return [w for w in words if w[4] == word and sub_hdr[1] - 30 <= w[1] <= sub_hdr[1] + 2]
hdr_y = sub_hdr[1]
x_aln = [w for w in hx("Listing")][0][0] - 40
x_ptid = [w for w in hx("Pass-through")][0][0] - 40
x_sub = [w for w in hx("Subrecipients")][0][0] - 15
x_tot = [w for w in hx("Expenditures")][0][0] - 15
body_end = min(w[1] for w in words if w[4] == "Note" and w[1] > hdr_y)

lines = {}
for w in words:
    if w[1] <= hdr_y + 5 or w[1] >= body_end: continue
    key = round(w[3])
    k = next((k for k in lines if abs(k - key) <= 2), key)
    lines.setdefault(k, []).append(w)

rows = []
for y in sorted(lines):
    ws = sorted(lines[y], key=lambda w: w[0])
    lab = " ".join(w[4] for w in ws if w[0] < x_aln).strip()
    aln = " ".join(w[4] for w in ws if x_aln <= w[0] < x_ptid).strip()
    ptid = " ".join(w[4] for w in ws if x_ptid <= w[0] < x_sub).strip()
    sub = "".join(w[4] for w in ws if x_sub <= w[0] < x_tot and w[4] != "$")
    tot = "".join(w[4] for w in ws if w[0] >= x_tot and w[4] != "$")
    rows.append(dict(y=y, x=ws[0][0], label=re.sub(r"\s+", " ", lab), aln=aln, ptid=ptid, sub=sub, tot=tot))

records, subtotals = [], {}
agency = pass_through = None
pt_open = False
total = None
pending = []
for r in rows:
    L = r["label"]
    if L.startswith("Total Federal Awards"):
        total = cents(r["tot"]) * mult
        subrecip_total = cents(r["sub"]) * mult if r["sub"] else None
        continue
    if L.startswith("Total "):
        subtotals[L] = cents(r["tot"]) * mult
        continue
    if r["aln"]:
        prog = " ".join(pending + [L]).strip()
        pending = []
        records.append({"aln": r["aln"], "program": prog, "federal_agency": agency,
                        "pass_through": pass_through,
                        "pass_through_entity_identifying_number": r["ptid"] or None,
                        "passed_to_subrecipients_cents": cents(r["sub"]) * mult if r["sub"] else None,
                        "amount_cents": cents(r["tot"]) * mult})
        pt_open = False
        continue
    if r["tot"] or r["sub"]:
        flags.append({"code": "unparsed_amount_row", "detail": str(r)}); continue
    if r["x"] < 55:  # agency heading at left margin
        agency, pass_through, pt_open, pending = L, None, False, []
    elif L.lower().startswith("pass through"):
        pass_through = re.sub(r"^pass through\s+(the\s+)?", "", L, flags=re.I); pt_open = True
    elif L.lower().startswith("direct"):
        pass_through = None; pt_open = False
    elif pt_open and r["x"] < 67 - 0.5:  # indented continuation of pass-through name
        pass_through += " - " + L
    else:
        pt_open = False; pending.append(L)

# ---- identity checks (computed, never forced) ----
checks = {}
rec_sum = sum(r["amount_cents"] for r in records)
checks["sum_award_lines_eq_total"] = rec_sum == total
if rec_sum != total:
    flags.append({"code": "total_mismatch", "detail": f"sum of lines {rec_sum} vs printed total {total}, diff {rec_sum - total}"})
for lab, v in subtotals.items():
    ag = lab[len("Total "):]
    s_ = sum(r["amount_cents"] for r in records if r["federal_agency"] == ag)
    checks[f"agency_lines_eq_{lab}"] = s_ == v
    if s_ != v:
        flags.append({"code": "subtotal_mismatch", "detail": f"{lab}: lines {s_} vs printed {v}"})
checks["sum_agency_subtotals_eq_total"] = sum(subtotals.values()) == total
sub_sum = sum(r["passed_to_subrecipients_cents"] or 0 for r in records)
checks["subrecipient_lines_eq_total"] = sub_sum == subrecip_total
# cross-references elsewhere in the report (context only)
full = "\n".join(p.get_text() for p in doc)
m = re.search(r"\nMajor Programs:[^\n]*\n.*?CFDA.*?(?<![\d.])(\d{2}\.\d{3})(?![\d])", full, re.S)
if m:
    checks["major_program_aln_on_sefa"] = m.group(1) in [r["aln"] for r in records]
for r in records:
    if r["aln"] == "21.019":
        amt = f"{r['amount_cents'] // 100:,}"
        if re.search(r"ARPA Reserve Expenses\s*\(" + re.escape(amt) + r"\)", full):
            flags.append({"code": "aln_title_doubt", "detail": f"Line printed as ALN 21.019 'COVID 19-Coronavirus Relief Fund' ({amt}) equals 'ARPA Reserve Expenses ({amt})' in the budgetary schedule; ARPA SLFRF is normally ALN 21.027. Kept as printed."})
flags.append({"code": "scope", "detail": "Only Schedule 2 (SEFA) extracted per client instruction; 'Pass through to Subrecipients' column kept as an extra field (all 0)."})

out = {"doc": os.path.basename(SRC), "status": "extracted", "doc_type": "sefa",
       "scale_printed": scale, "records": records,
       "controls": {"total_federal_expenditures_cents": total,
                    "total_passed_to_subrecipients_cents": subrecip_total,
                    "subtotals_cents": subtotals,
                    "source_page_index": pages[0], "identity_checks": checks, "printed_page": "(34)" if "(34)" in text else None},
       "flags": flags}
json.dump(out, open(OUT, "w"), indent=1)
print(OUT, len(records))
