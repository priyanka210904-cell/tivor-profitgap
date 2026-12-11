"""The playbook's Word and PDF files (Task D): the Tivor reference.docx, the finishing of the DOCX, and the read-back
checks O6, G6-1, G6-4 (04-PIPELINE.md §15) and AT-7.6 (08-BUILD-PLAN.md).

Two kinds of test:
- plain XML and HTML tests that run anywhere (the style patch, the header/footer/contents finishing on a hand-made
  DOCX, the HTML for each target, the text normaliser);
- the rendered-file tests, which need pandoc 3, WeasyPrint and python-docx: they exist only in the server image and
  CI (CLAUDE.md §5, D-67). Elsewhere they skip with that reason; with PG_REQUIRE_DOC_TOOLS=1 (the CI job
  `playbook-docs`) a missing tool FAILS them instead, so CI can never pass by skipping.
Synthetic job only (CLAUDE.md S6).
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import sys
import zipfile
from importlib.util import find_spec
from pathlib import Path

import pytest

from pg.render import docx_reference as ref
from pg.render import document as doc
from pg.render import readback as rb
from tests.render import render_world as rw

REPO = Path(__file__).resolve().parents[3]
REQUIRE = os.environ.get("PG_REQUIRE_DOC_TOOLS") == "1"
TOOLS = {"pandoc": shutil.which("pandoc") is not None, "WeasyPrint": doc.have_weasyprint(),
         "python-docx": find_spec("docx") is not None}
MISSING = [k for k, v in TOOLS.items() if not v]
W = ref.W


def needs_tools():
    """Skip where the server-image tools are missing; fail instead when CI says they must be there."""
    if MISSING:
        msg = f"not rendered here: needs {', '.join(MISSING)} (server image / CI)"
        if REQUIRE:
            pytest.fail(msg)
        pytest.skip(msg)


# =============================================================== runs anywhere ==================================

STYLES = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="{W}">
<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:asciiTheme="minorHAnsi" w:hAnsiTheme="minorHAnsi"/></w:rPr>
</w:rPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:rPr>
<w:rFonts w:asciiTheme="majorHAnsi" w:hAnsiTheme="majorHAnsi"/><w:color w:val="4F81BD" w:themeColor="accent1"/>
</w:rPr></w:style>
<w:style w:type="character" w:styleId="VerbatimChar"><w:name w:val="Verbatim Char"/><w:rPr>
<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas"/></w:rPr></w:style>
</w:styles>""".encode()


def test_patch_styles_is_monochrome_inter_with_mono_figures_and_contents_styles():
    out = ref.patch_styles(STYLES).decode()
    assert "Theme" not in out and "themeColor" not in out
    colours = set(re.findall(r'w:color w:val="([0-9A-Fa-f]{6})"', out))
    assert colours == {ref.INK}
    heading = re.search(r'w:styleId="Heading1".*?</w:style>', out, re.S).group(0)
    assert f'w:ascii="{ref.FONT_BODY}"' in heading
    verbatim = re.search(r'w:styleId="VerbatimChar".*?</w:style>', out, re.S).group(0)
    assert f'w:ascii="{ref.FONT_FIGURES}"' in verbatim and "Consolas" not in verbatim
    assert 'w:styleId="TOCHeading"' in out and 'w:styleId="TOC2"' in out


def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
    return buf.getvalue()


def _pandoc_like_docx(path: Path, disclaimer: str) -> None:
    """A minimal DOCX shaped like pandoc's output: cover paragraphs, the contents marker, one section heading."""
    p = lambda style, text: (f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>')  # noqa: E731
    body = (p("Heading1", "Turnaround playbook") + p("BodyText", disclaimer) + p("BodyText", ref.TOC_MARKER)
            + p("Heading2", "1. Executive summary and action plan") + p("BodyText", "Body text.")
            + '<w:sectPr><w:footerReference w:type="default" r:id="rIdOld"/><w:pgSz w:w="11906" w:h="16838"/></w:sectPr>')
    path.write_bytes(_zip({
        "[Content_Types].xml": f'<?xml version="1.0"?><Types xmlns="{ref.CT}"><Default Extension="xml" '
                               'ContentType="application/xml"/></Types>'.encode(),
        "word/document.xml": f'<?xml version="1.0"?><w:document xmlns:w="{W}" xmlns:r="{ref.R}"><w:body>{body}'
                             '</w:body></w:document>'.encode(),
        "word/_rels/document.xml.rels": f'<?xml version="1.0"?><Relationships xmlns="{ref.PKG_REL}"/>'.encode(),
        "word/settings.xml": f'<?xml version="1.0"?><w:settings xmlns:w="{W}"><w:compat/></w:settings>'.encode(),
        "docProps/core.xml": (f'<?xml version="1.0"?><cp:coreProperties xmlns:cp="{ref.CP}" xmlns:dc="{ref.DC}">'
                              '</cp:coreProperties>').encode(),
    }))


def _reference(path: Path) -> None:
    svg = ref.LOGO_SVG.read_text(encoding="utf-8")
    w, h = ref.logo_size_emu(svg)
    path.write_bytes(_zip({ref.HEADER_PART: ref.header_xml(w, h), ref.HEADER_RELS: ref.header_rels(),
                           ref.FOOTER_PART: ref.footer_xml(), ref.LOGO_PNG_PART: b"\x89PNG stand-in for the test",
                           ref.LOGO_SVG_PART: svg.encode()}))


def test_finish_docx_adds_logo_header_fingerprint_footer_contents_and_hash(tmp_path):
    c = rw.job().copy
    disclaimer = c["playbook_disclaimer"]
    docx, reference = tmp_path / "p.docx", tmp_path / "reference.docx"
    _pandoc_like_docx(docx, disclaimer)
    _reference(reference)
    footer = doc.footer_text(rw.EFM_SHA, c)
    ref.finish_docx(docx, reference=reference, title="Turnaround playbook", footer_text=footer,
                    fingerprint=doc.fingerprint_text(rw.EFM_SHA, c), efm_sha256=rw.EFM_SHA,
                    contents_heading=c["contents_heading"], contents_titles=["1. Executive summary and action plan"])
    with zipfile.ZipFile(docx) as z:
        parts = {n: z.read(n).decode("utf-8", "replace") for n in z.namelist()}
    document = parts["word/document.xml"]
    assert ref.TOC_MARKER not in document
    assert f'r:id="{ref.HEADER_RID}"' in document and f'r:id="{ref.FOOTER_RID}"' in document
    assert "rIdOld" not in document                                         # pandoc's own footer reference replaced
    assert 'TOC \\o "2-2"' in document and c["contents_heading"] in document
    assert rw.EFM_SHA in parts[ref.FOOTER_PART] and ref.FOOTER_TOKEN not in parts[ref.FOOTER_PART]
    assert "svgBlip" in parts[ref.HEADER_PART] and ref.LOGO_SVG_PART in parts
    assert f"efm_sha256:{rw.EFM_SHA}" in parts["docProps/core.xml"] and "Turnaround playbook" in parts["docProps/core.xml"]
    assert 'w:updateFields w:val="true"' in parts["word/settings.xml"]
    assert parts["word/settings.xml"].index("updateFields") < parts["word/settings.xml"].index("compat")
    types = parts["[Content_Types].xml"]
    assert "/word/tivor_header.xml" in types and "/word/tivor_footer.xml" in types and 'Extension="svg"' in types
    # page one is the cover with the disclaimer; the contents come after the first page break
    assert disclaimer in rb.docx_page_one(docx) and c["contents_heading"] not in rb.docx_page_one(docx)
    text = rb.docx_text(docx)
    assert text.index(c["contents_heading"]) < text.index("Body text.")


def test_finish_docx_refuses_a_docx_without_the_contents_marker(tmp_path):
    docx, reference = tmp_path / "p.docx", tmp_path / "reference.docx"
    _pandoc_like_docx(docx, "x")
    _reference(reference)
    data = docx.read_bytes()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        files = {n: z.read(n) for n in z.namelist()}
    files["word/document.xml"] = files["word/document.xml"].replace(ref.TOC_MARKER.encode(), b"gone")
    docx.write_bytes(_zip(files))
    with pytest.raises(ValueError, match="contents marker"):
        ref.finish_docx(docx, reference=reference, title="T", footer_text="f", fingerprint="f", efm_sha256="0" * 64,
                        contents_heading="Contents", contents_titles=[])


def _filled():
    from tests.render.test_document import build, job

    return doc.fill(build(), job(), mode="client").markdown


def test_pdf_html_carries_hash_metadata_contents_and_footer():
    md = _filled()
    page = doc.to_html(md, efm_sha256=rw.EFM_SHA, title="T", client_name="C", generated_on="d")
    assert f'<meta name="keywords" content="efm_sha256:{rw.EFM_SHA}">' in page
    assert re.search(r'<meta name="description" content="[^"]*' + rw.EFM_SHA, page)
    assert '<nav class="toc">' in page and rw.EFM_SHA in page[page.index("<footer"):page.index("</footer>")]
    titles = doc.contents_titles(md)
    assert titles and all(f'<a href="#sec-{n}">' in page for n in range(1, len(titles) + 1))
    assert page.index("not an audit") < page.index('<nav class="toc">')               # disclaimer before contents


def test_docx_html_has_the_marker_and_no_footer_title_or_logo():
    page = doc.to_html(_filled(), efm_sha256=rw.EFM_SHA, title="T", client_name="C", generated_on="d", target="docx")
    assert f"<p>{ref.TOC_MARKER}</p>" in page
    assert "<footer" not in page and "<title>" not in page and "<svg" not in page


def test_docx_html_has_no_main_element_because_pandoc_drops_everything_outside_it():
    """CI 2026-11-24: pandoc keeps only <main> / role="main", so the cover, the disclaimer and the contents marker
    were gone from the DOCX. The PDF page keeps its <main>."""
    kw = dict(efm_sha256=rw.EFM_SHA, title="T", client_name="C", generated_on="d")
    page = doc.to_html(_filled(), target="docx", **kw)
    assert "<main" not in page.lower() and 'role="main"' not in page.lower()
    assert "<main>" in doc.to_html(_filled(), **kw)


def test_ordered_list_numbers_are_text_in_both_outputs():
    html = doc.markdown_to_html("1. First step.\n2. Second step.\n")
    assert "<ol>" not in html and '<p class="li">1. First step.</p>' in html


def test_normalise_ignores_layout_only():
    assert rb.normalise("A  ﬁne\nline • here­") == rb.normalise("A fine line here")
    assert rb.normalise("A1") != rb.normalise("A2")


def test_at_7_6_scan_catches_a_number_the_writer_typed(tmp_path):
    """The numeral-scan half of AT-7.6 (the document half needs the rendered files)."""
    from pg.render.numeral_scan import scan

    assert scan("Revenue rose 12% to {{m:revenue_invoiced@FY2025}}.")
    assert not scan("Revenue rose to {{m:revenue_invoiced@FY2025}}.")


def test_pdf_contents_numbers_are_pagination_and_entries_are_read_in_order():
    """Task FU: the contents page prints "<title> .... <page>"; the text checks leave the numbers out (like the
    footer) and contents_numbers() reads them, joining a title wrapped over two lines."""
    toc = "Contents\r\n1. Executive summary ........ 3\r\n2. Where the money\r\ngoes .......... 5\r\n"
    assert rb.is_contents_page(toc)
    assert rb.normalise(rb.strip_contents_numbers(toc)) == rb.normalise("Contents 1. Executive summary 2. Where the money goes")
    assert rb.contents_entries([toc]) == [("Contents 1. Executive summary", 3), ("2. Where the money goes", 5)]
    body = "Rent rose ... 12\r\nSales were steady across the year.\r\nCosts fell.\r\n"
    assert not rb.is_contents_page(body) and rb.strip_contents_numbers(body) == body     # body text is never cut


def test_pdf_css_prints_contents_page_numbers_and_page_numbers_in_plex_mono():
    page = doc.to_html("## 1. Executive summary\n\nText.\n", efm_sha256=rw.EFM_SHA, title="T", client_name="C",
                       generated_on="D", target="pdf")
    assert "target-counter(attr(href url), page)" in page and "leader('.')" in page
    assert "counter(page); font: 8pt 'IBM Plex Mono'" in page


def test_font_check_refuses_a_pdf_without_the_playbook_fonts_embedded():
    """Negative test for fonts_embedded: a synthetic corpus PDF printed in Helvetica, not embedded."""
    pdf = REPO / "development-and-testing" / "testdata" / "synthetic" / "corpus" / "balance_sheet_2023.pdf"
    problems = rb.fonts_embedded(pdf)
    assert any("no Inter font" in x for x in problems) and any("no IBM Plex Mono font" in x for x in problems)
    assert any("Helvetica is not embedded" in x for x in problems)



def test_font_names_match_with_or_without_hyphens_and_other_fonts_do_not():
    """CI 2026-11-24: WeasyPrint embeds IBM Plex Mono under the name "IBM-Plex-Mono"."""
    mono = rb.PLAYBOOK_FONTS["IBM Plex Mono"]
    assert rb._is_font("IBM-Plex-Mono", mono) and rb._is_font("IBMPlexMono-Regular", mono)
    assert not any(rb._is_font(n, mono) for n in ("IBM-Plex-Sans", "DejaVu-Sans-Mono", "Courier-New", "Inter"))


def test_writer_headings_never_skip_a_level_under_the_section_heading():
    """O6 (CI 2026-11-24: a writer's '##' became level 4 right under the level-2 section heading)."""
    def levels(md):
        return [len(m) for m in re.findall(r"(?m)^(#+) ", doc._nest(md))]

    assert levels("## A\n\ntext\n\n## B\n") == [3, 3] == levels("# A\n\n# B\n")
    assert levels("# A\n\n### C\n\n## B\n\n# D\n") == [3, 4, 4, 3]
    assert levels("# A\n## B\n### C\n#### D\n##### E\n") == [3, 4, 5, 6, 6]
    sys.path.insert(0, str(REPO / "development-and-testing" / "scripts"))
    import render_synthetic_playbook as R

    sections, job = R.synthetic()
    md = doc.fill(doc.assemble(sections, job), job, mode="client").markdown
    tree = [1] + [len(m) for m in re.findall(r"(?m)^(#+) ", md)]
    assert len(tree) > 12 and all(b <= a + 1 for a, b in zip(tree, tree[1:]))


def test_every_placeholder_figure_is_in_a_figure_span_tables_included():
    """FU2: the HTML both documents are made from puts every value code filled from a placeholder (the render map) in a
    <code> span, the monospace figure style (IBM Plex Mono), the projection table's cells included; a page filled
    without the figure wrap fails the check."""
    sys.path.insert(0, str(REPO / "development-and-testing" / "scripts"))
    import render_synthetic_playbook as R

    sections, job = R.synthetic()
    playbook = doc.assemble(sections, job)
    filled = doc.fill(playbook, job, mode="client")
    figures = rb.figure_texts(filled.render_map)
    kw = dict(efm_sha256=rw.EFM_SHA, title="T", client_name="C", generated_on="D", copy=job.copy)
    assert any("→" in f for f in figures)                                    # the projection table is in the set
    assert rb.figures_marked(doc.to_html(filled.markdown, **kw), figures) == []
    plain = doc.fill(playbook, job, mode="client", wrap="plain")
    assert rb.figures_marked(doc.to_html(plain.markdown, **kw), figures)

# =============================================================== server image / CI ==============================

@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    needs_tools()
    sys.path.insert(0, str(REPO / "development-and-testing" / "scripts"))
    import render_synthetic_playbook as R

    out = tmp_path_factory.mktemp("playbook")
    sections, job = R.synthetic()
    playbook = doc.assemble(sections, job)
    result = doc.render(playbook, job, out, title=R.TITLE, client_name=R.CLIENT, generated_on=R.DATE)
    assert result.problems == [] and result.not_rendered == {}
    filled = doc.fill(playbook, job, mode="client")
    return {"docx": result.files["docx"], "pdf": result.files["pdf"], "job": job, "sections": sections,
            "page": result.files["html"].read_text(encoding="utf-8"), "titles": doc.contents_titles(filled.markdown),
            "figures": rb.figure_texts(filled.render_map),
            "map": json.loads(result.files["render_map"].read_text(encoding="utf-8"))}


def test_o6_docx_and_pdf_generate_heading_tree_intact_tables_render(rendered):
    assert rb.o6(rendered["docx"], rendered["pdf"], section_titles=rendered["titles"], page=rendered["page"],
                 disclaimer=rendered["job"].copy["playbook_disclaimer"]) == []


def test_g6_1_model_hash_equal_in_docx_properties_and_footer_and_pdf_metadata(rendered):
    assert rb.g6_1(rendered["docx"], rendered["pdf"], page=rendered["page"],
                   efm_sha256=str(rendered["job"].model["efm_sha256"])) == []


def test_g6_4_docx_and_pdf_text_equal_apart_from_pagination(rendered):
    assert rb.g6_4(rendered["docx"], rendered["pdf"]) == []


def test_at_7_6_every_number_came_from_a_placeholder(rendered):
    assert rb.at_7_6(rendered["docx"], rendered["pdf"], writer_texts=rendered["sections"], page=rendered["page"]) == []



def test_pdf_embeds_inter_and_ibm_plex_mono(rendered):
    """Task FU: the server image ships Inter and IBM Plex Mono (official OFL releases) and the PDF embeds both."""
    assert rb.fonts_embedded(rendered["pdf"]) == []


def test_pdf_prints_every_placeholder_figure_in_ibm_plex_mono(rendered):
    """FU2: every value filled from a placeholder (the render map) prints in IBM Plex Mono, tables included."""
    assert rendered["figures"]
    assert rb.fonts_embedded(rendered["pdf"], figures=rendered["figures"]) == []


def test_pdf_contents_page_numbers_match_the_heading_pages(rendered):
    assert rb.contents_numbers(rendered["pdf"], section_titles=rendered["titles"]) == []

def test_reference_docx_has_tivor_styles_logo_and_footer(rendered, tmp_path):
    needs_tools()
    path = ref.REFERENCE_DOCX if ref.REFERENCE_DOCX.is_file() else ref.build_reference(tmp_path / "reference.docx")
    with zipfile.ZipFile(path) as z:
        styles = z.read("word/styles.xml").decode()
        names = z.namelist()
    assert ref.FONT_BODY in styles and ref.FONT_FIGURES in styles and "themeColor" not in styles
    assert ref.LOGO_PNG_PART in names and ref.LOGO_SVG_PART in names and ref.FOOTER_PART in names
    import docx

    d = docx.Document(str(rendered["docx"]))
    assert any(p.style.name == "Heading 2" for p in d.paragraphs)
    assert d.core_properties.title == "Turnaround playbook"


def test_g6_4_check_catches_a_changed_figure(rendered, tmp_path):
    """Negative test: one digit changed in the DOCX text must fail G6-4 and AT-7.6."""
    bad = tmp_path / "bad.docx"
    with zipfile.ZipFile(rendered["docx"]) as z:
        files = {n: z.read(n) for n in z.namelist()}
    xml = files["word/document.xml"].decode("utf-8")
    m = re.search(r"(<w:t[^>]*>[^<]*?)(\d)", xml[xml.index("TOC"):])
    i = xml.index("TOC") + m.end() - 1
    xml = xml[:i] + str((int(xml[i]) + 1) % 10) + xml[i + 1:]
    files["word/document.xml"] = xml.encode("utf-8")
    bad.write_bytes(_zip(files))
    assert rb.g6_4(bad, rendered["pdf"])
    assert rb.at_7_6(bad, rendered["pdf"], writer_texts=rendered["sections"], page=rendered["page"])


def test_pr_07_the_server_image_has_no_libreoffice(rendered):
    """06 PR-07 (R-145): the image that made these files has no LibreOffice; WeasyPrint made the PDF."""
    assert [t for t in ("soffice", "libreoffice", "unoconv") if shutil.which(t)] == []
    assert find_spec("uno") is None and find_spec("weasyprint") is not None


def test_e_06_the_same_playbook_rendered_twice_gives_the_same_docx_and_pdf_text(rendered, tmp_path):
    """06 E-06, its DOCX-text part: the same input rendered again gives identical DOCX text (and PDF text); file
    timestamps are not compared."""
    again = doc.render(doc.assemble(rendered["sections"], rendered["job"]), rendered["job"], tmp_path,
                       title=_R().TITLE, client_name=_R().CLIENT, generated_on=_R().DATE)
    assert again.problems == [] and again.not_rendered == {}
    assert rb.docx_text(again.files["docx"]) == rb.docx_text(rendered["docx"])
    assert rb.pdf_text(again.files["pdf"]) == rb.pdf_text(rendered["pdf"])


def _R():
    sys.path.insert(0, str(REPO / "development-and-testing" / "scripts"))
    import render_synthetic_playbook as R
    return R


def _g6_2_copies(docx_path, pdf_path, render_map) -> list[str]:
    """04 §15 G6-2 (a, b) on the delivered copies: each recorded substitution prints, in order, the string the render
    map holds, and every money figure maps back to one. The dashboard half (c) runs on 12b's real files in
    tests/orchestrator/test_rehearsal_10_to_13.py; together they are 08 AT-7.2 (dashboard = DOCX/PDF)."""
    from pg.render.crosscheck import checks as C
    from pg.render.crosscheck import readers

    return C.g6_2({"docx": readers.docx_text(docx_path), "pdf": readers.pdf_text(pdf_path)}, render_map)


def test_at_7_2_every_recorded_figure_prints_the_same_in_the_docx_and_the_pdf(rendered):
    assert _g6_2_copies(rendered["docx"], rendered["pdf"], rendered["map"]) == []


def test_at_7_2_a_changed_figure_in_the_docx_fails_g6_2(rendered, tmp_path):
    """Negative: one digit of a recorded figure (a render-map substitution, never a contents-page number) is changed
    in the Word file only; G6-2 fails on the Word copy."""
    from pg.render.crosscheck import checks as C

    bad = tmp_path / "bad.docx"
    with zipfile.ZipFile(rendered["docx"]) as z:
        files = {n: z.read(n) for n in z.namelist()}
    xml = files["word/document.xml"].decode("utf-8")
    body = xml.index("TOC")                                              # after the contents field
    shown = next(t for t in (e.get("text") or "" for e in C.figure_entries(rendered["map"]))
                 if re.search(r"\d", t) and t in xml[body:])
    at = xml.index(shown, body)
    i = at + max(k for k, ch in enumerate(shown) if ch.isdigit())        # the figure's last digit
    files["word/document.xml"] = (xml[:i] + str((int(xml[i]) + 1) % 10) + xml[i + 1:]).encode("utf-8")
    bad.write_bytes(_zip(files))
    assert any(f.startswith("docx:") for f in _g6_2_copies(bad, rendered["pdf"], rendered["map"]))
