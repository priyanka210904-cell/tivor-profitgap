"""A minimal Excel binary workbook (.xlsb, [MS-XLSB]) writer for tests: no library writes .xlsb, so synthetic ones
are built record by record. Numbers are written as BrtCellReal (an IEEE double) or BrtCellRk (the compact form
Excel uses for 2-decimal money and small integers); text as shared strings; a cell may carry a number format
(e.g. a date format, so 45383 is printed as a date)."""

from __future__ import annotations

import io
import struct
import zipfile
from decimal import Decimal


def _var(n: int, max_bytes: int) -> bytes:
    out = bytearray()
    for _ in range(max_bytes):
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            break
    return bytes(out)


def rec(rid: int, body: bytes = b"") -> bytes:
    """A record: its type number ([MS-XLSB] 2.1.4, e.g. BrtBeginBook = 131) and its size, each a 7-bit varint (131
    is stored 83 01), then its body."""
    return _var(rid, 2) + _var(len(body), 4) + body


def wstr(s: str) -> bytes:
    return struct.pack("<I", len(s)) + s.encode("utf-16-le")


def _style(ixfe: int) -> bytes:
    return struct.pack("<I", ixfe & 0xFFFFFF)


def rk(value: Decimal) -> int | None:
    """The RK form of a value when it has one (an integer, or 2 decimals times 100), else None."""
    for scaled, flag in ((value, 0), (value * 100, 1)):
        if scaled == scaled.to_integral() and -(1 << 29) <= int(scaled) < (1 << 29):
            return ((int(scaled) << 2) | 0x02 | flag) & 0xFFFFFFFF
    return None


def make_xlsb(sheets: dict[str, list[list]], formats: dict[tuple[str, int, int], str] | None = None) -> bytes:
    """sheets: name -> rows of cells (str text, Decimal number, or None). formats: (sheet, row, col) -> number format
    code for that cell (0-based row and col)."""
    formats = formats or {}
    codes = sorted(set(formats.values()), key=str)
    custom = [c for c in codes if isinstance(c, str)]
    fmt_id = {c: 164 + k for k, c in enumerate(custom)}                # custom number formats start at 164
    fmt_id.update({c: c for c in codes if isinstance(c, int)})         # a built-in format by its number (14 = date)
    xf_of = {c: 1 + k for k, c in enumerate(codes)}                    # XF 0 = General
    strings: list[str] = []
    sst: dict[str, int] = {}

    styles = rec(278) + rec(615, struct.pack("<I", len(custom)))
    for c in custom:
        styles += rec(44, struct.pack("<H", fmt_id[c]) + wstr(c))
    styles += rec(616) + rec(617, struct.pack("<I", 1 + len(codes)))
    for ifmt in [0] + [fmt_id[c] for c in codes]:
        styles += rec(47, struct.pack("<HHHHHBBHBB", 0xFFFF, ifmt, 0, 0, 0, 0, 0, 0, 0, 0))   # 16 bytes
    styles += rec(618) + rec(279)

    sheet_parts = {}
    for n, (name, rows) in enumerate(sheets.items(), start=1):
        width = max((len(r) for r in rows), default=1)
        body = rec(129) + rec(148, struct.pack("<IIII", 0, max(len(rows) - 1, 0), 0, max(width - 1, 0)))
        body += rec(145)
        for r, row in enumerate(rows):
            body += rec(0, struct.pack("<IIHBBBI", r, 0, 300, 0, 0, 0, 0))
            for c, v in enumerate(row):
                if v is None or v == "":
                    continue
                ixfe = xf_of.get(formats.get((name, r, c)), 0)
                if isinstance(v, Decimal):
                    k = rk(v)
                    if k is not None:
                        body += rec(2, struct.pack("<I", c) + _style(ixfe) + struct.pack("<I", k))
                    else:
                        body += rec(5, struct.pack("<I", c) + _style(ixfe) + struct.pack("<d", float(v)))   # float-ok: test writer
                else:
                    if v not in sst:
                        sst[v] = len(strings)
                        strings.append(v)
                    body += rec(7, struct.pack("<I", c) + _style(ixfe) + struct.pack("<I", sst[v]))
        body += rec(146) + rec(130)
        sheet_parts[f"xl/worksheets/sheet{n}.bin"] = body

    shared = rec(159, struct.pack("<II", len(strings), len(strings)))
    for s in strings:
        shared += rec(19, b"\x00" + wstr(s))
    shared += rec(160)

    book = rec(131) + rec(153, struct.pack("<II", 0, 0) + wstr("")) + rec(143)
    rels = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">']
    for n, name in enumerate(sheets, start=1):
        book += rec(156, struct.pack("<II", 0, n) + wstr(f"rId{n}") + wstr(name))
        rels.append(f'<Relationship Id="rId{n}" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                    f'relationships/worksheet" Target="worksheets/sheet{n}.bin"/>')
    k = len(sheets)
    rels.append(f'<Relationship Id="rId{k + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                'relationships/styles" Target="styles.bin"/>')
    rels.append(f'<Relationship Id="rId{k + 2}" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                'relationships/sharedStrings" Target="sharedStrings.bin"/>')
    rels.append("</Relationships>")
    book += rec(144) + rec(132)

    ct = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="bin" ContentType="application/vnd.ms-excel.sheet.binary.macroEnabled.main"/>'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/xl/workbook.bin" ContentType="application/vnd.ms-excel.sheet.binary.macroEnabled.main"/>']
    for part in sheet_parts:
        ct.append(f'<Override PartName="/{part}" ContentType="application/vnd.ms-excel.worksheet"/>')
    ct.append('<Override PartName="/xl/styles.bin" ContentType="application/vnd.ms-excel.styles"/>'
              '<Override PartName="/xl/sharedStrings.bin" ContentType="application/vnd.ms-excel.sharedStrings"/>'
              "</Types>")
    root_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                 '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                 'officeDocument" Target="xl/workbook.bin"/></Relationships>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "".join(ct))
        z.writestr("_rels/.rels", root_rels)
        z.writestr("xl/workbook.bin", book)
        z.writestr("xl/_rels/workbook.bin.rels", "".join(rels))
        z.writestr("xl/styles.bin", styles)
        z.writestr("xl/sharedStrings.bin", shared)
        for part, body in sheet_parts.items():
            z.writestr(part, body)
    return buf.getvalue()
