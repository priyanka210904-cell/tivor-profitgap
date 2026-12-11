import json, re, sys, os
from datetime import date
import docx
from docx.table import Table
from docx.text.paragraph import Paragraph

SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/stress/corpus/ap_ledger_coastal_packaging_2023.docx"
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "ap_ledger_coastal_packaging_2023.docx.json")
FIX_DOUBLE_POSTED = "--v1" not in sys.argv  # v1 kept rows exactly as printed

def cents(s):
    s = s.strip().replace(",", "")
    if not s: return 0
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    m = re.fullmatch(r"(\d+)\.(\d{2})", s)
    if not m: raise ValueError(s)
    v = int(m.group(1)) * 100 + int(m.group(2))
    return -v if neg else v

def bal(s):
    m = re.fullmatch(r"\s*([\d,]+\.\d{2})\s*(Cr|Dr)\s*", s)
    if not m: return None
    v = cents(m.group(1))
    return v if m.group(2) == "Cr" else -v

def iso(s, flags, where):
    m = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", s.strip())
    if not m: return None
    try:
        return date(int(m.group(3)), int(m.group(1)), int(m.group(2))).isoformat()
    except ValueError:
        flags.append({"code": "invalid_date", "detail": f"{where}: '{s}' is not a valid date; set null"})
        return None

d = docx.Document(SRC)
flags, records = [], []
opening = closing = None
tot_dr = tot_cr = None
row_balances = []  # (record index after this row, printed balance)
carry = []
tno = 0

def cell_lines(cell):
    return [p.text.strip() for p in cell.paragraphs]

for el in d.element.body.iterchildren():
    tag = el.tag.split("}")[1]
    if tag == "p":
        t = Paragraph(el, d).text.strip()
        m = re.fullmatch(r"(\d{2}/\d{2}/\d{4})\s+(\S+-\d+)\s+(.*?)\s+([\d,]+\.\d{2})(?:\s+([\d,]+\.\d{2}\s*(?:Cr|Dr)))?", t)
        if m:
            dt, ref, desc, amt, b = m.groups()
            side = "credit" if desc.startswith("By ") else ("debit" if desc.startswith("To ") else None)
            rec = {"date": iso(dt, flags, "paragraph outside table"), "ref": ref, "description": desc,
                   "debit_cents": cents(amt) if side == "debit" else 0,
                   "credit_cents": cents(amt) if side == "credit" else 0}
            records.append(rec)
            flags.append({"code": "row_outside_table", "detail": f"Transaction {ref} ({dt}, {amt}) is printed as a free paragraph between table 2 and table 3, not inside a table; captured as a {side} (side inferred from '{desc.split()[0]}' prefix, single amount column ambiguous); no running balance printed on it"})
            continue
        mc = re.search(r"Closing Balance as on (\d{2}/\d{2}/\d{4})\s*:\s*([\d,]+\.\d{2}\s*(?:Cr|Dr))", t)
        if mc:
            closing = bal(mc.group(2))
        continue
    if tag != "tbl": continue
    tno += 1
    tbl = Table(el, d)
    for ri, row in enumerate(tbl.rows):
        cells = [cell_lines(c) for c in row.cells]
        texts = [" ".join(x).strip() for x in cells]
        if texts[0] == "Date": continue
        part = texts[2]
        where = f"table {tno} row {ri+1}"
        if part == "Opening Balance":
            opening = bal(texts[5]); continue
        if part in ("Balance c/f", "Balance b/f"):
            carry.append((part, bal(texts[5]), len(records))); continue
        if part == "Total":
            tot_dr, tot_cr = cents(texts[3]), cents(texts[4]); continue
        dates, refs, descs = cells[0], cells[1], cells[2]
        if len(dates) > 1:
            dr_vals = [v for v in cells[3] if v]; cr_vals = [v for v in cells[4] if v]
            flags.append({"code": "merged_row", "detail": f"{where}: {len(dates)} transactions ({', '.join(refs)}) printed in one table row with stacked lines; split by line, debit/credit assigned by 'To'/'By' prefix; only one running balance ({texts[5]}) printed for the pair"})
            dq, cq = list(dr_vals), list(cr_vals)
            for i in range(len(dates)):
                desc = descs[i]
                rec = {"date": iso(dates[i], flags, where), "ref": refs[i], "description": desc, "debit_cents": 0, "credit_cents": 0}
                if desc.startswith("To ") and dq: rec["debit_cents"] = cents(dq.pop(0))
                elif desc.startswith("By ") and cq: rec["credit_cents"] = cents(cq.pop(0))
                records.append(rec)
            if dq or cq:
                flags.append({"code": "merged_row_unassigned", "detail": f"{where}: amounts left unassigned {dq} {cq}"})
        else:
            rec = {"date": iso(texts[0], flags, where), "ref": texts[1] or None, "description": part,
                   "debit_cents": cents(texts[3]), "credit_cents": cents(texts[4])}
            records.append(rec)
            if rec["debit_cents"] and rec["credit_cents"]:
                pb = bal(texts[5]); prev = None
                # find previous printed balance
                for k in range(len(row_balances)-1, -1, -1):
                    prev = row_balances[k][1]; break
                implied_cr_only = prev + rec["credit_cents"] if prev is not None else None
                if FIX_DOUBLE_POSTED and pb is not None and implied_cr_only == pb and part.startswith("By "):
                    flags.append({"code": "duplicate_amount_both_columns", "detail": f"{where} {rec['ref']}: {texts[3]} printed in BOTH Debit and Credit columns. Running balance moves {prev/100:,.2f} -> {pb/100:,.2f} Cr (credit only) and particulars say 'By Purchase', so the Debit entry was treated as erroneous and set to 0 (debit_cents was {rec['debit_cents']}). Printed Total Debit also excludes it (v1 with the debit kept over-stated debits by exactly this amount)."})
                    rec["debit_cents"] = 0
                elif not FIX_DOUBLE_POSTED:
                    pass
        if texts[5]:
            row_balances.append((len(records), bal(texts[5]), where))

out = {"doc": os.path.basename(SRC), "status": "extracted", "doc_type": "account_ledger",
       "records": records,
       "controls": {"balance_side_positive": "Cr", "opening_balance_cents": opening,
                    "closing_balance_cents": closing, "total_debit_cents": tot_dr, "total_credit_cents": tot_cr},
       "flags": flags}

# ---- consistency checks (flags only; never alter numbers) ----
if "--v1" not in sys.argv:
    sd = sum(r["debit_cents"] for r in records); sc = sum(r["credit_cents"] for r in records)
    if sd != tot_dr:
        flags.append({"code": "total_debit_mismatch", "detail": f"Sum of extracted debits {sd} vs printed Total Debit {tot_dr}: diff {sd - tot_dr} cents"})
    if sc != tot_cr:
        flags.append({"code": "total_credit_mismatch", "detail": f"Sum of extracted credits {sc} vs printed Total Credit {tot_cr}: diff {sc - tot_cr} cents"})
    if opening + tot_cr - tot_dr != closing:
        flags.append({"code": "printed_totals_do_not_roll", "detail": f"Opening {opening} + printed credits {tot_cr} - printed debits {tot_dr} = {opening + tot_cr - tot_dr} vs printed closing {closing}: diff {opening + tot_cr - tot_dr - closing} cents"})
    if opening + sc - sd != closing:
        flags.append({"code": "records_do_not_roll", "detail": f"Opening + record credits - record debits = {opening + sc - sd} vs closing {closing}: diff {opening + sc - sd - closing} cents"})
    run = opening; j = 0
    for n, pb, where in row_balances:
        while j < n:
            run += records[j]["credit_cents"] - records[j]["debit_cents"]; j += 1
        if pb != run:
            flags.append({"code": "running_balance_mismatch", "detail": f"{where}: printed balance {pb} vs computed {run}: diff {pb - run} cents"})
    for part, b, n in carry:
        prior = [rb for rb in row_balances if rb[0] <= n]
        if prior and prior[-1][1] != b:
            flags.append({"code": "carry_forward_mismatch", "detail": f"{part} {b} vs last printed balance {prior[-1][1]}"})

json.dump(out, open(OUT, "w"), indent=2)
print(OUT, len(records))
