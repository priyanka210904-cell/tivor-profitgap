"""Engine A (legacy Excel 97–2003 `.xls`; 04 §5.5 "Legacy .xls"): our own BIFF8 reader over the original bytes.

The workbook lives in the `Workbook` stream of an OLE2 compound file (pg.core.cfb). Each cell record is read
directly: NUMBER (an IEEE 754 double), RK and MULRK (compressed numbers), LABELSST (a shared string), LABEL,
FORMULA (its cached result), BOOLERR. A double is decoded bit by bit into an exact Decimal (no float is ever made),
then rounded to 15 significant digits: the value the person typed (the same rule as an .xlsx `<v>`). The printed text
is rendered from the cell's own number format with the same formatter as the .xlsx reader (pg.parsers.xlsx_a.render);
dates use the workbook's 1900 or 1904 system.

What .xls cannot give: formulas are stored as compiled tokens, so nothing is recomputed (footing uses the stored
values) and the file is single source unless its twin passes (04 §5.5). Encrypted workbooks (FILEPASS) and Excel 95
(BIFF5) files are refused with the reason; the client is asked for .xlsx or CSV.
Flags: hidden rows, columns and sheets (`hidden_cell`), merged cells (`merged_cell`), integers of 16+ digits
(`possible_truncated_id`), a stored value with more decimals than printed (`stored_vs_printed_mismatch`), numbers stored
as text (`number_as_text`), formulas whose cached result is an error (`unsupported_formula`).

The spec's library for this is xlrd 2.0.2 (floats only); it is not installable here, and this reader is exact
without it (deviation recorded in build/PROGRESS.md). Engine B for .xls is python-calamine (pg.parsers_b.xlsx_b).
"""

from __future__ import annotations

import struct
from decimal import Decimal

from pg.core import inventory, money
from pg.core.flags import flag
from pg.core.cfb import CFBError, CompoundFile
from pg.parsers.xlsx_a import BUILTIN, is_date_format, render, serial_to_date, sig15

ENGINE = "A:biff8-exact@1.0"


ERRORS = {0x00: "#NULL!", 0x07: "#DIV/0!", 0x0F: "#VALUE!", 0x17: "#REF!", 0x1D: "#NAME?", 0x24: "#NUM!",
          0x2A: "#N/A"}                                          # [MS-XLS] 2.5.97.2 BErr


class XLSError(ValueError):
    pass


def double_exact(raw: bytes) -> Decimal:
    """An IEEE 754 binary64 value, decoded exactly (every bit) into a Decimal."""
    bits = struct.unpack("<Q", raw)[0]
    sign, exp, frac = bits >> 63, (bits >> 52) & 0x7FF, bits & ((1 << 52) - 1)
    if exp == 0x7FF:
        raise XLSError("a cell holds infinity or NaN")
    if exp == 0:
        mant, e = frac, -1074
    else:
        mant, e = frac | (1 << 52), exp - 1075
    value = Decimal(mant << e) if e >= 0 else Decimal(f"{mant * 5 ** (-e)}E{e}")   # exact: no context rounding
    return -value if sign else value


def rk_exact(rk: int) -> Decimal:
    """An RK number: a 30-bit integer or the top 30 bits of a double, optionally divided by 100."""
    if rk & 2:
        n = rk >> 2
        value = Decimal(n - (1 << 30) if n & (1 << 29) else n)
    else:
        value = double_exact(struct.pack("<Q", (rk & 0xFFFFFFFC) << 32))
    return value / 100 if rk & 1 else value


def _records(stream: bytes):
    pos = 0
    while pos + 4 <= len(stream):
        rtype, size = struct.unpack_from("<HH", stream, pos)
        yield pos, rtype, stream[pos + 4:pos + 4 + size]
        pos += 4 + size


class _Chunks:
    """Bytes of a record plus its CONTINUE records, for strings that cross record boundaries (SST)."""

    def __init__(self, chunks: list[bytes]):
        self.chunks, self.i, self.p = chunks, 0, 0

    def take(self, n: int) -> bytes:
        out = b""
        while n:
            if self.p >= len(self.chunks[self.i]):
                self.i, self.p = self.i + 1, 0
                if self.i >= len(self.chunks):
                    raise XLSError("a shared string runs past the end of its records")
            part = self.chunks[self.i][self.p:self.p + n]
            out += part
            self.p += len(part)
            n -= len(part)
        return out

    def chars(self, cch: int, high: bool) -> str:
        out = []
        while cch:
            if self.p >= len(self.chunks[self.i]):         # a new CONTINUE: it starts with its own width flag
                self.i, self.p = self.i + 1, 0
                if self.i >= len(self.chunks):
                    raise XLSError("a shared string runs past the end of its records")
                high = bool(self.chunks[self.i][0] & 1)
                self.p = 1
            width = 2 if high else 1
            avail = (len(self.chunks[self.i]) - self.p) // width
            n = min(cch, avail)
            raw = self.chunks[self.i][self.p:self.p + n * width]
            out.append(raw.decode("utf-16-le") if high else raw.decode("latin-1"))
            self.p += n * width
            cch -= n
        return "".join(out)


def _sst(chunks: list[bytes]) -> list[str]:
    r = _Chunks(chunks)
    _, unique = struct.unpack("<II", r.take(8))
    out = []
    for _ in range(unique):
        cch = struct.unpack("<H", r.take(2))[0]
        grbit = r.take(1)[0]
        runs = struct.unpack("<H", r.take(2))[0] if grbit & 0x08 else 0
        ext = struct.unpack("<I", r.take(4))[0] if grbit & 0x04 else 0
        out.append(r.chars(cch, bool(grbit & 1)))
        r.take(4 * runs)
        r.take(ext)
    return out


def _unicode(data: bytes, pos: int, len_bytes: int = 2) -> tuple[str, int]:
    cch = data[pos] if len_bytes == 1 else struct.unpack_from("<H", data, pos)[0]
    pos += len_bytes
    grbit = data[pos]
    pos += 1
    runs = ext = 0
    if grbit & 0x08:
        runs = struct.unpack_from("<H", data, pos)[0]
        pos += 2
    if grbit & 0x04:
        ext = struct.unpack_from("<I", data, pos)[0]
        pos += 4
    width = 2 if grbit & 1 else 1
    raw = data[pos:pos + cch * width]
    text = raw.decode("utf-16-le") if width == 2 else raw.decode("latin-1")
    return text, pos + cch * width + 4 * runs + ext


def _col(n: int) -> str:
    s, n = "", n + 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


class Book:
    def __init__(self, data: bytes):
        try:
            cf = CompoundFile(data)
        except CFBError as e:
            raise XLSError(str(e)) from e
        name = "Workbook" if cf.has("Workbook") else "Book" if cf.has("Book") else None
        if name is None:
            raise XLSError("no Workbook stream: not an Excel 97-2003 file")
        try:
            self.stream = cf.stream(name)
        except CFBError as e:
            raise XLSError(str(e)) from e
        self.formats: dict[int, str] = {}
        self.xf_fmt: list[int] = []
        self.date1904 = False
        self.sheets: list[dict] = []
        self.sst: list[str] = []
        self._globals()

    def _globals(self) -> None:
        records = list(_records(self.stream))
        if not records or records[0][1] != 0x0809 or struct.unpack_from("<H", records[0][2], 0)[0] != 0x0600:
            raise XLSError("an Excel 95 (BIFF5) or older file: please send .xlsx or CSV")
        for i, (pos, rtype, body) in enumerate(records):
            if rtype == 0x000A:                                  # EOF of the globals
                break
            if rtype == 0x002F:
                raise XLSError("the workbook is password-protected: please send it without a password")
            if rtype == 0x0022:
                self.date1904 = struct.unpack_from("<H", body, 0)[0] == 1
            elif rtype == 0x041E:
                ifmt = struct.unpack_from("<H", body, 0)[0]
                self.formats[ifmt] = _unicode(body, 2)[0]
            elif rtype == 0x00E0:
                self.xf_fmt.append(struct.unpack_from("<H", body, 2)[0])
            elif rtype == 0x0085:
                offset = struct.unpack_from("<I", body, 0)[0]
                state, kind = body[4], body[5]
                sheet_name = _unicode(body, 6, 1)[0]
                self.sheets.append({"name": sheet_name, "offset": offset, "hidden": state != 0, "kind": kind})
            elif rtype == 0x00FC:
                chunks = [body]
                for _, t2, b2 in records[i + 1:]:
                    if t2 != 0x003C:
                        break
                    chunks.append(b2)
                self.sst = _sst(chunks)

    def fmt(self, ixfe: int) -> tuple[int, str]:
        fid = self.xf_fmt[ixfe] if ixfe < len(self.xf_fmt) else 0
        return fid, self.formats.get(fid, BUILTIN.get(fid, "General"))

    def cells(self, sheet: dict) -> tuple[list[dict], set[int], set[int], list[tuple]]:
        out, hidden_rows, hidden_cols, merges = [], set(), set(), []
        pending_string = None
        for _, rtype, body in _records(self.stream[sheet["offset"]:]):
            if rtype == 0x000A:
                break
            if rtype == 0x0208:                                    # ROW
                rw = struct.unpack_from("<H", body, 0)[0]
                if len(body) >= 16 and struct.unpack_from("<I", body, 12)[0] & 0x20:
                    hidden_rows.add(rw)
            elif rtype == 0x007D:                                  # COLINFO
                first, last, _, _, opts = struct.unpack_from("<HHHHH", body, 0)
                if opts & 1:
                    hidden_cols.update(range(first, last + 1))
            elif rtype == 0x00E5:                                  # MERGEDCELLS
                n = struct.unpack_from("<H", body, 0)[0]
                merges += [struct.unpack_from("<HHHH", body, 2 + 8 * k) for k in range(n)]
            elif rtype == 0x00FD:                                  # LABELSST
                rw, col, ixfe, isst = struct.unpack_from("<HHHI", body, 0)
                out.append({"row": rw, "col": col, "ixfe": ixfe, "type": "text",
                            "text": self.sst[isst] if isst < len(self.sst) else ""})
            elif rtype in (0x0204, 0x00D6):                        # LABEL, RSTRING
                rw, col, ixfe = struct.unpack_from("<HHH", body, 0)
                out.append({"row": rw, "col": col, "ixfe": ixfe, "type": "text", "text": _unicode(body, 6)[0]})
            elif rtype == 0x0203:                                  # NUMBER
                rw, col, ixfe = struct.unpack_from("<HHH", body, 0)
                out.append({"row": rw, "col": col, "ixfe": ixfe, "type": "number",
                            "exact": double_exact(body[6:14])})
            elif rtype == 0x027E:                                  # RK
                rw, col, ixfe, rk = struct.unpack_from("<HHHI", body, 0)
                out.append({"row": rw, "col": col, "ixfe": ixfe, "type": "number", "exact": rk_exact(rk)})
            elif rtype == 0x00BD:                                  # MULRK
                rw, first = struct.unpack_from("<HH", body, 0)
                n = (len(body) - 6) // 6
                for k in range(n):
                    ixfe, rk = struct.unpack_from("<HI", body, 4 + 6 * k)
                    out.append({"row": rw, "col": first + k, "ixfe": ixfe, "type": "number", "exact": rk_exact(rk)})
            elif rtype == 0x0006:                                  # FORMULA: its cached result
                rw, col, ixfe = struct.unpack_from("<HHH", body, 0)
                res = body[6:14]
                cell = {"row": rw, "col": col, "ixfe": ixfe, "formula": True}
                if res[6:8] == b"\xff\xff":
                    kind = res[0]
                    if kind == 0:
                        cell.update(type="text", text="", empty_result=True)
                        pending_string = cell
                    elif kind == 1:
                        cell.update(type="bool", text="TRUE" if res[2] else "FALSE")
                    elif kind == 2:
                        cell.update(type="error", text=ERRORS.get(res[2], "#ERROR"))
                    else:                                       # 3: an empty-string result
                        cell.update(type="text", text="", empty_result=True)
                else:
                    cell.update(type="number", exact=double_exact(res))
                out.append(cell)
            elif rtype == 0x0207 and pending_string is not None:    # STRING: a formula's text result
                pending_string["text"] = _unicode(body, 0)[0]
                pending_string["empty_result"] = pending_string["text"] == ""
                pending_string = None
            elif rtype == 0x0205:                                  # BOOLERR
                rw, col, ixfe = struct.unpack_from("<HHH", body, 0)
                out.append({"row": rw, "col": col, "ixfe": ixfe, "type": "error" if body[7] else "bool",
                            "text": (ERRORS.get(body[6], "#ERROR") if body[7] else ("TRUE" if body[6] else "FALSE"))})
        return out, hidden_rows, hidden_cols, merges


def _dstr(d: Decimal) -> str:
    s = format(d, "f")
    return (s.rstrip("0").rstrip(".") if "." in s else s) or "0"


def _cell_text(book: Book, c: dict, sheet: dict, hidden: bool, merged: bool) -> tuple[str, dict]:
    extra = {"cell": f"{_col(c['col'])}{c['row'] + 1}", "row": c["row"] + 1, "flags": []}
    if hidden:
        extra["flags"].append("hidden_cell")
    if merged:
        extra["flags"].append("merged_cell")
    if c["type"] == "number":
        fid, code = book.fmt(c["ixfe"])
        v15 = sig15(c["exact"])
        if v15.copy_abs() >= Decimal("1E15") and v15 == v15.to_integral():
            extra["flags"].append("possible_truncated_id")
        if is_date_format(code, fid):
            iso, _, _ = serial_to_date(v15, book.date1904)
            return iso, {**extra, "kind": "date", "value": iso}
        text, info = render(v15, code, fid)
        dec = info.get("decimals")
        if dec is not None and not info.get("percent") and info.get("scale", 1) == 1 \
                and v15 != v15.quantize(Decimal(1).scaleb(-dec), rounding="ROUND_HALF_UP"):
            extra["flags"].append("stored_vs_printed_mismatch")
        return text, {**extra, "kind": "money", "value": _dstr(v15)}
    if c["type"] == "error":
        return c["text"], {**extra, "kind": "text", "flags": extra["flags"] + ["unsupported_formula"]}
    if c["type"] == "bool":
        return c["text"], {**extra, "kind": "text"}
    text = c.get("text", "")
    n = money.tokenize(text) if text.strip() else None
    if n is not None and n.kind == "number" and not n.problem and not text.strip().isalpha():
        parsed = money.parse(text, None)
        if parsed is not None and parsed.value is not None:
            return text, {**extra, "kind": "money", "value": str(parsed.value), "flags": extra["flags"] +
                          ["number_as_text"]}
    return text, {**extra, "kind": "text"}


def inventory_xls(data: bytes, file_sha256: str) -> dict:
    """The cell inventory of an .xls, in the same shape as the .xlsx inventory (locator kind `xlsx`: sheet, cell)."""
    try:
        book = Book(data)
    except (struct.error, IndexError) as e:            # a damaged record: refused, never half-read
        return inventory.build(ENGINE, file_sha256, "xlsx", "", [], [flag("excluded_row", f"the .xls is damaged ({e})")])
    except XLSError as e:
        return inventory.build(ENGINE, file_sha256, "xlsx", "", [], [flag("excluded_row", str(e))])
    rows, flags = [], []
    for sheet in book.sheets:
        if sheet["kind"] != 0:
            continue
        cells, hidden_rows, hidden_cols, merges = book.cells(sheet)
        if sheet["hidden"]:
            flags.append(flag("hidden_cell", f"sheet {sheet['name']!r} is hidden"))
        merged = {(r, c) for r1, r2, c1, c2 in merges for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)
                  if (r, c) != (r1, c1)}
        by_row: dict[int, dict[int, dict]] = {}
        for c in cells:
            by_row.setdefault(c["row"], {})[c["col"]] = c
        for r in sorted(by_row):
            line = by_row[r]
            out = []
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
