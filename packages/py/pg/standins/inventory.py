"""The cell inventory, "layer 0" (04 §6.6): every non-empty cell or line of a file, with the exact printed
characters, where it is, and its exact Decimal value when it is a number. Readers produce it; the recipe
interpreter, coverage (A-10) and `locator.reread` (A-12) work on it. Never a float anywhere.

    inv = read_inventory(data, "csv", locale={"country": "US"})
    for row in inv.rows():          # (sheet, row number) -> cells in column order
        ...

Shared contract between the exact readers (pg.standins.csv_exact, pg.standins.xlsx_exact) and pg.recipes.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

KINDS = ("money", "number", "date", "text")


@dataclass(frozen=True)
class Cell:
    inventory_id: str                 # "C-<sheet index>-<row>-<col>": stable for the same bytes
    locator: dict                     # 04 §6.2: {"kind":"csv","line":n,"field":k} | {"kind":"xlsx","sheet":s,"cell":"B12","row":12}
    sheet: str | None                 # None for csv / txt
    row: int                          # 1-based physical line (csv) or sheet row (xlsx)
    col: int                          # 1-based field (csv) or column (xlsx)
    printed: str                      # the characters exactly as printed / stored (Excel: as its number format prints)
    kind: str                         # money | number | date | text
    value: Decimal | None = None      # exact value of a number (money and number kinds); None when not a number or flagged
    date: str | None = None           # ISO date when the cell is an unambiguous date; None otherwise
    flags: tuple[str, ...] = ()       # 04 §6.4 flag codes (e.g. date_ambiguous, text_number, stale_formula)
    formula: str | None = None        # xlsx: the formula text when the cell holds one


@dataclass
class Inventory:
    format: str                       # csv | tsv | txt | xlsx | xlsm
    sha256: str
    sheets: list[str] = field(default_factory=list)   # xlsx sheet names in order; [] for text formats
    cells: list[Cell] = field(default_factory=list)
    flags: list[dict] = field(default_factory=list)   # file-level: [{"code", "detail"}] (encoding, dialect, …)
    meta: dict = field(default_factory=dict)          # reader facts: encoding, delimiter, date order, …

    def by_id(self) -> dict[str, Cell]:
        return {c.inventory_id: c for c in self.cells}

    def rows(self) -> dict[tuple[str | None, int], list[Cell]]:
        out: dict[tuple[str | None, int], list[Cell]] = defaultdict(list)
        for c in self.cells:
            out[(c.sheet, c.row)].append(c)
        return {k: sorted(v, key=lambda c: c.col) for k, v in sorted(out.items(), key=lambda kv: (
            self.sheets.index(kv[0][0]) if kv[0][0] in self.sheets else -1, kv[0][1]))}

    def row_text(self, sheet: str | None, row: int, sep: str = " ") -> str:
        return sep.join(c.printed for c in self.rows().get((sheet, row), []))


def cell_id(sheet_index: int, row: int, col: int) -> str:
    return f"C-{sheet_index}-{row}-{col}"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


TEXT_FORMATS = ("csv", "tsv", "txt")
SHEET_FORMATS = ("xlsx", "xlsm")


def read_inventory(data: bytes, fmt: str, locale: dict | None = None) -> Inventory:
    """Dispatch to the exact reader of the format (reader A's primary engine, 04 §5)."""
    if fmt in TEXT_FORMATS:
        from pg.standins.csv_exact import read
    elif fmt in SHEET_FORMATS:
        from pg.standins.xlsx_exact import read
    else:
        raise NotImplementedError(f"no exact reader for {fmt} yet")
    return read(data, locale or {})
