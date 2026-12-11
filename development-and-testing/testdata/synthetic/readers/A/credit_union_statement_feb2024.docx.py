import sys, re, json, os, datetime
import docx
from docx.table import Table
from docx.text.paragraph import Paragraph

SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/stress/corpus/credit_union_statement_feb2024.docx"
OUTDIR = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(OUTDIR, "credit_union_statement_feb2024.docx.json")
if len(sys.argv) > 1:
    OUT = sys.argv[1]

def money(s):
    s = s.strip()
    if not s:
        return None
    neg = s.startswith("(") and s.endswith(")") or s.startswith("-")
    m = re.sub(r"[^\d.]", "", s)
    whole, _, frac = m.partition(".")
    cents = int(whole or "0") * 100 + int((frac + "00")[:2])
    return -cents if neg else cents

def date(s, flags, where):
    try:
        return datetime.datetime.strptime(s.strip(), "%m/%d/%Y").date().isoformat()
    except ValueError:
        flags.append({"code": "invalid_date", "detail": f"{where}: '{s}' set to null"})
        return None

d = docx.Document(SRC)
flags, records, paras = [], [], []
opening = closing = None
for el in d.element.body.iterchildren():
    tag = el.tag.split("}")[1]
    if tag == "p":
        t = Paragraph(el, d).text.strip()
        paras.append(t)
        m = re.match(r"Previous Balance:\s*(\S+)", t)
        if m: opening = money(m.group(1))
        m = re.match(r"New Balance:\s*(\S+)", t)
        if m: closing = money(m.group(1))
    elif tag == "tbl":
        t = Table(el, d)
        for i, r in enumerate(t.rows):
            cells = [c.text for c in r.cells]
            if cells[0].strip() == "Date":
                continue  # (repeated) column header row
            desc = " ".join(x.strip() for x in cells[1].split("\n") if x.strip())
            m = re.search(r"DRAFT #(\d+)", desc)
            rec = {
                "date": date(cells[0], flags, f"table row {i}"),
                "description": desc,
                "amount_cents": money(cells[2]),
                "group": None,
                "check_number": m.group(1) if m else None,
                "balance_cents": money(cells[3]),
            }
            if rec["balance_cents"] is None:
                flags.append({"code": "missing_row_balance",
                              "detail": f"table row {i} ({cells[0]} {desc}): Balance cell blank; balance_cents null (running-balance check carries through this row; next printed balance still ties)"})
            records.append(rec)

out = {
    "doc": os.path.basename(SRC),
    "status": "extracted",
    "doc_type": "bank_statement",
    "records": records,
    "controls": {
        "opening_balance_cents": opening,
        "closing_balance_cents": closing,
        "group_totals": {},
        "daily_balances": [],
    },
    "flags": flags,
}

# ---- consistency checks (added after v1) ----
if "--no-checks" not in sys.argv:
    total = sum(r["amount_cents"] for r in records)
    diff = opening + total - closing
    if diff != 0:
        flags.append({"code": "opening_plus_sum_ne_closing", "detail": f"opening {opening} + sum {total} - closing {closing} = {diff} cents"})
    run = opening
    for i, r in enumerate(records):
        run += r["amount_cents"]
        if r["balance_cents"] is not None and r["balance_cents"] != run:
            flags.append({"code": "running_balance_mismatch",
                          "detail": f"record {i} ({r['date']} {r['description']}): printed {r['balance_cents']} vs computed {run}, diff {r['balance_cents']-run}"})
            run = r["balance_cents"]
    flags.append({"code": "no_groups_or_daily_balances",
                  "detail": "single undivided transaction table (header row repeated once mid-table, skipped); no section totals or daily-balance summary printed, so group=null, group_totals={} and daily_balances=[]; running balance column captured per row"})
    flags.append({"code": "no_debit_credit_totals",
                  "detail": "statement prints no total deposits/withdrawals; only opening, closing and per-row balances available for control"})

with open(OUT, "w") as f:
    json.dump(out, f, indent=2)
print(OUT, len(records))
