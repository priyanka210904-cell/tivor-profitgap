"""Recipe: Taylor Devices FY2024 annual report -> primary financial statements JSON (schema US)."""
import json, re, sys, datetime
import pymupdf

SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/ustest/corpus/taylor_devices_FY2024_annual_report.pdf"
OUT = sys.argv[1] if len(sys.argv) > 1 else SRC.replace("/corpus/", "/readers/B/").replace(".pdf", ".pdf.json")

NUM_RE = re.compile(r"^\$?\s*(\(?-?[\d,]+(?:\.\d+)?\)?)\s*\$?$")
YEAR_RE = re.compile(r"^(?:.*\s)?(20\d\d)$")

TITLES = {
    "balance_sheet": "Consolidated Balance Sheets",
    "income_statement": "Consolidated Statements of Income",
    "cash_flow": "Consolidated Statements of Cash Flows",
}

flags = []


def find_pages(doc):
    pages = {}
    for i, p in enumerate(doc):
        head = p.get_text()[:400]
        for st, t in TITLES.items():
            if t in head and "Notes to" not in head and st not in pages:
                pages[st] = i
    return pages


def parse_num(t):
    m = NUM_RE.match(t.strip())
    if not m:
        return None
    s = m.group(1)
    neg = s.startswith("(") or s.startswith("-")
    s = s.strip("()-").replace(",", "")
    return s, neg


def spans_of(page):
    out = []
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            for s in l["spans"]:
                t = s["text"].strip()
                if not t:
                    continue
                out.append({"t": t, "x0": s["bbox"][0], "x1": s["bbox"][2], "y": s["bbox"][3],
                            "bold": bool(s["flags"] & 16) or "Bold" in s["font"]})
    return out


def extract_statement(page, st):
    spans = spans_of(page)
    # period end month/day from header text
    text = page.get_text()
    md = re.search(r"May\s+31", text)
    month, day = (5, 31) if md else (None, None)
    if not md:
        flags.append({"code": "period_header_unparsed", "detail": f"{st}: could not read 'May 31' header"})
    hdr = [s for s in spans if s["y"] < 160 and re.search(r"\b20\d\d$", s["t"])]
    years = []
    for s in hdr:
        y = int(re.search(r"(20\d\d)$", s["t"]).group(1))
        years.append({"year": y, "x0": s["x0"], "bold": s["bold"], "y": s["y"]})
    years = sorted({y["year"]: y for y in years}.values(), key=lambda d: -d["year"])
    data_top = max(y["y"] for y in years) + 3
    # Column assignment rule. If the newest-year header is bold and the other is not,
    # the newest column's figures are set in bold (cash-flow page has an unreliable
    # x-position text layer, so font weight is used); otherwise use x position.
    use_bold = years[0]["bold"] and not years[1]["bold"]
    split_x = (max(y["x0"] for y in years) + min(y["x0"] for y in years)) / 2 + 15
    numbers, labels = [], []
    for s in spans:
        if s["y"] <= data_top:
            continue
        if s["t"] in ("$",) or s["t"].startswith("See notes"):
            continue
        pn = parse_num(s["t"])
        if pn is not None and (s["x0"] > 300 or s["x1"] > 330 or use_bold):
            # exclude digits embedded in labels (e.g. "(Note 2)") -- labels contain letters so parse_num fails
            if use_bold:
                col = 0 if s["bold"] else 1
            else:
                col = 0 if s["x0"] < split_x else 1
            numbers.append({"raw": s["t"], "val": pn, "y": s["y"], "col": col})
        elif s["t"] == "-" :
            continue  # printed dash (nil) -- no amount
        else:
            labels.append(s)
    # cluster label spans into lines
    labels.sort(key=lambda s: (s["y"], s["x0"]))
    lines = []
    for s in labels:
        if lines and abs(lines[-1]["y"] - s["y"]) <= 2.5:
            lines[-1]["parts"].append(s)
        else:
            lines.append({"y": s["y"], "parts": [s]})
    for ln in lines:
        ln["text"] = " ".join(p["t"] for p in sorted(ln["parts"], key=lambda p: p["x0"]))
        ln["x0"] = min(p["x0"] for p in ln["parts"])
        ln["nums"] = {}
    unlabeled = []
    for n in numbers:
        best = min(lines, key=lambda ln: abs(ln["y"] - n["y"])) if lines else None
        if best is not None and abs(best["y"] - n["y"]) <= 4:
            if n["col"] in best["nums"]:
                flags.append({"code": "duplicate_cell", "detail": f"{st}: '{best['text']}' col {n['col']} has {best['nums'][n['col']]['raw']} and {n['raw']}"})
            best["nums"][n["col"]] = n
        else:
            # unlabeled total line: group by y
            for u in unlabeled:
                if abs(u["y"] - n["y"]) <= 2.5:
                    u["nums"][n["col"]] = n
                    break
            else:
                unlabeled.append({"y": n["y"], "text": None, "nums": {n["col"]: n}, "x0": None})
    rows = sorted(lines + unlabeled, key=lambda r: r["y"])
    # join wrapped labels: label-only line followed by a line starting lowercase
    for i in range(1, len(rows)):
        r, p = rows[i], rows[i - 1]
        if r["text"] and p["text"] and not p["nums"] and r["text"][0].islower():
            r["text"] = p["text"] + " " + r["text"]
            p["joined"] = True
    # walk rows with section headings
    recs, section = [], None
    out_rows = []
    for r in rows:
        if r.get("joined"):
            continue
        if not r["nums"]:
            section = r["text"].rstrip(":")
            continue
        label = r["text"]
        if label is None:
            label = "[unlabeled total line]"
        out_rows.append((section, label, r))
        reset_after = label.startswith("Total ") or re.match(r"Net \w+ activities$", label)
        for col, n in sorted(r["nums"].items()):
            yr = years[col]["year"]
            pe = datetime.date(yr, month, day)
            ps = None if st == "balance_sheet" else (datetime.date(yr - 1, month, day) + datetime.timedelta(days=1)).isoformat()
            digits, neg = n["val"]
            if "." in digits:  # per-share amount (dollars.cents) -> cents
                d, c = digits.split(".")
                cents = int(d) * 100 + int(c.ljust(2, "0")[:2])
            else:
                cents = int(digits) * 100
            if neg:
                cents = -cents
            recs.append({"statement": st, "section": section, "label": label, "period_end": pe.isoformat(),
                         "period_start": ps, "value_cents": cents, "printed": n["raw"], "page": page.number + 1})
        if len(r["nums"]) < 2:
            missing = [years[c]["year"] for c in (0, 1) if c not in r["nums"]]
            flags.append({"code": "blank_or_dash_cell", "detail": f"{st} (pdf page {page.number+1}): '{label}' has no printed amount for FY{missing[0]} (shown as '-' or blank in the PDF); no record emitted"})
        if reset_after:
            section = None
    return recs, years


def main():
    doc = pymupdf.open(SRC)
    pages = find_pages(doc)
    all_recs, scale = [], "units"
    for st in ("balance_sheet", "income_statement", "cash_flow"):
        if st not in pages:
            flags.append({"code": "statement_missing", "detail": st})
            continue
        t = doc[pages[st]].get_text().lower()
        if "in thousands" in t or "in millions" in t:
            scale = "mixed"
            flags.append({"code": "scale", "detail": f"{st} prints a scale; not handled"})
        recs, _ = extract_statement(doc[pages[st]], st)
        all_recs.extend(recs)
    flags.append({"code": "scale_assumed_units", "detail": "No '(in thousands)' or similar caption on the statements; amounts printed in whole dollars with $ signs, treated as units."})

    def get(st, pe, pred):
        for r in all_recs:
            if r["statement"] == st and r["period_end"] == pe and pred(r):
                return r["value_cents"]
        return None

    controls = {}
    pes = sorted({r["period_end"] for r in all_recs}, reverse=True)
    for pe in pes:
        bs = [r for r in all_recs if r["statement"] == "balance_sheet" and r["period_end"] == pe]
        unl = [r for r in bs if r["label"] == "[unlabeled total line]"]
        # total assets = unlabeled total line in the Assets part (section before Liabilities heading)
        labs = [r["label"] for r in bs]
        i_tcl = labs.index("Total current liabilities") if "Total current liabilities" in labs else len(bs)
        # first unlabeled ruled total above the liabilities block = total assets; last unlabeled line after equity = total L&E
        ta = next((r["value_cents"] for r in bs[:i_tcl] if r["label"] == "[unlabeled total line]"), None)
        tail = [r for r in bs[i_tcl:] if r["label"] == "[unlabeled total line]"]
        tle = tail[-1]["value_cents"] if tail and bs[-1]["label"] == "[unlabeled total line]" else None
        controls[pe] = {
            "balance_sheet": {
                "total_assets": ta,
                "total_liabilities": get("balance_sheet", pe, lambda r: r["label"].lower() == "total liabilities"),
                "total_equity": get("balance_sheet", pe, lambda r: r["label"].lower().startswith("total stockholders")),
                "total_liabilities_and_equity": tle,
            },
            "income_statement": {
                "revenue": get("income_statement", pe, lambda r: r["label"].lower().startswith("sales")),
                "net_income": get("income_statement", pe, lambda r: r["label"].lower() == "net income"),
                "eps_basic": get("income_statement", pe, lambda r: r["label"].lower().startswith("basic earnings per")),
                "eps_diluted": get("income_statement", pe, lambda r: r["label"].lower().startswith("diluted earnings per")),
            },
            "cash_flow": {
                "net_cash_operating": get("cash_flow", pe, lambda r: r["label"].lower() == "net operating activities"),
                "net_cash_investing": get("cash_flow", pe, lambda r: r["label"].lower() == "net investing activities"),
                "net_cash_financing": get("cash_flow", pe, lambda r: r["label"].lower() == "net financing activities"),
                "net_change_in_cash": get("cash_flow", pe, lambda r: r["label"].lower().startswith("net change in cash")),
                "cash_beginning": get("cash_flow", pe, lambda r: r["label"].lower().endswith("beginning")),
                "cash_ending": get("cash_flow", pe, lambda r: r["label"].lower().endswith("ending")),
            },
        }
    flags.append({"code": "total_liabilities_not_printed", "detail": "Balance sheet prints only 'Total current liabilities' (no non-current liabilities lines and no 'Total liabilities' line); control total_liabilities set to null."})
    flags.append({"code": "unlabeled_totals", "detail": "Balance sheet prints total assets, total liabilities and stockholders' equity, and the equity subtotal before treasury stock as unlabeled ruled lines; recorded with label '[unlabeled total line]'."})
    out = {"doc": SRC.split("/")[-1], "status": "extracted", "doc_type": "financial_statements",
           "scale_printed": scale, "records": all_recs, "controls": controls, "flags": flags}
    json.dump(out, open(OUT, "w"), indent=1)
    print(len(all_recs), "records ->", OUT)


if __name__ == "__main__":
    main()
