"""Playbook assembly and rendering, 04-PIPELINE.md §17 (structure, section 12 drop rule, generation) and G6-4.
pandoc and WeasyPrint are server-image tools (CLAUDE.md §3.1, §5): where they are missing, DOCX and PDF are reported
"not rendered here" and their tests skip with that reason; no file is ever faked. Synthetic job only."""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

import pytest

from pg.render import document as doc
from tests.render import render_world as rw

REPO = Path(__file__).resolve().parents[3]
HAVE_PANDOC = shutil.which("pandoc") is not None
HAVE_WEASYPRINT = doc.have_weasyprint()            # installed and loading (D163): what render() itself asks
# CI job `playbook-docs` sets PG_REQUIRE_DOC_TOOLS=1: there a missing tool fails these tests instead of skipping (Task D)
REQUIRE = os.environ.get("PG_REQUIRE_DOC_TOOLS") == "1"
BLANK = "\n\n"

SECTIONS = {
    "s11": "Every assumption is listed here.\n",
    "s3": "Raise prices on the slowest lines, owner.\n",
    "s1": "## The bottom line\n\nSales invoiced was {{m:revenue_invoiced@FY2025}}, paid by {{p:PK-0031}} and others.\n",
    "s2": "## What went wrong\n\n- Contribution as a share of sales was {{m:contribution_pct@FY2025}}.\n",
    "s4": "Not used: this Fix has no finding.\n",
    "s5": "Chase late payers.\n", "s6": "Name the depot.\n", "s7": "Sell more of the best line.\n",
    "s8": "Train the accounts lead.\n", "s9": "The roadmap.\n", "s10": "Never skip the weekly bank check.\n",
    "s12_intro": "The plan above works on its own. This part shows how software could make it stick.\n",
    "s12_sol_cash": "Late invoices are noticed late.\n\nWaiting costs {{pj:sol_cash.cost_of_waiting}}.\n\n"
                    "{{block:fair_note}}\n\n{{block:request_quote}}\n",
    "s12_sol_hidden": "This solution was not confirmed.\n",
}


def job(**over):
    sols = {"sol_cash": rw.solution("sol_cash", True), "sol_hidden": rw.solution("sol_hidden", False)}
    over.setdefault("solutions", sols)
    return rw.job(**over)


def build(sections=SECTIONS, **kw):
    kw.setdefault("fixes_without_evidence", {"s4": "the supplier invoices for each year"})
    return doc.assemble(sections, job(), **kw)


def headings(md):
    return [line for line in md.splitlines() if line.startswith("## ")]


def test_fixed_section_order_with_2a_after_2_and_12_last():
    pb = build()
    order = [p.section_id for p in pb.parts]
    assert order[:4] == ["s1", "s2", "s2a", "s3"]
    assert order[3:12] == [f"s{n}" for n in range(3, 12)]
    assert order[12:] == ["s12_intro", "s12_sol_cash"]
    titles = headings(pb.markdown)
    assert titles[0].startswith("## 1. Executive summary and action plan")
    assert titles[2] == "## 2a. What's coming: the next months"
    assert titles[-1] == "## 12. Making the fixes stick: software, AI and hardware"


def test_s12_part_is_titled_with_the_problem_and_its_headings_go_deeper():      # 10 §2.2; owner, 2026-11-25
    from dataclasses import replace

    sols = {"sol_cash": replace(rw.solution("sol_cash", True), tab="Customers pay late")}
    sections = {k: v for k, v in SECTIONS.items() if k != "s12_sol_hidden"}
    sections["s12_sol_cash"] = "## Why this keeps happening\n\nLate.\n\n### More\n\nText.\n"
    part = doc.assemble(sections, job(solutions=sols),
                        fixes_without_evidence={"s4": "the supplier invoices"}).parts[-1]
    heads = [ln for ln in part.markdown.splitlines() if ln.startswith("#")]
    assert heads == ["### Customers pay late", "#### Why this keeps happening", "##### More"]
    assert part.section_id == "s12_sol_cash"


def test_s12_part_of_an_older_solution_has_no_sub_title():
    part = build().parts[-1]
    assert part.markdown.startswith("Late invoices are noticed late.")


def test_s12_drops_solutions_that_are_not_client_visible():
    pb = build()
    assert "s12_sol_hidden" not in [p.section_id for p in pb.parts]
    assert "This solution was not confirmed." not in pb.markdown


def test_no_visible_solution_drops_the_intro_and_prints_the_fixed_line():
    sections = {k: v for k, v in SECTIONS.items() if k != "s12_sol_cash"}
    pb = build(sections)
    assert [p.section_id for p in pb.parts][-1] == "s12_none"
    assert "This part shows how software" not in pb.markdown
    assert doc.copy_text("s12_none") in pb.markdown
    assert "Tivor" not in doc.copy_text("s12_none")


def test_a_section_12_text_for_an_unknown_solution_is_refused():
    with pytest.raises(doc.AssemblyError):
        build(dict(SECTIONS, s12_sol_ghost="Text.\n"))


def test_missing_fixed_section_is_refused():
    with pytest.raises(doc.AssemblyError):
        build({k: v for k, v in SECTIONS.items() if k != "s5"})


def test_fix_without_evidence_becomes_the_fixed_line():
    pb = build()
    part = next(p for p in pb.parts if p.section_id == "s4")
    body = part.markdown.split(BLANK, 1)[1]                           # after the fixed section heading
    assert body.startswith("We did not find evidence on this in the files provided.")
    assert "the supplier invoices for each year" in part.markdown
    assert "Not used: this Fix has no finding." not in pb.markdown
    with pytest.raises(doc.AssemblyError):
        build(fixes_without_evidence={"s9": "x"})            # only Fix sections (3-8) may be replaced


def test_section_2a_is_printed_by_code_from_the_tested_forecasts():
    s2a = {"include": True, "title": "2a. What's coming: the next months", "intro": "This section looks ahead.",
           "forecasts": [{"what": "Money in the bank", "range": "$180,000 to $240,000 for May 2026",
                          "track_record": "one month ahead: held in most tests", "method": "repeat the past",
                          "tag": "A"}],
           "impacts": [{"label": "Cash runs low", "headline": "Money may fall below your floor.", "when": "around June",
                        "how_likely": "Possible", "how_big": "up to $40,000", "why": "Two payments land together.",
                        "proof": [], "assumptions": [], "actions": [{"n": "1", "text": "Chase the claims.",
                                                                      "who": "Owner", "by": "18 May 2026",
                                                                      "effect": "Possible → Unlikely",
                                                                      "strength": "moderate", "proof": []}],
                        "severity_label": "Act soon"}],
           "cant_forecast": [], "note": "Forecast, not a promise."}
    pb = build(section_2a=s2a)
    part = next(p for p in pb.parts if p.section_id == "s2a")
    assert "Money in the bank" in part.markdown and "Chase the claims." in part.markdown
    assert "Forecast, not a promise." in part.markdown


def test_section_2a_fixed_line_when_nothing_was_forecast():
    part = next(p for p in build(section_2a=None).parts if p.section_id == "s2a")
    assert part.markdown == "## 2a. What's coming: the next months" + BLANK + "What's coming was not prepared for this job."
    off = {"include": False, "data_note": "What's coming shows the forecasts only for this job."}
    part = next(p for p in build(section_2a=off).parts if p.section_id == "s2a")
    assert part.markdown.split(BLANK, 1)[1] == "What's coming shows the forecasts only for this job."


def test_writer_headings_are_nested_under_the_section_heading():
    part = next(p for p in build().parts if p.section_id == "s1")
    assert "### The bottom line" in part.markdown


# --- fill: code fills every value -------------------------------------------------------------------------------

def test_filled_playbook_has_no_placeholder_left_and_real_names_for_the_client():
    filled = doc.fill(build(), job(), mode="client")
    assert filled.problems == []
    assert "{{" not in filled.markdown and "}}" not in filled.markdown
    assert "Northwind Mills" in filled.markdown and "Customer BC" not in filled.markdown
    assert "$1.84M" in filled.markdown                         # the registry's money_short
    assert "or email info@tivor.us" in filled.markdown


def test_preview_text_for_the_tester_uses_pseudonyms_and_plain_figures():
    preview = doc.fill(build(), job(), mode="ai", wrap="plain")
    assert "Customer BC" in preview.markdown and "Northwind" not in preview.markdown
    assert "`$" not in preview.markdown


def test_fill_reports_each_problem_with_its_section():
    bad = dict(SECTIONS, s3="Waiting costs {{pj:sol_cash.cost_of_waiting}}.\n")
    filled = doc.fill(build(bad), job(), mode="client")
    assert [(p.section_id, p.kind) for p in filled.problems] == [("s3", "unregistered_projection")]


def test_disclaimer_is_in_section_11():
    part = next(p for p in build().parts if p.section_id == "s11")
    assert doc.copy_text("playbook_disclaimer") in part.markdown
    assert "not an audit" in doc.copy_text("playbook_disclaimer")


# --- HTML: monochrome, fonts, logo, disclaimer on page 1, fingerprint in the footer ----------------------------------

def html():
    filled = doc.fill(build(), job(), mode="client")
    return doc.to_html(filled.markdown, efm_sha256=rw.EFM_SHA, title="Turnaround playbook", client_name="Northwind Mills",
                       generated_on="3 Nov 2026")


def test_html_has_logo_fonts_disclaimer_first_and_fingerprint_footer():
    h = html()
    assert "<svg" in h and 'aria-label="Tivor"' in h
    assert "IBM Plex Mono" in h and "Inter" in h
    first_section = h.index("<h2")
    assert "not an audit" in h[:first_section]
    assert rw.EFM_SHA in h[h.index("<footer"):]
    assert "<code>$1.84M</code>" in h                      # figures in the mono font
    assert "{{" not in h


def test_html_is_monochrome():
    h = html()
    for hexcol in re.findall(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b", h):
        full = hexcol if len(hexcol) == 6 else "".join(c * 2 for c in hexcol)
        assert full[0:2].lower() == full[2:4].lower() == full[4:6].lower(), hexcol
    for r, g, b in re.findall(r"rgba?\((\d+),\s*(\d+),\s*(\d+)", h):
        assert r == g == b


def test_html_escapes_text():
    h = doc.to_html("A <script>x</script> & more.", efm_sha256=rw.EFM_SHA, title="T", client_name="C",
                    generated_on="d")
    assert "<script>x" not in h and "&lt;script&gt;" in h


def test_logo_asset_is_the_owner_supplied_logo():
    design = REPO / "development-and-testing" / "design" / "brand" / "tivor-logo.svg"
    assert doc.LOGO_PATH.read_bytes() == design.read_bytes()


# --- render: files written, DOCX and PDF never faked ------------------------------------------------------------------

def test_render_writes_md_filled_md_and_html_and_reports_missing_tools(tmp_path):
    result = doc.render(build(), job(), tmp_path, title="Turnaround playbook", client_name="Northwind Mills",
                        generated_on="3 Nov 2026")
    assert result.problems == []
    for name in ("playbook.md", "playbook.filled.md", "playbook.html"):
        assert (tmp_path / name).is_file(), name
    assert "{{m:revenue_invoiced@FY2025}}" in (tmp_path / "playbook.md").read_text(encoding="utf-8")
    if not HAVE_PANDOC:
        assert result.not_rendered["docx"] == "not rendered here: needs pandoc (server image)"
        assert not (tmp_path / "playbook.docx").exists()
    if not HAVE_WEASYPRINT:
        assert result.not_rendered["pdf"] == "not rendered here: needs WeasyPrint (server image)"
        assert not (tmp_path / "playbook.pdf").exists()


def test_render_refuses_to_write_outputs_when_a_placeholder_fails(tmp_path):
    bad = dict(SECTIONS, s3="Waiting costs {{pj:sol_cash.cost_of_waiting}}.\n")
    result = doc.render(build(bad), job(), tmp_path, title="T", client_name="C", generated_on="d")
    assert result.problems and not (tmp_path / "playbook.html").exists()


@pytest.mark.skipif(not HAVE_PANDOC and not REQUIRE, reason="not rendered here: needs pandoc (server image)")
def test_docx_is_rendered_with_pandoc(tmp_path):
    result = doc.render(build(), job(), tmp_path, title="T", client_name="C", generated_on="d")
    assert (tmp_path / "playbook.docx").stat().st_size > 0 and "docx" not in result.not_rendered


@pytest.mark.skipif(not HAVE_WEASYPRINT and not REQUIRE, reason="not rendered here: needs WeasyPrint (server image)")
def test_pdf_is_rendered_with_weasyprint(tmp_path):
    result = doc.render(build(), job(), tmp_path, title="T", client_name="C", generated_on="d")
    assert (tmp_path / "playbook.pdf").read_bytes()[:4] == b"%PDF" and "pdf" not in result.not_rendered


@pytest.mark.skipif(not (HAVE_PANDOC and HAVE_WEASYPRINT) and not REQUIRE,
                    reason="G6-4 not run here: needs pandoc and WeasyPrint (server image)")
def test_g6_4_docx_and_pdf_come_from_the_same_source(tmp_path):
    doc.render(build(), job(), tmp_path, title="T", client_name="C", generated_on="d")
    docx_text = doc.extract_docx_text(tmp_path / "playbook.docx")
    pdf_text = doc.extract_pdf_text(tmp_path / "playbook.pdf")
    assert doc.normalise_text(docx_text) == doc.normalise_text(pdf_text)
