"""The hand-off from step 5 to step 6: a proved reading becomes what the freeze locks (04 §10.1, item 86).

    envelope = for_freeze(extraction_a, inventory_a)    # reader A's reading of one file, as pg.freeze.store takes it
    trust = TRUST[label]                                # step 5's label -> the freeze's trust level

What changes, and why:
  - record ids are made unique across the job: "R-0001" of file F1 becomes "F1-R0001" (step 7 labels and step 8
    figures are keyed by record id across every file);
  - each record's locator points at its money cell (the CSV field of the amount), because step 6's tester traces a
    record by its date, amount and reference and finds it at that field;
  - a statement that prints money in separate in/out columns keeps that side's printed characters as the amount's
    (04 §6.2: every money value keeps its printed characters);
  - reader-only keys (cell ids per field, spans) are left out; every field of the document type, and every field of
    an invoice line, is present, null when the file does not print it (EFM-T01).
Only reader A's reading of a file that passed step 5 is frozen; reader B and the tester are the proof, not the data.
"""

from __future__ import annotations

from typing import Any

from pg.freeze.store import FIELDS

# 04 §7.2: the step-5 label -> the trust level the freeze records. A file without a label here is never frozen.
TRUST = {"FULLY_CHECKED": "full", "CHECKED_ONE_SOURCE": "single"}
READER_ONLY = {"cells", "spans"}
LINE_FIELDS = ("qty", "unit", "rate", "value", "description")
MONEY_CELL = ("amount", "amount_out", "amount_in", "debit", "credit", "total", "value")


def for_freeze(extraction: dict, inventory: dict | None) -> dict[str, Any]:
    """Reader A's extraction of one file, as the freeze takes it."""
    fid, doc_type = extraction["file_id"], extraction["doc_type"]
    # a record's own currency (kind C, D115) is never defaulted here: absent means the file's one currency
    fields = [name for name, kind in FIELDS.get(doc_type, []) if kind != "C"]
    records = []
    # the freeze's record ids replace the reader's; a composite's parts point at their voucher by id, so they move too
    new_id = {r["record_id"]: f"{fid}-R{r['seq']:04d}" for r in extraction["records"] if r.get("record_id")}
    for r in extraction["records"]:
        rec = {k: v for k, v in r.items() if k not in READER_ONLY}
        rec["record_id"] = f"{fid}-R{r['seq']:04d}"
        if rec.get("parent_record_id"):
            rec["parent_record_id"] = new_id.get(rec["parent_record_id"], rec["parent_record_id"])
        rec["locator"] = _money_locator(r, inventory) or r["locator"]
        for name in fields:
            rec.setdefault(name, None)
        printed = rec.get("printed") or {}
        if "amount" in fields and not printed.get("amount"):   # in/out columns: the amount was printed in one side
            side = next((printed[s] for s in ("amount_in", "amount_out") if printed.get(s)), None)
            if side is not None:
                rec["printed"] = {**printed, "amount": side}
        if rec.get("lines"):
            rec["lines"] = [{k: line.get(k) for k in LINE_FIELDS} for line in rec["lines"]]
        records.append(rec)
    return {**extraction, "records": records}


def _money_locator(record: dict, inventory: dict | None) -> dict | None:
    if not inventory:
        return None
    cells = record.get("cells", {})
    cid = next((cells[k] for k in MONEY_CELL if cells.get(k)), None)
    cell = inventory["cells"].get(cid) if cid else None
    return dict(cell["locator"]) if cell else None
