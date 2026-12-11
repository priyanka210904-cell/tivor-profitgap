"""Recipe: account ledger (vendor/AP ledger) in a .docx, tables + stray paragraph rows."""
import json, re, sys, os
from datetime import datetime
import docx
from docx.table import Table
from docx.text.paragraph import Paragraph

SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/stress/corpus/ap_ledger_coastal_packaging_2023.docx"
OUT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(OUT_DIR, "ap_ledger_coastal_packaging_2023.docx.json")
if len(sys.argv) > 1:
    OUT = sys.argv[1]

APPLY_CORRECTIONS = True  # see flags; set False to emit purely as-printed values

def cents(s):
    s = (s or "").strip()
    if not s:
        return 0
    m = re.fullmatch(r"\(?-?\$?([\d,]+)\.(\d{2})\)?", s)
    if not m:
        raise ValueError(f"bad amount {s!r}")
    v = int(m.group(1).replace(",", "")) * 100 + int(m.group(2))
    return -v if s.startswith("(") or s.startswith("-") else v

def bal(s):
    s = (s or "").strip()
    if not s:
        return None
    m = re.fullmatch(r"([\d,]+\.\d{2})\s*(Cr|Dr)", s)
    v = cents(m.group(1))
    return v if m.group(2) == "Cr" else -v   # Cr side positive

def iso(d, flags, where):
    try:
        return datetime.strptime(d.strip(), "%m/%d/%Y").strftime("%Y-%m-%d")
    except ValueError:
        flags.append({"code": "invalid_date", "detail": f"{where}: {d!r}"})
        return None

d = docx.Document(SRC)
flags, records, rows = [], [], []   # rows: list of (kind, data, where)
opening = closing_printed = None
tot_dr = tot_cr = None
tcount = 0
for el in d.element.body.iterchildren():
    tag = el.tag.split("}")[1]
    if tag == "tbl":
        tcount += 1
        t = Table(el, d)
        for ri, r in enumerate(t.rows):
            cells = [c.text for c in r.cells]
            where = f"table {tcount} row {ri+1}"
            if cells[0].strip() == "Date":
                continue
            rows.append(("row", cells, where))
    elif tag == "p":
        txt = Paragraph(el, d).text.strip()
        if not txt:
            continue
        m = re.fullmatch(r"(\d{2}/\d{2}/\d{4})\s+(\S+-\d+)\s+((?:By|To)\s.+?)\s+([\d,]+\.\d{2})", txt)
        if m:
            dt, ref, desc, amt = m.groups()
            if desc.startswith("By"):
                cells = [dt, ref, desc, "", amt, ""]
            else:
                cells = [dt, ref, desc, amt, "", ""]
            rows.append(("para", cells, f"paragraph after table {tcount}: {txt!r}"))
            continue
        m = re.search(r"Closing Balance as on (\S+)\s*:\s*([\d,]+\.\d{2}\s*(?:Cr|Dr))", txt)
        if m:
            closing_printed = bal(m.group(2))
            continue

running = None
prev_balance = None
for kind, cells, where in rows:
    dt, ref, part, dr, cr, b = [c.strip() for c in cells]
    pl = part.lower()
    if pl == "opening balance":
        opening = bal(b); running = opening; prev_balance = opening
        continue
    if pl in ("balance c/f", "balance b/f"):
        if bal(b) != running:
            flags.append({"code": "carry_forward_mismatch", "detail": f"{where}: {part} {b} vs running {running}"})
        continue
    if pl == "total":
        tot_dr, tot_cr = cents(dr), cents(cr)
        continue
    # split rows that contain multiple transactions (newline-separated)
    parts = [x.split("\n") for x in (dt, ref, part)]
    n = len(parts[0])
    if n > 1:
        txs = []
        for i in range(n):
            desc = parts[2][i]
            is_cr = desc.startswith("By")
            # assign the amount cells by side: 'To' lines -> debit column, 'By' lines -> credit column
            txs.append([parts[0][i], parts[1][i], desc, "" if is_cr else dr, cr if is_cr else "", ""])
        txs[-1][5] = b
        flags.append({"code": "merged_row_split", "detail": f"{where}: one table row holds {n} transactions ({' | '.join(parts[1])}); split by line, debit {dr} assigned to the 'To' line and credit {cr} to the 'By' line; printed balance {b} belongs to the last line"})
    else:
        txs = [[dt, ref, part, dr, cr, b]]
    if kind == "para":
        flags.append({"code": "row_outside_table", "detail": f"{where}: transaction printed as a plain paragraph between tables, no balance printed; included as {'credit' if txs[0][4] else 'debit'} based on 'By'/'To' prefix"})
    for tdt, tref, tdesc, tdr, tcr, tb in txs:
        rec = {"date": iso(tdt, flags, where), "ref": tref or None, "description": tdesc,
               "debit_cents": cents(tdr), "credit_cents": cents(tcr)}
        if rec["debit_cents"] and rec["credit_cents"]:
            pb = bal(tb)
            implied = pb - running if pb is not None else None
            note = f"{where} {tref}: both Debit {tdr} and Credit {tcr} printed; printed balance moves {running} -> {pb} (net {implied} cents, Cr+)"
            if APPLY_CORRECTIONS and implied == rec["credit_cents"] and tdesc.startswith("By"):
                rec["debit_cents"] = 0
                note += "; balance and 'By Purchase' narration show credit only, so the debit amount was treated as a stray duplicate and set to 0"
            flags.append({"code": "debit_and_credit_on_same_row", "detail": note})
        running = running + rec["credit_cents"] - rec["debit_cents"]
        pb = bal(tb)
        if pb is not None and pb != running:
            flags.append({"code": "running_balance_mismatch", "detail": f"{where} {tref}: printed {pb}, computed {running}, diff {pb-running}"})
        records.append(rec)

out = {
    "doc": os.path.basename(SRC),
    "status": "extracted",
    "doc_type": "account_ledger",
    "records": records,
    "controls": {
        "balance_side_positive": "Cr",
        "opening_balance_cents": opening,
        "closing_balance_cents": closing_printed,
        "total_debit_cents": tot_dr,
        "total_credit_cents": tot_cr,
    },
    "flags": flags,
}
# consistency checks (reported as flags, never forced)
sd = sum(r["debit_cents"] for r in records); sc = sum(r["credit_cents"] for r in records)
for f in flags:
    if f["code"] == "debit_and_credit_on_same_row" and tot_dr is not None:
        f["detail"] += f"; printed Total debit {tot_dr} equals record debits {'with' if sd == tot_dr else 'NOT with'} that debit excluded (sum now {sd})"
if tot_dr is not None and sd != tot_dr:
    flags.append({"code": "total_debit_mismatch", "detail": f"sum of record debits {sd} vs printed Total debit {tot_dr}, diff {sd-tot_dr}"})
if tot_cr is not None and sc != tot_cr:
    flags.append({"code": "total_credit_mismatch", "detail": f"sum of record credits {sc} vs printed Total credit {tot_cr}, diff {sc-tot_cr}"})
if opening + sc - sd != closing_printed:
    flags.append({"code": "closing_balance_mismatch", "detail": f"opening {opening} + credits {sc} - debits {sd} = {opening+sc-sd} vs printed closing {closing_printed}, diff {opening+sc-sd-closing_printed}"})
if running != closing_printed:
    flags.append({"code": "running_vs_closing", "detail": f"last running {running} vs printed closing {closing_printed}"})
json.dump(out, open(OUT, "w"), indent=2)
print(f"records={len(records)} debits={sd} credits={sc} flags={len(flags)}")
