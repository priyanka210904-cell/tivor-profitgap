import json, re, sys, os
import docx
from docx.table import Table
from docx.text.paragraph import Paragraph

SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/stress/corpus/credit_union_statement_feb2024.docx"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "credit_union_statement_feb2024.docx.json")
if len(sys.argv) > 1:
    OUT = sys.argv[1]

def cents(s):
    s = s.strip()
    if not s:
        return None
    neg = s.startswith("(") and s.endswith(")")
    s2 = s.strip("()").replace("$", "").replace(",", "").strip()
    if s2.startswith("-"):
        neg = not neg; s2 = s2[1:]
    m = re.fullmatch(r"(\d+)\.(\d{2})", s2)
    if not m:
        raise ValueError("bad amount %r" % s)
    v = int(m.group(1)) * 100 + int(m.group(2))
    return -v if neg else v

def iso(d):
    import datetime
    m = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", d.strip())
    if not m:
        return None
    try:
        return datetime.date(int(m.group(3)), int(m.group(1)), int(m.group(2))).isoformat()
    except ValueError:
        return None

d = docx.Document(SRC)
records, flags = [], []
paras = []
opening = closing = None
row_no = 0
for el in d.element.body.iterchildren():
    tag = el.tag.split('}')[1]
    if tag == 'p':
        t = Paragraph(el, d).text
        paras.append(t)
        m = re.match(r"\s*Previous Balance:\s*(\S+)", t)
        if m: opening = cents(m.group(1))
        m = re.match(r"\s*New Balance:\s*(\S+)", t)
        if m: closing = cents(m.group(1))
    elif tag == 'tbl':
        t = Table(el, d)
        for r in t.rows:
            cells = [c.text for c in r.cells]
            row_no += 1
            if cells[0].strip() == "Date":
                continue
            date = iso(cells[0])
            if date is None:
                flags.append({"code": "invalid_date", "detail": f"table row {row_no}: {cells[0]!r}"})
            desc = " ".join(x.strip() for x in cells[1].split("\n") if x.strip())
            amt = cents(cells[2])
            bal = cents(cells[3])
            chk = None
            m = re.match(r"SHARE DRAFT DRAFT #(\d+)", desc)
            if m: chk = m.group(1)
            if bal is None:
                flags.append({"code": "missing_row_balance", "detail": f"table row {row_no} ({cells[0]} {desc}): balance cell blank; balance_cents set null"})
            records.append({"date": date, "description": desc, "amount_cents": amt, "group": None,
                            "check_number": chk, "balance_cents": bal})

# ---- consistency checks ----
run = opening
for i, rec in enumerate(records):
    run += rec["amount_cents"]
    if rec["balance_cents"] is not None and rec["balance_cents"] != run:
        flags.append({"code": "running_balance_mismatch",
                      "detail": f"record {i+1} ({rec['date']} {rec['description']}): printed {rec['balance_cents']} vs computed {run}, diff {rec['balance_cents']-run}"})
        run = rec["balance_cents"]
total = sum(r["amount_cents"] for r in records)
if opening is not None and closing is not None and opening + total != closing:
    flags.append({"code": "closing_mismatch", "detail": f"opening {opening} + sum {total} = {opening+total} vs printed closing {closing}, diff {closing-(opening+total)}"})
if records and closing is not None and records[-1]["balance_cents"] != closing:
    flags.append({"code": "last_row_balance_vs_closing", "detail": f"last row balance {records[-1]['balance_cents']} vs New Balance {closing}"})
flags.append({"code": "no_groups_printed", "detail": "Transactions are in one Date/Description/Amount/Balance table with no section groupings or section totals; group=null, group_totals={}."})
flags.append({"code": "no_daily_balance_summary", "detail": "No separate end-of-day balance table printed; daily_balances=[] (per-row running balances are in records.balance_cents)."})
flags.append({"code": "check_number_scope", "detail": "check_number set only for SHARE DRAFT rows (draft #). Mobile check deposit numbers (MOBILE CHECK DEP #...) are deposit references and kept in description only."})
flags.append({"code": "repeated_header_skipped", "detail": "Table header row 'Date/Description/Amount/Balance' repeated mid-table (page-break style); skipped, not a transaction."})
for t in paras:
    if re.search(r"Dividends Paid YTD", t):
        flags.append({"code": "value_outside_table", "detail": f"Footer line not used as a control: {t!r}"})

out = {"doc": os.path.basename(SRC), "status": "extracted", "doc_type": "bank_statement",
       "records": records,
       "controls": {"opening_balance_cents": opening, "closing_balance_cents": closing,
                    "group_totals": {}, "daily_balances": []},
       "flags": flags}
with open(OUT, "w") as f:
    json.dump(out, f, indent=2)
print(len(records), opening, closing, total)
for fl in flags: print(fl)
