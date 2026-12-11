"""Tiny synthetic files, one per accepted extension of 02 §6 (the content is made up; only the shape matters)."""

from __future__ import annotations

import importlib.util
import io
import zipfile
from pathlib import Path

MARKER = b"SYNTH-MARKER-7Q4Z harbor test vendor"


def _zip(members: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in members.items():
            z.writestr(name, data)
    return buf.getvalue()


def _compound(stream_name: str, data: bytes) -> bytes:
    """A real legacy-Office container holding one stream: the format check opens it to tell a workbook from a
    Word document, so a bare OLE2 header is no longer enough (the xls generator's own writer)."""
    path = Path(__file__).resolve().parents[3] / "testdata" / "synthetic" / "xls" / "generate.py"
    spec = importlib.util.spec_from_file_location("xls_generate", path)
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    return gen.compound(stream_name, data)


OLE2 = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 504

TEXT_PDF = (b"%PDF-1.4\n1 0 obj << /Type /Page /Resources << /Font << /F1 2 0 R >> >> >> endobj\n"
            b"2 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n"
            b"3 0 obj << /Length 44 >> stream\nBT /F1 12 Tf 72 712 Td (" + MARKER + b") Tj ET\nendstream endobj\n%%EOF\n")
SCANNED_PDF = (b"%PDF-1.4\n1 0 obj << /Type /Page /Resources << /XObject << /Im1 2 0 R >> >> >> endobj\n"
               b"2 0 obj << /Type /XObject /Subtype /Image /Width 1 /Height 1 /Length 3 >> stream\n\x00\x00\x00\n"
               b"endstream endobj\n%%EOF\n")

SAMPLES: dict[str, bytes] = {
    ".csv": b"date,description,amount\n04/01/2024," + MARKER + b",100.00\n04/02/2024,Synthetic sale,25.50\n",
    ".tsv": b"date\tdescription\tamount\n04/01/2024\t" + MARKER + b"\t100.00\n",
    ".txt": b"04/01/2024  " + MARKER + b"   100.00\n",
    ".xlsx": _zip({"xl/workbook.xml": b"<workbook/>", "xl/sharedStrings.xml": MARKER}),
    ".xlsm": _zip({"xl/workbook.xml": b"<workbook/>", "xl/vbaProject.bin": b"\x00", "x.xml": MARKER}),
    ".xls": _compound("Workbook", MARKER),
    ".xlsb": _zip({"xl/workbook.bin": b"\x00", "x.bin": MARKER}),
    ".xml": b"<ENVELOPE><TALLYMESSAGE><LEDGER NAME=\"" + MARKER + b"\"/></TALLYMESSAGE></ENVELOPE>",
    ".xbrl": b"<?xml version=\"1.0\"?><xbrl><note>" + MARKER + b"</note></xbrl>",
    ".htm": b"<html><body><ix:nonFraction name=\"x\">" + MARKER + b"</ix:nonFraction></body></html>",
    ".html": b"<html><body><ix:nonNumeric name=\"y\">" + MARKER + b"</ix:nonNumeric></body></html>",
    ".ofx": b"OFXHEADER:100\nDATA:OFXSGML\n<OFX><BANKMSGSRSV1><MEMO>" + MARKER + b"</OFX>",
    ".qfx": b"OFXHEADER:100\nDATA:OFXSGML\n<OFX><MEMO>qfx " + MARKER + b"</OFX>",
    ".qbo": b"OFXHEADER:100\nDATA:OFXSGML\n<OFX><MEMO>qbo " + MARKER + b"</OFX>",
    ".pdf": TEXT_PDF,
    ".docx": _zip({"word/document.xml": b"<w:document>" + MARKER + b"</w:document>"}),
    ".doc": _compound("WordDocument", b"doc " + MARKER),
    ".jpg": b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + MARKER,
    ".jpeg": b"\xff\xd8\xff\xe1\x00\x10Exif\x00" + MARKER,
    ".png": b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + MARKER,
    ".heic": b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic" + MARKER,
    ".tif": b"II*\x00\x08\x00\x00\x00" + MARKER,
    ".tiff": b"MM\x00*\x00\x00\x00\x08" + MARKER,
    ".zip": _zip({"bank.csv": b"a,b\n1," + MARKER + b"\n"}),
}

SCANS = {"photo.jpg": SAMPLES[".jpg"], "photo.jpeg": SAMPLES[".jpeg"], "scan.png": SAMPLES[".png"],
         "phone.heic": SAMPLES[".heic"], "scan.tif": SAMPLES[".tif"], "scan.tiff": SAMPLES[".tiff"],
         "scanned-statement.pdf": SCANNED_PDF}
