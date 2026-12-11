"""Size limits checked before a reader opens a client file (audit P1-6). Client files are untrusted (W11): a small
.xlsx or .docx can unzip to gigabytes (a "zip bomb"), and a PDF can carry an absurd number of pages; either would
exhaust the reader's memory. A file over a limit is refused with the reason, never read in part (N5: flag, don't
guess). Real files are far below the limits (the largest test file: ratio 34, 1.3 MB unzipped, 523 pages).

Settings (.env; defaults in brackets):
    READER_MAX_UNZIPPED_MB   [500]    total size of a zip-based file (xlsx, xlsm, docx) once unzipped
    READER_MAX_ZIP_RATIO     [200]    unzipped / zipped size of any one part bigger than 10 MB unzipped
    READER_MAX_ZIP_ENTRIES   [10000]  parts inside one zip-based file
    READER_MAX_PDF_PAGES     [2000]   pages in one PDF
"""

from __future__ import annotations

import io
import zipfile

from pg.core.env import setting

ZIP_FORMATS = ("xlsx", "xlsm", "xlsb", "docx")
RATIO_FLOOR = 10 * 1024 * 1024    # small parts may compress very well (empty sheets); only big ones are judged


class UnsafeFile(ValueError):
    """The file is over a reader limit. The message says which, in plain words."""


def check(data: bytes, fmt: str) -> None:
    """Raise UnsafeFile when a client file is over a limit; return quietly otherwise (and for other formats)."""
    if fmt in ZIP_FORMATS:
        _check_zip(data)
    elif fmt == "pdf":
        _check_pdf(data)


def _limit(name: str, default: int) -> int:
    return int(setting(name, str(default)))


def _check_zip(data: bytes) -> None:
    try:
        entries = zipfile.ZipFile(io.BytesIO(data)).infolist()
    except zipfile.BadZipFile:
        return                          # not a zip at all: the engine reports a damaged file in its own words
    if len(entries) > _limit("READER_MAX_ZIP_ENTRIES", 10000):
        raise UnsafeFile(f"the file holds {len(entries)} parts, more than READER_MAX_ZIP_ENTRIES allows")
    total = sum(e.file_size for e in entries)
    if total > _limit("READER_MAX_UNZIPPED_MB", 500) * 1024 * 1024:
        raise UnsafeFile(f"the file unzips to {total // (1024 * 1024)} MB, more than READER_MAX_UNZIPPED_MB allows")
    ratio = _limit("READER_MAX_ZIP_RATIO", 200)
    for e in entries:
        if e.file_size > RATIO_FLOOR and e.file_size > ratio * max(e.compress_size, 1):
            raise UnsafeFile(f"part {e.filename} unzips to {e.file_size // max(e.compress_size, 1)} times its "
                             "stored size, more than READER_MAX_ZIP_RATIO allows (a zip bomb)")


def _check_pdf(data: bytes) -> None:
    import pypdfium2 as pdfium

    try:
        pdf = pdfium.PdfDocument(data)
    except pdfium.PdfiumError:
        return                          # unreadable: the engine reports it in its own words
    try:
        pages = len(pdf)
    finally:
        pdf.close()
    if pages > _limit("READER_MAX_PDF_PAGES", 2000):
        raise UnsafeFile(f"the PDF has {pages} pages, more than READER_MAX_PDF_PAGES allows")
