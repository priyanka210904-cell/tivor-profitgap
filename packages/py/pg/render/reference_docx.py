"""The Tivor `reference.docx` for pandoc (04-PIPELINE.md §17.2; CLAUDE.md U4 monochrome, §0 item 15 logo).

    python development-and-testing/scripts/make_reference_docx.py            # rewrites assets/reference.docx
    python development-and-testing/scripts/make_reference_docx.py --check    # exit 1 when the committed file is stale

pandoc takes the styles, page set-up, header and footer of this file (`--reference-doc`); the playbook's own text
replaces the body. Built with the standard library only (zipfile; python-docx is not in the project), and
reproducibly: fixed zip timestamps and a fixed file order, so the same code always makes the same content and a test
compares the committed asset with build() part by part (contents(): compressed bytes may differ between zlib builds).

What it holds:
- Word's built-in heading styles `heading 1` … `heading 6` (ids Heading1 … Heading6, the ids pandoc and
  pg.final_checks.docs read), Title, Subtitle, Date, Body Text, First Paragraph, Compact, TOC Heading and the other
  paragraph, character and table styles pandoc writes into; every colour black, white or grey.
- Body in Inter, figures (`Verbatim Char`, what pandoc uses for the HTML <code> that wraps every figure) in
  IBM Plex Mono with tabular digits; Word falls back to its own fonts where these are not installed.
- Header: the Tivor logo (a grey-scale PNG drawn here from the owner's vector logo, assets/tivor-logo.svg).
- Footer: "Data fingerprint:" + a DOCPROPERTY field on the custom property `efm_sha256` whose shown text is the slot
  FINGERPRINT_SLOT, then the page number (PAGE field). pg.render.document.stamp_docx writes the locked model's hash
  into that slot, the custom property and the core properties after pandoc ran, so the footer is right even before
  Word updates its fields (check G6-1).
- settings: update fields on open (so the table of contents pandoc inserts fills in when Word asks to update it).
"""

from __future__ import annotations

import re
import struct
import sys
import zipfile
import zlib
from fractions import Fraction
from pathlib import Path

ASSETS = Path(__file__).resolve().parent / "assets"
REFERENCE_DOCX = ASSETS / "reference.docx"
LOGO_SVG = ASSETS / "tivor-logo.svg"
FINGERPRINT_SLOT = "‹fingerprint›"
FINGERPRINT_PROPERTY = "efm_sha256"
BODY_FONT = "Inter"
FIGURE_FONT = "IBM Plex Mono"
INK = "111111"           # near-black text
GREY = "555555"          # footer, captions
RULE = "999999"          # table borders
_ZIP_TIME = (2026, 1, 1, 0, 0, 0)

W_NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')


# =============================================================== logo PNG ========================================

def _polygons(svg: str) -> tuple[tuple[Fraction, ...], list[list[tuple[Fraction, ...]]]]:
    """viewBox and polygon points as exact fractions (no binary floats in pg.render: rules PG001)."""
    vb = tuple(Fraction(x) for x in re.search(r'viewBox="([^"]+)"', svg).group(1).split())
    polys = [[tuple(Fraction(v) for v in pt.split(",")) for pt in m.split()]
             for m in re.findall(r'<polygon points="([^"]+)"', svg)]
    return vb, polys


def logo_png(height_px: int = 160, supersample: int = 4) -> bytes:
    """The logo as a grey-scale PNG (black shapes on white, anti-aliased greys), drawn from the SVG's polygons with a
    scan-line fill in exact arithmetic. Deterministic: the same SVG always gives the same pixels."""
    (vx, vy, vw, vh), polys = _polygons(LOGO_SVG.read_text(encoding="utf-8"))
    width_px = round(height_px * vw / vh)
    s = supersample
    scale = height_px * s / vh
    cover = [[0] * width_px for _ in range(height_px)]
    for row in range(height_px * s):
        y = vy + (row + Fraction(1, 2)) / scale
        spans = []
        for poly in polys:
            xs = []
            for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
                if (y1 <= y < y2) or (y2 <= y < y1):
                    xs.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
            xs.sort()
            spans += list(zip(xs[0::2], xs[1::2]))
        line = cover[row // s]
        for a, b in spans:
            c0 = max(0, round((a - vx) * scale))
            c1 = min(width_px * s, round((b - vx) * scale))
            for col in range(c0, c1):
                line[col // s] += 1
    full = s * s
    raw = b"".join(b"\x00" + bytes(255 - (255 * min(v, full)) // full for v in line) for line in cover)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width_px, height_px, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


# =============================================================== styles ==========================================

def _rpr(font: str | None = None, size: int | None = None, bold: bool = False, color: str = INK,
         italic: bool = False) -> str:
    bits = []
    if font:
        bits.append(f'<w:rFonts w:ascii="{font}" w:hAnsi="{font}" w:cs="{font}" w:eastAsia="{font}"/>')
    if bold:
        bits.append("<w:b/><w:bCs/>")
    if italic:
        bits.append("<w:i/><w:iCs/>")
    bits.append(f'<w:color w:val="{color}"/>')
    if size:
        bits.append(f'<w:sz w:val="{size}"/><w:szCs w:val="{size}"/>')
    return "<w:rPr>" + "".join(bits) + "</w:rPr>"


def _pstyle(sid: str, name: str, *, based: str | None = "Normal", nxt: str | None = None, ppr: str = "",
            rpr: str = "", primary: bool = True, outline: int | None = None) -> str:
    out = [f'<w:style w:type="paragraph" w:styleId="{sid}"><w:name w:val="{name}"/>']
    if based:
        out.append(f'<w:basedOn w:val="{based}"/>')
    if nxt:
        out.append(f'<w:next w:val="{nxt}"/>')
    if primary:
        out.append("<w:qFormat/>")
    if outline is not None:
        ppr = ppr + f'<w:outlineLvl w:val="{outline}"/>'
    out.append(f"<w:pPr>{ppr}</w:pPr>" if ppr else "")
    out.append(rpr)
    out.append("</w:style>")
    return "".join(out)


def _cstyle(sid: str, name: str, rpr: str, based: str | None = None) -> str:
    base = f'<w:basedOn w:val="{based}"/>' if based else ""
    return f'<w:style w:type="character" w:styleId="{sid}"><w:name w:val="{name}"/>{base}{rpr}</w:style>'


HEADING_SIZES = {1: 36, 2: 30, 3: 24, 4: 22, 5: 21, 6: 21}      # half-points


def styles_xml() -> str:
    border = (f'<w:top w:val="single" w:sz="4" w:space="0" w:color="{RULE}"/>'
              f'<w:left w:val="single" w:sz="4" w:space="0" w:color="{RULE}"/>'
              f'<w:bottom w:val="single" w:sz="4" w:space="0" w:color="{RULE}"/>'
              f'<w:right w:val="single" w:sz="4" w:space="0" w:color="{RULE}"/>'
              f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="{RULE}"/>'
              f'<w:insideV w:val="single" w:sz="4" w:space="0" w:color="{RULE}"/>')
    styles = [
        f'<w:docDefaults><w:rPrDefault>{_rpr(BODY_FONT, 21)}</w:rPrDefault>'
        '<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="276" w:lineRule="auto"/></w:pPr></w:pPrDefault>'
        '</w:docDefaults>',
        _pstyle("Normal", "Normal", based=None),
        _pstyle("BodyText", "Body Text", ppr='<w:spacing w:before="60" w:after="120"/>'),
        _pstyle("FirstParagraph", "First Paragraph", based="BodyText", nxt="BodyText"),
        _pstyle("Compact", "Compact", based="BodyText", ppr='<w:spacing w:before="20" w:after="20"/>'),
        _pstyle("Title", "Title", nxt="BodyText", ppr='<w:spacing w:before="480" w:after="240"/>',
                rpr=_rpr(BODY_FONT, 48, bold=True)),
        _pstyle("Subtitle", "Subtitle", nxt="BodyText", rpr=_rpr(BODY_FONT, 28, color="333333")),
        _pstyle("Author", "Author", nxt="BodyText", rpr=_rpr(BODY_FONT, 24, color="333333")),
        _pstyle("Date", "Date", nxt="BodyText", rpr=_rpr(BODY_FONT, 21, color=GREY)),
        _pstyle("Abstract", "Abstract", nxt="BodyText", rpr=_rpr(BODY_FONT, 20, color="333333")),
        _pstyle("BlockText", "Block Text", based="BodyText", nxt="BodyText",
                ppr='<w:ind w:left="360" w:right="360"/>', rpr=_rpr(BODY_FONT, 21, color="333333")),
        _pstyle("FootnoteText", "footnote text", primary=False, rpr=_rpr(BODY_FONT, 18)),
        _pstyle("DefinitionTerm", "Definition Term", nxt="Definition", rpr=_rpr(BODY_FONT, bold=True)),
        _pstyle("Definition", "Definition"),
        _pstyle("Caption", "caption", ppr='<w:spacing w:before="0" w:after="120"/>',
                rpr=_rpr(BODY_FONT, 18, italic=True, color=GREY)),
        _pstyle("TableCaption", "Table Caption", based="Caption"),
        _pstyle("ImageCaption", "Image Caption", based="Caption"),
        _pstyle("Figure", "Figure"),
        _pstyle("CaptionedFigure", "Captioned Figure", based="Figure"),
        _pstyle("TOCHeading", "TOC Heading", based="Heading1", nxt="BodyText", outline=9),
        _pstyle("TOC1", "toc 1", primary=False, ppr='<w:spacing w:after="60"/>'),
        _pstyle("TOC2", "toc 2", primary=False, ppr='<w:spacing w:after="60"/><w:ind w:left="220"/>'),
        _pstyle("TOC3", "toc 3", primary=False, ppr='<w:spacing w:after="60"/><w:ind w:left="440"/>'),
        _pstyle("Footer", "footer", primary=False, rpr=_rpr(BODY_FONT, 16, color=GREY),
                ppr='<w:tabs><w:tab w:val="right" w:pos="9638"/></w:tabs><w:spacing w:after="0"/>'),
        _pstyle("Header", "header", primary=False, ppr='<w:spacing w:after="0"/>'),
    ]
    for n, size in HEADING_SIZES.items():
        rule = (f'<w:pBdr><w:bottom w:val="single" w:sz="4" w:space="4" w:color="{RULE}"/></w:pBdr>'
                if n == 2 else "")
        styles.append(_pstyle(f"Heading{n}", f"heading {n}", nxt="BodyText", outline=n - 1,
                              ppr=f'<w:keepNext/><w:keepLines/>{rule}<w:spacing w:before="{360 if n <= 2 else 240}" '
                                  'w:after="120"/>',
                              rpr=_rpr(BODY_FONT, size, bold=True, color="000000")))
    styles += [
        '<w:style w:type="character" w:default="1" w:styleId="DefaultParagraphFont">'
        '<w:name w:val="Default Paragraph Font"/><w:uiPriority w:val="1"/><w:semiHidden/></w:style>',
        _cstyle("BodyTextChar", "Body Text Char", _rpr(BODY_FONT), "DefaultParagraphFont"),
        _cstyle("VerbatimChar", "Verbatim Char",
                f'<w:rPr><w:rFonts w:ascii="{FIGURE_FONT}" w:hAnsi="{FIGURE_FONT}" w:cs="{FIGURE_FONT}" '
                f'w:eastAsia="{FIGURE_FONT}"/><w:color w:val="000000"/><w:sz w:val="20"/><w:szCs w:val="20"/>'
                '</w:rPr>', "BodyTextChar"),
        _cstyle("SectionNumber", "Section Number", _rpr(), "BodyTextChar"),
        _cstyle("FootnoteReference", "footnote reference", '<w:rPr><w:vertAlign w:val="superscript"/></w:rPr>',
                "BodyTextChar"),
        _cstyle("Hyperlink", "Hyperlink", f'<w:rPr><w:color w:val="{INK}"/><w:u w:val="single"/></w:rPr>',
                "BodyTextChar"),
        '<w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:name w:val="Normal Table"/>'
        '<w:semiHidden/><w:tblPr><w:tblInd w:w="0" w:type="dxa"/><w:tblCellMar><w:top w:w="0" w:type="dxa"/>'
        '<w:left w:w="108" w:type="dxa"/><w:bottom w:w="0" w:type="dxa"/><w:right w:w="108" w:type="dxa"/>'
        '</w:tblCellMar></w:tblPr></w:style>',
        f'<w:style w:type="table" w:styleId="Table"><w:name w:val="Table"/><w:basedOn w:val="TableNormal"/>'
        f'<w:tblPr><w:tblBorders>{border}</w:tblBorders><w:tblCellMar><w:top w:w="40" w:type="dxa"/>'
        '<w:bottom w:w="40" w:type="dxa"/></w:tblCellMar></w:tblPr>'
        '<w:tblStylePr w:type="firstRow"><w:rPr><w:b/></w:rPr><w:tcPr>'
        '<w:shd w:val="clear" w:color="auto" w:fill="EEEEEE"/></w:tcPr></w:tblStylePr></w:style>',
    ]
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:styles {W_NS}>' + "".join(styles)
            + "</w:styles>")


# =============================================================== parts ===========================================

def _field(instr: str, shown: str, rpr: str = "") -> str:
    return (f'<w:r>{rpr}<w:fldChar w:fldCharType="begin"/></w:r>'
            f'<w:r>{rpr}<w:instrText xml:space="preserve"> {instr} </w:instrText></w:r>'
            f'<w:r>{rpr}<w:fldChar w:fldCharType="separate"/></w:r>'
            f'<w:r>{rpr}<w:t xml:space="preserve">{shown}</w:t></w:r>'
            f'<w:r>{rpr}<w:fldChar w:fldCharType="end"/></w:r>')


def footer_xml() -> str:
    mono = (f'<w:rPr><w:rFonts w:ascii="{FIGURE_FONT}" w:hAnsi="{FIGURE_FONT}" w:cs="{FIGURE_FONT}"/>'
            '<w:sz w:val="14"/><w:szCs w:val="14"/></w:rPr>')
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:ftr {W_NS}><w:p><w:pPr>'
            '<w:pStyle w:val="Footer"/></w:pPr><w:r><w:t xml:space="preserve">Data fingerprint: </w:t></w:r>'
            + _field(f"DOCPROPERTY {FINGERPRINT_PROPERTY} \\* MERGEFORMAT", FINGERPRINT_SLOT, mono)
            + '<w:r><w:tab/><w:t xml:space="preserve">Page </w:t></w:r>' + _field("PAGE", "1")
            + "</w:p></w:ftr>")


def header_xml(cx: int, cy: int) -> str:
    drawing = (
        '<w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0">'
        f'<wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="1" name="Tivor logo" descr="Tivor"/>'
        '<wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>'
        '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        '<pic:pic><pic:nvPicPr><pic:cNvPr id="1" name="tivor-logo.png"/><pic:cNvPicPr/></pic:nvPicPr>'
        '<pic:blipFill><a:blip r:embed="rIdLogo"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
        f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic>'
        '</wp:inline></w:drawing>')
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<w:hdr {W_NS} xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
            'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            f'<w:p><w:pPr><w:pStyle w:val="Header"/></w:pPr><w:r>{drawing}</w:r></w:p></w:hdr>')


def document_xml() -> str:
    # A4, 18 mm side margins (as the PDF); header and footer on every page.
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:document {W_NS}><w:body>'
            '<w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr><w:r><w:t>Turnaround playbook</w:t></w:r></w:p>'
            '<w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>Heading</w:t></w:r></w:p>'
            '<w:p><w:pPr><w:pStyle w:val="BodyText"/></w:pPr><w:r><w:t>Body text.</w:t></w:r></w:p>'
            '<w:sectPr><w:headerReference w:type="default" r:id="rIdHeader1"/>'
            '<w:footerReference w:type="default" r:id="rIdFooter1"/>'
            '<w:pgSz w:w="11906" w:h="16838"/>'
            '<w:pgMar w:top="1247" w:right="1021" w:bottom="1361" w:left="1021" w:header="567" w:footer="567" '
            'w:gutter="0"/></w:sectPr></w:body></w:document>')


def settings_xml() -> str:
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:settings {W_NS}>'
            '<w:updateFields w:val="true"/><w:defaultTabStop w:val="720"/>'
            '<w:characterSpacingControl w:val="doNotCompress"/><w:compat>'
            '<w:compatSetting w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" '
            'w:val="15"/></w:compat></w:settings>')


CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Default Extension="png" ContentType="image/png"/>'
    '<Override PartName="/word/document.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    '<Override PartName="/word/styles.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
    '<Override PartName="/word/settings.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/>'
    '<Override PartName="/word/header1.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>'
    '<Override PartName="/word/footer1.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>'
    '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
    '<Override PartName="/docProps/app.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
    '<Override PartName="/docProps/custom.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.custom-properties+xml"/>'
    '</Types>')

ROOT_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="word/document.xml"/>'
    '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" '
    'Target="docProps/core.xml"/>'
    '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" '
    'Target="docProps/app.xml"/>'
    '<Relationship Id="rId4" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/custom-properties" '
    'Target="docProps/custom.xml"/>'
    '</Relationships>')

_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
DOCUMENT_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    f'<Relationship Id="rIdStyles" Type="{_REL}/styles" Target="styles.xml"/>'
    f'<Relationship Id="rIdSettings" Type="{_REL}/settings" Target="settings.xml"/>'
    f'<Relationship Id="rIdHeader1" Type="{_REL}/header" Target="header1.xml"/>'
    f'<Relationship Id="rIdFooter1" Type="{_REL}/footer" Target="footer1.xml"/>'
    '</Relationships>')

HEADER_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    f'<Relationship Id="rIdLogo" Type="{_REL}/image" Target="media/tivor-logo.png"/>'
    '</Relationships>')

CORE = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
    'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
    'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
    '<dc:title>Turnaround playbook</dc:title><dc:creator>Tivor</dc:creator>'
    f'<dc:description>Data fingerprint {FINGERPRINT_SLOT}</dc:description></cp:coreProperties>')

APP = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
       '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
       '<Application>Tivor</Application></Properties>')


def custom_xml(value: str) -> str:
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties" '
            'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
            '<property fmtid="{D5CDD505-2E9C-101B-9397-08002B2CF9AE}" pid="2" '
            f'name="{FINGERPRINT_PROPERTY}"><vt:lpwstr>{value}</vt:lpwstr></property></Properties>')


def build() -> bytes:
    """The reference.docx bytes (deterministic)."""
    import io

    png = logo_png()
    w, h = struct.unpack(">II", png[16:24])
    cy = 288000                                                    # 8 mm high
    cx = cy * w // h
    parts = [
        ("[Content_Types].xml", CONTENT_TYPES), ("_rels/.rels", ROOT_RELS),
        ("word/document.xml", document_xml()), ("word/_rels/document.xml.rels", DOCUMENT_RELS),
        ("word/styles.xml", styles_xml()), ("word/settings.xml", settings_xml()),
        ("word/header1.xml", header_xml(cx, cy)), ("word/_rels/header1.xml.rels", HEADER_RELS),
        ("word/footer1.xml", footer_xml()), ("word/media/tivor-logo.png", png),
        ("docProps/core.xml", CORE), ("docProps/app.xml", APP), ("docProps/custom.xml", custom_xml(FINGERPRINT_SLOT)),
    ]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, body in parts:
            info = zipfile.ZipInfo(name, date_time=_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, body if isinstance(body, bytes) else body.encode("utf-8"))
    return buf.getvalue()


def contents(data: bytes) -> dict[str, bytes]:
    """The parts of a .docx with every PNG reduced to its pixel rows, so two builds compare equal whatever zlib
    build compressed them (CPython's zlib differs between platforms; the content does not)."""
    import io

    out = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for name in sorted(z.namelist()):
            body = z.read(name)
            if name.endswith(".png"):
                idat, pos = b"", 8
                while pos < len(body):
                    (n,), kind = struct.unpack(">I", body[pos:pos + 4]), body[pos + 4:pos + 8]
                    if kind == b"IDAT":
                        idat += body[pos + 8:pos + 8 + n]
                    elif kind == b"IHDR":
                        out[name + "#IHDR"] = body[pos + 8:pos + 8 + n]
                    pos += 12 + n
                body = zlib.decompress(idat)
            out[name] = body
    return out


def main(argv: list[str]) -> int:
    data = build()
    if "--check" in argv:
        same = REFERENCE_DOCX.is_file() and contents(REFERENCE_DOCX.read_bytes()) == contents(data)
        print("reference.docx is up to date" if same else
              "reference.docx differs: run development-and-testing/scripts/make_reference_docx.py")
        return 0 if same else 1
    REFERENCE_DOCX.write_bytes(data)
    print(f"wrote {REFERENCE_DOCX.name} ({len(data)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
