"""Reader A = engine A (builds the inventory) + recipe A + the interpreter (understands the inventory)."""

from __future__ import annotations

from pg.core import file_limits
from pg.parsers import csv_a, doc_a, docx_a, ofx_a, pdf_a, tally_a, xbrl_a, xls_a, xlsb_a, xlsx_a
from pg.parsers.structured import STRUCTURED
from pg.recipes.reader_interpret import cannot_extract, interpret

ENGINES = {"csv": csv_a, "tsv": csv_a, "txt": csv_a, "pdf": pdf_a, "xlsx": xlsx_a, "xlsm": xlsx_a, "docx": docx_a,
           "xls": xls_a, "xlsb": xlsb_a, "doc": doc_a, "ofx": ofx_a, "xml_tally": tally_a, "xbrl": xbrl_a,
           "ixbrl": xbrl_a}
# Structured files (Tally XML, OFX/QFX/.qbo, XBRL, inline XBRL) name their own fields: engine A reads them into records
# itself, with no recipe (both readers are code; pg.parsers.structured). An .xls reads into the Excel family and a .doc
# into the Word family, so their recipes use the Excel and Word grammar.
PROBE_CTX = {"job_id": None, "file_id": None, "file_sha256": None, "doc": None, "format": None, "currency": None,
             "locale": {}}


def read_structured_a(data: bytes, fmt: str, file_sha256: str, ctx: dict) -> tuple[dict | None, dict]:
    file_limits.check(data, fmt)
    return ENGINES[fmt].read(data, file_sha256, ctx)


def inventory_a(data: bytes, fmt: str, file_sha256: str, recipe: dict | None = None,
                render_check: bool = True) -> dict | None:
    """Engine A's inventory, or None if there is no engine A for this format yet. A file over a size limit is refused
    before it is opened (pg.core.file_limits.UnsafeFile). render_check=False skips the PDF render check (text and
    layout only: intake and the layout fingerprint)."""
    file_limits.check(data, fmt)
    if fmt == "pdf":
        return pdf_a.inventory_pdf(data, file_sha256, render_check=render_check)
    if fmt in ("xlsx", "xlsm"):
        return xlsx_a.inventory_xlsx(data, file_sha256)
    if fmt == "docx":
        return docx_a.inventory_docx(data, file_sha256)
    if fmt == "xlsb":
        return xlsb_a.inventory_xlsb(data, file_sha256)
    if fmt == "xls":
        return xls_a.inventory_xls(data, file_sha256)
    if fmt == "doc":
        return doc_a.inventory_doc(data, file_sha256)
    if fmt in STRUCTURED:
        return ENGINES[fmt].read(data, file_sha256, {**PROBE_CTX, "format": fmt})[0]
    if fmt not in ENGINES:
        return None
    if fmt == "txt" and ((recipe or {}).get("format") == "txt_fixed"
                         or ((recipe or {}).get("format") != "csv" and csv_a.looks_fixed_width(data))):
        return csv_a.inventory_fixed(data, file_sha256)          # a fixed-width text file: one cell per line
    text = (recipe or {}).get("text", {})
    return csv_a.inventory_csv(data, file_sha256, text.get("delimiter"), text.get("quote_char", '"'))


def read_a(inv: dict | None, recipe: dict | None, ctx: dict) -> dict:
    if inv is None:
        if ctx.get("format") == "doc" and doc_a.unavailable():
            return cannot_extract(ctx, "A", doc_a.unavailable())
        return cannot_extract(ctx, "A", f"no exact reader for {ctx['format']} files yet")
    scan = next((f["code"] for f in inv["flags"] if f["code"] in ("cannot_extract_no_text_layer", "ocr_layer_only")), None)
    if not inv["rows"] and scan:  # a scan has no text to find a recipe by: say so, never guess
        return cannot_extract(ctx, "A", "the file has no printed text layer (a scan); it is never guessed",
                              inv["engine"], None, scan)
    if recipe is None:
        return cannot_extract(ctx, "A", "no recipe for this layout yet (step 3)", inv["engine"])
    return interpret(recipe, inv, ctx, "A")
