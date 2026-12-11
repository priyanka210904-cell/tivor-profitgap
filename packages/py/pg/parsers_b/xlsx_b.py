"""Engine B (Excel .xlsx / .xlsm): the same job as engine A, done differently. It reads each sheet's values with
python-calamine (a separate library, written in Rust), turns each value into exact text itself, and builds the same
inventory shape so the two readings can be compared. It never uses engine A's XML reader or formula engine.
"""

from __future__ import annotations

import datetime as dt
import io
import posixpath
import struct
import zipfile
from decimal import Decimal
from xml.etree import ElementTree as ET

import python_calamine
from python_calamine import CalamineWorkbook

from pg.core import inventory
from pg.core.cfb import CFBError, CompoundFile

ENGINE = f"B:calamine@{getattr(python_calamine, '__version__', '?')}"


class ReadError(ValueError):
    pass


def inventory_xlsx(data: bytes, file_sha256: str) -> dict:
    try:
        wb = CalamineWorkbook.from_filelike(io.BytesIO(data))
    except BaseException as e:  # calamine raises a Rust panic (a BaseException) on some damaged files
        if isinstance(e, (KeyboardInterrupt, SystemExit)):
            raise
        raise ReadError(f"engine B could not open the workbook: {e}") from None
    hidden = {m.name for m in wb.sheets_metadata if str(m.visible).split(".")[-1].lower() != "visible"}
    formulas = _formulas(data)
    biff = _biff_facts(data) if data[:8] == _OLE else None   # a legacy .xls: what calamine's values lose
    rows = []
    for name in wb.sheet_names:
        for r, values in enumerate(wb.get_sheet_by_name(name).to_python(skip_empty_area=False), 1):
            cells = [_cell(v, name, r, col, name in hidden, formulas, biff) for col, v in enumerate(values, 1)]
            while cells and cells[-1] == "":
                cells.pop()
            if cells:
                rows.append(({"sheet": name, "line": r}, cells))
    return inventory.build(ENGINE, file_sha256, "xlsx", "", rows, [])


def _cell(v, sheet: str, row: int, col: int, hidden: bool, formulas: dict | None = None, biff: dict | None = None):
    """(text, extra) for one value. Numbers come back as binary floats: their shortest exact text is the typed value."""
    extra = {"cell": f"{_letters(col)}{row}", "row": row, "flags": ["hidden_cell"] if hidden else []}
    fact = (biff or {}).get("cells", {}).get((sheet, row - 1, col - 1))
    if (v == "" or v is None) and fact and fact[0] == "error":       # calamine gives an error cell as empty
        return fact[1], {**extra, "kind": "text", "flags": extra["flags"] + ["unsupported_formula"]}
    if v == "" or v is None:
        return ""
    formula = (formulas or {}).get((sheet, extra["cell"]))
    if formula:
        extra["formula"] = formula
    if isinstance(v, bool):
        return ("TRUE" if v else "FALSE"), {**extra, "kind": "text"}
    if isinstance(v, (int, float)):
        value = Decimal(repr(v)) if isinstance(v, float) else Decimal(v)
        text = format(value.normalize(), "f") if value == value.to_integral() else format(value, "f")
        return text, {**extra, "kind": "money", "value": text}
    if isinstance(v, (dt.datetime, dt.date, dt.time)) and fact and fact[0] == "number":
        iso, flags = _serial_day(fact[1], biff["date1904"])          # from the stored serial, not calamine's date
        if iso is not None:
            return iso, {**extra, "kind": "date", "value": iso, "flags": extra["flags"] + flags}
    if isinstance(v, (dt.datetime, dt.date)):
        day = v.date() if isinstance(v, dt.datetime) else v
        return day.isoformat(), {**extra, "kind": "date", "value": day.isoformat()}
    return str(v), extra


# ---- legacy .xls: engine B's own scan of the BIFF8 records ([MS-XLS]) --------------------------------------------
# calamine turns a date cell into a Python date and so loses three things a reading must keep (phase-4 accuracy
# report, 2026-11-30): the 1904 date system's day 0 (it gives a time), the phantom 29 Feb 1900 of the 1900 system
# (it gives 28 Feb) and error cells (it gives them empty). This scan is engine B's own code (only the shared
# compound-file reader of pg.core is common): it reads the workbook's date system, the stored serial of every number
# cell and the error code of every error cell, and _cell uses them only where calamine's value lost them.

_OLE = bytes.fromhex("D0CF11E0A1B11AE1")
_ERRORS = {0x00: "#NULL!", 0x07: "#DIV/0!", 0x0F: "#VALUE!", 0x17: "#REF!", 0x1D: "#NAME?", 0x24: "#NUM!",
           0x2A: "#N/A"}
_E1900 = dt.date(1899, 12, 31)          # serial 1 = 1900-01-01 (serials 1..59)
_E1900_AFTER = dt.date(1899, 12, 30)    # from serial 61 on (Excel counts a 29 Feb 1900 that never was)
_E1904 = dt.date(1904, 1, 1)            # serial 0 = 1904-01-01


def _serial_day(serial: Decimal, date1904: bool) -> tuple[str | None, list[str]]:
    day = int(serial.to_integral_value(rounding="ROUND_FLOOR"))
    if day < 0:
        return None, []
    if date1904:
        return (_E1904 + dt.timedelta(days=day)).isoformat(), []
    if day == 60:
        return "1900-02-29", ["date_impossible"]
    if day == 0:
        return None, []
    return ((_E1900 if day < 60 else _E1900_AFTER) + dt.timedelta(days=day)).isoformat(), []


def _rk(v: int) -> Decimal:
    if v & 0x02:
        n = Decimal(v >> 2 if not v & 0x80000000 else (v >> 2) - (1 << 30))
    else:
        n = Decimal(repr(struct.unpack("<d", struct.pack("<Q", (v & 0xFFFFFFFC) << 32))[0]))
    return n / 100 if v & 0x01 else n


def _biff_facts(data: bytes) -> dict | None:
    """{"date1904": bool, "cells": {(sheet, row0, col0): ("number", Decimal) | ("error", "#REF!")}}; None when the
    file cannot be scanned (calamine's values are then used as they are)."""
    try:
        cf = CompoundFile(data)
        wbs = cf.stream("Workbook") if "Workbook" in cf.names() else cf.stream("Book")
    except (CFBError, struct.error, IndexError, ValueError):
        return None

    def records(start: int):
        pos = start
        while pos + 4 <= len(wbs):
            rtype, size = struct.unpack_from("<HH", wbs, pos)
            yield rtype, wbs[pos + 4:pos + 4 + size]
            pos += 4 + size
            if rtype == 0x000A:          # EOF of this substream
                return

    try:
        date1904, sheets = False, []
        for rtype, body in records(0):
            if rtype == 0x0022 and len(body) >= 2:
                date1904 = struct.unpack_from("<H", body, 0)[0] == 1
            elif rtype == 0x0085 and len(body) >= 8:
                offset = struct.unpack_from("<I", body, 0)[0]
                n, flags = body[6], body[7]
                raw = body[8:8 + (n * 2 if flags & 1 else n)]
                sheets.append((raw.decode("utf-16-le" if flags & 1 else "latin-1"), offset))
        cells: dict = {}
        for name, offset in sheets:
            for rtype, body in records(offset):
                if rtype == 0x0203 and len(body) >= 14:                       # NUMBER
                    r, c = struct.unpack_from("<HH", body, 0)
                    cells[(name, r, c)] = ("number", Decimal(repr(struct.unpack_from("<d", body, 6)[0])))
                elif rtype == 0x027E and len(body) >= 10:                     # RK
                    r, c = struct.unpack_from("<HH", body, 0)
                    cells[(name, r, c)] = ("number", _rk(struct.unpack_from("<I", body, 6)[0]))
                elif rtype == 0x00BD and len(body) >= 6:                      # MULRK
                    r, c0 = struct.unpack_from("<HH", body, 0)
                    for i in range((len(body) - 6) // 6):
                        cells[(name, r, c0 + i)] = ("number", _rk(struct.unpack_from("<I", body, 4 + i * 6 + 2)[0]))
                elif rtype == 0x0205 and len(body) >= 8 and body[7] == 1:     # BOOLERR holding an error
                    r, c = struct.unpack_from("<HH", body, 0)
                    cells[(name, r, c)] = ("error", _ERRORS.get(body[6], "#ERROR"))
                elif rtype == 0x0006 and len(body) >= 14:                     # FORMULA: its cached result
                    r, c = struct.unpack_from("<HH", body, 0)
                    res = body[6:14]
                    if res[6:8] == b"\xff\xff":
                        if res[0] == 2:
                            cells[(name, r, c)] = ("error", _ERRORS.get(res[2], "#ERROR"))
                    else:
                        cells[(name, r, c)] = ("number", Decimal(repr(struct.unpack("<d", res)[0])))
        return {"date1904": date1904, "cells": cells}
    except (struct.error, IndexError, UnicodeDecodeError):
        return None


_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
_PKG = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def _formulas(data: bytes) -> dict[tuple[str, str], str]:
    """(sheet name, cell ref) -> formula text ("=E51*90"), read with the standard library's own zip and XML readers
    (calamine does not give formulas; engine A's reader is never used here). Only a formula written out in its own
    cell counts: a cell that shares another cell's formula (t="shared" with no text) is left out, never worked out
    here, so a rate inside it is simply not found (D115). Any problem reading: no formulas at all."""
    def xml(name: str):
        raw = z.read(name)
        if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():   # never expand an entity (04 §5.4 safety)
            raise ET.ParseError("entity declarations refused")
        return ET.fromstring(raw)

    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        book = xml("xl/workbook.xml")
        rels = {r.get("Id"): r.get("Target") for r in xml("xl/_rels/workbook.xml.rels")
                if r.tag == _PKG + "Relationship"}
        out: dict[tuple[str, str], str] = {}
        for sh in book.iter(_MAIN + "sheet"):
            target = rels.get(sh.get(_REL))
            if not target:
                continue
            path = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join("xl", target))
            for c in xml(path).iter(_MAIN + "c"):
                f = c.find(_MAIN + "f")
                if f is not None and f.text and c.get("r"):
                    out[(sh.get("name"), c.get("r"))] = f.text if f.text.startswith("=") else "=" + f.text
        return out
    except (KeyError, zipfile.BadZipFile, ET.ParseError):
        return {}


def _letters(n: int) -> str:
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s
