"""Steps 6-8 look a record's cells up in the inventory step 4 used (pg.inventories sidecar beside the original in the
job folder), not in one built again. Before 2026-12-02 a CSV-family original was re-read with a comma-only
`csv.reader` and its cell ids renumbered by `csv_cells`: a tab-separated file was split at the commas inside its
text, so a printed amount was not found at its place. Synthetic file, no client data."""

from __future__ import annotations

import hashlib
import json

import pytest

from pg import inventories
from pg.freeze import trace
from pg.freeze.locator import OriginalReader
from pg.parsers import inventory_a

TSV = b"Date\tNarration\tAmount\n01/04/2024\tOpening\t100.00\n02/04/2024\tSale, to buyer\t4210.50\n"


def _job(tmp_path, data: bytes, *, sidecar: bytes | None = None) -> tuple[OriginalReader, object]:
    files = tmp_path / "files"
    files.mkdir()
    original = files / "F1.tsv"
    original.write_bytes(data)
    inv = inventory_a(sidecar or data, "tsv", hashlib.sha256(sidecar or data).hexdigest())
    inventories.write_sidecar(original, inv)
    store = tmp_path / "store"
    store.mkdir()
    manifest = {"files": [{"file_id": "F1", "doc": "F1.tsv", "source_sha256": hashlib.sha256(data).hexdigest()}]}
    (store / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return OriginalReader(store, files), original


def test_a_tab_separated_value_is_read_at_its_place(tmp_path):
    reader, original = _job(tmp_path, TSV)
    assert reader.reread("F1", {"kind": "csv", "line": 3, "field": 3}) == "4210.50"
    assert reader.reread("F1", {"kind": "csv", "line": 3, "field": 2}) == "Sale, to buyer"
    assert trace._reread(original, {"kind": "csv", "line": 3, "field": 3}) == "4210.50"
    assert trace._printed_line(original, {"kind": "csv", "line": 3}) == ["02/04/2024", "Sale, to buyer", "4210.50"]


def test_a_records_cell_ids_are_those_step_4_used(tmp_path):
    reader, original = _job(tmp_path, TSV)
    assert reader.own_cells("F1", ["C000008", "C000009"]) == ["Sale, to buyer", "4210.50"]
    assert reader.own_cells("F1", ["C999999"]) == []                       # an unknown id finds nothing
    assert trace._own_cells(original, {"inventory_ids_json": '["C000009"]'}) == ["4210.50"]


def test_nothing_is_found_where_nothing_is_printed(tmp_path):
    reader, _ = _job(tmp_path, TSV)
    assert reader.reread("F1", {"kind": "csv", "line": 9, "field": 3}) is None


def test_an_inventory_of_other_bytes_is_refused_not_used(tmp_path):
    reader, original = _job(tmp_path, TSV, sidecar=TSV.replace(b"4210.50", b"4210.05"))
    with pytest.raises(inventories.InventoryMismatch):
        reader.reread("F1", {"kind": "csv", "line": 3, "field": 3})
    with pytest.raises(inventories.InventoryMismatch):
        trace._reread(original, {"kind": "csv", "line": 3, "field": 3})


def test_a_job_read_before_inventories_were_stored_reads_as_before(tmp_path):
    reader, original = _job(tmp_path, b"Date,Amount\n01/04/2024,100.00\n")
    inventories.sidecar_path(original).unlink()
    original.rename(original.with_suffix(".csv"))
    manifest = tmp_path / "store" / "manifest.json"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace("F1.tsv", "F1.csv"), encoding="utf-8")
    reader = OriginalReader(tmp_path / "store", tmp_path / "files")
    assert reader.reread("F1", {"kind": "csv", "line": 2, "field": 2}) == "100.00"
