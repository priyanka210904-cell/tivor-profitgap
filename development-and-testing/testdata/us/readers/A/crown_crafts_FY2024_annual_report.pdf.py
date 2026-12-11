"""Recipe: Crown Crafts FY2024 annual report -> primary financial statements JSON.
Reads balance sheet, income statement, cash flow statement pages located by title.
All amounts parsed from the PDF; scale read from each statement header."""
import json, re, sys, datetime as dt
import pymupdf

SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/ustest/corpus/crown_crafts_FY2024_annual_report.pdf"
OUT_DIR = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/ustest/readers/A/"
NAME = "crown_crafts_FY2024_annual_report.pdf"
out_path = OUT_DIR + NAME + (".v1.json" if "--v1" in sys.argv else ".json")

doc = pymupdf.open(SRC)
flags = []
MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july",
                                       "august", "september", "october", "november", "december"], 1)}


def find_page(title):
    """Statement page: title on the line right after the company name (not the TOC / auditor report)."""
    for i, p in enumerate(doc):
        lines = [l.strip() for l in p.get_text().splitlines() if l.strip()]
        for j, l in enumerate(lines[:6]):
            if l.upper() == title and j > 0 and "CROWN CRAFTS" in lines[j - 1].upper():
                return i
    raise SystemExit("not found " + title)


def parse_date(s):
    m = re.match(r"([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})", s.strip())
    return dt.date(int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2)))


def scale_of(text):
    t = text.lower()
    if "in thousands" in t:
        return 1000, "thousands"
    if "in millions" in t:
        return 1000000, "millions"
    return 1, "units"


NUM = re.compile(r"^\(?-?[\d,]*\.?\d+\)?$")


def rows_of(page):
    words = page.get_text("words")
    words.sort(key=lambda w: (round((w[1] + w[3]) / 2), w[0]))
    rows = []
    for w in words:
        yc = (w[1] + w[3]) / 2
        if rows and abs(rows[-1]["y"] - yc) < 3:
            rows[-1]["w"].append(w)
        else:
            rows.append({"y": yc, "w": [w]})
    for r in rows:
        r["w"].sort(key=lambda w: w[0])
    return rows


def parse_statement(pi, stmt):
    page = doc[pi]
    text = page.get_text()
    mult, sname = scale_of(text)
    rows = rows_of(page)
    # value area starts after dot leaders; find leader right edge
    leader_x = max(w[2] for r in rows for w in r["w"] if re.fullmatch(r"\.{5,}", w[4]))
    # column headers: row with year tokens / dates above first data row
    out = []
    pending = ""
    stack = []  # [label, indent, child_indent]
    started = False
    hdr_seen = False
    prev_y = None
    for r in rows:
        txt = " ".join(w[4] for w in r["w"])
        if txt.startswith("See notes"):
            break
        if not started:
            # data begins after the column-heading row that follows the "(amounts in ...)" line
            if txt.startswith("(amounts") or txt.startswith("(Dollar amounts"):
                hdr_seen = True
            elif hdr_seen and re.search(r"\b(19|20)\d\d\b", txt) and r["w"][0][0] > leader_x - 10:
                started = True
                prev_y = r["y"]
            continue
        lab_words = [w for w in r["w"] if w[0] < leader_x and not re.fullmatch(r"\.{2,}", w[4])]
        val_words = [w for w in r["w"] if w[0] >= leader_x - 1 and w[4] != "$"]
        vals = []
        for w in val_words:
            if w[4] == ")" and vals:
                vals[-1] = (vals[-1][0] + ")", w[2])
            else:
                vals.append((w[4], w[2]))
        label = " ".join(w[4] for w in lab_words).strip()
        label = re.sub(r"\s*\.{2,}\s*", " ", label).strip()
        indent = round(lab_words[0][0]) if lab_words else 0
        if prev_y is not None and r["y"] - prev_y > 15 and not pending:
            stack = []  # blank line separates blocks
        prev_y = r["y"]
        if not vals:
            if label.endswith(":") or (label.isupper() and len(label) > 3):
                full = (pending + " " + label).strip() if pending else label
                ind = pending_indent if pending else indent
                pending = ""
                if label.isupper():
                    stack = []
                    continue
                stack = [h for h in stack if h[1] < ind]
                stack.append([full, ind, None])
            elif label:
                if not pending:
                    pending_indent = indent
                pending = (pending + " " + label).strip()
            continue
        if pending:
            label = pending + " " + label
            indent = pending_indent
            pending = ""
        if stack and stack[-1][2] is None:
            stack[-1][2] = indent
        while stack and stack[-1][2] is not None and indent < stack[-1][2]:
            stack.pop()
        section = " > ".join(h[0] for h in stack) or None
        out.append({"label": label, "section": section, "vals": vals})
    return out, mult, sname, text


def to_num(s):
    s = s.strip()
    if s in ("-", "—"):
        return 0.0
    neg = s.startswith("(") or s.startswith("-")
    v = float(s.strip("()-").replace(",", ""))
    return -v if neg else v


pages = {
    "balance_sheet": find_page("CONSOLIDATED BALANCE SHEETS"),
    "income_statement": find_page("CONSOLIDATED STATEMENTS OF INCOME"),
    "cash_flow": find_page("CONSOLIDATED STATEMENTS OF CASH FLOWS"),
}
eq_page = find_page("CONSOLIDATED STATEMENTS OF CHANGES IN SHAREHOLDERS' EQUITY")

# Period ends from balance sheet header line "MARCH 31, 2024 AND APRIL 2, 2023"
bs_text = doc[pages["balance_sheet"]].get_text()
hdr = re.search(r"([A-Z]+ \d{1,2}, \d{4}) AND ([A-Z]+ \d{1,2}, \d{4})", bs_text)
ends = [parse_date(hdr.group(1).title()), parse_date(hdr.group(2).title())]
# Income/CF header must cover the same fiscal years
for k in ("income_statement", "cash_flow"):
    t = doc[pages[k]].get_text()
    h = re.search(r"FISCAL YEARS ENDED ([A-Z]+ \d{1,2}, \d{4}) AND ([A-Z]+ \d{1,2}, \d{4})", t)
    assert [parse_date(h.group(1).title()), parse_date(h.group(2).title())] == ends, k
# Period starts: day after prior fiscal year end. Earliest prior end from equity statement opening balance.
eq_text = doc[eq_page].get_text()
opening = [parse_date(m) for m in re.findall(r"Balances\s*-\s*([A-Za-z]+ \d{1,2}, \d{4})", eq_text)]
prior_end = min(opening)
starts = [ends[1] + dt.timedelta(days=1), prior_end + dt.timedelta(days=1)]
flags.append({"code": "period_start_derived",
              "detail": f"period_start = day after prior fiscal year end; FY2023 prior end {prior_end} taken from "
                        f"equity statement opening balance date (fiscal year is 52/53 weeks)."})

records = []
scales = set()
raw = {}
for stmt, pi in pages.items():
    rows, mult, sname, text = parse_statement(pi, stmt)
    scales.add(sname)
    raw[stmt] = rows
    for row in rows:
        lab, sec, vals = row["label"], row["section"], row["vals"]
        if len(vals) != 2:
            flags.append({"code": "row_skipped", "detail": f"{stmt} p{pi+1}: '{lab}' has {len(vals)} values"})
            continue
        if stmt == "income_statement" and sec and "weighted average shares" in sec.lower():
            flags.append({"code": "share_count_excluded",
                          "detail": f"'{sec} {lab}' is a share count (thousands of shares), not money: "
                                    f"{[v[0] for v in vals]}"})
            continue
        for ci, (v, _) in enumerate(vals):
            n = to_num(v)
            if lab.lower().startswith("earnings per share"):
                cents = int(round(n * 100))  # dollars per share -> cents per share, not scaled
            else:
                cents = int(round(n * mult * 100))
            records.append({
                "statement": stmt, "label": lab, "section": sec,
                "period_end": ends[ci].isoformat(),
                "period_start": None if stmt == "balance_sheet" else starts[ci].isoformat(),
                "value_cents": cents,
                "page": pi + 1,
            })


def get(stmt, pred, pe):
    hits = [r for r in records if r["statement"] == stmt and r["period_end"] == pe and pred(r["label"].lower())]
    if len(hits) != 1:
        return None
    return hits[0]["value_cents"]


controls = {}
for pe in [e.isoformat() for e in ends]:
    c = {}
    c["total_assets"] = get("balance_sheet", lambda l: l == "total assets", pe)
    tcl = get("balance_sheet", lambda l: l == "total current liabilities", pe)
    tncl = get("balance_sheet", lambda l: l == "total non-current liabilities", pe)
    c["total_liabilities"] = None  # not printed as a single line
    c["total_equity"] = get("balance_sheet", lambda l: l == "total shareholders' equity", pe)
    c["total_liabilities_and_equity"] = get("balance_sheet", lambda l: l.startswith("total liabilities and"), pe)
    c["revenue"] = get("income_statement", lambda l: l == "net sales", pe)
    c["net_income"] = get("income_statement", lambda l: l == "net income", pe)
    eps = get("income_statement", lambda l: l.startswith("earnings per share - basic and diluted"), pe)
    c["eps_basic"] = eps
    c["eps_diluted"] = eps
    c["net_cash_operating"] = get("cash_flow", lambda l: l.startswith("net cash provided by operating"), pe)
    c["net_cash_investing"] = get("cash_flow", lambda l: l.startswith("net cash used in investing"), pe)
    c["net_cash_financing"] = get("cash_flow", lambda l: "financing activities" in l and l.startswith("net cash"), pe)
    c["net_change_in_cash"] = get("cash_flow", lambda l: "in cash and cash equivalents" in l and l.startswith("net"), pe)
    c["cash_beginning"] = get("cash_flow", lambda l: "beginning of period" in l, pe)
    c["cash_ending"] = get("cash_flow", lambda l: "end of period" in l, pe)
    controls[pe] = c

flags.append({"code": "total_liabilities_not_printed",
              "detail": "No single 'Total liabilities' line; statement prints Total current liabilities and "
                        "Total non-current liabilities separately. total_liabilities control left null."})
flags.append({"code": "eps_combined_line",
              "detail": "EPS printed once as 'Earnings per share - basic and diluted'; same value used for eps_basic "
                        "and eps_diluted. EPS value_cents is cents per share (not scaled by thousands)."})
flags.append({"code": "cash_flow_supplemental_included",
              "detail": "Cash flow page also prints 'Supplemental cash flow information' and 'Noncash activities' "
                        "lines; included as records with their section label."})

result = {"doc": NAME, "status": "extracted", "doc_type": "financial_statements",
          "scale_printed": scales.pop() if len(scales) == 1 else "mixed",
          "records": records, "controls": controls, "flags": flags}

if "--v1" not in sys.argv:
    # ---- identity checks (report only, never force) ----
    checks = []

    def chk(name, a, b):
        ok = a is not None and b is not None and a == b
        checks.append((name, ok, a, b))
        if not ok:
            flags.append({"code": "identity_mismatch",
                          "detail": f"{name}: {a} vs {b} (diff {None if a is None or b is None else a - b})"})

    def block(stmt, pe, first, last):
        """values of rows strictly between label `first` (inclusive) and `last` (exclusive) in printed order"""
        rs = [r for r in records if r["statement"] == stmt and r["period_end"] == pe]
        labs = [r["label"] for r in rs]
        i, j = labs.index(first), labs.index(last)
        return [r["value_cents"] for r in rs[i:j]]

    def v(stmt, pe, label):
        return get(stmt, lambda l: l == label.lower(), pe)

    for pe in controls:
        c = controls[pe]
        B = lambda L: v("balance_sheet", pe, L)
        tca, tcl, tncl = B("Total current assets"), B("Total current liabilities"), B("Total non-current liabilities")
        chk(f"{pe} BS total current assets = sum of lines", tca,
            sum(block("balance_sheet", pe, "Cash and cash equivalents", "Total current assets")))
        g = B("Property, plant and equipment - gross")
        chk(f"{pe} BS PP&E gross = sum", g, sum(block("balance_sheet", pe, "Vehicles", "Property, plant and equipment - gross")))
        chk(f"{pe} BS PP&E net = gross - acc dep", B("Property, plant and equipment - net"), g - B("Less accumulated depreciation"))
        fg = B("Finite-lived intangible assets - gross")
        chk(f"{pe} BS intangibles gross = sum", fg, sum(block("balance_sheet", pe, "Customer relationships", "Finite-lived intangible assets - gross")))
        chk(f"{pe} BS intangibles net = gross - acc amort", B("Finite-lived intangible assets - net"), fg - B("Less accumulated amortization"))
        tail = block("balance_sheet", pe, "Goodwill", "Total Assets")
        chk(f"{pe} BS total assets = TCA + ROU + PP&E net + intangibles net + goodwill/other", c["total_assets"],
            tca + B("Operating lease right of use assets") + B("Property, plant and equipment - net")
            + B("Finite-lived intangible assets - net") + sum(tail))
        chk(f"{pe} BS total current liabilities = sum", tcl, sum(block("balance_sheet", pe, "Accounts payable", "Total current liabilities")))
        chk(f"{pe} BS total non-current liabilities = sum", tncl, sum(block("balance_sheet", pe, "Long-term debt", "Total non-current liabilities")))
        eq_first = next(r["label"] for r in records if r["statement"] == "balance_sheet" and r["label"].startswith("Common stock"))
        chk(f"{pe} BS total equity = sum", c["total_equity"], sum(block("balance_sheet", pe, eq_first, "Total shareholders' equity")))
        chk(f"{pe} BS assets = current liab + non-current liab + equity", c["total_assets"], tcl + tncl + c["total_equity"])
        chk(f"{pe} BS total assets = total liabilities and equity", c["total_assets"], c["total_liabilities_and_equity"])
        I = lambda L: v("income_statement", pe, L)
        chk(f"{pe} IS gross profit", I("Gross profit"), I("Net sales") - I("Cost of products sold"))
        chk(f"{pe} IS income from operations", I("Income from operations"), I("Gross profit") - I("Marketing and administrative expenses"))
        chk(f"{pe} IS pretax = op income + other", I("Income before income tax expense"),
            sum(block("income_statement", pe, "Income from operations", "Income before income tax expense")))
        chk(f"{pe} IS net income = pretax - tax", c["net_income"], I("Income before income tax expense") - I("Income tax expense"))
        C = lambda L: v("cash_flow", pe, L)
        chk(f"{pe} CF net income = IS net income", C("Net income"), c["net_income"])
        chk(f"{pe} CF operating = sum", c["net_cash_operating"], sum(block("cash_flow", pe, "Net income", "Net cash provided by operating activities")))
        chk(f"{pe} CF investing = sum", c["net_cash_investing"],
            sum(block("cash_flow", pe, "Capital expenditures for property, plant and equipment", "Net cash used in investing activities")))
        chk(f"{pe} CF financing = sum", c["net_cash_financing"],
            sum(block("cash_flow", pe, "Repayments under revolving line of credit", "Net cash (used in) provided by financing activities")))
        chk(f"{pe} CF net change = op + inv + fin", c["net_change_in_cash"],
            c["net_cash_operating"] + c["net_cash_investing"] + c["net_cash_financing"])
        chk(f"{pe} CF beginning + change = ending", c["cash_ending"], c["cash_beginning"] + c["net_change_in_cash"])
        chk(f"{pe} CF ending cash = BS cash", c["cash_ending"], B("Cash and cash equivalents"))
    pes = list(controls)
    chk(f"{pes[0]} CF beginning cash = {pes[1]} BS cash", controls[pes[0]]["cash_beginning"],
        v("balance_sheet", pes[1], "Cash and cash equivalents"))
    result["identity_checks"] = [{"check": n, "ties": ok, "a": a, "b": b} for n, ok, a, b in checks]
    for n, ok, a, b in checks:
        print(("TIE " if ok else "FAIL"), n, a, b)

json.dump(result, open(out_path, "w"), indent=1)
print("records", len(records), "->", out_path)
