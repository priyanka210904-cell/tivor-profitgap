"""Layer (b): reader A must equal reader B (04 §4.3). Never settled by picking a side.

    diffs = compare_readings(reading_a, reading_b)   # [] when they agree
    extract(reading) -> dict                          # the stored extraction (Decimals as strings, 04 §6.1 style)

Match key: the record's position in the file (sheet, row) for native formats, where both readers see the same
rows; voucher type + number when both print one. Amounts and dates must match exactly (Decimal after scale);
text after normalising case, spaces and punctuation; every record's presence; every control value.
"""

from __future__ import annotations

import re
from decimal import Decimal

from pg.standins.interpret import DATE_FIELDS, MONEY_FIELDS, Reading


def _norm(text) -> str:
    return re.sub(r"[\W_]+", " ", str(text or "")).strip().lower()


def _key(record: dict) -> tuple:
    f = record["fields"]
    if f.get("voucher_type") and f.get("voucher_no"):
        return ("voucher", _norm(f["voucher_type"]), _norm(f["voucher_no"]))
    return ("row", record["sheet"] or "", record["row"])


def compare_readings(a: Reading, b: Reading) -> list[dict]:
    diffs: list[dict] = []
    ka = {_key(r): r for r in a.records}
    kb = {_key(r): r for r in b.records}
    for key in sorted(set(ka) - set(kb), key=str):
        diffs.append({"kind": "missing_in_b", "key": list(key), "record_id": ka[key]["record_id"]})
    for key in sorted(set(kb) - set(ka), key=str):
        diffs.append({"kind": "missing_in_a", "key": list(key), "record_id": kb[key]["record_id"]})
    for key in sorted(set(ka) & set(kb), key=str):
        ra, rb = ka[key], kb[key]
        for name in sorted(set(ra["fields"]) | set(rb["fields"])):
            va, vb = ra["fields"].get(name), rb["fields"].get(name)
            if name in MONEY_FIELDS or name in DATE_FIELDS:
                same = va == vb
            else:
                same = _norm(va) == _norm(vb)
            if not same:
                diffs.append({"kind": "value", "key": list(key), "record_id": ra["record_id"], "field": name,
                              "a": None if va is None else str(va), "b": None if vb is None else str(vb),
                              "locator_a": ra["inventory_ids"].get(name)})
    for name in sorted(set(a.controls) | set(b.controls)):
        va, vb = a.controls.get(name, {}).get("value"), b.controls.get(name, {}).get("value")
        if va != vb:
            diffs.append({"kind": "control", "field": name, "a": None if va is None else str(va),
                          "b": None if vb is None else str(vb)})
    return diffs


def _plain(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def extract(reading: Reading, reader: str, file_sha256: str) -> dict:
    """The stored extraction of one reader (04 §6.1, 'extract_A.json' / 'extract_B.json')."""
    return {"schema": "pg.extraction.v1", "reader": reader, "file_sha256": file_sha256,
            "status": "extracted" if reading.records else "cannot_extract",
            "records": [_plain({k: r[k] for k in ("record_id", "seq", "sheet", "row", "fields", "printed",
                                                   "inventory_ids", "flags")}) for r in reading.records],
            "totals": [_plain({k: t[k] for k in ("sheet", "row", "class", "fields", "printed")}) for t in reading.totals],
            "controls": _plain(reading.controls)}
