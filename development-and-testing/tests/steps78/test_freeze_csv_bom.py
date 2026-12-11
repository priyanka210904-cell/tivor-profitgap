"""Step 6 re-reads a CSV original the way both readers decode it: a UTF-8 byte-order mark is not a printed character.

Found on a live job (2026-11-18): a Tally bank book exported as CSV starts with a BOM; the reader took its printed
ledger name from line 1 field 1 without it, and step 6's re-check found the BOM in front and refused the freeze
("the printed ledger_name ... is not in the original at its locator"). Synthetic file, no client data.
"""

import hashlib
import json

from pg.freeze import trace
from pg.freeze.locator import OriginalReader

CSV = "﻿Example Bank Book\n1-Apr-23 to 31-Mar-24\nDate,Vch Type,Vch No,Ledger,Debit,Credit,Narration\n"


def test_control_reread_strips_bom(tmp_path):
    path = tmp_path / "bank.csv"
    path.write_bytes(CSV.encode("utf-8"))
    assert trace._reread(path, {"kind": "csv", "line": 1, "field": 1}) == "Example Bank Book"
    assert trace._reread(path, {"kind": "csv", "line": 3, "field": 1}) == "Date"


def test_original_reader_strips_bom(tmp_path):
    data = CSV.encode("utf-8")
    (tmp_path / "files").mkdir()
    (tmp_path / "files" / "F1.csv").write_bytes(data)
    store = tmp_path / "store"
    store.mkdir()
    manifest = {"files": [{"file_id": "F1", "doc": "F1.csv", "source_sha256": hashlib.sha256(data).hexdigest()}]}
    (store / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    reader = OriginalReader(store, tmp_path / "files")
    assert reader.reread("F1", {"kind": "csv", "line": 1, "field": 1}) == "Example Bank Book"
