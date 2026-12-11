"""Read the rendered playbook back (04-PIPELINE.md §15 O6, G6-1, G6-4; 08-BUILD-PLAN.md AT-7.6; 02-ARCHITECTURE.md
§12.3: "read-back with python-docx and pypdf/pypdfium2"; Task D).

    docx_text(path)      the DOCX body text in document order (w:t runs; field codes and the footer left out)
    pdf_text(path)       the PDF body text (pypdfium2), the running footer and page number left out by position,
                         the contents page's page numbers left out (pagination)
    normalise(text)      for comparisons "apart from pagination": NFKC, list bullets and every kind of space removed
    pdf_fonts(path)      the fonts the PDF's text uses, and whether each is embedded
    pdf_text_by_font(path)  the PDF's text grouped by the font it prints in

    o6(...)      DOCX and PDF open; heading tree intact; tables render; disclaimer on page one
    g6_1(...)    the model hash in the DOCX properties and footer, the PDF metadata and footers, the HTML: all equal
    g6_4(...)    DOCX text == PDF text after normalise()
    fonts_embedded(...)   the PDF prints in Inter and IBM Plex Mono and embeds every font (Task FU); with figures,
                          every placeholder value prints in IBM Plex Mono (figures_in_mono, FU2)
    figures_marked(...)   every placeholder value of the HTML page is in a <code> figure span (FU2)
    contents_numbers(...) the PDF contents page gives each section the page its heading is on (Task FU)
    at_7_6(...)  both open; the writer's own text has no typed number (numeral scan); each document holds exactly the
                 text code filled (so every figure in it came from a placeholder or code's fixed text)

Each check returns a list of plain problems ([] = pass). python-docx is imported only inside o6 and g6_1: it exists in
the server image and CI only (never installed on anyone's laptop, D-67).
"""

from __future__ import annotations

import re
import unicodedata
import zipfile
from pathlib import Path
from typing import Any, Iterable, Mapping

from lxml import etree, html as lxml_html

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

# The PDF page's bottom margin is 24 mm (document._CSS @page); the running footer and the page number sit in it.
# Text whose centre is lower than this is footer, not body.
BODY_BOTTOM_MM = 20
BODY_BOTTOM_PT = BODY_BOTTOM_MM * 720 // 254           # in PDF points (1 pt = 1/72 inch = 25.4/72 mm), whole points
BULLETS = "•◦▪‣∙"
HASH_RE = re.compile(r"[0-9a-f]{64}")


def _w(tag: str) -> str:
    return f"{{{W}}}{tag}"


# =============================================================== text ===========================================

def docx_text(path: Path | str) -> str:
    """Body text of word/document.xml in document order, one line per paragraph (table cells included)."""
    with zipfile.ZipFile(path) as z:
        root = etree.fromstring(z.read("word/document.xml"),
                                etree.XMLParser(resolve_entities=False, no_network=True))
    lines = []
    for p in root.iter(_w("p")):
        if any(a.tag == _w("p") for a in p.iterancestors()):        # a paragraph inside a text box is read with it
            continue
        lines.append("".join(t.text or "" for t in p.iter(_w("t"))))
    return "\n".join(lines)


def docx_page_one(path: Path | str) -> str:
    """The DOCX text before the first page break (page one)."""
    with zipfile.ZipFile(path) as z:
        root = etree.fromstring(z.read("word/document.xml"),
                                etree.XMLParser(resolve_entities=False, no_network=True))
    out = []
    for node in root.iter(_w("t"), _w("br")):
        if node.tag == _w("br") and node.get(_w("type")) == "page":
            break
        if node.tag == _w("t"):
            out.append(node.text or "")
    return "".join(out)


def pdf_pages(path: Path | str, *, body_only: bool = True, keep_contents_numbers: bool = False) -> list[str]:
    """Text of every page; body_only leaves out what lies in the footer zone (BODY_BOTTOM_MM) and the contents page's
    page numbers (pagination, like the footer's; contents_numbers() checks them), unless keep_contents_numbers."""
    pages = _pdf_pages(path, body_only=body_only)
    if body_only and not keep_contents_numbers:
        pages = [strip_contents_numbers(p) for p in pages]
    return pages


# The PDF contents page prints "<title> ........ <page>" (document._CSS `nav.toc a::after`: a dot leader, then the
# page number). A page counts as a contents page when at least half its lines end that way.
LEADER_LINE = re.compile(r"^(?P<title>.*?)[ \t]*\.{3,}[ \t.]*(?P<page>\d+)[ \t]*$")


def _lines(text: str) -> list[str]:
    return re.split(r"\r\n|\r|\n", text)


def is_contents_page(text: str) -> bool:
    lines = [ln for ln in _lines(text) if ln.strip()]
    hits = sum(1 for ln in lines if LEADER_LINE.match(ln))
    return hits > 0 and hits * 2 >= len(lines)


def strip_contents_numbers(text: str) -> str:
    """A contents page without its dot leaders and page numbers; any other page unchanged."""
    if not is_contents_page(text):
        return text
    return "\n".join(m.group("title") if (m := LEADER_LINE.match(ln)) else ln for ln in _lines(text))


def contents_entries(pages: Iterable[str]) -> list[tuple[str, int]]:
    """(entry text, printed page number) per contents entry, in order; a title wrapped over lines is joined (the
    contents heading may lead the first entry's text)."""
    out: list[tuple[str, int]] = []
    pending: list[str] = []
    for page in pages:
        for ln in _lines(page):
            m = LEADER_LINE.match(ln)
            if m:
                out.append((" ".join(pending + [m.group("title")]).strip(), int(m.group("page"))))
                pending = []
            elif ln.strip():
                pending.append(ln.strip())
    return out


def _pdf_pages(path: Path | str, *, body_only: bool) -> list[str]:
    import pypdfium2

    pdf = pypdfium2.PdfDocument(str(path))
    cut = BODY_BOTTOM_PT
    pages = []
    try:
        for page in pdf:
            tp = page.get_textpage()
            try:
                chars = []
                for i in range(tp.count_chars()):
                    ch = tp.get_text_range(i, 1)
                    if body_only:
                        _left, bottom, _right, top = tp.get_charbox(i)
                        if (bottom + top) / 2 < cut and not ch.isspace():
                            continue
                    chars.append(ch)
                pages.append("".join(chars).replace("\x02", "-"))   # pdfium marks a hyphen at a line end with \x02
            finally:
                tp.close()
                page.close()
    finally:
        pdf.close()     # closed before the caller removes the file: Windows refuses to delete an open file (step 13
    return pages        # "could not run its checks", J-2026-41D95A, 2026-12-05)


def pdf_text(path: Path | str) -> str:
    return "\n".join(pdf_pages(path))


def pdf_fonts(path: Path | str) -> dict[str, bool]:
    """Every font the PDF's text uses: base font name (subset prefix "ABCDEF+" removed) -> embedded."""
    import pypdfium2
    import pypdfium2.raw as raw

    out: dict[str, bool] = {}
    pdf = pypdfium2.PdfDocument(str(path))
    for page in pdf:
        for obj in page.get_objects(filter=(raw.FPDF_PAGEOBJ_TEXT,)):
            font = raw.FPDFTextObj_GetFont(obj.raw)
            if not font:
                continue
            name = _font_name(font)
            out[name] = out.get(name, False) or bool(raw.FPDFFont_GetIsEmbedded(font))
    return out


def _font_name(font) -> str:
    import ctypes

    import pypdfium2.raw as raw

    size = raw.FPDFFont_GetBaseFontName(font, None, 0)
    buf = ctypes.create_string_buffer(max(int(size), 1))
    raw.FPDFFont_GetBaseFontName(font, buf, size)
    return buf.value.decode("utf-8", "replace").split("+", 1)[-1]


def pdf_text_by_font(path: Path | str) -> dict[str, str]:
    """The PDF's text, grouped by the base font name it is printed in (one line per text object)."""
    import ctypes

    import pypdfium2
    import pypdfium2.raw as raw

    out: dict[str, list[str]] = {}
    pdf = pypdfium2.PdfDocument(str(path))
    for page in pdf:
        tp = page.get_textpage()
        for obj in page.get_objects(filter=(raw.FPDF_PAGEOBJ_TEXT,)):
            font = raw.FPDFTextObj_GetFont(obj.raw)
            size = int(raw.FPDFTextObj_GetText(obj.raw, tp.raw, None, 0))
            buf = (raw.FPDF_WCHAR * (size // 2 + 1))()
            raw.FPDFTextObj_GetText(obj.raw, tp.raw, buf, size)
            text = ctypes.string_at(buf, size).decode("utf-16-le", "replace").rstrip("\x00")
            out.setdefault(_font_name(font) if font else "", []).append(text)
    return {name: "\n".join(parts) for name, parts in out.items()}


def figure_texts(render_map: Iterable[Mapping[str, Any]]) -> list[str]:
    """The values code filled from placeholders (render map entries that are not code's own parts), in order."""
    return [str(e["text"]) for e in render_map if e.get("raw") != "code" and str(e.get("text") or "").strip()]


def figures_marked(page: str, figures: Iterable[str]) -> list[str]:
    """Every value filled from a placeholder is inside a <code> figure span of the HTML page (IBM Plex Mono; FU2)."""
    root = lxml_html.fromstring(page)
    codes = [normalise("".join(c.itertext())) for c in root.iter("code")]
    return [f"the figure {f!r} is not in a figure span" for f in figures if normalise(f) not in codes]


def figures_in_mono(pdf_path: Path | str, figures: Iterable[str]) -> list[str]:
    """Every value filled from a placeholder prints in IBM Plex Mono in the PDF (FU2)."""
    prefix = PLAYBOOK_FONTS["IBM Plex Mono"]
    by_font = pdf_text_by_font(pdf_path)
    mono = normalise("".join(t for name, t in by_font.items() if _is_font(name, prefix)))
    return [f"the figure {f!r} is not printed in IBM Plex Mono" for f in figures if normalise(f) not in mono]


# The playbook's two families (05-UI.md, CLAUDE.md U4) by their PostScript name prefix.
PLAYBOOK_FONTS = {"Inter": "Inter", "IBM Plex Mono": "IBMPlexMono"}


def _is_font(name: str, prefix: str) -> bool:
    """WeasyPrint names an embedded font by its family with hyphens ("IBM-Plex-Mono"); the font file's own PostScript
    name has none ("IBMPlexMono-Regular")."""
    return re.sub(r"[\s-]", "", name).startswith(prefix)


def fonts_embedded(pdf_path: Path | str, families: Mapping[str, str] = PLAYBOOK_FONTS, *,
                   figures: Iterable[str] | None = None) -> list[str]:
    """The PDF prints with Inter and IBM Plex Mono, both embedded, and every font it uses is embedded (Task FU); with
    `figures` (figure_texts of the render map), every value filled from a placeholder prints in IBM Plex Mono (FU2)."""
    fonts = pdf_fonts(pdf_path)
    problems = [f"the PDF uses no {label} font (fonts used: {', '.join(sorted(fonts)) or 'none'})"
                for label, prefix in families.items() if not any(_is_font(n, prefix) for n in fonts)]
    problems += [f"the font {name} is not embedded in the PDF" for name, embedded in sorted(fonts.items())
                 if not embedded]
    if figures is not None:
        problems += figures_in_mono(pdf_path, figures)
    return problems


def contents_numbers(pdf_path: Path | str, *, section_titles: Iterable[str]) -> list[str]:
    """The PDF contents page lists every section with the page its heading is printed on (Task FU)."""
    pages = pdf_pages(pdf_path, keep_contents_numbers=True)
    toc = [i for i, p in enumerate(pages) if is_contents_page(p)]
    if not toc:
        return ["the PDF contents page has no page numbers"]
    entries = contents_entries(pages[i] for i in toc)
    titles = list(section_titles)
    problems = [] if len(entries) == len(titles) else [
        f"the PDF contents page has {len(entries)} entries, the playbook {len(titles)} sections"]
    start = max(toc) + 1
    for title, (text, printed) in zip(titles, entries):
        if not normalise(text).endswith(normalise(title)):
            problems.append(f"the contents entry {text!r} is not the section {title!r}")
            continue
        where = next((i for i in range(start, len(pages)) if normalise(title) in normalise(pages[i])), None)
        if where is None:
            problems.append(f"the section heading {title!r} is not in the PDF")
            continue
        start = where
        if printed != where + 1:
            problems.append(f"the contents page says {title!r} is on page {printed}; it is on page {where + 1}")
    return problems


def pdf_metadata(path: Path | str) -> dict[str, str]:
    import pypdfium2
    return dict(pypdfium2.PdfDocument(str(path)).get_metadata_dict())


def html_text(page: str) -> str:
    """The text a reader sees in one of document.to_html()'s pages (head, running footer and logo left out)."""
    root = lxml_html.fromstring(page)
    for node in root.xpath("//head | //footer | //svg | //style | //script"):
        node.getparent().remove(node)
    return "\n".join(t for t in root.itertext())


def normalise(text: str) -> str:
    """Apart from pagination and layout: Unicode NFKC (ligatures), list bullets dropped, every space and line break
    removed (Word and the PDF break lines in different places)."""
    text = unicodedata.normalize("NFKC", text or "")
    text = "".join(ch for ch in text if ch not in BULLETS and unicodedata.category(ch) != "Cf")
    return re.sub(r"\s+", "", text)


def first_difference(a: str, b: str, *, width: int = 40) -> str | None:
    if a == b:
        return None
    i = next((k for k, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    return f"at character {i}: …{a[max(0, i - width):i + width]}… vs …{b[max(0, i - width):i + width]}…"


# =============================================================== checks =========================================

def _docx(path: Path | str):
    import docx                                                     # python-docx: server image / CI only
    return docx.Document(str(path))


def _heading_level(style_name: str) -> int | None:
    m = re.fullmatch(r"Heading (\d)", style_name or "")
    return int(m.group(1)) if m else None


def html_tables(page: str) -> list[dict[str, list[str]]]:
    """Each table of the page: its header cells and all its cell texts, in order."""
    root = lxml_html.fromstring(page)
    out = []
    for t in root.iter("table"):
        out.append({"head": ["".join(c.itertext()) for c in t.iter("th")],
                    "cells": ["".join(c.itertext()) for c in t.iter("th", "td")]})
    return out


def o6(docx_path: Path | str, pdf_path: Path | str, *, section_titles: Iterable[str], page: str,
       disclaimer: str) -> list[str]:
    """O6: DOCX and PDF generate; heading tree intact; tables render (python-docx and the PDF text layer)."""
    problems: list[str] = []
    try:
        d = _docx(docx_path)
    except Exception as e:                                          # noqa: BLE001 - the problem is the result
        return [f"the DOCX does not open: {e}"]
    try:
        pages = pdf_pages(pdf_path)
    except Exception as e:                                          # noqa: BLE001
        return [f"the PDF does not open: {e}"]
    if not pages:
        problems.append("the PDF has no pages")

    levels = [(lvl, p.text) for p in d.paragraphs if (lvl := _heading_level(p.style.name)) is not None]
    if not levels or levels[0][0] != 1 or sum(1 for lvl, _ in levels if lvl == 1) != 1:
        problems.append("the DOCX heading tree does not start with the one title (Heading 1)")
    for (prev, _), (lvl, text) in zip(levels, levels[1:]):
        if lvl > prev + 1:
            problems.append(f"heading level jumps from {prev} to {lvl} at {text!r}")
    want = [normalise(t) for t in section_titles]
    got = [normalise(t) for lvl, t in levels if lvl == 2]
    if got != want:
        problems.append(f"the DOCX section headings differ from the playbook's: {first_difference(''.join(got), ''.join(want))}")
    body = normalise("".join(pages))
    for t in section_titles:
        if normalise(t) not in body:
            problems.append(f"the PDF is missing the section heading {t!r}")

    tables = html_tables(page)
    if len(d.tables) != len(tables):
        problems.append(f"the DOCX has {len(d.tables)} tables, the playbook {len(tables)}")
    for n, (dt, ht) in enumerate(zip(d.tables, tables), start=1):
        head = [normalise(c.text) for c in dt.rows[0].cells] if dt.rows else []
        if head != [normalise(c) for c in ht["head"]]:
            problems.append(f"DOCX table {n}: header cells differ from the playbook's")
        if normalise("".join(ht["cells"])) not in body:
            problems.append(f"PDF table {n}: its cells are not in the PDF text in order")

    if normalise(disclaimer) not in normalise(docx_page_one(docx_path)):
        problems.append("the DOCX page one does not carry the disclaimer")
    if pages and normalise(disclaimer) not in normalise(pages[0]):
        problems.append("the PDF page one does not carry the disclaimer")
    return problems


def g6_1(docx_path: Path | str, pdf_path: Path | str, *, page: str, efm_sha256: str) -> list[str]:
    """G6-1 (the DOCX and PDF parts): the model hash in the DOCX properties and footer, the PDF metadata and every PDF
    page footer, and the HTML the documents were made from, all equal to the locked model's hash."""
    places: dict[str, set[str]] = {}
    d = _docx(docx_path)
    props = d.core_properties
    places["DOCX properties (keywords)"] = set(HASH_RE.findall(props.keywords or ""))
    places["DOCX properties (subject)"] = set(HASH_RE.findall(props.subject or ""))
    footer = " ".join(p.text for s in d.sections for p in s.footer.paragraphs)
    places["DOCX footer"] = set(HASH_RE.findall(footer))
    meta = pdf_metadata(pdf_path)
    places["PDF metadata (Keywords)"] = set(HASH_RE.findall(meta.get("Keywords") or ""))
    places["PDF metadata (Subject)"] = set(HASH_RE.findall(meta.get("Subject") or ""))
    full = pdf_pages(pdf_path, body_only=False)
    body = pdf_pages(pdf_path)
    for n, (f, b) in enumerate(zip(full, body), start=1):
        places[f"PDF page {n} footer"] = set(HASH_RE.findall(normalise(f))) - set(HASH_RE.findall(normalise(b)))
    m = re.search(r'<meta name="efm-sha256" content="([^"]*)"', page)
    places["HTML"] = {m.group(1)} if m else set()
    return [f"{where}: {sorted(found) or 'no hash'} is not the model's hash" for where, found in places.items()
            if found != {efm_sha256}]


def g6_4(docx_path: Path | str, pdf_path: Path | str) -> list[str]:
    """G6-4: DOCX ≡ PDF, the normalised text diff empty apart from pagination."""
    diff = first_difference(normalise(docx_text(docx_path)), normalise(pdf_text(pdf_path)))
    return [f"the DOCX and PDF text differ {diff}"] if diff else []


def at_7_6(docx_path: Path | str, pdf_path: Path | str, *, writer_texts: Mapping[str, str], page: str,
           fixed_texts: Iterable[str] = ()) -> list[str]:
    """AT-7.6: DOCX and PDF open; every number came from a placeholder; no typed numbers.

    (1) The writer's accepted texts (with placeholders) pass the numeral scan (04 §14.3): no digit or number word an
    AI typed. (2) Each document's text equals, after normalise(), the text of the page code filled from them: nothing
    was added or changed on the way, so every figure in the DOCX and PDF is a placeholder's value or code's fixed
    text."""
    from pg.render.numeral_scan import scan, tokens

    problems: list[str] = []
    fixed = [t for t in fixed_texts if t]
    for sid, text in writer_texts.items():
        hits = scan(text, fixed_texts=fixed)
        if hits:
            problems.append(f"{sid}: typed numbers in the writer's text: {', '.join(tokens(hits))}")
    want = normalise(html_text(page))
    for name, read in (("DOCX", docx_text), ("PDF", pdf_text)):
        try:
            got = normalise(read(docx_path if name == "DOCX" else pdf_path))
        except Exception as e:                                      # noqa: BLE001
            problems.append(f"the {name} does not open: {e}")
            continue
        diff = first_difference(got, want)
        if diff:
            problems.append(f"the {name} text is not the text code filled {diff}")
    return problems
