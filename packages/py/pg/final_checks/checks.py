"""The code checks of step 13 (04 §15), one function each, all pure: `run_all(bundle)` returns every result.

Each function takes the Bundle (and the render map where it needs one) and returns a list of results in the shape
of pg.final_checks.core (`ok`, `bad`, `not_run`). A check with a part whose input does not exist here returns a
separate `<id>.<part>` result marked not run with the reason; the parts that could run are reported as they are.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from importlib.util import find_spec
from typing import Any, Callable

from pg.final_checks import dashboard as D
from pg.final_checks import docs
from pg.final_checks.core import Bundle, bad, not_run, ok

PLAYBOOK_CHECKS = ("O1", "N-1", "O2", "O3", "O4", "O5", "O6", "O7", "O8", "O9", "O10", "S-1", "S-4", "S-5", "S-6",
                   "S-7", "S-8", "G6-1", "G6-2", "G6-3", "G6-4", "G6-5", "G6-6", "R-096")
_SPAN = re.compile(r"`([^`]+)`")
_CODE = re.compile(r"<code>(.*?)</code>", re.S)
ACCOUNT_NO = re.compile(r"(?<![\d.,])\d{9,18}(?![\d.,])|\b(?:a/c|acct|account)\s*(?:no\.?|number|#)?\s*:?\s*\d{4,}",
                        re.IGNORECASE)
DEBT_WORDS = ("debt", "borrowing", "borrowings", "loan", "loans", "owed")
RISE_WORDS = ("rose", "rise", "rises", "rising", "risen", "grew", "grow", "grows", "growing", "increased",
              "increase", "increases", "up")
GOOD_WORDS = ("good", "healthy", "improved", "improvement", "strong", "stronger", "better", "positive", "great")
OWNER_WORDS = ("owner", "owners", "owner's", "proprietor", "partner", "drawings", "drawing")
TRANSFER_WORDS = ("transfer", "transfers", "transferred", "drawings", "drawing", "withdrawal", "withdrawals")


# =============================================================== the render map ==================================

@dataclass
class RenderMap:
    """Code's own render of the accepted sections against today's locked model: every placeholder → rendered string."""
    playbook_md: str = ""
    filled_md: str = ""                       # what document.render writes as playbook.filled.md
    parts: dict[str, str] = field(default_factory=dict)          # part section id -> its filled text
    entries: list[dict] = field(default_factory=list)            # {section, placeholder, text, tag}
    problems: list[tuple[str, Any]] = field(default_factory=list)
    error: str | None = None

    def texts(self) -> set[str]:
        return {e["text"] for e in self.entries}


def render_map(b: Bundle) -> RenderMap:
    from pg.render import RenderContext, assemble_playbook, fill_section
    from pg.render.document import AssemblyError

    sections = {sid: r["markdown_with_placeholders"] for sid, r in b.sections.items() if sid != "panel"}
    try:
        pb = assemble_playbook(sections, b.job, section_2a=b.section_2a)
    except AssemblyError as exc:
        return RenderMap(error=str(exc))
    rm = RenderMap(playbook_md=pb.markdown)
    out = []
    for part in pb.parts:
        if part.section_id == "s12_none":
            out.append(part.markdown)
            rm.parts[part.section_id] = part.markdown
            continue
        filled = fill_section(part.markdown, RenderContext(b.job, part.section_id, "client"), wrap="code")
        out.append(filled.text)
        rm.parts[part.section_id] = filled.text
        rm.problems += [(part.section_id, p) for p in filled.problems]
        rm.entries += [{"section": part.section_id, "placeholder": f.raw, "text": f.text, "tag": f.tag}
                       for f in filled.figures]
    efm = str(b.job.model.get("efm_sha256") or "")
    rm.filled_md = "\n\n".join(p.strip("\n") for p in out) + "\n" + f"\nData fingerprint: {efm}\n"
    return rm


def _sec(b: Bundle, part: str | None) -> str | None:
    """The writer section a rendered part belongs to (None: code's own text, e.g. section 2a)."""
    return part if part in b.sections else None


def _part_of(rm: RenderMap, needle: str) -> str | None:
    return next((sid for sid, text in rm.parts.items() if needle in text), None)


def _ctx(b: Bundle, sid: str, mode: str = "ai"):
    from pg.render import RenderContext
    return RenderContext(b.job, sid, mode)


def _no_dashboard(b: Bundle) -> bool:
    return b.dashboard is None or b.dashboard.data is None


def _lint(b: Bundle, check_id: str, fn: Callable, kinds: set[str] | None = None, skip: set[str] | None = None,
          families: tuple[str, ...] | None = None) -> list[dict]:
    """Run one pg.render.lints function on every accepted section again, on today's data."""
    out = []
    for sid, rec in b.sections.items():
        ctx = _ctx(b, sid)
        if families and ctx.family not in families:
            continue
        for p in fn(rec, ctx):
            if (kinds and p.kind not in kinds) or (skip and p.kind in skip):
                continue
            out.append(bad(check_id, f"{sid}: {p.message}", section=sid))
    return out


# =============================================================== O1, N-1, O2, O3, O4 ============================

def o1(b: Bundle, rm: RenderMap) -> list[dict]:
    """Every displayed number exists in the locked model: code renders the accepted sections again (every placeholder
    resolves in the model) and the stored playbook is exactly that render; every figure in it is in the render map."""
    from pg.render import fill_section

    out = [bad("O1", f"{sid}: {p.message}", section=_sec(b, sid)) for sid, p in rm.problems]
    if rm.error:
        out.append(bad("O1", f"the accepted sections do not make a playbook: {rm.error}"))
    elif b.playbook_md is None or b.filled_md is None:
        out.append(bad("O1", "step 12 stored no playbook.md / playbook.filled.md for this locked version"))
    else:
        if b.playbook_md != rm.playbook_md:
            out.append(bad("O1", "the stored playbook.md is not what the accepted sections make now (a solution's "
                                 "status or section 2a changed): render again"))
        if b.filled_md != rm.filled_md:
            out.append(bad("O1", "the stored playbook.filled.md is not what the locked model gives now: render again"))
        stray = sorted({s for s in _SPAN.findall(b.filled_md)} - rm.texts())
        if stray:
            out.append(bad("O1", f"figures in the playbook that code did not fill from the model: {', '.join(stray[:5])}",
                           section=_sec(b, _part_of(rm, f"`{stray[0]}`"))))
    if b.panel is not None and "panel" in b.sections:
        fresh = fill_section(b.sections["panel"]["markdown_with_placeholders"], _ctx(b, "panel", "client"),
                             wrap="plain")
        if fresh.problems:
            out += [bad("O1", f"panel: {p.message}", section="panel") for p in fresh.problems]
        elif fresh.text != b.panel.get("filled"):
            out.append(bad("O1", "the stored Solution panel is not what the locked model gives now: render again"))
    if not out:
        out.append(ok("O1", f"{len(rm.entries)} figures in the playbook, every one filled by code from the locked "
                            "model; the stored files equal code's render"))
    if _no_dashboard(b):
        out.append(not_run("O1.dashboard", b.dashboard_missing))
    else:
        miss = D.efm_mismatch(b.dashboard.data, b.job.model)
        out.append(bad("O1.dashboard", "; ".join(miss[:5]), send_to="12b") if miss else
                   ok("O1.dashboard", "every figure in data.json is a row of the locked model with the same amount"))
    out += _since_last_read_back(b)
    return out


def _since_last_read_back(b: Bundle) -> list[dict]:
    """Change request 2026-11-22 H-10 on re-check jobs: every figure of the comparison reads back exactly as locked
    from the stored playbook (section 1a) and from dashboard block 1b. Nothing on a job that re-checks nothing."""
    from pg.rediagnosis.view import block_mismatches, read_back

    view = getattr(b.job, "since_last", None)
    if not view:
        return []
    out = []
    if b.filled_md is None:
        out.append(not_run("O1.since_last", "step 12 stored no playbook.filled.md for this locked version"))
    else:
        missing = read_back(b.filled_md, view)
        out.append(bad("O1.since_last", "section 1a does not print, exactly as locked: " + ", ".join(missing[:5]),
                       section="s1a") if missing else
                   ok("O1.since_last", "every figure of the comparison reads back exactly in section 1a"))
    block = (b.dashboard.spec or {}).get("since_last_time") if b.dashboard is not None else None
    if block is None:
        out.append(not_run("O1.since_last.dashboard", b.dashboard_missing if _no_dashboard(b) else
                           "the dashboard holds no block 1b"))
    else:
        diff = block_mismatches(block, view)
        out.append(bad("O1.since_last.dashboard", "block 1b differs from the locked comparison: " +
                       ", ".join(diff[:5]), send_to="12b") if diff else
                   ok("O1.since_last.dashboard", "block 1b shows every figure of the comparison exactly as locked"))
    return out


def n1(b: Bundle) -> list[dict]:
    """No free numerals in any AI-written text (04 §14.3), scanned again on every accepted section and the panel."""
    from pg.render import scan_text

    out = []
    for sid, rec in b.sections.items():
        hits = scan_text(rec.get("markdown_with_placeholders") or "", inputs_text=b.inputs_text.get(sid, ""))
        if hits:
            out.append(bad("N-1", f"{sid}: typed number(s) {', '.join(h.token for h in hits[:5])}", section=sid))
    if not out:
        out.append(ok("N-1", f"{len(b.sections)} AI-written texts scanned: no typed number"))
    if b.dashboard is None or b.dashboard.spec is None:
        out.append(not_run("N-1.dashboard", b.dashboard_missing))
    else:
        from pg.prescribe.dashboard_spec import PROSE, numerals
        found = []

        def walk(node: Any) -> None:
            if isinstance(node, dict):
                for k, v in node.items():
                    if (k in PROSE or k in ("title", "subtitle", "finding")) and isinstance(v, str):
                        found.extend(numerals(re.sub(r"\{\{[^{}]*\}\}", " ", v)))
                    else:
                        walk(v)
            elif isinstance(node, list):
                for v in node:
                    walk(v)
        walk(b.dashboard.spec)
        out.append(bad("N-1.dashboard", f"typed number(s) in the dashboard's words: {', '.join(found[:5])}",
                       send_to="12b") if found else ok("N-1.dashboard", "no typed number in the dashboard's words"))
    return out


def o2(b: Bundle) -> list[dict]:
    """Registry assertions on the locked model (default reading, owner can change): its fingerprint is its content;
    every figure is a registered metric; tag and status agree (04 §7.3); a not-measurable figure has no value and
    only it; the model was built with the job's registry."""
    from pg.analysis.input_gate.contract import model_sha256
    from pg.render.placeholders import STATUS_TAG

    model = b.job.model
    out = []
    if model_sha256(dict(model)) != model.get("efm_sha256") or model.get("efm_sha256") != b.efm_sha256:
        out.append(bad("O2", "the locked model's fingerprint does not match its content or the job's current "
                             "version", send_to="person"))
    rows = model.get("metrics") or []
    if b.registry_ids is not None:
        unknown = sorted({str(m.get("id")) for m in rows
                          if m.get("id") not in b.registry_ids and str(m.get("id")).split("[", 1)[0] not in b.registry_ids})
        if unknown:
            out.append(bad("O2", f"figures not in the metric registry: {', '.join(unknown[:5])}", send_to="person"))
    wrong = []
    for m in rows:
        status, tag, value = m.get("status"), m.get("tag"), m.get("value")
        if status in STATUS_TAG and tag != STATUS_TAG[status] and not (status == "not_measurable" and tag is None):
            wrong.append(f"{m.get('id')}@{m.get('period')} is {status} with tag {tag}")
        if (status == "not_measurable") != (value is None):
            wrong.append(f"{m.get('id')}@{m.get('period')}: status {status} with value {value!r}")
    if wrong:
        out.append(bad("O2", "; ".join(wrong[:5]), send_to="person"))
    if b.job_registry_sha and model.get("registry_sha") and b.job_registry_sha != model.get("registry_sha"):
        out.append(bad("O2", "the model was built with another metric registry than the job's", send_to="person"))
    if out:
        return out
    res = [ok("O2", f"{len(rows)} figures: fingerprint matches, tags agree with statuses"
                    + (", every metric registered" if b.registry_ids is not None else ""))]
    if b.registry_ids is None:
        res.append(not_run("O2.registry", "the metric registry is not approved, so registered ids cannot be checked"))
    return res


def o3(b: Bundle, rm: RenderMap) -> list[dict]:
    """Every number carries a V/D/A tag (playbook: code's figures; dashboard: tag and provenance id in data.json)."""
    untagged = [e for e in rm.entries if e["tag"] not in D.TAGS]
    out = [bad("O3", f"{e['section']}: {e['placeholder']} prints with no V/D/A tag", section=_sec(b, e["section"]))
           for e in untagged[:10]]
    if not out:
        out.append(ok("O3", f"{len(rm.entries)} playbook figures, each with a V/D/A tag"))
    if _no_dashboard(b):
        out.append(not_run("O3.dashboard", b.dashboard_missing))
    else:
        probs = D.tag_prov_problems(b.dashboard.data, b.dashboard.provenance)
        out.append(bad("O3.dashboard", "; ".join(probs[:5]), send_to="12b") if probs else
                   ok("O3.dashboard", "every dashboard figure has a tag and a provenance id in provenance.json"))
    return out


def o4(b: Bundle, rm: RenderMap) -> list[dict]:
    """No A figure in a headline without a caveat: the §14.4 headline lint again, and on the rendered playbook no
    heading carries an assumption figure."""
    from pg.render import lints

    out = _lint(b, "O4", lints.assumption_in_headline)
    note = str(b.job.copy.get("figure_note_assumption") or "(assumption)")
    for sid, text in rm.parts.items():
        for line in text.splitlines():
            if line.lstrip().startswith("#") and note in line:
                out.append(bad("O4", f"{sid}: a heading shows an assumption figure: {line.strip()[:120]}",
                               section=_sec(b, sid)))
    return out or [ok("O4", "no assumption opens a headline or sits in a heading")]


# =============================================================== O5 – O10 ========================================

def o5(b: Bundle) -> list[dict]:
    why = [b.dashboard_missing] if b.dashboard is None or b.dashboard.html is None else []
    if find_spec("playwright") is None:
        why.append("no headless browser here (needs Playwright with Chromium, server image)")
    why.append("the headless-browser run (1440 and 390 wide, light and dark, colour pixels, console errors, year "
               "switch) is not built yet")
    return [not_run("O5", "; ".join(why))]


def o6(b: Bundle) -> list[dict]:
    """DOCX and PDF generate; heading tree intact; tables render (read back from the files)."""
    body = b.filled_md or ""
    heads = [t for _, t in docs.markdown_headings(body)]
    tables = len([ln for ln in body.splitlines() if re.match(r"^\s*\|\s*:?-{3,}", ln)])
    out = []
    if b.docx is None:
        out.append(not_run("O6.docx", b.not_rendered.get("docx") or "no playbook.docx was made"))
    else:
        try:
            parts = docs.docx_parts(b.docx)
        except (KeyError, ValueError, OSError) as exc:
            parts = None
            out.append(bad("O6.docx", f"playbook.docx cannot be read: {type(exc).__name__}"))
        if parts is not None:
            got = iter(re.sub(r"\s+", " ", t) for _, t in parts["headings"])
            lost = [h for h in heads if not any(h == g for g in got)]
            if lost:
                out.append(bad("O6.docx", f"headings missing or out of order in the Word file: {'; '.join(lost[:3])}"))
            elif parts["tables"] < tables:
                out.append(bad("O6.docx", f"the Word file has {parts['tables']} table(s), the playbook {tables}"))
            else:
                out.append(ok("O6.docx", f"{len(heads)} headings in order, {parts['tables']} table(s)"))
    if b.pdf is None:
        out.append(not_run("O6.pdf", b.not_rendered.get("pdf") or "no playbook.pdf was made"))
    elif docs.pdf_reader_missing():
        out.append(not_run("O6.pdf", docs.pdf_reader_missing()))
    else:
        text = re.sub(r"\s+", " ", docs.pdf_parts(b.pdf)["text"])
        lost = [h for h in heads if re.sub(r"\s+", " ", h) not in text]
        out.append(bad("O6.pdf", f"headings missing from the PDF text: {'; '.join(lost[:3])}") if lost else
                   ok("O6.pdf", f"{len(heads)} headings found in the PDF text"))
    return out


def o7(b: Bundle, visible: set[str]) -> list[dict]:
    if _no_dashboard(b):
        return [not_run("O7", b.dashboard_missing)]
    probs = D.self_test(b.dashboard, b.efm_sha256, b.job.model, visible)
    return [bad("O7", "; ".join(probs[:5]), send_to="12b") if probs else
            ok("O7", "the dashboard self-test (file invariants of 04 §19.4) found nothing broken")]


def o8(b: Bundle) -> list[dict]:
    if b.g11_problems:
        return [bad("O8", "the red-team gate G11 is not clear on the current locked version: "
                          + "; ".join(b.g11_problems[:3]), send_to="wait")]
    return [ok("O8", "gate G11 is clear on the current locked version")]


def o9(b: Bundle) -> list[dict]:
    if b.open_questions:
        return [bad("O9", f"{len(b.open_questions)} question(s) still open (neither answered nor settled as an "
                          f"assumption): {', '.join(b.open_questions[:5])}", send_to="wait")]
    return [ok("O9", "no open question: every question is answered or settled as an assumption")]


def o10(b: Bundle, rm: RenderMap) -> list[dict]:
    """Client mode: no preview string in the client's outputs (playbook files, panel, dashboard)."""
    texts = {"playbook": (b.filled_md or "") + "\n" + (b.html or ""),
             "panel": str((b.panel or {}).get("filled") or "")}
    out = []
    for where, text in texts.items():
        low = text.lower()
        hits = [s for s in b.preview_strings if s.lower() in low]
        if hits:
            sid = "panel" if where == "panel" else _sec(b, _part_of(rm, hits[0]))
            out.append(bad("O10", f"the {where} shows preview text: {', '.join(hits)}", section=sid))
    if not out:
        out.append(ok("O10", f"no preview string in the playbook or the panel (list: {b.preview_source})"))
    if b.dashboard is None or b.dashboard.html is None:
        out.append(not_run("O10.dashboard", b.dashboard_missing + " (no client-mode dashboard page to read)"))
    else:
        hits = D.html_hits(b.dashboard.html, b.preview_strings)
        out.append(bad("O10.dashboard", f"the client dashboard shows: {', '.join(hits[:5])}", send_to="12b") if hits
                   else ok("O10.dashboard", "no preview string, edit control or layout word on the client dashboard"))
    return out


# =============================================================== S-1 … S-8 =======================================

def s1(b: Bundle) -> list[dict]:
    from pg.render import lints
    out = _lint(b, "S-1", lints.labels) or [ok("S-1", "every figure is labelled with its registry name")]
    if b.dashboard is None or b.dashboard.spec is None:
        out.append(not_run("S-1.dashboard", b.dashboard_missing))
    else:
        out.append(ok("S-1.dashboard", "the dashboard's labels come from the registry (checked when 12b built the "
                                       "spec, V-02 to V-18)"))
    return out


S4_KINDS = {"missing_owner", "missing_target_or_date", "bad_sentence_ref"}


def s4(b: Bundle) -> list[dict]:
    from pg.render import lints
    return _lint(b, "S-4", lambda r, c: lints.actions(r, c, b.carried), kinds=S4_KINDS) or [
        ok("S-4", "every action has an owner, a target and a date")]


def s5(b: Bundle, rm: RenderMap) -> list[dict]:
    """Disclaimer present (page one and section 11); no account number in the client's outputs."""
    disclaimer = str(b.job.copy.get("playbook_disclaimer") or "")
    out = []
    if not disclaimer or disclaimer not in (b.filled_md or "") or disclaimer not in (b.html or ""):
        out.append(bad("S-5", "the 'not an audit' disclaimer is missing from the playbook or its first page"))
    for sid, text in list(rm.parts.items()) + [("panel", str((b.panel or {}).get("filled") or ""))]:
        bare = _SPAN.sub(" ", text)
        m = ACCOUNT_NO.search(bare)
        if m:
            out.append(bad("S-5", f"{sid}: an account number is printed ({m.group(0)[:4]}…); redact it",
                           section=_sec(b, sid)))
    if not out:
        out.append(ok("S-5", "disclaimer on page one and in section 11; no account number printed"))
    if b.dashboard is None or b.dashboard.html is None:
        out.append(not_run("S-5.dashboard", b.dashboard_missing))
    else:
        m = ACCOUNT_NO.search(re.sub(r"<[^>]+>", " ", b.dashboard.html))
        out.append(bad("S-5.dashboard", "an account number is printed on the dashboard", send_to="12b") if m else
                   ok("S-5.dashboard", "no account number on the dashboard"))
    return out


def s6(b: Bundle) -> list[dict]:
    """Every action has Why, Proof (confirmed metric citations) and a strength, strongest first; every
    recommendation shown has every piece of its evidence confirmed by code."""
    from pg.render import lints
    out = _lint(b, "S-6", lambda r, c: lints.actions(r, c, b.carried), skip=S4_KINDS)
    if b.unconfirmed_recs:
        out.append(bad("S-6", f"{len(b.unconfirmed_recs)} recommendation(s) shown with evidence code has not "
                              "confirmed", send_to="person"))
    return out or [ok("S-6", "every action has Why, Proof and a strength, strongest first; every shown "
                             "recommendation's evidence is confirmed")]


def s7(b: Bundle, rm: RenderMap) -> list[dict]:
    """No selling and no projection outside section 12; the Solution panel holds nothing but code's quiet link."""
    from pg.prescribe.dashboard_spec import SELLING_TERMS, _words
    from pg.prescribe.handoff import QUIET_LINK
    from pg.render import lints

    out = _lint(b, "S-7", lints.no_selling, families=("fixed", "panel"))
    note = str(b.job.copy.get("projection_note") or "").split("‹", 1)[0].strip()
    for sid, text in rm.parts.items():
        if not sid.startswith("s12") and note and note in text:
            out.append(bad("S-7", f"{sid}: a projection is printed outside section 12", section=_sec(b, sid)))
    if b.panel is not None:
        hits = _words(str(b.panel.get("filled") or ""), SELLING_TERMS)
        if hits:
            out.append(bad("S-7", f"the Solution panel sells ({', '.join(hits[:5])})", section="panel"))
        link = b.panel.get("quiet_link")
        if link not in (None, QUIET_LINK):
            out.append(bad("S-7", "the Solution panel's link is not code's quiet link"))
        if link and not any(s.client_visible for s in b.job.solutions.values()):
            out.append(bad("S-7", "the Solution panel links to section 12 but no solution is confirmed"))
    return out or [ok("S-7", "no selling or projection outside section 12; the panel holds only code's quiet link")]


def s8(b: Bundle, rm: RenderMap) -> list[dict]:
    """Section 12 shows only client-visible, tested solutions, each in the 8-part order with the projection note."""
    from pg.render import lints

    out = _lint(b, "S-8", lints.section12_story, families=("s12_intro", "s12_solution"))
    note = str(b.job.copy.get("projection_note") or "").split("‹", 1)[0].strip()
    for sid, text in rm.parts.items():
        if not sid.startswith("s12_") or sid in ("s12_intro", "s12_none"):
            continue
        sol = b.job.solutions.get(sid[4:])
        if sol is None or not sol.client_visible or sol.test_verdict != "pass":
            out.append(bad("S-8", f"{sid}: shown although engineering has not confirmed it", section=_sec(b, sid)))
        elif note and note not in text:
            out.append(bad("S-8", f"{sid}: the 'Projection, not a promise' note is missing", section=_sec(b, sid)))
    if not out:
        shown = [s for s in rm.parts if s.startswith("s12_") and s not in ("s12_intro", "s12_none")]
        out.append(ok("S-8", f"section 12 shows {len(shown)} confirmed solution(s), each in the 8-part order"
                             if shown else "section 12 prints code's fixed line: no confirmed solution"))
    out.append(not_run("S-8.dashboard", b.dashboard_missing) if _no_dashboard(b) else
               ok("S-8.dashboard", "block 7 and block 6 are checked by the self-test (O7)"))
    return out


# =============================================================== G6 =============================================

def g61(b: Bundle) -> list[dict]:
    efm = b.efm_sha256
    out = []
    stamps = {"the locked model": str(b.job.model.get("efm_sha256") or ""),
              "playbook.filled.md": (re.findall(r"Data fingerprint: ([0-9a-f]+)", b.filled_md or "") or [""])[-1],
              "playbook.html": (re.findall(r'name="efm-sha256" content="([0-9a-f]*)"', b.html or "") or [""])[0],
              "solution_panel.json": str((b.panel or {}).get("efm_sha256") or "")}
    wrong = [k for k, v in stamps.items() if v != efm]
    out.append(bad("G6-1", f"the model fingerprint differs in: {', '.join(wrong)}") if wrong else
               ok("G6-1", "the same model fingerprint in the model, playbook.filled.md, playbook.html and the panel"))
    if b.docx is None:
        out.append(not_run("G6-1.docx", b.not_rendered.get("docx") or "no playbook.docx was made"))
    else:
        parts = docs.docx_parts(b.docx)
        where = [w for w, text in (("properties", parts["properties"]), ("footer", parts["footers"]))
                 if efm not in text]
        out.append(ok("G6-1.docx", "fingerprint in the Word properties and footer") if not where else
                   bad("G6-1.docx", f"the Word file's {' and '.join(where)} do not carry the model fingerprint"))
    if b.pdf is None:
        out.append(not_run("G6-1.pdf", b.not_rendered.get("pdf") or "no playbook.pdf was made"))
    elif docs.pdf_reader_missing():
        out.append(not_run("G6-1.pdf", docs.pdf_reader_missing()))
    else:
        p = docs.pdf_parts(b.pdf)
        out.append(ok("G6-1.pdf", "fingerprint in the PDF") if efm in p["metadata"] + p["text"].replace("\n", "")
                   else bad("G6-1.pdf", "the PDF does not carry the model fingerprint"))
    if _no_dashboard(b):
        out.append(not_run("G6-1.dashboard", b.dashboard_missing))
    else:
        same = str(b.dashboard.data.get("efm_sha256") or "") == efm
        out.append(ok("G6-1.dashboard", "fingerprint in data.json") if same else
                   bad("G6-1.dashboard", "data.json carries another model fingerprint", send_to="12b"))
    return out


def g62(b: Bundle, rm: RenderMap) -> list[dict]:
    """Same numbers: a figure rendered in two places prints the same string; every money token maps back."""
    from pg.render import fill_section
    import html as html_lib

    out = []
    md_figs = _SPAN.findall((b.filled_md or "").split("\nData fingerprint:")[0])
    html_figs = [html_lib.unescape(x) for x in _CODE.findall(b.html or "")]
    if b.html is not None and md_figs != html_figs:
        out.append(bad("G6-2", "playbook.html does not show the same figures as playbook.filled.md"))
    by_raw: dict[str, set[str]] = {}
    for e in rm.entries:
        by_raw.setdefault(e["placeholder"], set()).add(e["text"])
    if "panel" in b.sections:
        filled = fill_section(b.sections["panel"]["markdown_with_placeholders"], _ctx(b, "panel", "client"),
                              wrap="plain")
        for f in filled.figures:
            if f.raw in by_raw and by_raw[f.raw] != {f.text}:
                out.append(bad("G6-2", f"{f.raw} prints {f.text} on the panel and {sorted(by_raw[f.raw])[0]} in "
                                       "the playbook"))
    if not out:
        out.append(ok("G6-2", "the playbook HTML, the filled text and the panel print every shared figure the same"))
    known = rm.texts()
    for kind, data in (("docx", b.docx), ("pdf", b.pdf)):
        if data is None:
            out.append(not_run(f"G6-2.{kind}", b.not_rendered.get(kind) or f"no playbook.{kind} was made"))
            continue
        if kind == "pdf" and docs.pdf_reader_missing():
            out.append(not_run("G6-2.pdf", docs.pdf_reader_missing()))
            continue
        text = docs.docx_parts(data)["text"] if kind == "docx" else docs.pdf_parts(data)["text"]
        stray = [t for t in docs.money_tokens(text) if not any(t.strip() in k or k in t for k in known)]
        out.append(bad(f"G6-2.{kind}", f"money figures that map back to no placeholder: {', '.join(stray[:5])}")
                   if stray else ok(f"G6-2.{kind}", "every money figure maps back to a placeholder"))
    if _no_dashboard(b):
        out.append(not_run("G6-2.dashboard", b.dashboard_missing))
    else:
        diff = []
        for f in D.figures(b.dashboard.data):
            texts = by_raw.get(f"{{{{m:{f.get('id')}@{f.get('period')}}}}}")
            if texts and f.get("display") not in texts:
                diff.append(f"{f.get('id')}@{f.get('period')}: {f.get('display')} vs {sorted(texts)[0]}")
        out.append(bad("G6-2.dashboard", "; ".join(diff[:5]), send_to="12b") if diff else
                   ok("G6-2.dashboard", "the dashboard and the playbook print every shared figure the same"))
    return out


def g63(b: Bundle, rm: RenderMap) -> list[dict]:
    if _no_dashboard(b):
        return [not_run("G6-3", b.dashboard_missing)]
    tags = {e["placeholder"]: e["tag"] for e in rm.entries}
    diff = [f"{f.get('id')}@{f.get('period')}" for f in D.figures(b.dashboard.data)
            if tags.get(f"{{{{m:{f.get('id')}@{f.get('period')}}}}}") not in (None, f.get("tag"))]
    return [bad("G6-3", f"labels or status differ for: {', '.join(diff[:5])}", send_to="12b") if diff else
            ok("G6-3", "the same metric has the same tag in the dashboard and the playbook")]


def g64(b: Bundle) -> list[dict]:
    if b.docx is None or b.pdf is None:
        missing = [f"{k}: {b.not_rendered.get(k) or 'not made'}" for k, v in (("docx", b.docx), ("pdf", b.pdf))
                   if v is None]
        return [not_run("G6-4", "; ".join(missing))]
    if docs.pdf_reader_missing():
        return [not_run("G6-4", docs.pdf_reader_missing())]
    from pg.render.document import normalise_text
    a = normalise_text(docs.docx_parts(b.docx)["text"])
    p = normalise_text(docs.pdf_parts(b.pdf)["text"])
    return [ok("G6-4", "the Word and PDF texts are the same apart from pagination") if a == p else
            bad("G6-4", "the Word and PDF texts differ")]


def g65(b: Bundle, rm: RenderMap) -> list[dict]:
    shown = [s for s in rm.parts if s.startswith("s12_") and s not in ("s12_intro", "s12_none")]
    if b.dashboard is None or b.dashboard.spec is None:
        if shown:
            return [not_run("G6-5", f"{len(shown)} solution(s) shown; {b.dashboard_missing}")]
        return [ok("G6-5", "no solution is shown and no dashboard was made, so there is no projection to compare")]
    fails = _page_check("g6_5_data", b, rm)
    return [bad("G6-5", f, send_to="12b") for f in fails] or \
        [ok("G6-5", "section 12's projection tables equal block 7's projection at the three presets")]


def g66(b: Bundle, rm: RenderMap) -> list[dict]:
    s2a = b.section_2a or {}
    printed = bool(s2a.get("include") and s2a.get("forecasts"))
    if b.dashboard is None or b.dashboard.spec is None:
        if printed:
            return [not_run("G6-6", f"section 2a prints forecasts; {b.dashboard_missing}")]
        return [ok("G6-6", "no forecast is printed and no dashboard was made, so there is nothing to compare")]
    fails = _page_check("g6_6_data", b, rm)
    return [bad("G6-6", f, send_to="12b") for f in fails] or \
        [ok("G6-6", "block 5b and section 2a hold the same forecast strings (panel C20 is not built)")]


def _page_check(name: str, b: Bundle, rm: RenderMap) -> list[str]:
    """G6-5 / G6-6 on the dashboard spec: the same comparison step 13 runs (pg.render.crosscheck), so the two never
    disagree."""
    from pg.render import document
    from pg.render.crosscheck import checks as X
    from pg.render.placeholders import registry_copy

    copy = registry_copy()
    return getattr(X, name)(b.filled_md or rm.filled_md, {"page": b.dashboard.spec or {}}, copy,
                            document.section_titles(copy))


# =============================================================== R-096 ===========================================

def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+|\n+", _SPAN.sub(" FIGURE ", text)) if s.strip()]


def _has(words: list[str], terms: tuple[str, ...]) -> bool:
    return any(t in words for t in terms)


def r096(b: Bundle, rm: RenderMap) -> list[dict]:
    """R-096: debt rising never shown as good; owner transfers never called profit; no "Op. Net"; no zero shown
    where the model counts records. (The deployed-bundle hash is step 15's probe.)"""
    out = []
    texts = list(rm.parts.items()) + [("panel", str((b.panel or {}).get("filled") or ""))]
    for sid, text in texts:
        if re.search(r"\bop\.?\s*net\b", text, re.IGNORECASE):
            out.append(bad("R-096", f"{sid}: the label 'Op. Net' is used", section=_sec(b, sid)))
        for s in _sentences(text):
            words = re.findall(r"[a-z']+", s.lower())
            if _has(words, DEBT_WORDS) and _has(words, RISE_WORDS) and _has(words, GOOD_WORDS):
                out.append(bad("R-096", f"{sid}: rising debt is described as good: {s.strip()[:120]}",
                               section=_sec(b, sid)))
            if _has(words, OWNER_WORDS) and _has(words, TRANSFER_WORDS) and "profit" in words:
                out.append(bad("R-096", f"{sid}: money paid to the owner is called profit: {s.strip()[:120]}",
                               section=_sec(b, sid)))
    rows = D.model_rows(b.job.model)
    for e in rm.entries:
        m = re.fullmatch(r"\{\{m:([^@|{}]+)@([A-Za-z0-9-]+)(?:\|[^{}]*)?\}\}", e["placeholder"])
        row = rows.get((m.group(1), m.group(2))) if m else None
        if not row:
            continue
        try:
            zero = Decimal(str(row.get("value"))) == 0
        except (InvalidOperation, ValueError):
            zero = False
        count = int(((row.get("provenance") or {}).get("record_count")) or 0)
        if zero and count > 0:
            out.append(bad("R-096", f"{e['placeholder']} shows zero while the model counts {count} record(s)",
                           section=_sec(b, e["section"])))
    if not out:
        out.append(ok("R-096", "no rising debt shown as good, no owner money called profit, no 'Op. Net', no zero "
                               "shown where records exist"))
    if b.dashboard is None or b.dashboard.html is None:
        out.append(not_run("R-096.dashboard", b.dashboard_missing))
    else:
        bad_op = re.search(r"\bop\.?\s*net\b", b.dashboard.html, re.IGNORECASE)
        out.append(bad("R-096.dashboard", "the dashboard uses 'Op. Net'", send_to="12b") if bad_op else
                   ok("R-096.dashboard", "no 'Op. Net' on the dashboard (tiles' direction words: see O5)"))
    return out


# =============================================================== all ============================================

def run_all(b: Bundle) -> tuple[list[dict], RenderMap]:
    """Every code check of 04 §15, in the table's order. Returns (results, the render map)."""
    rm = render_map(b)
    visible = {k for k, s in b.job.solutions.items() if s.client_visible}
    results = (o1(b, rm) + n1(b) + o2(b) + o3(b, rm) + o4(b, rm) + o5(b) + o6(b) + o7(b, visible) + o8(b) + o9(b)
               + o10(b, rm) + s1(b) + s4(b) + s5(b, rm) + s6(b) + s7(b, rm) + s8(b, rm) + g61(b) + g62(b, rm)
               + g63(b, rm) + g64(b) + g65(b, rm) + g66(b, rm) + r096(b, rm))
    return results, rm
