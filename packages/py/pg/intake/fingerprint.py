"""Format detection by content and the format fingerprint (04 step 1; 02 `recipes.format_fingerprint` = "hash of
layout features"). Two files of the same layout (same producer export, same columns and sheets) get the same
fingerprint, so a saved recipe template is reused; the fingerprint never contains a client value.

    detect_format(data, "statement.csv")   # -> "csv" | "tsv" | "txt" | "xlsx" | "xlsm" | "xls" | "pdf" | "docx" | ...
    layout_fingerprint(inventory)          # -> "csv:3f9a…" (format + header shape, digits and values removed);
                                           #    `inventory` = engine A's (pg.parsers.inventory_a)
    format_fingerprint(conn, file_id)      # the hook step 3 uses; None when the file cannot be read yet
"""

from __future__ import annotations

import hashlib
import io
import re
import zipfile

OLE2 = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def detect_format(data: bytes, name: str = "") -> str:
    """By content, never by extension alone (a .xlsx renamed .pdf is Excel, 04 P1-3)."""
    head = data[:8]
    if head.startswith(b"%PDF"):
        return "pdf"
    if head == OLE2:                                     # legacy Office: which stream the container holds decides
        from pg.core.cfb import CFBError, CompoundFile
        try:
            cf = CompoundFile(data)
        except CFBError:
            return "unknown"
        if cf.has("WordDocument"):
            return "doc"
        if cf.has("Workbook") or cf.has("Book"):
            return "xls"
        return "unknown"
    if head.startswith(b"PK"):
        try:
            names = set(zipfile.ZipFile(io.BytesIO(data)).namelist())
        except zipfile.BadZipFile:
            return "unknown"
        if "xl/workbook.xml" in names:
            return "xlsm" if "xl/vbaProject.bin" in names else "xlsx"
        if "xl/workbook.bin" in names:
            return "xlsb"
        if "word/document.xml" in names:
            return "docx"
        return "unknown"
    codec = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8"
    text = data[:8192].decode(codec, "ignore").lstrip("\ufeff").lstrip()
    if text.startswith("OFXHEADER") or "<OFX>" in text[:4000] or "<?OFX" in text[:400]:
        return "ofx"
    if text.startswith("<?xml") or text.startswith("<"):
        big = data[:200000].decode(codec, "ignore")
        if "TALLYMESSAGE" in big:
            return "xml_tally"
        if "http://www.xbrl.org/2013/inlineXBRL" in big or "http://www.xbrl.org/2008/inlineXBRL" in big:
            return "ixbrl"
        if "http://www.xbrl.org/2003/instance" in big:
            return "xbrl"
        return "xml"
    if re.match(rb"^[\x89]PNG|^\xff\xd8\xff|^GIF8|^II\*\x00|^MM\x00\*", data[:4]):
        return "image"
    lines = [l for l in text.splitlines()[:50] if l.strip()]
    if lines and sum(l.count("\t") > 0 for l in lines) * 5 >= len(lines) * 4:
        return "tsv"
    if lines and sum(l.count(",") > 0 or l.count(";") > 0 or l.count("|") > 0 for l in lines) * 5 >= len(lines) * 4:
        return "csv"
    return "txt"


def _shape(text: str) -> str:
    """Layout words only: lower case, digits replaced, spaces collapsed."""
    return re.sub(r"\s+", " ", re.sub(r"\d", "#", text.strip().lower()))


def layout_fingerprint(inv: dict) -> str:
    """Per sheet (Excel) or part (Word), or once for the whole file (CSV, PDF): the first row in the first 30 that
    has at least two cells, all of them text (the header), with digits and spaces normalised."""
    groups: dict = {}
    for row in inv["rows"]:
        groups.setdefault(row.get("sheet") or row.get("part"), []).append(row)
    parts = [inv["format"]]
    for key, rows in groups.items():
        header = []
        for row in rows[:30]:
            cells = [inv["cells"][c] for c in row["cells"] if c]
            if len(cells) >= 2 and all(c["kind"] == "text" for c in cells):
                header = cells
                break
        parts.append(f"{_shape(key or '')}|{len(header)}|" + "¦".join(_shape(c["printed_text"]) for c in header))
    return f"{inv['format']}:" + hashlib.sha256("\n".join(parts).encode()).hexdigest()[:24]


def format_fingerprint(conn, file_id: str) -> str | None:
    """The file's fingerprint from engine A's inventory; None when no engine reads it (a scan, an unknown format)."""
    from pg.core.file_limits import UnsafeFile
    from pg.crypto.files import read_file
    from pg.parsers import inventory_a

    row = conn.execute("SELECT format::text, encode(sha256, 'hex') FROM files WHERE id = %s", (file_id,)).fetchone()
    if row is None or row[0] is None:
        return None
    try:
        inv = inventory_a(read_file(conn, file_id), row[0], row[1], render_check=False)   # layout only
    except (FileNotFoundError, UnsafeFile):
        return None
    if inv is None or not inv["rows"]:
        return None
    return layout_fingerprint(inv)
