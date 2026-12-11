"""Reader B = engine B + recipe B + the interpreter. It never sees recipe A or reader A's output.

Today reader B is code. Later a fresh AI session takes this place; it may hand in records instead of a recipe,
and `accept_records` takes them only if every value is really in the cell it names.
"""

from __future__ import annotations

from pg.core import file_limits
from pg.core.locator import check_records
from pg.parsers.structured import STRUCTURED
from pg.parsers_b import csv_b, doc_b, docx_b, ofx_b, pdf_b, tally_b, xbrl_b, xlsx_b
from pg.recipes.reader_interpret import cannot_extract, interpret

ENGINES = {"csv": csv_b, "tsv": csv_b, "txt": csv_b, "pdf": pdf_b, "xlsx": xlsx_b, "xlsm": xlsx_b, "docx": docx_b,
           "xls": xlsx_b, "xlsb": xlsx_b, "doc": doc_b, "ofx": ofx_b, "xml_tally": tally_b, "xbrl": xbrl_b, "ixbrl": xbrl_b}
PROBE_CTX = {"job_id": None, "file_id": None, "file_sha256": None, "doc": None, "format": None, "currency": None,
             "locale": {}}


def read_structured_b(data: bytes, fmt: str, file_sha256: str, ctx: dict) -> tuple[dict | None, dict]:
    file_limits.check(data, fmt)
    return ENGINES[fmt].read(data, file_sha256, ctx)


def inventory_b(data: bytes, fmt: str, file_sha256: str) -> dict | None:
    file_limits.check(data, fmt)        # a file over a size limit is refused before it is opened
    if fmt == "pdf":
        return pdf_b.inventory_pdf(data, file_sha256)
    if fmt in ("xlsx", "xlsm", "xls", "xlsb"):  # calamine reads the legacy BIFF8 .xls and the binary .xlsb too
        try:
            return xlsx_b.inventory_xlsx(data, file_sha256)
        except xlsx_b.ReadError:
            return None
    if fmt == "docx":
        return docx_b.inventory_docx(data, file_sha256)
    if fmt == "doc":
        return doc_b.inventory_doc(data, file_sha256)
    if fmt in STRUCTURED:
        return ENGINES[fmt].read(data, file_sha256, {**PROBE_CTX, "format": fmt})[0]
    if fmt == "txt" and csv_b.looks_fixed_width(data):     # a fixed-width text file: columns cut at its gutters
        return csv_b.inventory_fixed(data, file_sha256)
    return ENGINES[fmt].inventory_csv(data, file_sha256) if fmt in ENGINES else None


def read_b(inv: dict | None, recipe: dict | None, ctx: dict) -> dict:
    if inv is None:
        return cannot_extract(ctx, "B", f"no second reader for {ctx['format']} files yet")
    scan = next((f["code"] for f in inv["flags"] if f["code"] in ("cannot_extract_no_text_layer", "ocr_layer_only")), None)
    if not inv["rows"] and scan:  # a scan has no text to find a recipe by: say so, never guess
        return cannot_extract(ctx, "B", "the file has no printed text layer (a scan); it is never guessed",
                              inv["engine"], None, scan)
    if recipe is None:
        return cannot_extract(ctx, "B", "no recipe B for this layout yet", inv["engine"])
    return interpret(recipe, inv, ctx, "B")


def accept_records(extraction: dict, inv: dict) -> dict:
    problems = check_records(extraction, inv)
    if problems:
        raise ValueError("reader B records rejected: " + "; ".join(problems[:5]))
    return extraction
