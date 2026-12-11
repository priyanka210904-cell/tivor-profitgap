"""Synthetic legacy `.xls` copies of the X-XL-1 Excel trap fixtures, with answer keys (04 §5.10 X-XLS-1).

There is no .xls writer library in this environment, so this script writes BIFF8 inside an OLE2 compound file
itself, following the published formats ([MS-XLS], [MS-CFB]). Test tooling only: client files are never written.

    python development-and-testing/testdata/synthetic/xls/generate.py

For every `development-and-testing/prototypes/exact/excel/fixtures/f*.xlsx` it writes `<name>.xls` and
`<name>.xls.key.json` next to this script: every cell's value as the .xlsx reader proved it (value at 15 significant
digits, the printed text from its number format, dates as ISO), and what an .xls cannot carry (formulas: an .xls
written here stores the cached result only, which is what a real .xls gives a reader without a formula engine).
Numbers are written as a NUMBER double, or as an RK record when the value is an integer that fits (both are read).
"""

from __future__ import annotations

import io
import json
import struct
import sys
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "packages" / "py"))
from pg.parsers.xlsx_a import BUILTIN, Workbook  # noqa: E402

SRC = ROOT / "development-and-testing" / "prototypes" / "exact" / "excel" / "fixtures"


def rec(rtype: int, body: bytes) -> bytes:
    return struct.pack("<HH", rtype, len(body)) + body


def xl_string(text: str, len_bytes: int = 2) -> bytes:
    high = any(ord(ch) > 255 for ch in text)
    chars = text.encode("utf-16-le") if high else text.encode("latin-1")
    head = struct.pack("<B" if len_bytes == 1 else "<H", len(text))
    return head + bytes([1 if high else 0]) + chars


def number_cell(rw: int, col: int, ixfe: int, value: Decimal) -> bytes:
    if value == value.to_integral() and -(1 << 29) <= int(value) < (1 << 29):
        return rec(0x027E, struct.pack("<HHHI", rw, col, ixfe, ((int(value) << 2) | 2) & 0xFFFFFFFF))
    return rec(0x0203, struct.pack("<HHHd", rw, col, ixfe, float(value)))  # float-ok: writing a test double


def workbook(sheets: list[tuple[str, list[dict]]], date1904: bool = False) -> bytes:
    formats: dict[str, int] = {code: fid for fid, code in BUILTIN.items()}
    custom: list[tuple[int, str]] = []
    xfs: list[int] = []
    xf_of: dict[int, int] = {}
    strings: list[str] = []
    sst: dict[str, int] = {}

    def fmt_id(code: str) -> int:
        if code not in formats:
            formats[code] = 164 + len(custom)
            custom.append((formats[code], code))
        return formats[code]

    def xf(code: str) -> int:
        fid = fmt_id(code or "General")
        if fid not in xf_of:
            xf_of[fid] = 16 + len(xfs)
            xfs.append(fid)
        return xf_of[fid]

    def s_index(text: str) -> int:
        if text not in sst:
            sst[text] = len(strings)
            strings.append(text)
        return sst[text]

    bodies = []
    for name, cells in sheets:
        out = []
        for c in cells:
            rw, col = c["row"] - 1, c["col"] - 1
            if c["kind"] in ("number", "date") or (c["kind"] in ("formula", "formula_cached") and c.get("value15")):
                value = Decimal(c.get("serial") or c.get("value15") or c.get("exact"))
                out.append(number_cell(rw, col, xf(c.get("numfmt") or "General"), value))
            elif c["kind"] == "text":
                out.append(rec(0x00FD, struct.pack("<HHHI", rw, col, xf("General"), s_index(str(c["value"])))))
            elif c["kind"] == "error":
                code = {"#NULL!": 0, "#DIV/0!": 7, "#VALUE!": 15, "#REF!": 23, "#NAME?": 29, "#NUM!": 36,
                        "#N/A": 42}.get(str(c["value"]), 42)
                out.append(rec(0x0205, struct.pack("<HHHBB", rw, col, xf("General"), code, 1)))
            elif c["kind"] == "bool":
                out.append(rec(0x0205, struct.pack("<HHHBB", rw, col, xf("General"), 1 if c["value"] else 0, 0)))
        rows = [c["row"] for c in cells] or [1]
        cols = [c["col"] for c in cells] or [1]
        dims = rec(0x0200, struct.pack("<IIHHH", min(rows) - 1, max(rows), min(cols) - 1, max(cols), 0))
        bodies.append(rec(0x0809, struct.pack("<HHHHII", 0x0600, 0x0010, 0x0DBB, 0x07CC, 0, 0x06)) + dims
                      + b"".join(out) + rec(0x000A, b""))

    glob = [rec(0x0809, struct.pack("<HHHHII", 0x0600, 0x0005, 0x0DBB, 0x07CC, 0, 0x06)),
            rec(0x0042, struct.pack("<H", 1200)), rec(0x0022, struct.pack("<H", 1 if date1904 else 0))]
    font = struct.pack("<HHHHHBBBB", 200, 0, 0x7FFF, 400, 0, 0, 0, 0, 0) + xl_string("Arial", 1)
    glob += [rec(0x0031, font)] * 5
    glob += [rec(0x041E, struct.pack("<H", fid) + xl_string(code)) for fid, code in custom]
    style = struct.pack("<HHHBBBBIIH", 0, 0, 0xFFF5, 0x20, 0, 0, 0, 0, 0, 0x20C0)
    glob += [rec(0x00E0, style)] * 15
    glob += [rec(0x00E0, struct.pack("<HHHBBBBIIH", 0, 0, 0x0001, 0x20, 0, 0, 0, 0, 0, 0x20C0))]
    glob += [rec(0x00E0, struct.pack("<HHHBBBBIIH", 0, fid, 0x0001, 0x20, 0, 0, 0, 0, 0, 0x20C0)) for fid in xfs]
    sst_chunks, cur = [], struct.pack("<II", len(strings), len(strings))
    for s in strings:
        piece = xl_string(s)
        if len(cur) + len(piece) > 8224:
            sst_chunks.append(cur)
            cur = b""
        cur += piece
    sst_chunks.append(cur)
    sst_bytes = rec(0x00FC, sst_chunks[0]) + b"".join(rec(0x003C, c) for c in sst_chunks[1:])
    sheet_recs = [rec(0x0085, struct.pack("<IBB", 0, 0, 0) + xl_string(name, 1)) for name, _ in sheets]
    head = b"".join(glob) + b"".join(sheet_recs) + sst_bytes + rec(0x000A, b"")
    offsets, pos = [], len(head)
    for body in bodies:
        offsets.append(pos)
        pos += len(body)
    fixed = b"".join(glob)
    for (name, _), off in zip(sheets, offsets):
        fixed += rec(0x0085, struct.pack("<IBB", off, 0, 0) + xl_string(name, 1))
    stream = fixed + sst_bytes + rec(0x000A, b"") + b"".join(bodies)
    return compound("Workbook", stream)


def compound(name: str, stream: bytes) -> bytes:
    """A minimal OLE2 file with one stream (512-byte sectors; the stream padded past the 4096-byte mini cutoff).
    Like files Excel writes, it carries an (empty) mini stream and mini FAT: some readers expect both."""
    data = stream + b"\0" * (-len(stream) % 512)
    if len(data) < 4096:
        data += b"\0" * (4096 - len(data))
    size = len(data)                  # Excel too pads a small Workbook stream with zeros to the 4096-byte cutoff
    n_data = len(data) // 512
    dir_sid, minifat_sid, mini_sid = n_data, n_data + 1, n_data + 2
    n_fat = 1
    while (n_data + 3 + n_fat) > n_fat * 128:
        n_fat += 1
    fat_sids = list(range(n_data + 3, n_data + 3 + n_fat))
    fat = list(range(1, n_data)) + [0xFFFFFFFE]                     # the stream chain
    fat += [0xFFFFFFFE, 0xFFFFFFFE, 0xFFFFFFFE]                      # directory, mini FAT, mini stream
    fat += [0xFFFFFFFD] * n_fat                                      # the FAT sectors
    fat += [0xFFFFFFFF] * (n_fat * 128 - len(fat))

    def entry(nm: str, kind: int, child: int, start: int, sz: int) -> bytes:
        raw = nm.encode("utf-16-le") + b"\0\0"
        return (raw.ljust(64, b"\0") + struct.pack("<HBB", len(raw), kind, 1)
                + struct.pack("<III", 0xFFFFFFFF, 0xFFFFFFFF, child) + b"\0" * 16 + struct.pack("<I", 0)
                + b"\0" * 16 + struct.pack("<IQ", start, sz))
    unused = b"\0" * 64 + struct.pack("<HBB", 0, 0, 0) + struct.pack("<III", 0xFFFFFFFF, 0xFFFFFFFF,
                                                                    0xFFFFFFFF) + b"\0" * 48
    directory = entry("Root Entry", 5, 1, mini_sid, 64) + entry(name, 2, 0xFFFFFFFF, 0, size) + unused * 2
    minifat = struct.pack("<I", 0xFFFFFFFE) + struct.pack("<127I", *([0xFFFFFFFF] * 127))
    difat = fat_sids + [0xFFFFFFFF] * (109 - len(fat_sids))
    header = (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 16
              + struct.pack("<HHHHH", 0x3E, 3, 0xFFFE, 9, 6) + b"\0" * 6
              + struct.pack("<IIIIIIIII", 0, n_fat, dir_sid, 0, 4096, minifat_sid, 1, 0xFFFFFFFE, 0)
              + struct.pack("<109I", *difat))
    fat_bytes = struct.pack(f"<{len(fat)}I", *fat)
    return header + data + directory + minifat + b"\0" * 512 + fat_bytes


def main() -> None:
    for src in sorted(SRC.glob("f*.xlsx")):
        wb = Workbook(io.BytesIO(src.read_bytes()))
        sheets, key = [], {}
        for sh in wb.sheets:
            cells = wb.sheet_cells(sh["name"])
            sheets.append((sh["name"], cells))
            for c in cells:
                where = f"{sh['name']}!{c['ref']}"
                if c["kind"] == "number":
                    key[where] = {"value15": c["value15"], "printed": c["printed"]}
                elif c["kind"] == "date":
                    key[where] = {"date": c["date"]}
                elif c["kind"] in ("formula", "formula_cached") and c.get("value15"):
                    key[where] = {"value15": c["value15"], "printed": c.get("printed"), "formula_cached": True}
                elif c["kind"] == "text":
                    key[where] = {"text": c["value"]}
                elif c["kind"] == "error":
                    key[where] = {"error": c["value"]}
                elif c["kind"] == "formula_no_cache":
                    key[where] = {"absent": "a formula with no cached value: an .xls stores none, so the cell is empty"}
        out = HERE / (src.stem + ".xls")
        out.write_bytes(workbook(sheets, wb.date1904))
        (HERE / (src.stem + ".xls.key.json")).write_text(json.dumps(
            {"source": src.name, "cells": key}, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
