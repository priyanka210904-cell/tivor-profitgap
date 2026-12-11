"""Recipe: Crown Crafts FY2024 annual report -> primary financial statements JSON (SCHEMA_US financial_statements)."""
import json, re, sys, datetime as dt
import pdfplumber, pymupdf

BASE = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/ustest"
SRC = f"{BASE}/corpus/crown_crafts_FY2024_annual_report.pdf"
OUT = sys.argv[1] if len(sys.argv) > 1 else f"{BASE}/readers/B/crown_crafts_FY2024_annual_report.pdf.json"
DOC = "crown_crafts_FY2024_annual_report.pdf"

MONTHS = {m: i for i, m in enumerate(["JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", "JULY", "AUGUST",
                                       "SEPTEMBER", "OCTOBER", "NOVEMBER", "DECEMBER"], 1)}
TITLES = {"balance_sheet": "CONSOLIDATED BALANCE SHEETS",
          "income_statement": "CONSOLIDATED STATEMENTS OF INCOME",
          "cash_flow": "CONSOLIDATED STATEMENTS OF CASH FLOWS"}
SCALES = {"thousands": 1000, "millions": 1000000, "units": 1}
flags = []


def parse_date(s):
    m = re.match(r"([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})", s.strip())
    return dt.date(int(m.group(3)), MONTHS[m.group(1).upper()], int(m.group(2)))


pdf = pdfplumber.open(SRC)
mu = pymupdf.open(SRC)
full_text = " ".join(p.get_text() for p in mu)

# locate statement pages: title appears in the page header block (first lines)
pages = {}
for i, p in enumerate(pdf.pages):
    head = [l.strip().upper() for l in (p.extract_text() or "").splitlines()[:4]]
    for st, title in TITLES.items():
        if title in head and st not in pages:
            pages[st] = i

# fiscal period length, from the printed "52-week period ended <date>" language
period_weeks = {}
for m in re.finditer(r"(\d{2})-week\s+period\s+ended\s+([A-Z][a-z]+\s+\d{1,2},\s*\d{4})", full_text):
    period_weeks[parse_date(m.group(2))] = int(m.group(1))

NUM = r"\(?\s*-?[\d,]*\.?\d+\s*\)?|-"
VAL_RE = re.compile(r"(\$\s*)?(\(\s*[\d,]*\.?\d+\s*\)|[\d,]*\.?\d+|-)(?=\s|$)")


def to_num(tok):
    tok = tok.replace("$", "").replace(" ", "")
    if tok == "-":
        return 0
    neg = tok.startswith("(") and tok.endswith(")")
    tok = tok.strip("()").replace(",", "")
    v = float(tok) if "." in tok else int(tok)
    return -v if neg else v


records = []
controls = {"balance_sheet": {}, "income_statement": {}, "cash_flow": {}}
scale_seen = set()
excluded = []
supplemental = set()

for st, pi in pages.items():
    page = pdf.pages[pi]
    lines = (page.extract_text() or "").splitlines()
    header = " ".join(lines[:6])
    sm = re.search(r"amounts in (thousands|millions)", header, re.I)
    scale_name = sm.group(1).lower() if sm else "units"
    scale_seen.add(scale_name)
    mult = SCALES[scale_name]
    # column periods
    if st == "balance_sheet":
        hdr = next(l for l in lines if re.search(r"[A-Z][a-z]+ \d{1,2}, \d{4}\s+[A-Z][a-z]+ \d{1,2}, \d{4}", l))
        ends = [parse_date(x) for x in re.findall(r"[A-Z][a-z]+ \d{1,2}, \d{4}", hdr)]
        starts = [None] * len(ends)
    else:
        tm = re.search(r"ENDED\s+([A-Z]+\s+\d{1,2},\s*\d{4})\s+AND\s+([A-Z]+\s+\d{1,2},\s*\d{4})", header)
        ends = [parse_date(tm.group(1).title()), parse_date(tm.group(2).title())]
        yrs = next(l for l in lines if re.fullmatch(r"\s*\d{4}\s+\d{4}\s*", l))
        assert [int(y) for y in yrs.split()] == [e.year for e in ends], "column year header mismatch"
        starts = []
        for e in ends:
            w = period_weeks.get(e)
            if w is None:
                starts.append(None)
                flags.append({"code": "period_start_unknown", "detail": f"{st} {e}: no printed period length"})
            else:
                starts.append(e - dt.timedelta(days=7 * w - 1))
    ncol = len(ends)

    prefix = ""
    section = None
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if "See notes" in line:
            break
        if not re.search(r"\.{3,}", line):
            # header / continuation line
            if line.isupper() or line.endswith(":") or line in TITLES.values():
                prefix = ""
                if line.endswith(":"):
                    section = line.rstrip(":")
                continue
            if re.fullmatch(r"[\d\s]+", line) or re.search(r"amounts in|FISCAL YEARS|MARCH|APRIL", line) and line.isupper():
                continue
            if re.fullmatch(r"(\s*[A-Z][a-z]+ \d{1,2}, \d{4}){2}", line):
                continue
            if re.fullmatch(r"F-\d+", line) or re.match(r"\(amounts in", line, re.I):
                continue
            prefix = (prefix + " " + line).strip()
            continue
        m = re.match(r"^(.*?)\s*\.{2,}[\.\s]*(.*)$", line)
        label, rest = m.group(1).strip(), m.group(2).strip()
        if prefix:
            label = (prefix + " " + label).strip()
            prefix = ""
        toks = [t.group(0) for t in re.finditer(r"\$|\(\s*[\d,]*\.?\d+\s*\)|\([\d,]+\s*\)|[\d,]*\.?\d+|-", rest.replace(" )", ")"))]
        toks = [t for t in toks if t != "$"]
        if len(toks) != ncol:
            raise SystemExit(f"column count mismatch on {st}: {line!r} -> {toks}")
        vals = [to_num(t) for t in toks]
        is_eps = label.lower().startswith("earnings per share")
        is_shares = section and "shares outstanding" in section.lower()
        if is_shares and not is_eps:
            excluded.append(f"{label} ({section})")
            continue
        for v, e, s in zip(vals, ends, starts):
            if is_eps:
                cents = int(round(v * 100))
            else:
                cents = int(round(v * mult * 100))
            records.append({"statement": st, "label": label, "period_end": e.isoformat(),
                            "period_start": s.isoformat() if s else None, "value_cents": cents})
            if section and re.search(r"supplemental|noncash", section, re.I):
                supplemental.add(label)


def find(st, pattern, e):
    hits = [r for r in records if r["statement"] == st and r["period_end"] == e and re.search(pattern, r["label"], re.I)]
    return hits[0]["value_cents"] if hits else None


for st in controls:
    for e in sorted({r["period_end"] for r in records if r["statement"] == st}, reverse=True):
        if st == "balance_sheet":
            tl = None
            tcl, tncl = find(st, r"^Total current liabilities", e), find(st, r"^Total non-current liabilities", e)
            controls[st][e] = {"total_assets": find(st, r"^Total Assets$", e),
                               "total_liabilities": tl,
                               "total_equity": find(st, r"^Total shareholders' equity", e),
                               "total_liabilities_and_equity": find(st, r"^Total Liabilities and Shareholders' Equity", e)}
        elif st == "income_statement":
            eps = find(st, r"Earnings per share", e)
            controls[st][e] = {"revenue": find(st, r"^Net sales", e), "net_income": find(st, r"^Net income", e),
                               "eps_basic": eps, "eps_diluted": eps}
        else:
            controls[st][e] = {"net_cash_operating": find(st, r"^Net cash provided by operating", e),
                               "net_cash_investing": find(st, r"^Net cash used in investing", e),
                               "net_cash_financing": find(st, r"^Net cash \(used in\) provided by financing", e),
                               "net_change_in_cash": find(st, r"^Net \(decrease\) increase in cash", e),
                               "cash_beginning": find(st, r"at beginning of period", e),
                               "cash_ending": find(st, r"at end of period", e)}

flags.append({"code": "total_liabilities_not_printed",
              "detail": "Balance sheet prints Total current liabilities and Total non-current liabilities but no total liabilities line; control left null."})
flags.append({"code": "eps_single_line", "detail": "Income statement prints one line 'Earnings per share - basic and diluted'; used for both eps_basic and eps_diluted (cents per share, not scaled)."})
if excluded:
    flags.append({"code": "share_counts_excluded", "detail": "Weighted average share counts (thousands of shares, not money) excluded: " + "; ".join(excluded)})
flags.append({"code": "dash_as_zero", "detail": "Cells printed as '-' stored as 0."})
flags.append({"code": "period_start_derived", "detail": "period_start derived from printed '52-week period ended' text in Note 1 (end minus 363 days)."})
flags.append({"code": "supplemental_cf_included", "detail": "Supplemental/noncash lines printed on the cash flow statement face are included as records but are not part of the cash reconciliation: " + "; ".join(sorted(supplemental))})

out = {"doc": DOC, "status": "extracted", "doc_type": "financial_statements",
       "scale_printed": scale_seen.pop() if len(scale_seen) == 1 else "mixed",
       "records": records, "controls": controls, "flags": flags,
       "source_pages": {k: v + 1 for k, v in pages.items()}}
json.dump(out, open(OUT, "w"), indent=1)
print(len(records), "records ->", OUT)
