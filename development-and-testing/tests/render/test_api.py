"""The public interface of pg.render that the step-12 orchestration calls (packages/py/pg/render/__init__.py).
Synthetic job only."""

from __future__ import annotations

import pg.render as R
from tests.render import render_world as rw
from tests.render.test_document import SECTIONS, job as doc_job
from tests.render.test_lints import CARRIED, S12, sub


def ctx(section="s1"):
    return R.RenderContext(rw.job(), section, "ai")


def test_interface_names_are_stable():
    assert set(R.__all__) >= {"scan_text", "check_submission", "fill_section", "preview_text", "assemble_playbook",
                              "render_playbook", "JobData", "RenderContext", "SolutionData", "CarriedRecommendation",
                              "Problem", "ScanHit"}


def test_check_submission_passes_a_clean_section():
    assert R.check_submission(sub(), ctx(), carried=CARRIED) == []


def test_check_submission_reports_typed_numbers_with_their_place():
    problems = R.check_submission(sub(sub()["markdown_with_placeholders"] + "\nWe found twelve gaps in 2026.\n"),
                                  ctx(), carried=CARRIED)
    scan = [p for p in problems if p.reason == "NUMERAL_SCAN"]
    assert {p.excerpt for p in scan} == {"twelve", "2026."} and all(p.sentence == 12 for p in scan)


def test_check_submission_runs_placeholders_and_lints():
    md = "Waiting costs {{pj:sol_cash.cost_of_waiting}}, as check X-06 shows.\n"
    problems = R.check_submission(sub(md, claims=[], actions=[]), ctx(), carried=CARRIED)
    assert {"unregistered_projection", "internal_id_in_text"} <= {p.kind for p in problems}


def test_check_submission_refuses_a_section_12_part_for_an_untested_solution():
    problems = R.check_submission(sub(S12.replace("sol_cash", "sol_ghost"), "s12_sol_ghost", [], []),
                                  R.RenderContext(rw.job(), "s12_sol_ghost", "ai"), carried=CARRIED)
    assert "SOLUTION_NOT_TESTED" in {p.reason for p in problems}


def test_preview_text_is_the_tester_route():
    preview = R.preview_text(SECTIONS, doc_job(),
                             fixes_without_evidence={"s4": "the supplier invoices"})
    assert preview.problems == []
    assert "{{" not in preview.markdown and "Customer BC" in preview.markdown and "Northwind" not in preview.markdown
    assert "This solution was not confirmed." in preview.markdown        # tested, build check not answered yet


def test_numeral_scan_does_not_hijack_the_mcp_submit_hook_by_accident():
    # services/mcp/submit.py imports `numeral_scan` from pg.render.numeral_scan when it exists (PROGRESS.md D21).
    # The step-0 email needs a context the old one-argument hook cannot pass, so switching the hook over is the
    # MCP owner's change, not a side effect of this module (see the step-12 report).
    import pg.render.numeral_scan as ns
    assert not hasattr(ns, "numeral_scan")
