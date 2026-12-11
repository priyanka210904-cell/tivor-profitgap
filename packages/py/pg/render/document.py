"""The playbook document: assemble the accepted section texts in the fixed order, fill every value by code, and
render one HTML from which DOCX (pandoc) and PDF (WeasyPrint) are both made (04-PIPELINE.md §17.1, §17.1a, §17.2;
CLAUDE.md §3.1, §9.2 item 18; G6-4).

    pb = assemble(sections, job, fixes_without_evidence={...}, section_2a=whats_coming_view.section_2a(conn, job_id))
    pb.markdown                                   # playbook.md (placeholders)
    filled = fill(pb, job, mode="client")         # code fills every value; filled.problems must be []
    result = render(pb, job, out_dir, title=..., client_name=..., generated_on=...)

Order (fixed, §17.1): 1, 2, 2a (printed by code from the tested forecasts, never by the writer chain; without them,
the fixed line), 3–11 (a Fix section 3–8 with no supporting finding becomes the fixed line plus what would be
needed), then section 12: `s12_intro` and one `s12_<solution_id>` per solution that passed its test AND is
client_visible (a builder answered "yes"); none left -> `s12_intro` is dropped too and the fixed line `s12_none` is
printed. The disclaimer "not an audit" is printed on page one and at the end of section 11.

pandoc and WeasyPrint run in the server image only (infra/docker/Dockerfile.server). Where either is missing, render()
writes the filled Markdown and the HTML and reports "not rendered here: needs pandoc / WeasyPrint (server image)" for
that file; it never writes a stand-in file.

The DOCX uses the Tivor `reference.docx` (pg.render.docx_reference: Word heading styles, monospace figures, logo
header, footer with the data fingerprint and the page number); after pandoc, code adds the header and footer, the
table of contents after the cover (the disclaimer stays on page one) and the model hash in the document properties.
The PDF carries the same contents page, the fingerprint in every page's footer and the model hash in its metadata
(Subject, Keywords). pg.render.readback reads both back for O6, G6-1, G6-4 and AT-7.6.

The PDF contents page prints each section's page number after a dot leader (CSS target-counter; Task FU); Word
fills the DOCX's page numbers when it opens the file. Those numbers are pagination: pg.render.readback leaves them
out of the text checks and proves them separately (contents_numbers). Page numbers print in IBM Plex Mono, the body
in Inter; both are embedded in the PDF (readback.fonts_embedded).

Every value code fills from a placeholder is a `code` figure span (IBM Plex Mono in the PDF, the monospace figure
style in the DOCX), the projection table's cells included (FU2; readback.figures_marked, figures_in_mono).

Honest limits: the designed PDF cover is a plain monochrome cover.
"""

from __future__ import annotations

import html as html_lib
import json
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path
from typing import Any, Iterable, Mapping

from pg.render.placeholders import JobData, RenderContext, fill as fill_section
from pg.render.problems import Problem

LOGO_PATH = Path(__file__).resolve().parent / "assets" / "tivor-logo.svg"     # = development-and-testing/design/brand/tivor-logo.svg
FIXED_SECTIONS = tuple(f"s{n}" for n in range(1, 12))
FIX_SECTIONS = ("s3", "s4", "s5", "s6", "s7", "s8")
TITLED_SECTIONS = FIXED_SECTIONS + ("s1a", "s2a", "s12")   # s1a: quarterly re-check jobs only (change request A-9)                     # 04 §17.1, §17.1a; 15 §9 (fixed)
NOT_RENDERED = {"docx": "not rendered here: needs pandoc (server image)",
                "docx_reference": "not rendered here: the Word reference document needs WeasyPrint (server image)",
                "pdf": "not rendered here: needs WeasyPrint (server image)"}
TARGETS = ("pdf", "docx")


class AssemblyError(ValueError):
    """The accepted sections cannot make a playbook (a fixed section is missing, an unknown section was given)."""


@dataclass(frozen=True)
class Part:
    section_id: str          # s1 … s11, s2a, s12_intro, s12_<solution_id>, s12_none
    markdown: str


@dataclass(frozen=True)
class Playbook:
    parts: tuple[Part, ...]

    @property
    def markdown(self) -> str:
        return "\n\n".join(p.markdown.strip("\n") for p in self.parts) + "\n"


@dataclass(frozen=True)
class FilledPlaybook:
    markdown: str
    problems: list[Problem]
    figures: list = field(default_factory=list)
    # Task G (04 §3 step 13 outputs): the render map, one entry per substitution in document order:
    # {"section", "raw", "text", "tag"} for a placeholder; {"section", "raw": "code", "text"} for a part code wrote
    # itself (section 2a, the radar part, the section 11 parts, section 12's fixed line, the Sources list).
    render_map: list = field(default_factory=list)


@dataclass(frozen=True)
class RenderResult:
    files: dict[str, Path]
    not_rendered: dict[str, str]
    problems: list[Problem]


def copy_text(key: str, job: JobData | None = None) -> str:
    from pg.render.placeholders import registry_copy
    return (job.copy if job is not None else registry_copy())[key]


def section_title(section_id: str, copy: Mapping[str, str] | None = None) -> str:
    """The fixed heading of a playbook section, from registry/copy.yaml (`section_title_<id>`; 04 §17.1, 15 §9)."""
    if section_id not in TITLED_SECTIONS:
        raise KeyError(section_id)
    from pg.render.placeholders import registry_copy
    return (copy if copy is not None else registry_copy())[f"section_title_{section_id}"]


def section_titles(copy: Mapping[str, str] | None = None) -> dict[str, str]:
    """Every fixed section heading in document order (1, 2, 2a, 3 … 12), from registry/copy.yaml."""
    order = ("s1", "s2", "s2a") + FIXED_SECTIONS[2:] + ("s12",)
    return {sid: section_title(sid, copy) for sid in order}


# =============================================================== assembly =======================================

def _nest(md: str) -> str:
    """Writer headings sit under the section heading (level 2), whatever levels the writer used: the outermost become
    '###', each nested one exactly one deeper, so no level is skipped (O6: heading tree intact)."""
    above: list[int] = []

    def level(m: re.Match) -> str:
        n = len(m.group(1))
        while above and above[-1] >= n:
            above.pop()
        above.append(n)
        return "#" * min(2 + len(above), 6) + m.group(2)

    return re.sub(r"(?m)^(#{1,6})(\s)", level, md.strip("\n"))


def _titled(tab: str | None, md: str) -> str:
    """A section-12 part under its problem phrase, the same words as the block 7 tab (10 §2.2; owner, 2026-11-25). Its
    own headings go one level deeper. A solution made before the tab existed has no sub-title."""
    if not tab:
        return md
    return f"### {tab}\n\n" + re.sub(r"(?m)^(#{3,5})(\s)", r"#\1\2", md)


def _txt(item: Any) -> str:
    if isinstance(item, Mapping):
        for key in ("text", "label", "line", "title", "reason"):
            if item.get(key):
                return str(item[key])
        return ", ".join(str(v) for v in item.values() if isinstance(v, str))
    return str(item)


def _lastcheck_lines(last: Any) -> list[str]:
    """15 §9 part 2 (§8.7): under the heading, the summary, one line per checked forecast and per checked effect
    (code's result text), then the note. The title is the heading itself."""
    if not isinstance(last, Mapping):
        return [_txt(last)]
    lines = [str(last["summary"])] if last.get("summary") else []
    lines += [f"- {x['line']}" for x in [*(last.get("forecasts") or []), *(last.get("impacts") or [])]
              if isinstance(x, Mapping) and x.get("line")]
    return lines + ([str(last["note"])] if last.get("note") else [])


def _cant_line(item: Any) -> str:
    """15 §9 part 5 (§8.6): what could not be forecast, the reason from the failing gate, and what would fix it."""
    if not isinstance(item, Mapping):
        return _txt(item)
    text = str(item.get("label") or _txt(item))
    if item.get("reason_text"):
        text += f": {item['reason_text']}"
    return text + (f" {item['fix']}" if item.get("fix") else "")


def section_1a_markdown(view: Mapping[str, Any]) -> str:
    """Section 1a on quarterly re-check jobs (change request 2026-11-22 A-9): printed by code from the comparison
    (pg.rediagnosis.view) and fixed lines, like section 2a; the writer chain never writes it (H-9). It states what
    changed, never why."""
    def cell(x: Any) -> str:
        return str(x if x is not None else "").replace("|", "\\|")

    out = [f"## {section_title('s1a')}", "", str(view.get("what_not_why") or "")]
    head = [r for r in view.get("headline") or [] if r.get("comparable")]   # H-12: seasonal figures year on year
    if head:
        out += ["", f"### {view.get('headline_title')}", ""]
        for r in head:
            note = f" *{r['headline_note']}*" if r.get("headline_note") else ""
            out.append(f"- {r.get('sentence')}{note}")
    for v in view.get("views") or []:
        out += ["", f"### {v['title']}", "", "| Figure | Last time | Now | Change | Result |", "|---|---|---|---|---|"]
        for r in v["rows"]:
            if r.get("comparable"):
                cells = (r.get("name"), f"{r.get('display_before')} ({r.get('period_before')})",
                         f"{r.get('display_after')} ({r.get('period_after')})", r.get("change_text") or "",
                         r.get("wording"))
            else:
                cells = (r.get("name"), "", "", "", f"not comparable ({r.get('reason')})")
            out.append("| " + " | ".join(cell(x) for x in cells) + " |")
    fixes = view.get("fixes") or []
    if fixes:
        out += ["", "### Did the fix work?", ""]
        for f in fixes:
            proj, meas = f.get("projected"), f.get("measured")
            left = f"*Target set last time: {proj['to']} [assumption]*" if proj else "*No target was set last time*"
            right = (f"measured {meas['before']} → {meas['after']} ({meas.get('change') or ''}, {meas['wording']})"
                     if meas else (f.get("measured_text") or "Not measured yet"))
            out.append(f"- {f.get('owner_role') or ''}, marked done on {f.get('done_on')}: {left}; {right}.")
        out += ["", str(view.get("projection_line") or "")]
    for b in view.get("industry") or []:
        out += ["", str(b.get("line") or "")]
    fc = view.get("forecast_check") or {}
    if fc.get("summary"):
        out += ["", f"**{fc.get('title')}.** {fc['summary']}"]
    return "\n".join(out)


def section_2a_markdown(data: Mapping[str, Any] | None, job: JobData) -> str:
    """Section 2a printed by code (15 §9) from pg.prescribe.whats_coming_view.section_2a(); the writer chain never
    writes it. Without tested forecasts: the fixed line."""
    c = job.copy
    head = f"## {section_title('s2a', c)}"
    if not data:
        return f"{head}\n\n{job.copy['section_2a_not_prepared']}"
    if not data.get("include"):
        return f"{head}\n\n{data.get('data_note') or job.copy['section_2a_not_prepared']}"
    shown = bool(data.get("forecasts") or data.get("impacts"))
    # No forecast shown (every series failed its gate): never print the intro or note that speak of forecasts
    # worked out, ranges and charts; say plainly that none is shown and why (the reasons follow).
    intro = data.get("intro") if shown else c.get("section_2a_none_shown", "No forecast is shown in this section: "
                                                  "none could be worked out reliably from these records. The "
                                                  "reasons, and what would let us forecast each figure, are below.")
    out = [head, "", str(intro or "")]
    if data.get("lastcheck"):
        out += ["", f"### {c['section_2a_lastcheck_heading']}"]
        for t in _lastcheck_lines(data["lastcheck"]):
            out += ["", t]
    forecasts = data.get("forecasts") or []
    if forecasts:
        cols = [c[f"section_2a_table_{k}"] for k in ("what", "range", "track_record", "method")]
        out += ["", f"### {c['section_2a_forecasts_heading']}", "", "| " + " | ".join(cols) + " |",
                "|---|---|---|---|"]
        for f in forecasts:
            cells = [_txt(f.get(k) or "") .replace("|", "\\|") for k in ("what", "range", "track_record", "method")]
            out.append("| " + " | ".join(cells) + " |")
    impacts = data.get("impacts") or []
    if impacts:
        out += ["", f"### {c['section_2a_impacts_heading']}"]
        for imp in impacts:
            sev = imp.get("severity_label")
            out += ["", f"#### {imp.get('label') or ''}", "",
                    f"**{sev + ' · ' if sev else ''}{c['section_2a_forecast_word']}.** {imp.get('headline') or ''}",
                    ""]
            for key in ("when", "how_likely", "how_big"):
                if imp.get(key):
                    out.append(f"- **{c['section_2a_' + key]}:** {_txt(imp[key])}")
            if imp.get("why"):
                out += ["", f"**{c['section_2a_why']}:** {_txt(imp['why'])}"]
            if imp.get("proof"):
                out += ["", f"**{c['section_2a_proof']}:** " + "; ".join(_txt(p) for p in imp["proof"])]
            if imp.get("assumptions"):
                out += ["", f"**{c['section_2a_assumptions']}:**", ""] + [f"- {_txt(a)}" for a in imp["assumptions"]]
            acts = imp.get("actions") or []
            if acts:
                out += ["", f"**{c['section_2a_actions']}:**", ""]
                for n, a in enumerate(acts, start=1):
                    bits = [_txt(a.get("text") or "")]
                    if a.get("who"):
                        bits.append(c["section_2a_who"].replace("‹who›", str(a["who"])))
                    if a.get("by"):
                        bits.append(c["section_2a_by"].replace("‹by›", str(a["by"])))
                    if a.get("effect"):
                        bits.append(_txt(a["effect"]))
                    if a.get("strength"):
                        bits.append(c["section_2a_recommendation"].replace("‹strength›", str(a["strength"])))
                    out.append(f"{a.get('n') or n}. " + " ".join(bits))
            if imp.get("all_done"):
                out += ["", _txt(imp["all_done"])]
    cant = data.get("cant_forecast") or []
    if cant:
        out += ["", f"### {c['section_2a_cant_heading']}", ""] + [f"- {_cant_line(x)}" for x in cant]
    if data.get("note") and shown:
        out += ["", _txt(data["note"])]
    return "\n".join(out)


def assemble(sections: Mapping[str, str], job: JobData, *, fixes_without_evidence: Mapping[str, str] | None = None,
             section_2a: Mapping[str, Any] | None = None, solution_order: Iterable[str] | None = None) -> Playbook:
    """playbook.md from the accepted section texts (writer drafts with placeholders), in the fixed §17.1 order.

    sections: section_id -> accepted markdown_with_placeholders (s1 … s11 required; s12_intro and s12_<solution_id>
              optional; a "panel" entry is ignored: the Solution panel belongs to the dashboard).
    fixes_without_evidence: Fix section id (s3 … s8) -> what would be needed (code's text, no digits); that section
              prints the fixed no-evidence line instead of its text.
    section_2a: the dict of pg.prescribe.whats_coming_view.section_2a(), or None when nothing was forecast.
    """
    fixes = dict(fixes_without_evidence or {})
    wrong = sorted(k for k in fixes if k not in FIX_SECTIONS)
    if wrong:
        raise AssemblyError(f"only Fix sections (3 to 8) can have no evidence: {wrong}")
    missing = [s for s in FIXED_SECTIONS if s not in sections and s not in fixes]
    if missing:
        raise AssemblyError(f"accepted text missing for {missing}")
    s12 = {k[len("s12_"):]: v for k, v in sections.items() if k.startswith("s12_") and k != "s12_intro"}
    unknown = sorted(k for k in sections if k not in FIXED_SECTIONS and k not in ("s12_intro", "panel")
                     and not (k.startswith("s12_") and k[len("s12_"):] in job.solutions))
    if unknown:
        raise AssemblyError(f"unknown sections (no served solution or not a playbook section): {unknown}")

    parts: list[Part] = []
    for sid in FIXED_SECTIONS:
        head = f"## {section_title(sid, job.copy)}"
        if sid in fixes:
            body = f"{job.copy['no_evidence_fix']} " + job.copy["no_evidence_needed"].replace("‹needed›", fixes[sid])
        else:
            body = _nest(sections[sid])
        if sid == "s11":
            body = f"{body}\n\n{job.copy['playbook_disclaimer']}"
        parts.append(Part(sid, f"{head}\n\n{body}"))
        if sid == "s1" and job.since_last:              # quarterly re-check jobs only (change request A-9)
            parts.append(Part("s1a", section_1a_markdown(job.since_last)))
        if sid == "s2":
            parts.append(Part("s2a", section_2a_markdown(section_2a, job)))

    order = list(solution_order) if solution_order is not None else list(job.solutions)
    shown = [sid for sid in order if sid in s12 and job.solutions[sid].client_visible
             and job.solutions[sid].test_verdict == "pass"]
    head12 = f"## {section_title('s12', job.copy)}"
    if shown:
        intro = sections.get("s12_intro")
        parts.append(Part("s12_intro", head12 + (f"\n\n{_nest(intro)}" if intro else "")))
        parts += [Part(f"s12_{sid}", _titled(job.solutions[sid].tab, _nest(s12[sid]))) for sid in shown]
    else:
        parts.append(Part("s12_none", f"{head12}\n\n{job.copy['s12_none']}"))
    return Playbook(tuple(parts))


# =============================================================== fill ===========================================

def _content_parts(part_id: str, text: str, job: JobData, problems: list) -> str:
    """Task F: code's own parts, added after the writer's text is filled (they hold code-printed figures, so they
    never pass the writer's numeral scan): the radar part at the end of section 2 and, in section 11 before the
    disclaimer, "How we checked this", the differing decisions and the forecasts' assumptions (02 §12.3; 11 §3.11)."""
    from pg.render import content as C

    if job.content is None:
        return text
    if part_id == "s2":
        part, probs = C.radar_part(job.content.radar, job.copy)
        problems += probs
        return f"{text.rstrip()}\n\n{part}" if part else text
    if part_id == "s11":
        extra = C.section11_parts(job.content, job.copy)
        head, sep, tail = text.rpartition(job.copy["playbook_disclaimer"])
        return f"{head.rstrip()}\n\n{extra}\n\n{sep}{tail}" if sep else f"{text.rstrip()}\n\n{extra}"
    return text


def content_problems(filled_markdown: str, job: JobData, *, decisions_record: Iterable[Any] | None = None,
                     block6: Mapping[str, Any] | None = None, check_block6: bool = False) -> list[Problem]:
    """The Task F checks against independent records (N9): every differing decision of the answers record is in
    section 11 (04 §17.1); the section-2 radar part shows what dashboard block 6 shows (11 §3.11)."""
    from pg.render import content as C

    titles = section_titles(job.copy)
    out: list[Problem] = []
    if decisions_record is not None:
        out += C.decisions_problems(filled_markdown, decisions_record, job.copy, titles["s11"])
    if check_block6:
        out += C.radar_problems(filled_markdown, block6, job.copy, titles["s2"])
    return out


def fill(playbook: Playbook, job: JobData, *, mode: str = "client", wrap: str = "code") -> FilledPlaybook:
    """Code fills every value, section by section (each section's own placement rules). mode="client" for the
    delivered playbook (real names); mode="ai", wrap="plain" for the step-12 tester's preview (pseudonyms)."""
    out, problems, figures, rmap = [], [], [], []
    for part in playbook.parts:
        if part.section_id == "s12_none":
            out.append(part.markdown)
            rmap.append({"section": part.section_id, "raw": "code", "text": part.markdown})
            continue
        ctx = RenderContext(job, part.section_id, mode)
        filled = fill_section(part.markdown, ctx, wrap=wrap)
        whole = _content_parts(part.section_id, filled.text, job, problems)
        out.append(whole)
        problems += filled.problems
        figures += filled.figures
        rmap += [{"section": part.section_id, "raw": f.raw, "text": f.text, "tag": f.tag} for f in filled.figures]
        if part.section_id == "s2a":                         # section 2a: code prints it whole (15 §9)
            rmap.append({"section": "s2a", "raw": "code", "text": whole})
        elif whole != filled.text:                           # Task F's code parts (radar part, section 11 parts)
            rmap.append({"section": part.section_id, "raw": "code",
                         "text": whole.replace(filled.text.rstrip(), "", 1)})
    text = "\n\n".join(p.strip("\n") for p in out)
    if mode == "client":            # Task C: the Sources list each {{src:…}} links to (file names: client output only)
        from pg.render.sources import sources_markdown

        listing = sources_markdown(text, job.source_entries, job.copy)
        if listing:
            text = f"{text}\n\n{listing}"
            rmap.append({"section": "sources", "raw": "code", "text": listing})
    return FilledPlaybook(text + "\n", problems, figures, rmap)


# =============================================================== HTML ===========================================

_CSS = """
@page { size: A4; margin: 22mm 18mm 24mm 18mm;
        @bottom-left { content: element(pagefoot); } @bottom-right { content: counter(page); font: 8pt 'IBM Plex Mono'; } }
:root { color-scheme: light; }
body { font-family: 'Inter', 'Helvetica Neue', Arial, sans-serif; font-size: 10.5pt; line-height: 1.5;
       color: #111111; background: #ffffff; margin: 0; }
code, .fig { font-family: 'IBM Plex Mono', 'Courier New', monospace; font-size: 0.95em; background: none; }
.cover { page-break-after: always; padding-top: 30mm; }
.cover svg { width: 28mm; height: auto; }
.cover h1 { font-size: 24pt; margin: 12mm 0 4mm 0; }
.cover .client { font-size: 14pt; color: #333333; }
.cover .date { color: #555555; margin-top: 2mm; }
.cover .disclaimer { margin-top: 30mm; border-top: 1px solid #999999; padding-top: 4mm; color: #333333; }
h2 { font-size: 15pt; border-bottom: 1px solid #cccccc; padding-bottom: 2mm; margin-top: 10mm; page-break-after: avoid; }
h3 { font-size: 12pt; margin-top: 6mm; } h4, h5, h6 { font-size: 10.5pt; }
table { border-collapse: collapse; width: 100%; margin: 3mm 0; page-break-inside: avoid; }
th, td { border: 1px solid #bbbbbb; padding: 1.5mm 2mm; text-align: left; vertical-align: top; }
th { background: #eeeeee; }
a { color: #111111; }
footer.pagefoot { position: running(pagefoot); font-size: 8pt; color: #555555; }
nav.toc { page-break-after: always; }
nav.toc .toc-title { font-size: 15pt; font-weight: 700; margin: 0 0 6mm 0; }
nav.toc p { margin: 0 0 2mm 0; }
nav.toc a { text-decoration: none; }
nav.toc a::after { content: leader('.') target-counter(attr(href url), page);
                   font-family: 'IBM Plex Mono', 'Courier New', monospace; font-size: 0.95em; }
"""


def _inline(text: str) -> str:
    """Escape, then the small inline Markdown the playbook uses: `code` (figures), **bold**, [text](link)."""
    codes: list[str] = []

    def keep(m: re.Match) -> str:
        codes.append(f"<code>{html_lib.escape(m.group(1), quote=False)}</code>")
        return f"\x00{len(codes) - 1}\x00"

    text = re.sub(r"`([^`]+)`", keep, text)
    text = html_lib.escape(text, quote=False)

    def link(m: re.Match) -> str:
        href = m.group(2).strip()
        if href.lower().startswith(("javascript:", "data:", "vbscript:")):
            return m.group(1)
        return f'<a href="{html_lib.escape(href, quote=True)}">{m.group(1)}</a>'

    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", link, text)
    # a Sources list entry (Task C): [text]{#src-…}, the pandoc span with an id, so the DOCX keeps the anchor too
    text = re.sub(r"\[([^\]]+)\]\{#(src-[a-z]+)\}", r'<span id="\2">\1</span>', text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    return re.sub(r"\x00(\d+)\x00", lambda m: codes[int(m.group(1))], text)


def markdown_to_html(md: str) -> str:
    """The block Markdown the filled playbook uses (headings, paragraphs, lists, pipe tables). Code produced every
    line of it; anything else is printed as escaped text."""
    out: list[str] = []
    lines = md.splitlines()
    i = 0
    heading_no = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        h = re.match(r"^(#{1,6})\s+(.*)$", line)
        if h:
            n = len(h.group(1))
            hid = ""
            if n == 2:
                heading_no += 1
                hid = f' id="sec-{heading_no}"'
            out.append(f"<h{n}{hid}>{_inline(h.group(2).strip())}</h{n}>")
            i += 1
            continue
        if line.lstrip().startswith("|"):
            rows = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                rows.append(lines[i])
                i += 1
            cells = [[c.strip() for c in re.split(r"(?<!\\)\|", r.strip().strip("|"))] for r in rows]
            body = [r for r in cells if not all(re.fullmatch(r":?-{3,}:?", c) for c in r if c)]
            if body:
                head, rest = body[0], body[1:]
                out.append("<table><thead><tr>" + "".join(f"<th>{_inline(c.replace(chr(92) + '|', '|'))}</th>"
                                                           for c in head) + "</tr></thead><tbody>")
                out += ["<tr>" + "".join(f"<td>{_inline(c.replace(chr(92) + '|', '|'))}</td>" for c in r) + "</tr>"
                        for r in rest]
                out.append("</tbody></table>")
            continue
        item = re.match(r"^\s*([-*+]|\d+[.)])\s+(.*)$", line)
        if item:
            ordered = item.group(1)[0].isdigit()
            tag = "ol" if ordered else "ul"
            items = []
            while i < len(lines):
                m = re.match(r"^\s*([-*+]|\d+[.)])\s+(.*)$", lines[i])
                if not m or m.group(1)[0].isdigit() != ordered:
                    break
                items.append(m.group(2))
                i += 1
                while i < len(lines) and lines[i].strip() and not re.match(r"^\s*([-*+]|\d+[.)])\s+|^#|^\s*\|",
                                                                           lines[i]):
                    items[-1] += " " + lines[i].strip()
                    i += 1
            if ordered:     # the number is text, so Word and the PDF print the same characters (G6-4)
                out += [f'<p class="li">{n}. {_inline(t)}</p>' for n, t in enumerate(items, start=1)]
            else:
                out.append(f"<{tag}>" + "".join(f"<li>{_inline(t)}</li>" for t in items) + f"</{tag}>")
            continue
        para = [line.strip()]
        i += 1
        while i < len(lines) and lines[i].strip() and not re.match(r"^(#{1,6}\s|\s*\||\s*([-*+]|\d+[.)])\s)",
                                                                   lines[i]):
            para.append(lines[i].strip())
            i += 1
        out.append(f"<p>{_inline(' '.join(para))}</p>")
    return "\n".join(out)


def contents_titles(filled_markdown: str) -> list[str]:
    """The section headings (level 2) in document order: the entries of the contents page."""
    return [m.group(1).strip() for m in re.finditer(r"(?m)^##\s+(.*)$", filled_markdown)]


def fingerprint_text(efm_sha256: str, copy: Mapping[str, str]) -> str:
    return copy["data_fingerprint"].replace("‹sha›", efm_sha256)


def footer_text(efm_sha256: str, copy: Mapping[str, str]) -> str:
    """Every page's footer, in the PDF and the DOCX: the data fingerprint · the "not an audit" disclaimer."""
    return f"{fingerprint_text(efm_sha256, copy)} · {copy['playbook_disclaimer']}"


def to_html(filled_markdown: str, *, efm_sha256: str, title: str, client_name: str, generated_on: str,
            copy: Mapping[str, str] | None = None, target: str = "pdf") -> str:
    """One monochrome HTML page set: cover (logo, title, client, date, the "not an audit" disclaimer) on page one,
    the contents page, the filled playbook, and the data fingerprint (the locked model's hash) in every page's footer.

    target="pdf": the page WeasyPrint prints (running footer, contents page, the hash in the metadata: Subject =
    the data fingerprint line, Keywords = `efm_sha256:<hash>`). target="docx": the page pandoc converts (no running
    footer and no logo: both come from the reference.docx header and footer; a marker paragraph where
    docx_reference.finish_docx puts Word's contents field; no <title>, finish_docx sets the title property)."""
    from pg.render.placeholders import registry_copy
    from pg.render.docx_reference import TOC_MARKER

    if target not in TARGETS:
        raise ValueError(f"target must be one of {TARGETS}")
    c = copy or registry_copy()
    esc = lambda s: html_lib.escape(str(s), quote=False)                                     # noqa: E731
    attr = lambda s: html_lib.escape(str(s), quote=True)                                     # noqa: E731
    if target == "pdf":
        logo = re.sub(r"<\?xml[^>]*\?>", "", LOGO_PATH.read_text(encoding="utf-8")).strip()
        head = (f'<meta name="description" content="{attr(fingerprint_text(efm_sha256, c))}">\n'
                f'<meta name="keywords" content="{attr("efm_sha256:" + efm_sha256)}">\n<title>{esc(title)}</title>')
        foot = f'<footer class="pagefoot">{esc(footer_text(efm_sha256, c))}</footer>'
        toc = (f'<nav class="toc"><p class="toc-title">{esc(c["contents_heading"])}</p>'
               + "".join(f'<p><a href="#sec-{n}">{esc(t)}</a></p>'
                         for n, t in enumerate(contents_titles(filled_markdown), start=1)) + "</nav>")
    else:
        logo, head, foot, toc = "", "", "", f"<p>{TOC_MARKER}</p>"
    # pandoc keeps only a <main> (or role="main") and drops the rest: the DOCX page has none, or it loses its cover
    body_tag = "main" if target == "pdf" else "div"
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="efm-sha256" content="{attr(efm_sha256)}">
{head}
<style>{_CSS}</style>
</head>
<body>
{foot}
<section class="cover">
{logo}
<h1>{esc(title)}</h1>
<div class="client">{esc(client_name)}</div>
<div class="date">{esc(generated_on)}</div>
<p class="disclaimer">{esc(c['playbook_disclaimer'])}</p>
</section>
{toc}
<{body_tag}>
{markdown_to_html(filled_markdown)}
</{body_tag}>
</body>
</html>
"""


# =============================================================== render =========================================

def have_pandoc() -> bool:
    return shutil.which("pandoc") is not None


@lru_cache(maxsize=1)
def have_weasyprint() -> bool:
    """WeasyPrint installed **and** loading. Installed without its system libraries (GTK/Pango, e.g. a Windows
    virtual environment) it raises OSError on import; that machine cannot make the PDF, so the PDF is reported as not
    made, as when WeasyPrint is missing, instead of the error stopping step 12's gate (D163, 2026-12-01)."""
    if find_spec("weasyprint") is None:
        return False
    try:
        import weasyprint  # noqa: F401  # pyright: ignore[reportMissingImports]
    except OSError:
        return False
    return True


def reference_docx_path(out_dir: Path) -> Path:
    """The Tivor reference.docx: the one the server image built (infra/docker/Dockerfile.server), else built now
    (pandoc is here when this is called) next to the outputs."""
    from pg.render import docx_reference as ref

    if ref.REFERENCE_DOCX.is_file():
        return ref.REFERENCE_DOCX
    return ref.build_reference(out_dir / "reference.docx")


def render(playbook: Playbook, job: JobData, out_dir: Path | str, *, title: str, client_name: str, generated_on: str,
           reference_docx: Path | str | None = None, decisions_record: Iterable[Any] | None = None,
           block6: Mapping[str, Any] | None = None, check_block6: bool = False) -> RenderResult:
    """Write playbook.md (placeholders), playbook.filled.md, playbook.html, and — where the tools exist — the DOCX
    (pandoc) and PDF (WeasyPrint), both from that one HTML. A failed placeholder writes nothing but playbook.md and
    returns the problems."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    files: dict[str, Path] = {}
    md_path = out / "playbook.md"
    md_path.write_text(playbook.markdown, encoding="utf-8")
    files["md"] = md_path
    filled = fill(playbook, job, mode="client", wrap="code")
    problems = list(filled.problems) or content_problems(filled.markdown, job, decisions_record=decisions_record,
                                                         block6=block6, check_block6=check_block6)
    if problems:
        return RenderResult(files, {}, problems)
    efm = str(job.model.get("efm_sha256") or "")
    filled_md = filled.markdown + "\n" + job.copy["data_fingerprint"].replace("‹sha›", efm) + "\n"
    (out / "playbook.filled.md").write_text(filled_md, encoding="utf-8")
    files["filled_md"] = out / "playbook.filled.md"
    (out / "render_map.json").write_text(json.dumps({"efm_sha256": efm, "entries": filled.render_map},
                                                    ensure_ascii=False, indent=1), encoding="utf-8")
    files["render_map"] = out / "render_map.json"
    kw: dict[str, Any] = dict(efm_sha256=efm, title=title, client_name=client_name, generated_on=generated_on, copy=job.copy)
    page = to_html(filled.markdown, **kw)
    html_path = out / "playbook.html"
    html_path.write_text(page, encoding="utf-8")
    files["html"] = html_path
    docx_html = out / "playbook.docx.html"
    docx_html.write_text(to_html(filled.markdown, target="docx", **kw), encoding="utf-8")
    files["docx_html"] = docx_html

    not_rendered: dict[str, str] = {}
    from pg.render import docx_reference as ref
    # The reference.docx is built with WeasyPrint (its logo's PNG fallback) unless the server image already built it:
    # pandoc alone, as on a Windows test box, would stop step 12's gate with ModuleNotFoundError (J-2026-41D95A).
    if have_pandoc() and not (reference_docx or ref.REFERENCE_DOCX.is_file() or have_weasyprint()):
        not_rendered["docx"] = NOT_RENDERED["docx_reference"]
    elif have_pandoc():
        from pg.render.docx_reference import finish_docx

        docx = out / "playbook.docx"
        reference = Path(reference_docx) if reference_docx else reference_docx_path(out)
        cmd = ["pandoc", str(docx_html), "-f", "html", "-t", "docx", "-o", str(docx),
               "--reference-doc", str(reference)]
        subprocess.run(cmd, check=True, capture_output=True, timeout=120)
        finish_docx(docx, reference=reference, title=title, footer_text=footer_text(efm, job.copy),
                    fingerprint=fingerprint_text(efm, job.copy), efm_sha256=efm,
                    contents_heading=job.copy["contents_heading"], contents_titles=contents_titles(filled.markdown))
        files["docx"] = docx
    else:
        not_rendered["docx"] = NOT_RENDERED["docx"]
    if have_weasyprint():
        import weasyprint  # pyright: ignore[reportMissingImports]   # server image only
        pdf = out / "playbook.pdf"
        weasyprint.HTML(string=page, base_url=str(out)).write_pdf(str(pdf))
        files["pdf"] = pdf
    else:
        not_rendered["pdf"] = NOT_RENDERED["pdf"]
    return RenderResult(files, not_rendered, [])


# =============================================================== G6-4 helpers ===================================

def extract_docx_text(path: Path | str) -> str:
    """The DOCX body text in document order (pg.render.readback.docx_text)."""
    from pg.render.readback import docx_text
    return docx_text(path)


def extract_pdf_text(path: Path | str) -> str:
    """The PDF body text, page footers left out (pg.render.readback.pdf_text; pypdfium2, 02 §12.3)."""
    from pg.render.readback import pdf_text
    return pdf_text(path)


def normalise_text(text: str) -> str:
    """For G6-4 (DOCX ≡ PDF apart from pagination): pg.render.readback.normalise."""
    from pg.render.readback import normalise
    return normalise(text)
