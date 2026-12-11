"""Client files over a size limit are refused before any reader opens them (pg.core.file_limits; audit P1-6).
The zip bombs are built in memory here, so no harmful file is committed."""

from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path

import pytest

from pg.core.file_limits import UnsafeFile, check

ROOT = Path(__file__).resolve().parents[3]


def _zip(parts: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return buf.getvalue()


def test_a_zip_bomb_is_refused_by_both_readers():
    from pg.parsers import inventory_a
    from pg.parsers_b import inventory_b

    bomb = _zip({"[Content_Types].xml": b"<Types/>", "xl/worksheets/sheet1.xml": b"\0" * (64 * 1024 * 1024)})
    assert len(bomb) < 1024 * 1024                           # under a megabyte on disk, 64 MB unzipped
    sha = hashlib.sha256(bomb).hexdigest()
    with pytest.raises(UnsafeFile, match="zip bomb"):
        inventory_a(bomb, "xlsx", sha)
    with pytest.raises(UnsafeFile, match="zip bomb"):
        inventory_b(bomb, "xlsx", sha)


def test_the_total_unzipped_size_is_capped(monkeypatch):
    monkeypatch.setenv("READER_MAX_UNZIPPED_MB", "1")
    with pytest.raises(UnsafeFile, match="READER_MAX_UNZIPPED_MB"):
        check(_zip({"word/document.xml": bytes(range(256)) * 8192}), "docx")       # 2 MB, barely compressible


def test_too_many_parts_are_refused(monkeypatch):
    monkeypatch.setenv("READER_MAX_ZIP_ENTRIES", "5")
    with pytest.raises(UnsafeFile, match="parts"):
        check(_zip({f"p{i}.xml": b"x" for i in range(6)}), "xlsx")


def test_too_many_pdf_pages_are_refused(monkeypatch):
    pdf = next((ROOT / "development-and-testing" / "testdata").rglob("*.pdf")).read_bytes()
    monkeypatch.setenv("READER_MAX_PDF_PAGES", "0")
    with pytest.raises(UnsafeFile, match="pages"):
        check(pdf, "pdf")


def test_every_real_test_file_passes_the_limits():
    files = [p for ext in ("xlsx", "xlsm", "docx", "pdf") for p in (ROOT / "development-and-testing" / "testdata").rglob(f"*.{ext}")]
    files += [p for ext in ("xlsx", "docx", "pdf") for p in (ROOT / "development-and-testing/prototypes/exact").rglob(f"*.{ext}")]
    assert files
    for p in files:
        check(p.read_bytes(), p.suffix.lstrip(".").lower())


def test_text_formats_and_damaged_files_are_left_to_the_engines():
    check(b"Date,Amount\n01/02/2024,10.00\n", "csv")
    check(b"not a zip", "xlsx")
    check(b"not a pdf", "pdf")
