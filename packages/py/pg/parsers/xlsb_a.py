"""Engine A (Excel binary workbook `.xlsb`; 04 §5.5): our own [MS-XLSB] reader over the original bytes.

A .xlsb is a ZIP of binary record streams: `xl/workbook.bin` (the sheets and the 1900/1904 date system), its
relationships (which part each sheet is), `xl/styles.bin` (number formats: which cells are dates, how numbers print),
`xl/sharedStrings.bin` and one `xl/worksheets/sheetN.bin` per sheet. Each cell record is read directly: BrtCellReal
(an IEEE 754 double), BrtCellRk (the compressed number form, the same as .xls RK), BrtCellIsst (a shared string),
BrtCellSt (an inline string), the formula records' cached results, booleans and errors. Numbers are decoded bit by bit
into an exact Decimal (no float is ever made; pg.parsers.xls_a.double_exact, rk_exact) and printed with the cell's own
number format by the same formatter as .xlsx and .xls, so a date cell reads as its date.

The spec's library for .xlsb is python-calamine, values only (04 §5.5), which is engine B here
(pg.parsers_b.xlsx_b). Formulas are not recomputed (their cached results are read), so a .xlsb without a twin is
single source, as the spec says. Flags as .xls: hidden rows, columns and sheets, merged cells, 16+ digit integers,
stored-vs-printed differences, numbers stored as text, cached formula errors.
"""

from __future__ import annotations

import io
import re
import struct
import zipfile

from pg.core import inventory
from pg.core.flags import flag
from pg.parsers.xls_a import ERRORS, _cell_text, _col, double_exact, rk_exact
from pg.parsers.xlsx_a import BUILTIN

ENGINE = "A:biff12-exact@1.0"

# [MS-XLSB] 2.1.4 record type numbers
BEGIN_CELL_XFS, END_CELL_XFS, XF, FMT = 617, 618, 47, 44
WB_PROP, BUNDLE_SH, SST_ITEM = 153, 156, 19
ROW_HDR, BLANK, RK, ERROR, BOOL, IEEE_NUM, ST, ISST = 0, 1, 2, 3, 4, 5, 6, 7
FMLA_STRING, FMLA_NUM, FMLA_BOOL, FMLA_ERROR = 8, 9, 10, 11
COL_INFO, MERGE_CELL = 60, 176


class XLSBError(ValueError):
    pass


def _varint(data: bytes, pos: int, max_bytes: int) -> tuple[int, int]:
    value = shift = 0
    for _ in range(max_bytes):
        if pos >= len(data):
            raise XLSBError("a record is cut short")
        b = data[pos]
        pos += 1
        value |= (b & 0x7F) << shift
        shift += 7
        if not b & 0x80:
            break
    return value, pos


def records(data: bytes):
    """(record type, body) for each record of a binary part."""
    pos = 0
    while pos < len(data):
        rid, pos = _varint(data, pos, 2)
        size, pos = _varint(data, pos, 4)
        if pos + size > len(data):
            raise XLSBError("a record is longer than its part")
        yield rid, data[pos:pos + size]
        pos += size


def _wide(body: bytes, pos: int) -> tuple[str, int]:
    """An XLWideString: a 4-byte character count, then UTF-16LE characters."""
    n = struct.unpack_from("<I", body, pos)[0]
    if n == 0xFFFFFFFF:                      # an XLNullableWideString that is null
        return "", pos + 4
    end = pos + 4 + 2 * n
    if end > len(body):
        raise XLSBError("a string is longer than its record")
    return body[pos + 4:end].decode("utf-16-le"), end


class Book:
    def __init__(self, data: bytes):
        try:
            self.zip = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile as e:
            raise XLSBError(f"not an Excel binary workbook ({e})") from e
        names = set(self.zip.namelist())
        if "xl/workbook.bin" not in names:
            raise XLSBError("no xl/workbook.bin: not an Excel binary workbook")
        rels = self.zip.read("xl/_rels/workbook.bin.rels").decode("utf-8") \
            if "xl/_rels/workbook.bin.rels" in names else ""
        targets = {m.group(1): m.group(2) for m in
                   re.finditer(r'<Relationship\b[^>]*?Id="([^"]+)"[^>]*?Target="([^"]+)"', rels)}
        targets.update({m.group(2): m.group(1) for m in
                        re.finditer(r'<Relationship\b[^>]*?Target="([^"]+)"[^>]*?Id="([^"]+)"', rels)})
        self.date1904, self.sheets = False, []
        for rid, body in records(self.zip.read("xl/workbook.bin")):
            if rid == WB_PROP and len(body) >= 4:
                self.date1904 = bool(struct.unpack_from("<I", body, 0)[0] & 0x01)
            elif rid == BUNDLE_SH:
                state = struct.unpack_from("<I", body, 0)[0]
                rel, pos = _wide(body, 8)
                name, _ = _wide(body, pos)
                target = targets.get(rel, "")
                path = target.lstrip("/") if target.startswith("/") else f"xl/{target}"
                self.sheets.append({"name": name, "path": path, "hidden": state != 0, "kind": 0})
        self.formats, self.xf_fmt = {}, []
        if "xl/styles.bin" in names:
            in_cell_xfs = False
            for rid, body in records(self.zip.read("xl/styles.bin")):
                if rid == FMT:
                    code, _ = _wide(body, 2)
                    self.formats[struct.unpack_from("<H", body, 0)[0]] = code
                elif rid == BEGIN_CELL_XFS:
                    in_cell_xfs = True
                elif rid == END_CELL_XFS:
                    in_cell_xfs = False
                elif rid == XF and in_cell_xfs:
                    self.xf_fmt.append(struct.unpack_from("<H", body, 2)[0])
        self.sst = []
        if "xl/sharedStrings.bin" in names:
            for rid, body in records(self.zip.read("xl/sharedStrings.bin")):
                if rid == SST_ITEM:
                    self.sst.append(_wide(body, 1)[0])        # RichStr: a flags byte, then the text

    def fmt(self, ixfe: int) -> tuple[int, str]:
        fid = self.xf_fmt[ixfe] if ixfe < len(self.xf_fmt) else 0
        return fid, self.formats.get(fid, BUILTIN.get(fid, "General"))

    def cells(self, sheet: dict) -> tuple[list[dict], set[int], set[int], list[tuple]]:
        """The sheet's cells as pg.parsers.xls_a reads .xls cells, its hidden rows and columns, its merged areas."""
        cells, hidden_rows, hidden_cols, merges, row = [], set(), set(), [], 0
        for rid, body in records(self.zip.read(sheet["path"])):
            if rid == ROW_HDR:
                row = struct.unpack_from("<I", body, 0)[0]
                if len(body) > 11 and body[11] & 0x10:        # fDyZero: a hidden row
                    hidden_rows.add(row)
                continue
            if rid == COL_INFO:
                first, last = struct.unpack_from("<II", body, 0)
                if struct.unpack_from("<H", body, 16)[0] & 0x01:
                    hidden_cols.update(range(first, last + 1))
                continue
            if rid == MERGE_CELL:
                r1, r2, c1, c2 = struct.unpack_from("<IIII", body, 0)
                merges.append((r1, r2, c1, c2))
                continue
            if rid not in (RK, ERROR, BOOL, IEEE_NUM, ST, ISST, FMLA_STRING, FMLA_NUM, FMLA_BOOL, FMLA_ERROR):
                continue
            col, style = struct.unpack_from("<II", body, 0)
            c = {"row": row, "col": col, "ixfe": style & 0xFFFFFF, "formula": rid >= FMLA_STRING}
            if rid == RK:
                c.update(type="number", exact=rk_exact(struct.unpack_from("<I", body, 8)[0]))
            elif rid in (IEEE_NUM, FMLA_NUM):
                c.update(type="number", exact=double_exact(body[8:16]))
            elif rid in (ST, FMLA_STRING):
                text, _ = _wide(body, 8)
                c.update(type="text", text=text, empty_result=(rid == FMLA_STRING and text == ""))
            elif rid == ISST:
                k = struct.unpack_from("<I", body, 8)[0]
                if k >= len(self.sst):
                    raise XLSBError(f"cell {_col(col)}{row + 1} names shared string {k}, which is not in the file")
                c.update(type="text", text=self.sst[k])
            elif rid in (BOOL, FMLA_BOOL):
                c.update(type="bool", text="TRUE" if body[8] else "FALSE")
            else:
                c.update(type="error", text=ERRORS.get(body[8], "#ERROR"))
            cells.append(c)
        return cells, hidden_rows, hidden_cols, merges


def inventory_xlsb(data: bytes, file_sha256: str) -> dict:
    """The cell inventory of a .xlsb, in the same shape as the .xlsx inventory (locator kind `xlsx`: sheet, cell)."""
    try:
        book = Book(data)
    except (XLSBError, struct.error, KeyError, UnicodeDecodeError) as e:   # refused, never half-read
        return inventory.build(ENGINE, file_sha256, "xlsx", "", [], [flag("excluded_row", f"the .xlsb is unreadable ({e})")])
    rows, flags = [], []
    for sheet in book.sheets:
        try:
            cells, hidden_rows, hidden_cols, merges = book.cells(sheet)
        except (XLSBError, struct.error, KeyError) as e:
            return inventory.build(ENGINE, file_sha256, "xlsx", "", [],
                                   [flag("excluded_row", f"sheet {sheet['name']!r} is unreadable ({e})")])
        if sheet["hidden"]:
            flags.append(flag("hidden_cell", f"sheet {sheet['name']!r} is hidden"))
        merged = {(r, c) for r1, r2, c1, c2 in merges for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)
                  if (r, c) != (r1, c1)}
        by_row: dict[int, dict[int, dict]] = {}
        for c in cells:
            by_row.setdefault(c["row"], {})[c["col"]] = c
        for r in sorted(by_row):
            line, out = by_row[r], []
            for col in range(0, max(line) + 1):
                c = line.get(col)
                if c is None:
                    out.append("")
                    continue
                if c.get("formula") and c.get("empty_result"):
                    flags.append(flag("stale_formula", f"{sheet['name']}!{_col(col)}{r + 1}: a formula whose result "
                                      "was never calculated (an empty string)",
                                      {"kind": "xlsx", "sheet": sheet["name"], "cell": f"{_col(col)}{r + 1}"}))
                text, extra = _cell_text(book, c, sheet, sheet["hidden"] or r in hidden_rows or col in hidden_cols,
                                         (r, col) in merged)
                out.append((text, extra) if text != "" else "")
            rows.append(({"sheet": sheet["name"], "line": r + 1}, out))
    return inventory.build(ENGINE, file_sha256, "xlsx", "", rows, flags)
