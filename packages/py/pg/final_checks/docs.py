"""Reading the delivered DOCX and PDF back (04 §15 O6, G6-1, G6-2, G6-4). Pure; no tool is installed by this code.

DOCX is a zip of XML, read with the standard library (python-docx is not needed). The PDF needs a text extractor
(pypdf or poppler's pdftotext, both in the server image); where neither exists, `pdf_reader_missing()` says why and
the PDF checks come back "not run", never passed.
"""

from __future__ import annotations

import html as html_lib
import io
import re
import shutil
import subprocess
import tempfile
import zipfile
from importlib.util import find_spec
from pathlib import Path

_HEADING = re.compile(r"<w:p\b.*?</w:p>", re.S)
_STYLE = re.compile(r'<w:pStyle w:val="(?:Heading|heading)\s?(\d)"')


def _text(xml: str) -> str:
    return html_lib.unescape(re.sub(r"<[^>]+>", "", xml))


def docx_parts(data: bytes) -> dict:
    """{"headings": [(level, text)], "tables": n, "text": str, "properties": str (core + custom XML text),
    "footers": str (the shown text of every footer part; field instructions left out)}."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        doc = z.read("word/document.xml").decode("utf-8")
        props = ""
        for name in ("docProps/core.xml", "docProps/custom.xml", "docProps/app.xml"):
            if name in z.namelist():
                props += _text(z.read(name).decode("utf-8")) + "\n"
        footers = "\n".join(_text(re.sub(r"<w:instrText\b.*?</w:instrText>", "", z.read(n).decode("utf-8"), flags=re.S))
                            for n in sorted(z.namelist()) if re.fullmatch(r"word/footer\d*\.xml", n))
    headings = []
    for para in _HEADING.findall(doc):
        m = _STYLE.search(para)
        if m:
            headings.append((int(m.group(1)), re.sub(r"\s+", " ", _text(para)).strip()))
    text = _text(re.sub(r"</w:p>", "\n", doc))
    return {"headings": headings, "tables": doc.count("<w:tbl>"), "text": text, "properties": props,
            "footers": footers}


def pdf_reader_missing() -> str | None:
    if find_spec("pypdf") is not None or shutil.which("pdftotext"):
        return None
    return "no PDF text reader here (needs pypdf or pdftotext, server image)"


def pdf_parts(data: bytes) -> dict:
    """{"text": str, "metadata": str}. Raises RuntimeError when no reader exists (call pdf_reader_missing first)."""
    if find_spec("pypdf") is not None:
        import pypdf
        reader = pypdf.PdfReader(io.BytesIO(data))
        meta = " ".join(f"{k}={v}" for k, v in (reader.metadata or {}).items())
        return {"text": "\n".join(p.extract_text() or "" for p in reader.pages), "metadata": meta}
    if shutil.which("pdftotext"):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "p.pdf"
            path.write_bytes(data)
            text = subprocess.run(["pdftotext", str(path), "-"], check=True, capture_output=True, text=True,
                                  timeout=120).stdout
            meta = ""
            if shutil.which("pdfinfo"):
                meta = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True, timeout=60).stdout
        return {"text": text, "metadata": meta}
    raise RuntimeError(pdf_reader_missing())


def page_images_missing() -> str | None:
    """PDF pages as PNG for the visual tester need poppler's pdftoppm (server image)."""
    return None if shutil.which("pdftoppm") else "no PDF page renderer here (needs pdftoppm, server image)"


def pdf_page_images(data: bytes, dpi: int = 80) -> list[bytes]:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "p.pdf"
        path.write_bytes(data)
        subprocess.run(["pdftoppm", "-r", str(dpi), "-png", str(path), str(Path(tmp) / "page")], check=True,
                       capture_output=True, timeout=300)
        return [p.read_bytes() for p in sorted(Path(tmp).glob("page*.png"))]


def markdown_headings(md: str) -> list[tuple[int, str]]:
    """Headings of the filled Markdown, figures' backticks removed, the way pandoc writes them."""
    out = []
    for line in md.splitlines():
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            out.append((len(m.group(1)), re.sub(r"\s+", " ", m.group(2).replace("`", "").replace("**", "")).strip()))
    return out


def money_tokens(text: str) -> list[str]:
    """Money-shaped tokens (a currency sign followed by digits) for G6-2's 'every money token maps back' rule."""
    return re.findall(r"[$₹€£]\s?-?[\d][\d,]*(?:\.\d+)?(?:\s?(?:K|M|B|L|Cr|lakh|crore))?", text)
