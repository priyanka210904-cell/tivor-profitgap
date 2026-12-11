"""Step 13's own text readers (Task G). Written apart from the step-12 code (pg.render.readback is not used), so the
cross-artefact checks read each artefact by a second route:

    docx_text(path)    word/document.xml (+ headers and footers) read with zipfile and ElementTree; tabs and breaks
                       become spaces, paragraphs become lines. Needs no python-docx.
    docx_properties    docProps/core.xml: title, subject, description, keywords.
    pdf_text(path)     the PDF text layer through pypdfium2 (server image / CI only; None where it is missing).
    pdf_metadata(path) the PDF document information (Subject, Keywords).
    html_text(text)    the visible text of an HTML page (no script, style or head).
    html_meta(text)    the <meta name=… content=…> pairs.
    plain(text)        the comparison form used by every check: NFKC, code ticks and markdown emphasis removed,
                       runs of white space made one space.
"""

from __future__ import annotations

import re
import unicodedata
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
CORE = {"dc": "{http://purl.org/dc/elements/1.1/}",
        "cp": "{http://schemas.openxmlformats.org/package/2006/metadata/core-properties}"}


def plain(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    text = text.replace("`", "").replace("**", "")
    return re.sub(r"\s+", " ", text).strip()


def _xml_paragraph_text(root) -> list[str]:
    lines = []
    for p in root.iter(f"{W}p"):
        parts = []
        for node in p.iter():
            if node.tag == f"{W}t":
                parts.append(node.text or "")
            elif node.tag in (f"{W}tab", f"{W}br", f"{W}cr"):
                parts.append(" ")
        lines.append("".join(parts))
    return lines


def docx_text(path: Path | str, *, with_headers: bool = False) -> str:
    with zipfile.ZipFile(path) as z:
        names = ["word/document.xml"]
        if with_headers:
            names += sorted(n for n in z.namelist() if re.fullmatch(r"word/(header|footer)\d*\.xml", n))
        lines: list[str] = []
        for name in names:
            lines += _xml_paragraph_text(ET.fromstring(z.read(name)))
    return "\n".join(lines)


def docx_properties(path: Path | str) -> dict[str, str]:
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("docProps/core.xml"))
    out = {}
    for key, tag in (("title", CORE["dc"] + "title"), ("subject", CORE["dc"] + "subject"),
                     ("description", CORE["dc"] + "description"), ("keywords", CORE["cp"] + "keywords")):
        node = root.find(tag)
        out[key] = (node.text or "") if node is not None else ""
    return out


def docx_headings(path: Path | str) -> list[str]:
    """The body's heading texts in order (paragraph style "Heading <n>"); the contents list is not a heading."""
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    out = []
    for p in root.iter(f"{W}p"):
        style = p.find(f"{W}pPr/{W}pStyle")
        if style is not None and re.fullmatch(r"Heading ?\d", style.get(f"{W}val") or ""):
            out.append(plain(" ".join(_xml_paragraph_text(p))))
    return out


def docx_table_count(path: Path | str) -> int:
    with zipfile.ZipFile(path) as z:
        return sum(1 for _ in ET.fromstring(z.read("word/document.xml")).iter(f"{W}tbl"))


def docx_footer_texts(path: Path | str) -> dict[str, str]:
    """{part: text} of every footer the document's sections use (through its relationships, not by file name). A
    footer reference with no part gives ""."""
    rid = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        used = [n.get(rid) for n in ET.fromstring(z.read("word/document.xml")).iter(f"{W}footerReference")]
        rels = {}
        if "word/_rels/document.xml.rels" in names:
            rels = {r.get("Id"): r.get("Target") or "" for r in ET.fromstring(z.read("word/_rels/document.xml.rels"))}
        out = {}
        for i in used:
            part = rels.get(i, "")
            part = part.lstrip("/") if part.startswith("/") else f"word/{part}"
            out[part] = "\n".join(_xml_paragraph_text(ET.fromstring(z.read(part)))) if part in names else ""
    return out


def markdown_headings(md: str) -> list[str]:
    return [plain(m.group(1)) for m in re.finditer(r"(?m)^#{1,6}\s+(.*?)\s*$", md or "")]


def markdown_table_count(md: str) -> int:
    return len(re.findall(r"(?m)^\s*\|\s*:?-{3,}", md or ""))


def code_spans(md: str) -> list[str]:
    """The figures the renderer wraps in code ticks in playbook.filled.md."""
    return [plain(s) for s in re.findall(r"`([^`]+)`", md or "")]


def have_pdf_reader() -> bool:
    try:
        import pypdfium2  # noqa: F401
        return True
    except ImportError:
        return False


def pdf_text(path: Path | str) -> str | None:
    if not have_pdf_reader():
        return None
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(path))
    try:
        # \f: a new page. pdfium marks a hyphen at a line end with \x02 or U+FFFE; it is the printed "-" (as
        # pg.render.readback reads it), never a character of its own (G6-4, J-2026-41D95A 2026-12-05)
        return "\n\f\n".join(doc[i].get_textpage().get_text_range().replace("\x02", "-").replace("￾", "-")
                             for i in range(len(doc)))
    finally:
        doc.close()


def pdf_metadata(path: Path | str) -> dict[str, str] | None:
    if not have_pdf_reader():
        return None
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(path))
    try:
        return {k.lower(): str(v) for k, v in doc.get_metadata_dict().items()}
    finally:
        doc.close()


class _Text(HTMLParser):
    SKIP = {"script", "style", "head", "title"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.meta: dict[str, str] = {}
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        if tag == "meta":
            a = dict(attrs)
            if a.get("name"):
                self.meta[a["name"].lower()] = a.get("content") or ""
        if tag in ("p", "div", "li", "tr", "h1", "h2", "h3", "h4", "br", "td", "th"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_text(page: str) -> str:
    p = _Text()
    p.feed(page or "")
    return "".join(p.parts)


def html_meta(page: str) -> dict[str, str]:
    p = _Text()
    p.feed(page or "")
    return p.meta
