"""Recipe: Taylor Devices FY2024 annual report -> primary financial statements JSON (SCHEMA_US)."""
import json, re, sys, datetime, os
import pdfplumber
import pymupdf

SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/ustest/corpus/taylor_devices_FY2024_annual_report.pdf"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "taylor_devices_FY2024_annual_report.pdf.json")
if len(sys.argv) > 1:
    OUT = sys.argv[1]

NUM = re.compile(r"^\(?-?\d{1,3}(,\d{3})*(\.\d+)?\)?$")
MONTHS = {m: i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August",
                                      "September", "October", "November", "December"], 1)}
flags = []

def to_cents(tok, scale=1):
    neg = tok.startswith("(") or tok.startswith("-")
    t = tok.strip("()").replace(",", "").lstrip("-")
    v = int(round(float(t) * 100)) * scale
    return -v if neg else v

def find_page(pdf, title):
    for i, p in enumerate(pdf.pages):
        t = p.extract_text() or ""
        if title in t and "Notes to Consolidated" not in t:
            return i
    raise RuntimeError("page not found: " + title)

def lines_of(page, tol=4):
    ws = sorted(page.extract_words(), key=lambda w: (w["top"], w["x0"]))
    lines = []
    for w in ws:
        if lines and abs(w["top"] - lines[-1][0]) <= tol:
            lines[-1][1].append(w)
        else:
            lines.append([w["top"], [w]])
    return [(t, sorted(ws_, key=lambda w: w["x1"])) for t, ws_ in lines]

def parse_statement(page, statement):
    text = page.extract_text()
    scale_m = re.search(r"in (thousands|millions)", text, re.I)
    scale = {"thousands": 1000, "millions": 1000000}.get(scale_m.group(1).lower(), 1) if scale_m else 1
    scale_name = scale_m.group(1).lower() if scale_m else "units"
    lns = lines_of(page)
    # header: line containing month + two years
    hdr = None
    for t, ws in lns:
        txt = " ".join(w["text"] for w in ws)
        m = re.search(r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2}),", txt)
        yrs = [w for w in ws if re.fullmatch(r"(19|20)\d\d", w["text"])]
        if m and len(yrs) >= 2:
            hdr = (t, m, yrs)
            break
    t0, m, yrs = hdr
    month, day = MONTHS[m.group(1)], int(m.group(2))
    cols = []
    for y in yrs:
        cols.append({"year": int(y["text"]), "x1": y["x1"]})
    # Column anchor: right edge of numbers. Header year boxes may be wide (bad boxes), so calibrate from
    # numeric tokens: cluster x1 of numeric tokens right of x=330.
    # Column anchor: right edge of numbers. Some text layers stretch word boxes (tab-justified), so calibrate
    # from "narrow" numeric tokens only, and resolve stretched tokens by looking at the rendered ink.
    narrow = [w for t, ws in lns if t > t0 for w in ws
              if NUM.match(w["text"]) and w["x1"] > 330 and (w["x1"] - w["x0"]) < 80]
    xs = sorted(w["x1"] for w in narrow)
    gaps = [(xs[i + 1] - xs[i], i) for i in range(len(xs) - 1)]
    g, gi = max(gaps)
    split = (xs[gi] + xs[gi + 1]) / 2
    bands = [(min(w["x0"] for w in narrow if w["x1"] < split) - 2, max(w["x1"] for w in narrow if w["x1"] < split) + 2),
             (min(w["x0"] for w in narrow if w["x1"] >= split) - 2, max(w["x1"] for w in narrow if w["x1"] >= split) + 2)]
    zoom = 3
    pix = pymupdf.open(SRC)[page.page_number - 1].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csGRAY)
    def ink(x0, x1, y0, y1):
        n = 0
        for y in range(int(y0 * zoom), int(y1 * zoom)):
            row = y * pix.stride
            for x in range(int(x0 * zoom), int(x1 * zoom)):
                if pix.samples[row + x] < 128:
                    n += 1
        return n
    cols.sort(key=lambda c: c["x1"])
    left, right = cols[0], cols[1]
    periods = {}
    for c in cols:
        end = datetime.date(c["year"], month, day)
        start = (datetime.date(c["year"] - 1, month, day) + datetime.timedelta(days=1)) if statement != "balance_sheet" else None
        periods[c["year"]] = (end.isoformat(), start.isoformat() if start else None)
    recs = []
    pending_label = ""
    for t, ws in lns:
        if t <= t0 + 2:
            continue
        nums = [w for w in ws if NUM.match(w["text"]) and w["x1"] > 330]
        lab_words = sorted([w for w in ws if w not in nums and w["text"] not in ("$", "S")], key=lambda w: w["x0"])
        while lab_words and lab_words[-1]["text"] in ("-", "\u2013", "\u2014"):
            lab_words.pop()  # nil dash in an amount column, not part of the caption
        label = " ".join(w["text"] for w in lab_words).strip()
        if label.startswith("See notes"):
            break
        if not nums:
            # possible wrapped label start (ends with comma)
            if label.endswith(","):
                pending_label = label + " "
            else:
                pending_label = ""
            continue
        if pending_label:
            label = pending_label + label
            pending_label = ""
        for w in nums:
            if (w["x1"] - w["x0"]) < 80 or len(nums) == 2:
                c = left if w["x1"] < split else right
                if len(nums) == 2:
                    c = left if w is min(nums, key=lambda q: q["x1"]) else right
            else:
                il = ink(bands[0][0], bands[0][1], w["top"], w["bottom"])
                ir = ink(bands[1][0], bands[1][1], w["top"], w["bottom"])
                c = left if il > ir else right
                guess = left if w["x1"] < split else right
                if max(il, ir) < 3 * max(1, min(il, ir)):
                    flags.append({"code": "column_ambiguous", "detail": "p%d '%s' %s: ink %d vs %d" % (page.page_number, label, w["text"], il, ir)})
                if c is not guess:
                    flags.append({"code": "column_resolved_by_render", "detail": "p%d '%s' %s: text-layer box is stretched (x0=%.0f,x1=%.0f) and suggests the %d column; rendered ink (%d vs %d) places it in the %d column." % (page.page_number, label, w["text"], w["x0"], w["x1"], guess["year"], il, ir, c["year"])})
            pe, ps = periods[c["year"]]
            recs.append({"statement": statement, "label": label, "period_end": pe, "period_start": ps,
                         "value_cents": to_cents(w["text"], scale), "_top": t, "_raw": w["text"]})
    return recs, scale_name, periods

def main():
    pdf = pdfplumber.open(SRC)
    out_recs = []
    scales = set()
    pages = {"balance_sheet": "Consolidated Balance Sheets", "income_statement": "Consolidated Statements of Income",
             "cash_flow": "Consolidated Statements of Cash Flows"}
    allp = {}
    for st, title in pages.items():
        pi = find_page(pdf, title)
        recs, sc, periods = parse_statement(pdf.pages[pi], st)
        scales.add(sc)
        allp[st] = periods
        for r in recs:
            r["_page"] = pi + 1
        out_recs += recs

    # Name unlabeled balance-sheet lines from their position in the statement
    bs = [r for r in out_recs if r["statement"] == "balance_sheet"]
    unl = sorted({r["_top"] for r in bs if r["label"] == ""})
    names = {}
    if unl:
        names[unl[0]] = "[unlabeled total: total assets]"
        names[unl[-1]] = "[unlabeled total: total liabilities and stockholders' equity]"
        for t in unl[1:-1]:
            names[t] = "[unlabeled subtotal: common stock + paid-in capital + retained earnings]"
        for r in bs:
            if r["label"] == "" and r["_top"] in names:
                r["label"] = names[r["_top"]]
        flags.append({"code": "unlabeled_total_rows", "detail": "Balance sheet prints %d rows of amounts with no caption (total assets, an equity subtotal before treasury stock, total liabilities and equity); labels in brackets were assigned from position." % len(unl)})

    # EPS lines are per-share, not money in scale; keep as cents per share
    def get(st, lab_re, pe):
        for r in out_recs:
            if r["statement"] == st and re.search(lab_re, r["label"], re.I) and r["period_end"] == pe:
                return r["value_cents"]
        return None

    controls = {"balance_sheet": {}, "income_statement": {}, "cash_flow": {}}
    for pe, _ in allp["balance_sheet"].values():
        tl = get("balance_sheet", r"^Total liabilities$", pe)
        controls["balance_sheet"][pe] = {
            "total_assets": get("balance_sheet", r"unlabeled total: total assets", pe),
            "total_liabilities": tl,
            "total_equity": get("balance_sheet", r"^Total stockholders' equity", pe),
            "total_liabilities_and_equity": get("balance_sheet", r"unlabeled total: total liabilities and", pe),
        }
    for pe, _ in allp["income_statement"].values():
        controls["income_statement"][pe] = {
            "revenue": get("income_statement", r"^Sales, net", pe),
            "net_income": get("income_statement", r"^Net income", pe),
            "eps_basic": get("income_statement", r"^Basic earnings per", pe),
            "eps_diluted": get("income_statement", r"^Diluted earnings per", pe),
        }
    for pe, _ in allp["cash_flow"].values():
        controls["cash_flow"][pe] = {
            "net_cash_operating": get("cash_flow", r"^Net operating activities", pe),
            "net_cash_investing": get("cash_flow", r"^Net investing activities", pe),
            "net_cash_financing": get("cash_flow", r"^Net financing activities", pe),
            "net_change_in_cash": get("cash_flow", r"^Net change in cash", pe),
            "cash_beginning": get("cash_flow", r"beginning", pe),
            "cash_ending": get("cash_flow", r"ending", pe),
        }
    flags.append({"code": "total_liabilities_not_printed", "detail": "No 'Total liabilities' line is printed; only 'Total current liabilities' (the company reports no non-current liabilities). total_liabilities control left null."})
    flags.append({"code": "dash_cells_omitted", "detail": "Cells printed as '-' (nil) are not emitted as records."})
    flags.append({"code": "period_start_derived", "detail": "period_start for income/cash-flow columns derived as the day after the prior fiscal year end (statements say 'For the years ended May 31')."})
    flags.append({"code": "eps_units", "detail": "EPS records/controls are cents per share as printed (e.g. 2.68 -> 268), not scaled by the statement scale."})

    records = [{k: v for k, v in r.items() if not k.startswith("_")} for r in out_recs]
    doc = {"doc": os.path.basename(SRC), "status": "extracted", "doc_type": "financial_statements",
           "scale_printed": scales.pop() if len(scales) == 1 else "mixed",
           "records": records, "controls": controls, "flags": flags}
    json.dump(doc, open(OUT, "w"), indent=1)
    return doc, out_recs

if __name__ == "__main__":
    doc, raw = main()
    print(len(doc["records"]), "records ->", OUT)
