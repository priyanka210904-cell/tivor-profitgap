"""Re-reading values in the original PDF, Word and Excel files (04 §6.2: a record's `inventory_ids` are what
`locator.reread` checks; 04 A-12).

Engine A's cell inventory is copied, not merged, from branch SPC-RNG at commit 5baa4fb (steps 4-5, owner decision
2026-10-28): `csv_a`, `docx_a`, `pdf_a`, `xlsx_a` and their helpers `inventory`, `flags`, `textdecode`, `money`,
with only their imports changed to this package. Steps 6-8 use it to prove that a frozen value is printed in the
original; it never supplies a value. CSV keeps the re-read of `pg.freeze.locator`.
"""

from __future__ import annotations

from pg.reread import docx_a, pdf_a, xlsx_a

FORMATS = {".pdf": "pdf", ".xlsx": "xlsx", ".xlsm": "xlsx", ".docx": "docx",
           # added for the legacy and structured readers (originals are stored as <file_id>.<format>):
           ".xls": "xls", ".doc": "doc", ".ofx": "ofx", ".qfx": "ofx", ".qbo": "ofx", ".xml_tally": "xml_tally",
           ".xbrl": "xbrl", ".ixbrl": "ixbrl"}
STRUCTURED = {"ofx", "xml_tally", "xbrl", "ixbrl"}


def inventory(data: bytes, fmt: str, file_sha256: str) -> dict | None:
    """Engine A's inventory of one original (every printed cell with its place), or None for another format."""
    if fmt == "pdf":
        return pdf_a.inventory_pdf(data, file_sha256)
    if fmt == "xlsx":
        return xlsx_a.inventory_xlsx(data, file_sha256)
    if fmt == "docx":
        return docx_a.inventory_docx(data, file_sha256)
    if fmt == "xls":
        from pg.parsers.xls_a import inventory_xls
        return inventory_xls(data, file_sha256)
    if fmt == "doc":                     # the original bytes, read directly (never converted); a re-read only proves
        from pg.docread.docexact import inventory_doc    # the printed text is there, it never supplies a value
        return inventory_doc(data, file_sha256)
    if fmt in STRUCTURED:                # xml locators: the element path engine A recorded
        from pg.parsers import PROBE_CTX, read_structured_a
        return read_structured_a(data, fmt, file_sha256, {**PROBE_CTX, "format": fmt})[0]
    return None


def find_in_cells(inv: dict, cell_ids: list[str], printed: str) -> str | None:
    """`printed` when one of the record's own cells prints exactly those characters; else None. A value cut out of a
    longer cell (the inventory's `span`) counts when the cell's text holds those characters."""
    texts = [inv["cells"][c]["printed_text"] for c in cell_ids if c in inv["cells"]]
    if printed in texts or any(printed and printed in t for t in texts):
        return printed
    return None
