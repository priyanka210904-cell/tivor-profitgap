"""Recipe: Espey FY2024 10-K (docx) -> primary financial statements JSON (SCHEMA_US financial_statements)."""
import json, re, sys, datetime
from decimal import Decimal
import docx
from docx.table import Table
from docx.text.paragraph import Paragraph

BASE = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/ustest"
SRC = BASE + "/corpus/espey_FY2024_10K_converted.docx"
OUT = BASE + "/readers/B/espey_FY2024_10K_converted.docx.json"
V1_OUT = sys.argv[1] if len(sys.argv) > 1 else None

STATEMENTS = {  # heading text (exact paragraph) -> statement key
    "balance sheets": "balance_sheet",
    "statements of comprehensive income": "income_statement",
    "statements of cash flows": "cash_flow",
}
MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july",
                                      "august", "september", "october", "november", "december"], 1)}

d = docx.Document(SRC)
flags = []

# scale: look for any printed scale statement
full_text = "\n".join(p.text for p in d.paragraphs)
scale_printed = "units"
mult = 100  # dollars -> cents
if re.search(r"in thousands", full_text, re.I):
    flags.append({"code": "scale_check", "detail": "'in thousands' appears somewhere in document; statements treated per their own headings"})

# walk body, find heading + date line + table
found = {}
recent = []
for el in d.element.body.iterchildren():
    tag = el.tag.split('}')[1]
    if tag == 'p':
        t = Paragraph(el, d).text.strip()
        if t:
            recent.append(t)
            recent = recent[-6:]
    elif tag == 'tbl':
        for i, t in enumerate(recent):
            key = STATEMENTS.get(t.lower())
            if key and key not in found:
                found[key] = (Table(el, d), recent[i + 1:])
                break
        recent = []

NUM = re.compile(r"\(?\$?\s*[\d,]+(?:\.\d+)?\s*\)?|—|–")


def unique_cells(row):
    seen, out = set(), []
    for c in row.cells:
        if id(c._tc) in seen:
            continue
        seen.add(id(c._tc))
        out.append(c.text.strip())
    return out


def parse_num(tok):
    tok = tok.replace("$", "").replace(" ", "")
    if tok in ("—", "–"):
        return Decimal(0)
    neg = tok.startswith("(") or tok.endswith(")")
    v = Decimal(tok.strip("()").replace(",", ""))
    return -v if neg else v


def row_values(cells):
    rest = " ".join(cells[1:])
    rest = re.sub(r"\s+\)", ")", rest)
    toks = [m.group(0) for m in NUM.finditer(rest) if m.group(0).strip() not in ("", "$")]
    return [parse_num(t) for t in toks]


def period_ends(date_lines, years):
    """Statement date line e.g. 'June 30, 2024 and 2023' or 'Years Ended June 30, 2024 and 2023'."""
    for dl in date_lines:
        m = re.search(r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})", dl, re.I)
        if m:
            mon, day = MONTHS[m.group(1).lower()], int(m.group(2))
            return {y: datetime.date(int(y), mon, day) for y in years}, dl
    raise RuntimeError("no date line")


records, controls = [], {"balance_sheet": {}, "income_statement": {}, "cash_flow": {}}
for key in ["balance_sheet", "income_statement", "cash_flow"]:
    if key not in found:
        flags.append({"code": "statement_missing", "detail": key})
        continue
    tbl, date_lines = found[key]
    rows = [unique_cells(r) for r in tbl.rows]
    years = [c for c in rows[0] if re.fullmatch(r"\d{4}", c)]
    pe_map, dl = period_ends(date_lines, years)
    periods = []
    for y in years:
        pe = pe_map[y]
        ps = None
        if key != "balance_sheet":
            if not re.search(r"years? ended", dl, re.I):
                flags.append({"code": "period_length_assumed", "detail": f"{key}: '{dl}' not explicitly annual"})
            ps = (pe.replace(year=pe.year - 1) + datetime.timedelta(days=1))
        periods.append((pe, ps))
    section = None
    prev_label = ""
    pending_wrap = None  # value-less caption row directly above (e.g. 'Common stock, par value ...')
    for cells in rows[1:]:
        label = cells[0] if cells else ""
        vals = row_values(cells)
        if not vals:
            if label:
                section = label
            pending_wrap = label if label.lower().startswith("common stock") else None
            continue
        if pending_wrap and label:
            flags.append({"code": "wrapped_label_joined", "detail": f"{key}: caption '{pending_wrap}' joined with following line"})
            label = pending_wrap + "; " + label
        pending_wrap = None
        if len(vals) != len(periods):
            flags.append({"code": "row_value_count", "detail": f"{key} '{label}': {len(vals)} values for {len(periods)} periods; row skipped"})
            continue
        is_per_share = key == "income_statement" and section is not None and section.lower().startswith("net income per share")
        is_shares = key == "income_statement" and section is not None and "number of shares" in section.lower()
        if is_shares:
            continue  # share counts are not money
        out_label = label
        if not label:
            out_label = "[unlabeled subtotal]"
            flags.append({"code": "unlabeled_row", "detail": f"{key}: unlabeled subtotal row (after '{prev_label}') kept with placeholder label"})
        if is_per_share and label:
            out_label = f"{section} {label}"
        for (pe, ps), v in zip(periods, vals):
            if is_per_share:
                cents = int((v * 100).to_integral_value())
            else:
                cents = int((v * mult).to_integral_value())
            records.append({"statement": key, "label": out_label, "period_end": pe.isoformat(),
                            "period_start": ps.isoformat() if ps else None, "value_cents": cents})
        if label:
            prev_label = label

if any(r["label"] == "Income taxes paid" for r in records):
    flags.append({"code": "supplemental_cf", "detail": "Cash flow 'Supplemental Schedule' line 'Income taxes paid' included as printed on the statement; not part of the cash identity"})
if any(r["statement"] == "income_statement" for r in records):
    flags.append({"code": "per_share_in_records", "detail": "EPS lines (Net income per share: Basic/Diluted) stored as cents per share in value_cents; weighted-average share counts excluded (not money)"})
    flags.append({"code": "comprehensive_income", "detail": "Income statement is a Statement of Comprehensive Income; OCI lines (unrealized gain/loss, total comprehensive income) included as printed"})


def get(stmt, pe, *labels):
    for lab in labels:
        for r in records:
            if r["statement"] == stmt and r["period_end"] == pe and r["label"].lower() == lab.lower():
                return r["value_cents"]
    return None


pes = sorted({r["period_end"] for r in records}, reverse=True)
for pe in pes:
    controls["balance_sheet"][pe] = {
        "total_assets": get("balance_sheet", pe, "Total assets"),
        "total_liabilities": get("balance_sheet", pe, "Total liabilities"),
        "total_equity": get("balance_sheet", pe, "Total stockholders' equity"),
        "total_liabilities_and_equity": get("balance_sheet", pe, "Total liabilities and stockholders' equity"),
    }
    controls["income_statement"][pe] = {
        "revenue": get("income_statement", pe, "Net sales"),
        "net_income": get("income_statement", pe, "Net income"),
        "eps_basic": get("income_statement", pe, "Net income per share: Basic"),
        "eps_diluted": get("income_statement", pe, "Net income per share: Diluted"),
    }
    controls["cash_flow"][pe] = {
        "net_cash_operating": get("cash_flow", pe, "Net cash provided by operating activities", "Net cash used in operating activities"),
        "net_cash_investing": get("cash_flow", pe, "Net cash used in investing activities", "Net cash provided by investing activities"),
        "net_cash_financing": get("cash_flow", pe, "Net cash used in financing activities", "Net cash provided by financing activities"),
        "net_change_in_cash": get("cash_flow", pe, "Increase (decrease) in cash and cash equivalents"),
        "cash_beginning": get("cash_flow", pe, "Cash and cash equivalents, beginning of the year"),
        "cash_ending": get("cash_flow", pe, "Cash and cash equivalents, end of the year"),
    }

if V1_OUT:
    with open(V1_OUT, "w") as f:
        json.dump({"doc": "espey_FY2024_10K_converted.docx", "status": "extracted", "doc_type": "financial_statements",
                   "scale_printed": scale_printed, "records": records, "controls": controls, "flags": flags}, f, indent=1)

# ---- identity checks (computed from extracted records; reported, never forced) ----
checks = []


def chk(name, a, b):
    ok = a is not None and b is not None and a == b
    checks.append({"check": name, "lhs": a, "rhs": b, "ties": ok})
    if not ok:
        flags.append({"code": "identity_mismatch", "detail": f"{name}: {a} vs {b} (diff {None if a is None or b is None else a - b})"})


def s(stmt, pe, labels):
    vals = [get(stmt, pe, l) for l in labels]
    return None if None in vals else sum(vals)


for pe in pes:
    b = controls["balance_sheet"][pe]
    chk(f"BS {pe} assets = L+E total", b["total_assets"], b["total_liabilities_and_equity"])
    chk(f"BS {pe} L + E = L&E", (b["total_liabilities"] or 0) + (b["total_equity"] or 0), b["total_liabilities_and_equity"])
    chk(f"BS {pe} inventories", s("balance_sheet", pe, ["Raw materials", "Work-in-process", "Costs related to contracts in process"]), get("balance_sheet", pe, "Total inventories"))
    chk(f"BS {pe} current assets", s("balance_sheet", pe, ["Cash and cash equivalents", "Investment securities", "Trade accounts receivable, less allowance for credit losses of $3,000", "Income tax receivable", "Total inventories", "Deferred tax asset", "Prepaid expenses and other current assets"]), get("balance_sheet", pe, "Total current assets"))
    chk(f"BS {pe} total assets", s("balance_sheet", pe, ["Total current assets", "Property, plant and equipment, net"]), b["total_assets"])
    chk(f"BS {pe} current liabilities", s("balance_sheet", pe, ["Accounts payable", "Salaries and wages", "Vacation", "Other", "Payroll and other taxes withheld", "Contract liabilities", "Income taxes payable"]), get("balance_sheet", pe, "Total current liabilities"))
    chk(f"BS {pe} total liabilities", s("balance_sheet", pe, ["Total current liabilities", "Deferred tax liabilities"]), b["total_liabilities"])
    eq_lines = [r for r in records if r["statement"] == "balance_sheet" and r["period_end"] == pe]
    labs = [r["label"] for r in eq_lines]
    i0 = labs.index("Total liabilities") + 1
    i_sub = labs.index("[unlabeled subtotal]")
    chk(f"BS {pe} equity subtotal", sum(r["value_cents"] for r in eq_lines[i0:i_sub]), eq_lines[i_sub]["value_cents"])
    chk(f"BS {pe} total equity", sum(r["value_cents"] for r in eq_lines[i_sub:labs.index("Total stockholders' equity")]), b["total_equity"])
    # income
    chk(f"IS {pe} gross profit", s("income_statement", pe, ["Net sales"]) - s("income_statement", pe, ["Cost of sales"]), get("income_statement", pe, "Gross profit"))
    chk(f"IS {pe} operating income", get("income_statement", pe, "Gross profit") - get("income_statement", pe, "Selling, general and administrative expenses"), get("income_statement", pe, "Operating income"))
    chk(f"IS {pe} other income", s("income_statement", pe, ["Interest income", "Other"]), get("income_statement", pe, "Total other income"))
    chk(f"IS {pe} pretax", s("income_statement", pe, ["Operating income", "Total other income"]), get("income_statement", pe, "Income before provision for income taxes"))
    chk(f"IS {pe} net income", get("income_statement", pe, "Income before provision for income taxes") - get("income_statement", pe, "Provision for income taxes"), get("income_statement", pe, "Net income"))
    chk(f"IS {pe} comprehensive income", s("income_statement", pe, ["Net income", "Unrealized gain (loss) on investment securities"]), get("income_statement", pe, "Total comprehensive income"))
    # cash flow
    cf = [r for r in records if r["statement"] == "cash_flow" and r["period_end"] == pe]
    cl = [r["label"] for r in cf]
    iop = cl.index("Net cash provided by operating activities")
    chk(f"CF {pe} operating sum", sum(r["value_cents"] for r in cf[:iop]), cf[iop]["value_cents"])
    iinv = cl.index("Net cash used in investing activities")
    chk(f"CF {pe} investing sum", sum(r["value_cents"] for r in cf[iop + 1:iinv]), cf[iinv]["value_cents"])
    ifin = cl.index("Net cash used in financing activities")
    chk(f"CF {pe} financing sum", sum(r["value_cents"] for r in cf[iinv + 1:ifin]), cf[ifin]["value_cents"])
    c = controls["cash_flow"][pe]
    chk(f"CF {pe} op+inv+fin = change", c["net_cash_operating"] + c["net_cash_investing"] + c["net_cash_financing"], c["net_change_in_cash"])
    chk(f"CF {pe} begin + change = end", c["cash_beginning"] + c["net_change_in_cash"], c["cash_ending"])
    chk(f"CF/BS {pe} ending cash = BS cash", c["cash_ending"], get("balance_sheet", pe, "Cash and cash equivalents"))
    chk(f"CF/IS {pe} net income link", get("cash_flow", pe, "Net income"), controls["income_statement"][pe]["net_income"])

# cross-period: prior-year ending cash = current beginning
if len(pes) == 2:
    chk("CF prior end cash = current begin cash", controls["cash_flow"][pes[1]]["cash_ending"], controls["cash_flow"][pes[0]]["cash_beginning"])

result = {"doc": "espey_FY2024_10K_converted.docx", "status": "extracted", "doc_type": "financial_statements",
          "scale_printed": scale_printed, "records": records,
          "controls": {**controls, "identity_checks": checks}, "flags": flags}
with open(OUT, "w") as f:
    json.dump(result, f, indent=1)
print(len(records), "records;", sum(c["ties"] for c in checks), "/", len(checks), "checks tie")
for c in checks:
    if not c["ties"]:
        print("FAIL", c)
