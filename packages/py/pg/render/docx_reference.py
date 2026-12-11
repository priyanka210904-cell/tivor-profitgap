"""The Tivor `reference.docx` and the finishing of the playbook DOCX (04-PIPELINE.md §17.2; 02-ARCHITECTURE.md §12.3;
CLAUDE.md §0 item 15; Task D).

The reference document holds what pandoc takes from it (styles, page set-up, header and footer):
  - Word heading styles (Heading 1-6, Title, contents styles), monochrome (one ink colour, no theme colours);
  - body text in Inter, figures (pandoc's `Verbatim Char`, the playbook's `code` spans) in IBM Plex Mono;
  - a header with the Tivor logo (development-and-testing/design/brand/tivor-logo.svg = assets/tivor-logo.svg; SVG
    with a PNG fallback for older Word);
  - a footer with the data fingerprint text and the page number;
  - Word asked to update fields on opening (the table of contents gets its page numbers).

    build_reference(path)   server image / CI only: needs pandoc (its default reference.docx) and WeasyPrint (the
                            logo's PNG fallback). The image builds it once (infra/docker/Dockerfile.server).
    finish_docx(path, ...)  after pandoc: installs the header and footer, writes the fingerprint into the footer,
                            the table of contents after the cover (so the disclaimer stays on page 1), the title and
                            the model hash into the document properties. Plain XML; runs anywhere.

Never installed or run on anyone's laptop (CLAUDE.md §5, D-67). No LibreOffice.
"""

from __future__ import annotations

import io
import os
import re
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Iterable, Mapping
from xml.sax.saxutils import escape

from lxml import etree

ASSETS = Path(__file__).resolve().parent / "assets"
LOGO_SVG = ASSETS / "tivor-logo.svg"
REFERENCE_DOCX = Path(os.environ.get("PG_REFERENCE_DOCX") or ASSETS / "reference.docx")

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
CP = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
DC = "http://purl.org/dc/elements/1.1/"
NS = {"w": W, "r": R}

FONT_BODY = "Inter"                     # 04 §17.2: body in Inter
FONT_FIGURES = "IBM Plex Mono"          # 04 §17.2: figures in IBM Plex Mono
INK = "111111"                          # monochrome (CLAUDE.md U4): every coloured style becomes this ink
FIGURE_STYLES = ("VerbatimChar", "SourceCode")

HEADER_PART, FOOTER_PART = "word/tivor_header.xml", "word/tivor_footer.xml"
HEADER_RELS = "word/_rels/tivor_header.xml.rels"
LOGO_PNG_PART, LOGO_SVG_PART = "word/media/tivor-logo.png", "word/media/tivor-logo.svg"
HEADER_RID, FOOTER_RID = "rIdTivorHeader", "rIdTivorFooter"
FOOTER_TOKEN = "TIVOR-FOOTER-TEXT"      # replaced by the job's footer text (data fingerprint · disclaimer)
TOC_MARKER = "TIVOR-CONTENTS-MARKER"    # the paragraph the HTML puts where the contents page goes (DOCX only)
TOC_LEVELS = "2-2"                      # the section headings (h2); writer headings sit below them
LOGO_HEIGHT_EMU = 360000                # 10 mm
_SVG_EXT = "{96DAC541-7B7A-43D3-8B79-37D633B846F1}"
_REL_HEADER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/header"
_REL_FOOTER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer"
_REL_IMAGE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"
_CT_HEADER = "application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"
_CT_FOOTER = "application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"
# settings.xml children that come after w:updateFields in the schema order (CT_Settings)
_AFTER_UPDATE_FIELDS = ("hdrShapeDefaults", "footnotePr", "endnotePr", "compat", "docVars", "rsids", "mathPr",
                        "attachedSchema", "themeFontLang", "clrSchemeMapping", "doNotIncludeSubdocsInStats",
                        "doNotAutoCompressPictures", "forceUpgrade", "captions", "readModeInkLockDown",
                        "smartTagType", "schemaLibrary", "shapeDefaults", "doNotEmbedSmartTags", "decimalSymbol",
                        "listSeparator")


def _w(tag: str) -> str:
    return f"{{{W}}}{tag}"


def _xml(data: bytes) -> etree._Element:
    return etree.fromstring(data, etree.XMLParser(remove_blank_text=False, resolve_entities=False, no_network=True))


def _bytes(root: etree._Element) -> bytes:
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


# =============================================================== styles =========================================

def patch_styles(styles_xml: bytes) -> bytes:
    """Monochrome Tivor styles from pandoc's default ones: every font Inter (figures IBM Plex Mono), every colour the
    one ink, no theme colours or fonts; the contents styles added when missing."""
    root = _xml(styles_xml)
    theme_attrs = [_w(a) for a in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme")]
    for fonts in root.iter(_w("rFonts")):
        style = next((a for a in fonts.iterancestors(_w("style"))), None)
        face = FONT_FIGURES if style is not None and style.get(_w("styleId")) in FIGURE_STYLES else FONT_BODY
        for a in theme_attrs:
            fonts.attrib.pop(a, None)
        for a in ("ascii", "hAnsi", "cs", "eastAsia"):
            fonts.set(_w(a), face)
    for colour in root.iter(_w("color")):
        for a in ("themeColor", "themeShade", "themeTint"):
            colour.attrib.pop(_w(a), None)
        colour.set(_w("val"), INK)
    for sid in FIGURE_STYLES:                                   # a figure style with no fonts of its own gets them
        style = root.find(f"w:style[@w:styleId='{sid}']", NS)
        if style is not None and style.find(".//w:rFonts", NS) is None:
            rpr = style.find("w:rPr", NS)
            if rpr is None:
                rpr = etree.SubElement(style, _w("rPr"))
            rpr.insert(0, etree.fromstring(f'<w:rFonts xmlns:w="{W}" w:ascii="{FONT_FIGURES}" w:hAnsi="{FONT_FIGURES}" '
                                           f'w:cs="{FONT_FIGURES}" w:eastAsia="{FONT_FIGURES}"/>'))
    known = {s.get(_w("styleId")) for s in root.iter(_w("style"))}
    extra = {
        "TOCHeading": ('<w:style xmlns:w="{W}" w:type="paragraph" w:styleId="TOCHeading"><w:name w:val="TOC Heading"/>'
                       '<w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:uiPriority w:val="39"/>'
                       '<w:unhideWhenUsed/><w:qFormat/><w:pPr><w:keepNext/><w:spacing w:before="240" w:after="120"/>'
                       '</w:pPr><w:rPr><w:b/><w:sz w:val="30"/></w:rPr></w:style>'),
        "TOC2": ('<w:style xmlns:w="{W}" w:type="paragraph" w:styleId="TOC2"><w:name w:val="toc 2"/>'
                 '<w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:uiPriority w:val="39"/><w:unhideWhenUsed/>'
                 '<w:pPr><w:spacing w:after="80"/></w:pPr></w:style>'),
    }
    for sid, xml in extra.items():
        if sid not in known:
            root.append(etree.fromstring(xml.replace("{W}", W)))
    return _bytes(root)


# =============================================================== header and footer ==============================

def header_xml(width_emu: int, height_emu: int) -> bytes:
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:hdr xmlns:w="{W}" xmlns:r="{R}"
 xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
 xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
 xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"
 xmlns:asvg="http://schemas.microsoft.com/office/drawing/2016/SVG/main"><w:p><w:pPr><w:pStyle w:val="Header"/></w:pPr>
<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="{width_emu}" cy="{height_emu}"/>
<wp:docPr id="9001" name="Tivor logo" descr="Tivor"/><a:graphic><a:graphicData
 uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic><pic:nvPicPr><pic:cNvPr id="9001"
 name="tivor-logo.png"/><pic:cNvPicPr/></pic:nvPicPr><pic:blipFill><a:blip r:embed="rIdLogoPng"><a:extLst><a:ext
 uri="{_SVG_EXT}"><asvg:svgBlip r:embed="rIdLogoSvg"/></a:ext></a:extLst></a:blip><a:stretch><a:fillRect/></a:stretch>
</pic:blipFill><pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{width_emu}" cy="{height_emu}"/></a:xfrm><a:prstGeom
 prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>
</w:p></w:hdr>""".encode("utf-8")


def header_rels() -> bytes:
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="{PKG_REL}"><Relationship Id="rIdLogoPng" Type="{_REL_IMAGE}" Target="media/tivor-logo.png"/>
<Relationship Id="rIdLogoSvg" Type="{_REL_IMAGE}" Target="media/tivor-logo.svg"/></Relationships>""".encode("utf-8")


def footer_xml() -> bytes:
    """Footer: the job's footer text (FOOTER_TOKEN, filled by finish_docx) and the page number, small grey type."""
    small = f'<w:rPr><w:sz w:val="16"/><w:color w:val="{INK}"/></w:rPr>'
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:ftr xmlns:w="{W}" xmlns:r="{R}"><w:p><w:pPr><w:pStyle w:val="Footer"/><w:tabs><w:tab w:val="right" w:pos="9638"/>
</w:tabs></w:pPr><w:r>{small}<w:t xml:space="preserve">{FOOTER_TOKEN}</w:t></w:r><w:r>{small}<w:tab/></w:r>
<w:r>{small}<w:fldChar w:fldCharType="begin"/></w:r><w:r>{small}<w:instrText xml:space="preserve"> PAGE </w:instrText></w:r>
<w:r>{small}<w:fldChar w:fldCharType="separate"/></w:r><w:r>{small}<w:t>1</w:t></w:r>
<w:r>{small}<w:fldChar w:fldCharType="end"/></w:r></w:p></w:ftr>""".encode("utf-8")


def logo_size_emu(svg_text: str) -> tuple[int, int]:
    m = re.search(r'viewBox="\s*[-\d.]+\s+[-\d.]+\s+([\d.]+)\s+([\d.]+)"', svg_text)
    w, h = (int(m.group(1).split(".")[0]), int(m.group(2).split(".")[0])) if m else (1, 1)
    return LOGO_HEIGHT_EMU * w // h, LOGO_HEIGHT_EMU


def logo_png(svg_text: str, px_height: int = 240) -> bytes:
    """The logo's PNG fallback, drawn from the SVG by WeasyPrint and pypdfium2 (server image / CI only)."""
    import pypdfium2
    import weasyprint

    svg = re.sub(r"<\?xml[^>]*\?>", "", svg_text).strip()
    page = (f"<html><head><style>@page {{ size: auto; margin: 0 }} body {{ margin: 0 }} svg {{ display: block; "
            f"height: {px_height}px; width: auto }}</style></head><body>{svg}</body></html>")
    pdf = pypdfium2.PdfDocument(weasyprint.HTML(string=page).write_pdf())
    first = pdf[0]
    _w_pt, h_pt = first.get_size()
    image = first.render(scale=px_height / h_pt).to_pil()
    out = io.BytesIO()
    image.save(out, format="PNG", optimize=True)
    return out.getvalue()


# =============================================================== package plumbing ===============================

def _content_types(data: bytes, overrides: Mapping[str, str], defaults: Mapping[str, str]) -> bytes:
    root = _xml(data)
    have_default = {d.get("Extension") for d in root.findall(f"{{{CT}}}Default")}
    for ext, ctype in defaults.items():
        if ext not in have_default:
            etree.SubElement(root, f"{{{CT}}}Default", Extension=ext, ContentType=ctype)
    for part, ctype in overrides.items():
        for old in root.findall(f"{{{CT}}}Override[@PartName='{part}']"):
            root.remove(old)
        etree.SubElement(root, f"{{{CT}}}Override", PartName=part, ContentType=ctype)
    return _bytes(root)


def _document_rels(data: bytes, rels: Iterable[tuple[str, str, str]]) -> bytes:
    root = _xml(data)
    for rid, rtype, target in rels:
        for old in root.findall(f"{{{PKG_REL}}}Relationship[@Id='{rid}']"):
            root.remove(old)
        etree.SubElement(root, f"{{{PKG_REL}}}Relationship", Id=rid, Type=rtype, Target=target)
    return _bytes(root)


def _section_refs(document_xml: bytes) -> bytes:
    """The body's last section uses the Tivor header and footer (any other header or footer reference removed)."""
    root = _xml(document_xml)
    body = root.find("w:body", NS)
    sect = body.find("w:sectPr", NS)
    if sect is None:
        sect = etree.SubElement(body, _w("sectPr"))
    for ref in sect.findall("w:headerReference", NS) + sect.findall("w:footerReference", NS):
        sect.remove(ref)
    hdr = etree.Element(_w("headerReference"), {_w("type"): "default", f"{{{R}}}id": HEADER_RID})
    ftr = etree.Element(_w("footerReference"), {_w("type"): "default", f"{{{R}}}id": FOOTER_RID})
    sect.insert(0, ftr)
    sect.insert(0, hdr)
    return _bytes(root)


def _update_fields(settings_xml: bytes) -> bytes:
    """Word updates the fields (the contents page numbers) when the document opens."""
    root = _xml(settings_xml)
    for old in root.findall("w:updateFields", NS):
        root.remove(old)
    node = etree.Element(_w("updateFields"), {_w("val"): "true"})
    later = next((c for c in root if etree.QName(c).localname in _AFTER_UPDATE_FIELDS), None)
    if later is not None:
        later.addprevious(node)
    else:
        root.append(node)
    return _bytes(root)


def install_header_footer(files: dict[str, bytes], parts: Mapping[str, bytes]) -> dict[str, bytes]:
    """Put the Tivor header, footer and logo parts into a DOCX package and point its last section at them."""
    out = dict(files)
    out.update(parts)
    out["[Content_Types].xml"] = _content_types(
        out["[Content_Types].xml"], {"/" + HEADER_PART: _CT_HEADER, "/" + FOOTER_PART: _CT_FOOTER},
        {"png": "image/png", "svg": "image/svg+xml"})
    out["word/_rels/document.xml.rels"] = _document_rels(
        out["word/_rels/document.xml.rels"], [(HEADER_RID, _REL_HEADER, HEADER_PART.removeprefix("word/")),
                                              (FOOTER_RID, _REL_FOOTER, FOOTER_PART.removeprefix("word/"))])
    out["word/document.xml"] = _section_refs(out["word/document.xml"])
    if "word/settings.xml" in out:
        out["word/settings.xml"] = _update_fields(out["word/settings.xml"])
    return out


def _read(path: Path | str) -> tuple[list[str], dict[str, bytes]]:
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        return names, {n: z.read(n) for n in names}


def _write(path: Path | str, order: list[str], files: Mapping[str, bytes]) -> None:
    names = [n for n in order if n in files] + sorted(n for n in files if n not in order)
    names.sort(key=lambda n: n != "[Content_Types].xml")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n in names:
            info = zipfile.ZipInfo(n, date_time=(1980, 1, 1, 0, 0, 0))      # same bytes for the same input
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, files[n])
    Path(path).write_bytes(buf.getvalue())


def build_reference(out_path: Path | str | None = None) -> Path:
    """The Tivor reference.docx, from pandoc's own default (so every style pandoc uses exists). Server image / CI."""
    out = Path(out_path or REFERENCE_DOCX)
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / "default.docx"
        subprocess.run(["pandoc", "-o", str(base), "--print-default-data-file", "reference.docx"], check=True,
                       capture_output=True, timeout=60)
        order, files = _read(base)
    files["word/styles.xml"] = patch_styles(files["word/styles.xml"])
    svg = LOGO_SVG.read_text(encoding="utf-8")
    width, height = logo_size_emu(svg)
    parts = {HEADER_PART: header_xml(width, height), HEADER_RELS: header_rels(), FOOTER_PART: footer_xml(),
             LOGO_PNG_PART: logo_png(svg), LOGO_SVG_PART: svg.encode("utf-8")}
    files = install_header_footer(files, parts)
    out.parent.mkdir(parents=True, exist_ok=True)
    _write(out, order, files)
    return out


# =============================================================== finishing ======================================

def _para(style: str | None, text: str = "", *, page_break: bool = False) -> str:
    ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    run = '<w:r><w:br w:type="page"/></w:r>' if page_break else (
        f'<w:r><w:t xml:space="preserve">{escape(text)}</w:t></w:r>' if text else "")
    return f"<w:p>{ppr}{run}</w:p>"


def contents_xml(heading: str, titles: Iterable[str]) -> list[str]:
    """Page break, the contents heading, a Word TOC field whose stored result lists the section titles (Word adds the
    page numbers when it updates the field), page break."""
    titles = list(titles)
    out = [_para(None, page_break=True), _para("TOCHeading", heading)]
    begin = ('<w:r><w:fldChar w:fldCharType="begin" w:dirty="true"/></w:r>'
             f'<w:r><w:instrText xml:space="preserve"> TOC \\o "{TOC_LEVELS}" \\h \\z \\u </w:instrText></w:r>'
             '<w:r><w:fldChar w:fldCharType="separate"/></w:r>')
    end = '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
    for i, title in enumerate(titles or [""]):
        text = f'<w:r><w:t xml:space="preserve">{escape(title)}</w:t></w:r>' if title else ""
        out.append(f'<w:p><w:pPr><w:pStyle w:val="TOC2"/></w:pPr>{begin if i == 0 else ""}{text}'
                   f'{end if i == len(titles or [""]) - 1 else ""}</w:p>')
    out.append(_para(None, page_break=True))
    return out


def _replace_marker(document_xml: bytes, paragraphs: list[str]) -> bytes:
    root = _xml(document_xml)
    hit = next((p for p in root.iter(_w("p")) if "".join(t.text or "" for t in p.iter(_w("t"))).strip() == TOC_MARKER),
               None)
    if hit is None:
        raise ValueError("the contents marker is missing from the DOCX")
    for xml in paragraphs:
        hit.addprevious(etree.fromstring(f'<w:root xmlns:w="{W}">{xml}</w:root>')[0])
    hit.getparent().remove(hit)
    return _bytes(root)


def _core(core_xml: bytes, *, title: str, keywords: str, subject: str) -> bytes:
    root = _xml(core_xml)
    for ns, tag, value in ((DC, "title", title), (CP, "keywords", keywords), (DC, "subject", subject),
                           (DC, "description", subject)):
        node = root.find(f"{{{ns}}}{tag}")
        if node is None:
            node = etree.SubElement(root, f"{{{ns}}}{tag}")
        node.text = value
    return _bytes(root)


def finish_docx(path: Path | str, *, reference: Path | str, title: str, footer_text: str, fingerprint: str,
                efm_sha256: str, contents_heading: str, contents_titles: Iterable[str]) -> None:
    """After pandoc: the Tivor header and footer from the reference (footer text filled), the contents page in place
    of the marker, and the title, data fingerprint and model hash in the document properties (G6-1)."""
    order, files = _read(path)
    _ref_order, ref = _read(reference)
    parts = {n: ref[n] for n in (HEADER_PART, HEADER_RELS, FOOTER_PART, LOGO_PNG_PART, LOGO_SVG_PART)}
    parts[FOOTER_PART] = parts[FOOTER_PART].replace(FOOTER_TOKEN.encode(), escape(footer_text).encode("utf-8"))
    files = install_header_footer(files, parts)
    files["word/document.xml"] = _replace_marker(files["word/document.xml"],
                                                 contents_xml(contents_heading, contents_titles))
    files["docProps/core.xml"] = _core(files["docProps/core.xml"], title=title,
                                       keywords=f"efm_sha256:{efm_sha256}", subject=fingerprint)
    _write(path, order, files)


if __name__ == "__main__":                                  # the server image builds it once (Dockerfile.server)
    import sys

    print(build_reference(sys.argv[1] if len(sys.argv) > 1 else None))
