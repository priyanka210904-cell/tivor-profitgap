"""`locator.reread` (04-PIPELINE.md §6.8 rule 1): read the printed characters at a locator in the stored ORIGINAL file.

A recommendation may cite a figure only after code has read it at its source. The reader opens the original that
step 6 locked (its SHA-256 must still equal the manifest's `source_sha256`) and returns the exact characters at the
locator, never the frozen value. Anything it cannot read returns None, and the caller must treat the citation as
unconfirmed.

    reader = OriginalReader(store_dir, originals_dir)
    reader.reread("F1", {"kind": "csv", "line": 428, "field": 3})   # -> "5,000.00" or None

Step 4's stored inventory of a file (pg.inventories, written beside the original by step 6) is used whenever it
is there and was made from exactly the locked bytes: a record's `inventory_ids` name cells of THAT inventory.
Without one (a job read before inventories were stored) the inventory is built again as before.

CSV locators name the value's own field. PDF, Word and Excel locators (engine A of steps 4-5, `pg.reread`) name
where the record starts; a value of the record is re-read through the record's `inventory_ids` (04 §6.2):

    reader.reread("F2", locator, printed="4,313.94", inventory_ids=["C000052", "C000054"])   # -> "4,313.94" or None
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from pathlib import Path

from pg import inventories
from pg import reread as engine_a
from pg.freeze.store import load_manifest

PLACE_KINDS = ("pdf", "xlsx", "docx", "doc", "xml")   # doc / xml added with the legacy and structured readers


CSV_ENDINGS = (".csv", ".tsv", ".txt")


def csv_lines(data: bytes, name: str) -> list[list[str]]:
    """The lines of a delimited original, split as engine A splits them (pg.reread.csv_a): tab for a `.tsv`,
    otherwise the delimiter that gives the most consistent row widths (comma when none does). Splitting a TSV on
    commas left one field per line, so every locked TSV record failed the step-6 trace (found None).
    utf-8-sig, as both readers decode a CSV: a byte-order mark is not a printed character of line 1's first field."""
    from pg.reread.csv_a import _detect_delimiter
    text = data.decode("utf-8-sig")
    delimiter = "\t" if name.lower().endswith(".tsv") else (_detect_delimiter(text) or ",")
    return list(csv.reader(io.StringIO(text), delimiter=delimiter))


def csv_cells(lines: list[list[str]]) -> dict[str, str]:
    """{cell id: printed characters} of a CSV, numbered as engine A's inventory does (pg.core.inventory.build)."""
    return {f"C{n:06d}": text for n, text in enumerate((c for line in lines for c in line if c.strip()), start=1)}


def all_parts_printed(parts: list[str], cells: list[str]) -> bool:
    """Is every part of an amount printed over several lines in a cell of its own? A part inside a longer cell counts
    only as a whole amount, never as some digits of another one."""
    left = list(cells)
    for part in sorted(parts, key=len, reverse=True):
        whole = re.compile(rf"(?<![\d.,]){re.escape(part)}(?![.,]?\d)")
        hit = next((c for c in left if c == part), None) or next((c for c in left if whole.search(c)), None)
        if hit is None:
            return False
        left.remove(hit)
    return True


class OriginalReader:
    """Reads locators in the originals of one fact-store version: CSV, and PDF, Word and Excel through engine A."""

    def __init__(self, store_dir: Path, originals_dir: Path) -> None:
        self.files = {f["file_id"]: f for f in load_manifest(store_dir)["files"]}
        self.dir = originals_dir
        self._lines: dict[str, list[list[str]] | None] = {}
        self._stored_inv: dict[str, dict | None] = {}
        self._inv: dict[str, dict | None] = {}

    def _original(self, file_id: str) -> bytes | None:
        """The original's bytes, only when it is the one step 6 locked."""
        f = self.files.get(file_id)
        path = self.dir / f["doc"] if f else None
        if path is not None and path.is_file():
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() == f["source_sha256"]:
                return data
        return None

    def _csv(self, file_id: str) -> list[list[str]] | None:
        if file_id not in self._lines:
            data = self._original(file_id)
            self._lines[file_id] = None if data is None else csv_lines(data, self.files[file_id]["doc"])
        return self._lines[file_id]

    def stored(self, file_id: str) -> dict | None:
        """Step 4's inventory of the original (any format), when it is beside it and made from the locked bytes."""
        if file_id not in self._stored_inv:
            f = self.files.get(file_id)
            ok = f is not None and self._original(file_id) is not None
            self._stored_inv[file_id] = inventories.read_sidecar(self.dir / f["doc"]) if ok else None
        return self._stored_inv[file_id]

    def inventory(self, file_id: str) -> dict | None:
        """Engine A's cell inventory: step 4's stored one, else built again for a PDF, Word or Excel original; None
        for another format or a changed file."""
        if (stored := self.stored(file_id)) is not None:
            return stored
        if file_id not in self._inv:
            self._inv[file_id] = None
            f, data = self.files.get(file_id), self._original(file_id)
            fmt = engine_a.FORMATS.get(Path(f["doc"]).suffix.lower()) if f else None
            if data is not None and fmt is not None:
                self._inv[file_id] = engine_a.inventory(data, fmt, f["source_sha256"])
        return self._inv[file_id]

    def own_cells(self, file_id: str, inventory_ids: list[str]) -> list[str]:
        """The printed characters of a record's own cells, on every line it spans."""
        if self.stored(file_id) is None and self.files.get(file_id, {}).get("doc", "").lower().endswith(CSV_ENDINGS):
            texts = csv_cells(self._csv(file_id) or [])
        else:
            texts = {k: c["printed_text"] for k, c in (self.inventory(file_id) or {"cells": {}})["cells"].items()}
        return [texts[i] for i in inventory_ids if i in texts]

    def reread(self, file_id: str, locator: dict, printed: str | None = None,
               inventory_ids: list[str] | None = None) -> str | None:
        if not isinstance(locator, dict):
            return None
        if locator.get("kind") == "csv":
            return self._reread_csv(file_id, locator)
        if locator.get("kind") not in PLACE_KINDS:
            return None
        inv = self.inventory(file_id)
        if inv is None:
            return None
        if inventory_ids is not None:     # a record's value: it must be printed in one of the record's own cells
            return engine_a.find_in_cells(inv, inventory_ids, printed) if printed else None
        # a cited place on its own: exactly one cell of the original sits there
        hits = [c["printed_text"] for c in inv["cells"].values()
                if all(c["locator"].get(k) == v for k, v in locator.items())]
        return hits[0] if len(hits) == 1 else None

    def csv_line(self, file_id: str, line: int) -> list[str] | None:
        """The printed cells of one line of a CSV original (1-based), or None when it cannot be read there."""
        lines = self._csv(file_id)
        if lines is None or not isinstance(line, int) or not (1 <= line <= len(lines)):
            return None
        return lines[line - 1]

    def _reread_csv(self, file_id: str, locator: dict) -> str | None:
        line, field = locator.get("line"), locator.get("field")
        if (stored := self.stored(file_id)) is not None:     # the cell the reader saw at that line and field
            hits = [c["printed_text"] for c in stored["cells"].values()
                    if c["locator"].get("kind") == "csv" and (c["locator"].get("line"), c["locator"].get("field"))
                    == (line, field)]
            if len(hits) == 1:
                return hits[0]
            if hits:
                return None
            # no printed cell there: an empty field (the inventory lists only non-empty cells) reads as before
        lines = self._csv(file_id)
        if lines is None or not isinstance(line, int) or not isinstance(field, int):
            return None
        if not (1 <= line <= len(lines)) or not (1 <= field <= len(lines[line - 1])):
            return None
        return lines[line - 1][field - 1]
