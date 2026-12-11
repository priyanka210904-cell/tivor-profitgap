"""Step 12 (Analysing stage), the code half of "Write": check and fill a writer's text, and render the playbook.
04-PIPELINE.md step 12, §14 (placeholders, numeral scan, writer gate, formatting) and §17 (the playbook).

THE PUBLIC INTERFACE (stable; the step-12 orchestration calls only these). Everything is pure: no database, no
network. The caller reads the job (the CURRENT locked model, pseudonyms, served solutions, the analyst's
recommendations, the open-question readings, the tested forecasts) and hands it in.

    from pg.render import (JobData, SolutionData, RenderContext, CarriedRecommendation,
                           scan_text, check_submission, fill_section, preview_text, assemble_playbook,
                           render_playbook)

    job = JobData(model=efm_doc, calendar=periods.Calendar("US", 1), parties={...}, source_links={...},
                  solutions={sid: SolutionData(...)}, action_owner_roles={...}, turnaround=..., forecast_values={...})
    ctx = RenderContext(job, section_id="s3", mode="ai")      # s1…s11, s12_intro, s12_<solution_id>, panel, s2a, copy

    scan_text(text, inputs_text=..., quote_corpus=[...], context="prose") -> list[ScanHit]
        The 04 §14.3 numeral scan (U-RND-02). [] = clean.
    check_submission(submission, ctx, carried={rec_id: CarriedRecommendation}, inputs_text=..., quote_corpus=...,
                     open_reading_cites=..., extra_headline_refs=()) -> list[Problem]
        The whole code gate of one writer_playbook.v2 / writer_panel.v2 submission: numeral scan + every placeholder
        resolves in its section + the §14.4 / §17.1a lints. [] = pass. Every Problem has a reason from the closed
        list of 02 §19.4 (NUMERAL_SCAN, SCHEMA, ASSUMPTION_IN_HEADLINE, INTERNAL_ID_IN_TEXT, OPEN_READING_AS_FACT,
        SOLUTION_NOT_TESTED, EVIDENCE_UNCONFIRMED), a finer `kind`, a plain message, the section and sentence.
    fill_section(markdown, ctx, wrap="plain") -> Filled(text, problems, figures)
        Code fills one section's placeholders (figures with their V/D/A tag).
    preview_text(sections, job, fixes_without_evidence=None, section_2a=None) -> FilledPlaybook
        The rendered text the step-12 tester reads (numbers filled, pseudonyms, no code markup; E2E A1).
    assemble_playbook(sections, job, fixes_without_evidence=None, section_2a=None, solution_order=None) -> Playbook
        playbook.md in the fixed §17.1 order (2a printed by code; section 12 only for client-visible solutions).
    render_playbook(playbook, job, out_dir, title=..., client_name=..., generated_on=..., reference_docx=None)
        -> RenderResult(files, not_rendered, problems)
        playbook.md, playbook.filled.md, playbook.html; DOCX (pandoc) and PDF (WeasyPrint) from the same HTML where
        those tools exist, else not_rendered["docx"/"pdf"] = "not rendered here: needs … (server image)".

Modules: numeral_scan (04 §14.3), placeholders (§14.2, §14.5), lints (§14.4, §17.1a), sentences (§6.7 counting),
document (§17), problems (the one problem shape).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable, Mapping

from pg.render import sentences as _sentences
from pg.render.document import (AssemblyError, FilledPlaybook, Playbook, RenderResult, assemble as _assemble,
                                fill as _fill_playbook, render as _render)
from pg.render.lints import CarriedRecommendation, CiteScope, run_all as _run_all
from pg.render.numeral_scan import ScanHit, scan as _scan
from pg.render.placeholders import Filled, JobData, RenderContext, SolutionData, check as _check, fill as _fill
from pg.render.problems import Problem

__all__ = ["scan_text", "check_submission", "fill_section", "preview_text", "assemble_playbook", "render_playbook",
           "JobData", "SolutionData", "RenderContext", "CarriedRecommendation", "CiteScope", "Problem", "ScanHit", "Filled",
           "FilledPlaybook", "Playbook", "RenderResult", "AssemblyError"]


def scan_text(text: str, *, inputs_text: str = "", quote_corpus: Iterable[str] = (), context: str = "prose",
              fixed_texts: Iterable[str] = (), live: bool = False) -> list[ScanHit]:
    """04 §14.3 numeral scan of one AI-written text; see pg.render.numeral_scan.scan."""
    return _scan(text, inputs_text=inputs_text, quote_corpus=quote_corpus, context=context, fixed_texts=fixed_texts,
                 live=live)


def _sentence_of(markdown: str, offset: int) -> int | None:
    line = markdown.count("\n", 0, offset) + 1
    best = None
    for s in _sentences.split(markdown):
        if s.line <= line:
            best = s.n
    return best


def _metric_names(ctx: RenderContext) -> list[str]:
    """The registry display names the label lint requires in a sentence (§14.4). They are code's fixed text, so a
    number word inside one ("Three largest customers' share of sales") is not a typed number (MVP demo 2026-11-19)."""
    names = [str(d.get("display_name")) for d in ctx.job.metric_defs.values() if d.get("display_name")]
    return sorted({v for n in names for v in (n, n.replace("'", "\u2019"))}, key=len, reverse=True)


def check_submission(submission: Mapping[str, Any], ctx: RenderContext, *,
                     carried: Mapping[str, CarriedRecommendation], inputs_text: str = "",
                     quote_corpus: Iterable[str] = (), open_reading_cites: Iterable[str] = (),
                     extra_headline_refs: Iterable[str] = (), cite_scope: CiteScope | None = None) -> list[Problem]:
    """The code gate of one writer submission (section `ctx.section_id`). [] = pass."""
    md = submission.get("markdown_with_placeholders") or ""
    problems = [Problem("NUMERAL_SCAN", h.rule, f"A number is typed in the text ({h.token}); numbers come only from "
                        "placeholders.", ctx.section_id, _sentence_of(md, h.start), h.token)
                for h in _scan(md, inputs_text=inputs_text, quote_corpus=quote_corpus,
                               fixed_texts=_metric_names(ctx))]
    problems += _check(md, ctx)
    from pg.render.redact import problems as _account_numbers      # 04 §15 S-5 (Task C)

    problems += _account_numbers(md, ctx.section_id, ctx.job.account_numbers)
    problems += _run_all(submission, ctx, carried=carried, open_reading_cites=open_reading_cites,
                         extra_headline_refs=extra_headline_refs, cite_scope=cite_scope)
    return problems


def fill_section(markdown: str, ctx: RenderContext, *, wrap: str = "plain") -> Filled:
    """Code fills one section's placeholders; see pg.render.placeholders.fill."""
    return _fill(markdown, ctx, wrap=wrap)


def assemble_playbook(sections: Mapping[str, str], job: JobData, *,
                      fixes_without_evidence: Mapping[str, str] | None = None,
                      section_2a: Mapping[str, Any] | None = None,
                      solution_order: Iterable[str] | None = None) -> Playbook:
    """playbook.md from the accepted sections; see pg.render.document.assemble."""
    return _assemble(sections, job, fixes_without_evidence=fixes_without_evidence, section_2a=section_2a,
                     solution_order=solution_order)


def preview_text(sections: Mapping[str, str], job: JobData, *, fixes_without_evidence: Mapping[str, str] | None = None,
                 section_2a: Mapping[str, Any] | None = None) -> FilledPlaybook:
    """The tester's route (04 step 12, E2E A1): the playbook as the client will read it, numbers filled by code,
    parties as pseudonyms (an AI task reads it), figures without code markup. Section 12 parts are included for every
    served solution that passed its test, whatever its build-check answer (the tester runs before delivery)."""
    from dataclasses import replace
    preview_job = replace(job, solutions={k: replace(v, client_visible=True) if v.test_verdict == "pass" else v
                                          for k, v in job.solutions.items()})
    pb = _assemble(sections, preview_job, fixes_without_evidence=fixes_without_evidence, section_2a=section_2a)
    return _fill_playbook(pb, preview_job, mode="ai", wrap="plain")


def render_playbook(playbook: Playbook, job: JobData, out_dir: Path | str, *, title: str, client_name: str,
                    generated_on: str, reference_docx: Path | str | None = None,
                    decisions_record: Iterable[Any] | None = None, block6: Mapping[str, Any] | None = None,
                    check_block6: bool = False) -> RenderResult:
    """Write the delivered playbook files; see pg.render.document.render (Task F: the decisions and block-6
    checks)."""
    return _render(playbook, job, out_dir, title=title, client_name=client_name, generated_on=generated_on,
                   reference_docx=reference_docx, decisions_record=decisions_record, block6=block6,
                   check_block6=check_block6)
