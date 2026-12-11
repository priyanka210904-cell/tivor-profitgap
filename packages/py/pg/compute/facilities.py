"""Which lenders are packing-credit lenders, read once by shared code for both engines (contract v20 §2; owner
decision 2026-10-24 on `pc_interest`).

A packing-credit lender is the party of a locked account ledger a person classed `packing_credit_loan` (owner
decision 2026-10-17, X-13): the ledger's printed name, normalised as step 7 normalises names, matched to the party key
step 7 gave that name (`step7/names.json`). A ledger whose name matches no party gives none. The engines use the list
as given and never read ledgers or names for it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from pg.labels.names import normalise
from pg.labels.registry import load_labels


def read(job_dir: Path, inputs) -> dict[str, Any]:
    """{"packing_credit": [party keys]} (sorted, no duplicates)."""
    names_path = job_dir / "step7" / "names.json"
    if not names_path.exists():
        return {"packing_credit": []}
    reg = load_labels()
    key_of = {n["normalised"]: n["party_key"] for n in json.loads(names_path.read_text(encoding="utf-8"))}
    if "account_class" not in pq.read_schema(inputs.labels_path).names:
        return {"packing_credit": []}   # an older labels file: no ledger is classed, so no lender is packing credit
    classed = {}
    for row in pq.read_table(inputs.labels_path, columns=["file_id", "account_class"]).to_pylist():
        if row["account_class"] == "packing_credit_loan":
            classed[row["file_id"]] = True
    keys = set()
    for f in inputs.manifest["files"]:
        if f["doc_type"] != "account_ledger" or f["file_id"] not in classed:
            continue
        printed = ((f.get("controls") or {}).get("ledger_name") or {}).get("printed")
        if printed and normalise(printed, reg) in key_of:
            keys.add(key_of[normalise(printed, reg)])
    return {"packing_credit": sorted(keys)}
