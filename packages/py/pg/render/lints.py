"""Writer-gate code checks of step 12: 04-PIPELINE.md §14.4 (and step 12's gate list), §17.1 and §17.1a, as separate
functions, each testable on its own, each returning reason-coded problems (pg.render.problems.Problem).

Every function takes the writer's submission (`writer_playbook.v2` / `writer_panel.v2`: section_id,
markdown_with_placeholders, claims[], actions[]) and a RenderContext for that section; data a rule needs that is
not in the submission or the model is a parameter (the analyst's recommendations, the open-question readings).

    problems = run_all(submission, ctx, carried={rec_id: CarriedRecommendation(...)}, open_reading_cites={...})

| function | rule | reason / kind |
|---|---|---|
| assumption_in_headline | §14.4 headline lint (E2E F2, PD-03), U-RND-09 | ASSUMPTION_IN_HEADLINE |
| internal_ids | §14.4 internal-id lint (PD-12), U-RND-10 | INTERNAL_ID_IN_TEXT |
| tag_lint | §14.4 tag lint (PD-13), U-RND-11 | SCHEMA / tag_lint |
| open_reading_as_fact | §11.3 last rule | OPEN_READING_AS_FACT |
| no_selling | NN-10, NN-11: sections 1–11 and the panel | SCHEMA / selling_out_of_place |
| section12_story | §17.1a: 8 parts in order, `actions[]` empty; s12_intro without figures | SCHEMA / story_rule |
| section12_wording | §17.1a, 10 §3.5: no Tivor, no "will", staff as hours only, no hype, plain words | SCHEMA / selling_out_of_place, overclaim, staff_wording, wording |
| actions | §6.8, §14.4: owner role, target block, Why, Proof (confirmed metric ids), strength ≤ analyst's, counter-evidence, strongest first | SCHEMA / EVIDENCE_UNCONFIRMED |
| vague_nouns | §14.4 | SCHEMA / vague_noun |
| labels | §14.4: the registry display_name | SCHEMA / wrong_label |
| claims_cover_assertions | §14.4: every asserting sentence is in claims | SCHEMA / unclaimed_sentence |
| cite_validity | §14.4 first bullet, §6.8 rule 1: every cite exists and has sufficient status (Task E1) | registry/writer_rules.yaml reasons.claim_cite / cite_unknown, cite_withdrawn, cite_not_measurable, cite_finding_not_measurable, cite_fact_not_active |
| directions | §14.3: a direction or comparison word cites its proving metrics and matches them (Task E1) | reasons.direction / direction_unproven, direction_contradicts |
| section9_targets | §17.1 section 9: a figure called a target comes from code (Task E1) | reasons.section9_target / target_not_from_code |

Readings of the spec this module takes (default — owner can change; listed in the step-12 report):
- Headline positions in a writer section: the first paragraph of section 1; the first sentence of the panel (the
  bottom line); every list item under a "What went wrong" heading (its lead clause = text before the first ":" or
  dash); every action's sentence (the action title); every heading; plus `extra_headline_refs` from the caller
  (tile labels and chart titles live in the dashboard spec, not in writer text). A condition clause = the sentence
  (or clause) opens with "If", "Assuming" or "Should". Code blocks ({{block:…}}) are code's text, not a figure.
- A sentence "asserts" when it holds a figure placeholder or a direction / comparison word (list DIRECTION_WORDS;
  "fall" and "falls" are left out because "an invoice falls due" is not a direction).
- Tag of a cite: a metric cite (`m:<id>@<period>` or `<id>@<period>`) takes the model's tag; `pj:` takes the
  output's tag; `f:` the fact's tag. A claim's tag may never be stronger than its weakest known cite, and must be
  DERIVED when every cite is D.
- Section 12 parts: when the writer uses the part titles of 10 §2.2 as headings, all eight must be there, in order,
  with each code placeholder under its own part; without those headings, the placeholders' order and the prose
  around them are checked (part 1 before part 2, parts 3 and 4 between part 2 and the recommendation block).
- Selling words in sections 1–11 and the panel: 10 §3.4's list without "app" and "platform" (client businesses sell
  through apps and platforms, e.g. the brief's own "delivery-app fees") and without "price", "pricing", "buy" and
  "purchase" (Fix 1 is the client's pricing, Fix 2 its buying). The rendered-panel lint S-7 (10 §3.4) keeps its
  full list; that is a step-13 check, not this one.
- Vague nouns (list VAGUE_NOUNS) need a named item in the same sentence: a placeholder or a registry display name.
- Labels: every `{{m:…}}` sentence must contain the metric's registry display_name (case-insensitive).
- Tax, legal or compliance sentence (open readings): one with a word of TAX_LEGAL_WORDS.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from typing import Any, Iterable, Mapping

from pg.core.registry import load_yaml
from pg.render import sentences as S
from pg.render.placeholders import (FIGURE_KINDS, Placeholder, RenderContext, figure_tag, parse, section_family)
from pg.render import placeholders as PH
from pg.render.problems import Problem

STRENGTH_RANK = {"weak": 0, "moderate": 1, "strong": 2}
CLAIM_TAG = {"VERIFIED": "V", "DERIVED": "D", "ASSUMPTION": "A"}
TAG_RANK = {"V": 2, "D": 1, "A": 0}
CONDITION_RE = re.compile(r"^(?:if|assuming|should)\b", re.IGNORECASE)



@lru_cache(maxsize=1)
def _writer_rules_cached() -> dict:
    return load_yaml("writer_rules.yaml")


def writer_rules() -> dict:
    """registry/writer_rules.yaml: the refusal reasons of the cite, direction and section-9 target rules (the
    Q-B3-1..3 defaults, owner can change) and the word lists. The one place each reason is set."""
    return _writer_rules_cached()


def _reason(rule: str) -> str:
    return writer_rules()["reasons"][rule]


# Direction and comparison words (04 §14.3), from the registry groups (word order kept: list, then registry order).
DIRECTION_WORDS = tuple(dict.fromkeys(w for ws in _writer_rules_cached()["direction_words"].values() for w in ws))
VAGUE_NOUNS = ("operations", "operational", "efficiency", "efficiencies", "processes", "performance", "productivity",
               "things", "stuff", "issues")
TAX_LEGAL_WORDS = ("tax", "taxes", "taxable", "gst", "vat", "irs", "tds", "legal", "illegal", "unlawful", "lawful",
                   "law", "compliance", "compliant", "non-compliant", "penalty", "penalties", "fraud", "regulation",
                   "regulatory", "statutory", "court")
SELLING_1_11 = ("tivor", "software", "automate", "automated", "automation", "ai assistant", "subscription",
                "subscribe", "talk to us", "we can build", "can be built", "our product", "cost to build",
                "cost of building", "build this", "fixes stick", "sensor", "sensors", "device", "devices",
                "projection", "projected", "request a quote")
INTERNAL_ID_PATTERNS = (
    (re.compile(r"\bX-\d+\b"), "a check id"),
    (re.compile(r"\bG\d{1,2}[a-z]\b"), "a gate id"),
    (re.compile(r"\b(?:gate|check)\s+G\d{1,2}\b", re.IGNORECASE), "a gate id"),
    (re.compile(r"\bQ-\d+\b"), "a question id"),
    (re.compile(r"\boption [A-D]\b", re.IGNORECASE), "an option letter used as a label"),
    (re.compile(r"\bM\d{1,2}\b"), "an area id"),
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.IGNORECASE), "a task id"),
    (re.compile(r"\b(?:FND|CL|TF|PK|F|R|D|T)-\d+\b"), "an internal id"),
)
_PH = re.compile(r"\{\{[^{}\n]*\}\}")
_LABELS = re.compile(r"^(?:why|proof|against this|what would change this|strength)\s*:\s*", re.IGNORECASE)


@dataclass(frozen=True)
class CarriedRecommendation:
    """The analyst's recommendation an action carries (step 10, confirmed by code, checked by the red team)."""
    rec_id: str
    strength: str                                   # strong | moderate | weak
    owner_role: str | None = None                   # the analyst action's owner role
    proof_refs: tuple[str, ...] = ()                # the analyst's proof citations (<metric_id>@<period_id>)


@dataclass(frozen=True)
class CiteScope:
    """What a writer may cite besides the locked model (Task E1; Q-B3-3 default status rule): the attacked findings
    it was served (not withdrawn), the findings withdrawn in step 11, and the client's active facts (04 §8 status
    `active`; superseded and disputed facts are not citable). `fact_codes=None`: fact cites are not judged here.
    `finding_cites`: each served finding's own cites (a direction word may be proved through a cited finding)."""
    finding_ids: frozenset = frozenset()
    withdrawn_ids: frozenset = frozenset()
    fact_codes: frozenset | None = None
    finding_cites: Mapping[str, tuple] = field(default_factory=dict)
    # Task E1b (04 §12.3, SCHEMAS §11.5): what the job served about absences. `not_received`: the item ids on the
    # job's Not received line; `record_schema`: {record_type: fields} of the job's records. None = not judged.
    not_received: frozenset | None = None
    record_schema: Mapping[str, Any] | None = None


# =============================================================== shared helpers =================================

class _Doc:
    def __init__(self, submission: Mapping[str, Any], ctx: RenderContext) -> None:
        self.sub = submission
        self.ctx = ctx
        self.section_id = ctx.section_id
        self.md = submission.get("markdown_with_placeholders") or ""
        self.sentences = S.split(self.md)
        self.claims = list(submission.get("claims") or [])
        self.actions = list(submission.get("actions") or [])

    def sentence(self, ref: str | None) -> S.Sentence | None:
        n = S.ref_number(ref or "")
        return self.sentences[n - 1] if n and n <= len(self.sentences) else None

    def problem(self, reason: str, kind: str, message: str, sentence: S.Sentence | None = None,
                excerpt: str | None = None) -> Problem:
        return Problem(reason, kind, message, self.section_id, sentence.n if sentence else None,
                       excerpt if excerpt is not None else (sentence.text[:160] if sentence else None))

    def claimed(self) -> dict[int, list[dict]]:
        out: dict[int, list[dict]] = {}
        for c in self.claims:
            n = S.ref_number(c.get("sentence_ref") or "")
            if n:
                out.setdefault(n, []).append(c)
        return out


def _words(text: str) -> str:
    """Sentence words with placeholders blanked and markup stripped, lower case."""
    return S.strip_markup(_PH.sub(" ", text)).lower()


def _has(text_lower: str, terms: Iterable[str]) -> list[str]:
    return [t for t in terms if re.search(r"(?<![a-z])" + re.escape(t) + r"(?![a-z])", text_lower)]


def _phs(text: str) -> list[Placeholder]:
    return parse(text)[0]


def _cite_key(cite: str) -> str:
    """m:<id>@<p> and <id>@<p> are the same metric cite."""
    return cite[2:] if cite.startswith("m:") else cite


def _cite_tag(cite: str, ctx: RenderContext) -> str | None:
    model = ctx.job.model
    if cite.startswith("pj:"):
        body = cite[3:]
        sid, _, oid = body.partition(".")
        sol = ctx.job.solutions.get(sid)
        result = (sol.projection.get("expected") or {}) if sol else {}
        out = next((o for o in result.get("outputs") or [] if o.get("id") == oid), None)
        return out.get("tag", "A") if out else None
    if cite.startswith("f:"):
        row = next((f for f in model.get("facts_cited") or [] if f.get("id") == cite[2:]), None)
        return row.get("tag") if row else None
    key = _cite_key(cite)
    mid, _, pid = key.partition("@")
    if not pid:
        return None
    row = next((m for m in model.get("metrics") or [] if m.get("id") == mid and m.get("period") == pid), None)
    return row.get("tag") if row else None


def _sentence_cites(doc: _Doc, sentence: S.Sentence) -> set[str]:
    """Metric and fact ids a sentence uses: its claims' cites plus its own figure placeholders."""
    cites = {_cite_key(c) for cl in doc.claimed().get(sentence.n, []) for c in cl.get("cites") or []}
    for ph in _phs(sentence.text):
        if ph.kind == "m":
            cites.add(f"{ph.id}@{ph.period}")
        elif ph.kind == "f":
            cites.add(f"f:{ph.id}")
    return cites


# =============================================================== the lints ======================================

def _headline_spans(doc: _Doc, extra_refs: Iterable[str]) -> list[tuple[S.Sentence, str]]:
    """(sentence, the text that is the headline) for every headline position (see the module notes)."""
    out: list[tuple[S.Sentence, str]] = []
    fam = doc.ctx.family
    if doc.section_id == "s1":
        first = next((s.block for s in doc.sentences if s.kind == "paragraph"), None)
        out += [(s, s.text) for s in doc.sentences if s.block == first]
    if fam == "panel":
        first = next((s for s in doc.sentences if s.kind != "heading"), None)
        if first:
            out.append((first, first.text))
    under_wrong = False
    seen_blocks: set[int] = set()
    for s in doc.sentences:
        if s.kind == "heading":
            under_wrong = "what went wrong" in s.text.lower()
            out.append((s, s.text))
            continue
        if under_wrong and s.kind == "item" and s.block not in seen_blocks:
            seen_blocks.add(s.block)
            masked = _PH.sub(lambda m: "\x00" * len(m.group(0)), s.text)
            cut = re.search(r":|\s[—–-]\s", masked)
            out.append((s, s.text[:cut.start()] if cut else s.text))
    for ref in [a.get("sentence_ref") for a in doc.actions] + list(extra_refs):
        s = doc.sentence(ref)
        if s is not None:
            out.append((s, s.text))
    return out


def assumption_in_headline(submission: Mapping[str, Any], ctx: RenderContext,
                           extra_headline_refs: Iterable[str] = ()) -> list[Problem]:
    """§14.4 headline lint: an A-tagged figure that is the first figure of a headline sentence (or lead clause) with
    no condition clause ("If …", "Assuming …", "Should …") before it is refused (ASSUMPTION_IN_HEADLINE)."""
    doc = _Doc(submission, ctx)
    problems, done = [], set()
    for sentence, text in _headline_spans(doc, extra_headline_refs):
        figures = [ph for ph in _phs(text) if ph.kind in FIGURE_KINDS]
        if not figures or (sentence.n, text) in done:
            continue
        done.add((sentence.n, text))
        first = figures[0]
        if figure_tag(first, ctx.job, ctx.section_id) != "A":
            continue
        before = S.strip_markup(text[:text.find(first.raw)])
        if CONDITION_RE.match(before):
            continue
        problems.append(doc.problem("ASSUMPTION_IN_HEADLINE", "assumption_in_headline",
                                    "An assumption opens a headline. State the condition first ('If …'), or move "
                                    "the figure out of the headline.", sentence))
    return problems


def internal_ids(submission: Mapping[str, Any], ctx: RenderContext) -> list[Problem]:
    """§14.4 internal-id lint: no check id, question id, option letter used as a label, area id, task id or other
    internal id in client prose (ids belong in claims[].cites and the ref fields only)."""
    doc = _Doc(submission, ctx)
    problems = []
    for s in doc.sentences:
        prose = _PH.sub(" ", s.text)
        for rx, what in INTERNAL_ID_PATTERNS:
            m = rx.search(prose)
            if m:
                problems.append(doc.problem("INTERNAL_ID_IN_TEXT", "internal_id_in_text",
                                            f"The text names {what} ({m.group(0)}). Say it in plain words.", s,
                                            m.group(0)))
                break
    return problems


def tag_lint(submission: Mapping[str, Any], ctx: RenderContext) -> list[Problem]:
    """§14.4 tag lint: NONE is refused on a sentence with a placeholder, a direction or comparison word, or non-empty
    cites; all-D cites must be DERIVED; a tag is never stronger than its weakest cite."""
    doc = _Doc(submission, ctx)
    problems = []
    for c in doc.claims:
        s = doc.sentence(c.get("sentence_ref"))
        if s is None:
            problems.append(doc.problem("SCHEMA", "bad_sentence_ref", f"Claim {c.get('claim_id')} points at no "
                                        "sentence.", excerpt=str(c.get("sentence_ref"))))
            continue
        tag, cites = c.get("tag"), list(c.get("cites") or [])
        if tag == "NONE":
            # D181: a code block ({{block:…}}) is code's text, not a figure (module note above); a line holding only
            # {{block:target_and_date:…}} tagged NONE was refused, costing J-2026-41D95A several writing tries.
            figures = [p for p in _phs(s.text) if p.kind != "block"]
            if figures or _has(_words(s.text), DIRECTION_WORDS) or cites:
                problems.append(doc.problem("SCHEMA", "tag_lint", "This sentence carries a figure, a direction word "
                                            "or citations, so it cannot be tagged NONE.", s))
            continue
        tags = [_cite_tag(x, ctx) for x in cites]
        known = [t for t in tags if t]
        if known and len(known) == len(tags) and set(known) == {"D"} and tag != "DERIVED":
            problems.append(doc.problem("SCHEMA", "tag_lint", "Every citation is derived, so the claim must be "
                                        "tagged DERIVED.", s))
            continue
        if known and tag in CLAIM_TAG and TAG_RANK[CLAIM_TAG[tag]] > min(TAG_RANK[t] for t in known):
            problems.append(doc.problem("SCHEMA", "tag_lint", "The claim's tag is stronger than its weakest "
                                        "citation.", s))
    return problems


def open_reading_as_fact(submission: Mapping[str, Any], ctx: RenderContext,
                         open_reading_cites: Iterable[str]) -> list[Problem]:
    """§11.3: a reading applied from an open or skipped question stays an assumption. Refused when an action, a
    never-break rule (section 10), a tax, legal or compliance sentence, or a claim about a person cites it."""
    doc = _Doc(submission, ctx)
    opened = {_cite_key(c) for c in open_reading_cites}
    if not opened:
        return []
    problems: list[Problem] = []
    msg = "A reading from an open or skipped question is used as {what}; it may appear only as an assumption."
    for a in doc.actions:
        refs = {_cite_key(r) for r in a.get("proof_refs") or []}
        for key in ("sentence_ref", "why_sentence_ref"):
            s = doc.sentence(a.get(key))
            if s is not None:
                refs |= _sentence_cites(doc, s)
        if refs & opened:
            problems.append(doc.problem("OPEN_READING_AS_FACT", "open_reading_as_fact",
                                        msg.format(what="an action"), doc.sentence(a.get("sentence_ref"))))
    for s in doc.sentences:
        if not (_sentence_cites(doc, s) & opened):
            continue
        if doc.section_id == "s10":
            what = "a never-break rule"
        elif _has(_words(s.text), TAX_LEGAL_WORDS):
            what = "a tax, legal or compliance statement"
        elif any(ph.kind == "p" for ph in _phs(s.text)):
            what = "a claim about a person"
        else:
            continue
        problems.append(doc.problem("OPEN_READING_AS_FACT", "open_reading_as_fact", msg.format(what=what), s))
    return problems


def no_selling(submission: Mapping[str, Any], ctx: RenderContext) -> list[Problem]:
    """NN-10, NN-11: sections 1–11 and the Solution panel never mention Tivor, software to buy, building, prices
    or projections (projection placeholders are refused by the resolver)."""
    if ctx.family not in ("fixed", "panel"):
        return []
    doc = _Doc(submission, ctx)
    problems = []
    for s in doc.sentences:
        hits = _has(_words(s.text), SELLING_1_11)
        if hits:
            problems.append(doc.problem("SCHEMA", "selling_out_of_place", "Sections 1 to 11 and the panel never "
                                        f"sell or project ({', '.join(hits)}); that belongs in section 12.", s))
    return problems


def _story_titles() -> list[str]:
    from pg.prescribe.solutions import STORY_ORDER, STORY_TITLES      # 10 §2.2, the one list
    return [STORY_TITLES[k] for k in STORY_ORDER]


def section12_story(submission: Mapping[str, Any], ctx: RenderContext) -> list[Problem]:
    """§17.1a: `s12_intro` holds no figure; `s12_<solution_id>` keeps the 8 parts in order with each code
    placeholder once and in its part; section 12 has no actions."""
    fam = ctx.family
    if fam not in ("s12_intro", "s12_solution"):
        return []
    doc = _Doc(submission, ctx)
    problems = []

    def story(msg: str, s: S.Sentence | None = None) -> None:
        problems.append(doc.problem("SCHEMA", "story_rule", msg, s))

    if doc.actions:
        story("Section 12 has no actions: submit actions as [].")
    if fam == "s12_intro":
        for s in doc.sentences:
            if _phs(s.text):
                story("The section 12 opening has no figures and no code blocks.", s)
        return problems

    sid = ctx.solution_id
    part8 = PH.part8_block()
    markers = [(2, "pj", f"{sid}.cost_of_waiting"), (4, "block", f"solution_recommendation:{sid}"),
               (5, "t", f"projection_{sid}"), (5, "block", "projection_note"), (5, "block", f"projection_link:{sid}"),
               (6, "block", f"build_confirmed:{sid}"), (7, "block", "fair_note"), (8, "block", part8["use"])]
    found = _phs(doc.md)

    def body(ph: Placeholder) -> str:
        if ph.kind == "block":
            return ph.id + (f":{ph.arg}" if ph.arg else "")
        if ph.kind == "pj":
            return f"{ph.id}.{ph.field}"
        return ph.id

    positions = []
    for part, kind, want in markers:
        hits = [ph for ph in found if ph.kind == kind and body(ph) == want]
        if len(hits) != 1:
            story(f"Part {part} needs {{{{{kind}:{want}}}}} exactly once.")
            return problems
        positions.append((part, hits[0].start))
    if [p for _, p in positions] != sorted(p for _, p in positions):
        story("The eight parts are out of order.")
        return problems

    titles = [t.lower() for t in _story_titles()]
    headings = [(s, S.strip_markup(s.text).lower()) for s in doc.sentences if s.kind == "heading"]
    used = [(s, titles.index(h) + 1) for s, h in headings if h in titles]
    line_start = _line_offsets(doc.md)
    if used:
        if [n for _, n in used] != list(range(1, 9)):
            story("With part titles, all eight are needed, in the fixed order of 10 §2.2.")
            return problems
        starts = [line_start[s.line - 1] for s, _ in used] + [len(doc.md) + 1]
        for part, pos in positions:
            if not (starts[part - 1] <= pos < starts[part]):
                story(f"A code block of part {part} sits under another part's title.")
                return problems
        for part in (1, 3, 4):
            if not _prose_between(doc, starts[part - 1], starts[part], line_start):
                story(f"Part {part} has no text.")
        return problems
    pj_pos, rec_pos = positions[0][1], positions[1][1]
    if not _prose_between(doc, 0, pj_pos, line_start):
        story("Part 1 (why this keeps happening) comes before what waiting costs.")
    pj_line_end = doc.md.find("\n", pj_pos)
    if len(_prose_between(doc, pj_line_end if pj_line_end >= 0 else pj_pos, rec_pos, line_start)) < 2:
        story("Parts 3 and 4 come between what waiting costs and the recommendation.")
    return problems


def _line_offsets(md: str) -> list[int]:
    offs, pos = [], 0
    for line in md.split("\n"):
        offs.append(pos)
        pos += len(line) + 1
    return offs


def _prose_between(doc: _Doc, start: int, end: int, line_start: list[int]) -> list[S.Sentence]:
    out = []
    for s in doc.sentences:
        pos = line_start[s.line - 1]
        if start <= pos < end and s.kind != "heading" and not _phs(s.text) and _words(s.text):
            out.append(s)
    return out


def section12_wording(submission: Mapping[str, Any], ctx: RenderContext) -> list[Problem]:
    """§17.1a and 10 §3.5 on the AI-written text of section 12 (code blocks are code's text and are not linted):
    never names Tivor or sells (prices, buying; problem words allowed before the recommendation, parts 1 and 3),
    never says "will" or hypes (only "would" or "could"), staff effects only as hours freed, plain words."""
    if ctx.family not in ("s12_intro", "s12_solution"):
        return []
    from pg.prescribe.radar import BANNED_WORDS
    from pg.prescribe.solutions import AGENT, FIXED_PHRASES, HYPE, PROBLEM_WORDS_EXEMPT, SELLING, STAFF

    doc = _Doc(submission, ctx)
    titles = {t.lower() for t in _story_titles()}
    rec_at = doc.md.find("{{block:solution_recommendation:")
    line_start = _line_offsets(doc.md)
    problems = []
    for s in doc.sentences:
        words = _words(s.text)
        if not words or (s.kind == "heading" and words in titles):
            continue
        clean = FIXED_PHRASES.sub(" ", words)
        selling = _has(clean, SELLING)
        if rec_at >= 0 and line_start[s.line - 1] < rec_at:
            selling = [w for w in selling if w not in PROBLEM_WORDS_EXEMPT]
        found = []
        if selling:
            found.append(("selling_out_of_place", "Section 12's own text never names Tivor, a price or buying; code "
                          "adds the build line and the next step."))
        if _has(words, HYPE):
            found.append(("overclaim", "No promise, guarantee, superlative or 'will': say 'would' or 'could'."))
        if _has(words, STAFF):
            found.append(("staff_wording", "Staff effects are hours freed only, never firing or cutting people."))
        if _has(words, AGENT) or _has(words, [w for w in BANNED_WORDS if w not in AGENT and w not in HYPE]):
            found.append(("wording", "The text uses a word the client must not see (say 'AI assistant', never "
                          "'agent')."))
        problems += [doc.problem("SCHEMA", kind, msg, s) for kind, msg in found]
    return problems


def _foreign_targets(doc: _Doc, ctx: RenderContext, aid: str | None,
                     sentences: Iterable[S.Sentence]) -> list[Problem]:
    """Task E2 (04 §14.4, §12 "one target per action"): a target shown in an action's own sentences must belong to
    that action: `{{block:target_and_date:X}}` with X = the action id, and `{{tg:T.…}}` only for a target whose
    `action_id` is the action. Reason: writer_rules `reasons.target_action` (default, owner can change)."""
    owner_of = {t.get("id"): t.get("action_id") for t in (ctx.job.model or {}).get("targets") or []}
    out, seen = [], set()
    for s in sentences:
        if s.n in seen:
            continue
        seen.add(s.n)
        for ph in _phs(s.text):
            other = (ph.arg if ph.kind == "block" and ph.id in PH.ACTION_BLOCKS
                     else owner_of.get(ph.id) if ph.kind == "tg" else None)
            if other is not None and other != aid:
                out.append(doc.problem(_reason("target_action"), "target_not_this_action",
                                       f"Action {aid} shows the target of action {other}: {ph.raw}. Each action "
                                       f"shows only its own target.", s, ph.raw))
    return out


def actions(submission: Mapping[str, Any], ctx: RenderContext,
            carried: Mapping[str, CarriedRecommendation]) -> list[Problem]:
    """§6.8 and §14.4: every action has an owner role, {{block:target_and_date:<action_id>}}, a Why sentence, Proof
    (metric ids code confirms in the current model, from the analyst's proof), a strength never above the analyst's
    recommendation it carries, the counter-evidence and "what would change this" sentences; actions are ordered
    strongest-first. In section 10 a never-break rule needs a strong recommendation on verified figures only."""
    if ctx.family in ("s12_intro", "s12_solution"):
        return []
    doc = _Doc(submission, ctx)
    problems: list[Problem] = []
    for a in doc.actions:
        aid = a.get("action_id")
        refs = {k: doc.sentence(a.get(k)) for k in ("sentence_ref", "why_sentence_ref",
                                                    "counter_evidence_sentence_ref", "would_change_sentence_ref")}
        bad = [k for k, s in refs.items() if s is None]
        if bad:
            problems.append(doc.problem("SCHEMA", "bad_sentence_ref", f"Action {aid}: {', '.join(bad)} points at no "
                                        "sentence."))
            continue
        title = refs["sentence_ref"]
        rec = carried.get(a.get("rec_id") or "")
        printed = f"{{{{block:action_detail:{aid}}}}}" in doc.md   # code prints strength, Why, Proof, Against this
        #                                                            and What would change this (2026-12-09)
        if rec is None:
            problems.append(doc.problem("SCHEMA", "recommendation_unsupported", f"Action {aid} carries no known "
                                        "analyst recommendation.", title))
        elif not printed and STRENGTH_RANK.get(a.get("strength"), 3) > STRENGTH_RANK.get(rec.strength, -1):
            problems.append(doc.problem("SCHEMA", "strength_above_recommendation", f"Action {aid} is stronger than "
                                        "the analyst's recommendation it carries.", title))
        role = (rec.owner_role if rec else None) or ctx.job.action_owner_roles.get(aid or "")
        if not role or role.lower() not in _words(title.text):
            problems.append(doc.problem("SCHEMA", "missing_owner", f"Action {aid} must name its owner role.", title))
        if f"{{{{block:target_and_date:{aid}}}}}" not in doc.md:
            problems.append(doc.problem("SCHEMA", "missing_target_or_date", f"Action {aid} needs "
                                        f"{{{{block:target_and_date:{aid}}}}} for its target and date.", title))
        lo, hi = min(s.n for s in refs.values()), max(s.n for s in refs.values())   # the action's lines, its
        problems += _foreign_targets(doc, ctx, aid, doc.sentences[lo - 1:hi])          # target line included
        if printed:
            pass                                           # code's block holds them; nothing for the writer to miss
        elif not _LABELS.sub("", _words(refs["why_sentence_ref"].text)).strip():
            problems.append(doc.problem("SCHEMA", "missing_why", f"Action {aid} needs a Why sentence.",
                                        refs["why_sentence_ref"]))
        for key in () if printed else ("counter_evidence_sentence_ref", "would_change_sentence_ref"):
            if not _LABELS.sub("", _words(refs[key].text)).strip():
                problems.append(doc.problem("SCHEMA", "counter_evidence_missing", f"Action {aid} needs 'Against "
                                            "this' and 'What would change this'.", refs[key]))
        for ref in a.get("proof_refs") or []:
            status = _metric_status(_cite_key(ref), ctx)
            if status == "unknown":
                problems.append(doc.problem(_reason("claim_cite"), "proof_unconfirmed", f"Action {aid}: proof "
                                            f"{ref} is not in the locked model.", title, ref))
            elif status == "not_measurable":
                problems.append(doc.problem(_reason("claim_cite"), "proof_not_measurable", f"Action {aid}: proof "
                                            f"{ref} is not measurable from these files, so it proves nothing.",
                                            title, ref))
            elif rec is not None and rec.proof_refs and ref not in rec.proof_refs:
                problems.append(doc.problem("SCHEMA", "recommendation_unsupported", f"Action {aid}: proof {ref} is "
                                            "not among the analyst's proof citations.", title, ref))
        if doc.section_id == "s10" and rec is not None:
            tags = [_cite_tag(r, ctx) for r in a.get("proof_refs") or []]
            if rec.strength != "strong" or any(t != "V" for t in tags):
                problems.append(doc.problem("SCHEMA", "recommendation_unsupported", "A never-break rule needs a strong "
                                            "recommendation on verified figures.", title))
    problems += _order(doc)
    return problems


def _order(doc: _Doc) -> list[Problem]:
    try:
        orders = [int(str(a.get("order"))) for a in doc.actions]
    except ValueError:
        return [doc.problem("SCHEMA", "action_order", "Each action's order is a whole number from one.")]
    if sorted(orders) != list(range(1, len(orders) + 1)):
        return [doc.problem("SCHEMA", "action_order", "Action order must run from one with no gap or repeat.")]
    ranked = [STRENGTH_RANK.get(a.get("strength"), -1) for a in sorted(doc.actions, key=lambda a: int(a["order"]))]
    if any(ranked[i] < ranked[i + 1] for i in range(len(ranked) - 1)):
        return [doc.problem("SCHEMA", "action_order", "Actions must be ordered strongest first.")]
    return []


def _display_names(ctx: RenderContext) -> list[str]:
    return [str(d.get("display_name")).lower() for d in ctx.job.metric_defs.values() if d.get("display_name")]


def vague_nouns(submission: Mapping[str, Any], ctx: RenderContext) -> list[Problem]:
    """§14.4: no vague nouns ("operations", "efficiency", …) without a named item in the same sentence."""
    doc = _Doc(submission, ctx)
    names = _display_names(ctx)
    problems = []
    for s in doc.sentences:
        if s.kind == "heading":
            continue
        words = _words(s.text)
        hits = _has(words, VAGUE_NOUNS)
        if hits and not _phs(s.text) and not any(n and n in words for n in names):
            problems.append(doc.problem("SCHEMA", "vague_noun", f"Name the exact thing instead of "
                                        f"'{hits[0]}'.", s))
    return problems


def labels(submission: Mapping[str, Any], ctx: RenderContext) -> list[Problem]:
    """§14.4: a figure is labelled with its registry display_name ("customer collections" never labels
    trade_type_receipts)."""
    doc = _Doc(submission, ctx)
    problems = []
    for s in doc.sentences:
        if s.kind == "heading":
            continue
        words = re.sub(r"\s+", " ", _words(s.text))
        for ph in _phs(s.text):
            if ph.kind != "m":
                continue
            d = ctx.job.metric_defs.get(ph.id) or ctx.job.metric_defs.get(ph.id.split("[", 1)[0]) or {}
            name = str(d.get("display_name") or "").lower()
            if name and name not in words:
                problems.append(doc.problem("SCHEMA", "wrong_label", f"Label this figure '{d.get('display_name')}' "
                                            "(the registry name).", s, ph.raw))
    return problems


def claims_cover_assertions(submission: Mapping[str, Any], ctx: RenderContext) -> list[Problem]:
    """§14.4: every asserting sentence (a figure placeholder or a direction / comparison word) is in claims."""
    doc = _Doc(submission, ctx)
    claimed = doc.claimed()
    problems = []
    for s in doc.sentences:
        if s.kind == "heading" or s.n in claimed:
            continue
        figures = [ph for ph in _phs(s.text) if ph.kind in FIGURE_KINDS or ph.kind == "x"]
        if figures or _has(_words(s.text), DIRECTION_WORDS):
            problems.append(doc.problem("SCHEMA", "unclaimed_sentence", "This sentence asserts something; list it "
                                        "in claims with its citations.", s))
    return problems


# Quarterly re-check (change request 2026-11-22 A4, A-9, H-9; add-on D-14 D14-4). What changed, never why.
CAUSAL_PHRASES = ("because of our", "because of the work", "thanks to", "as a result of", "caused", "due to our",
                  "our work", "tivor helped", "we helped", "helped you", "because of tivor")


def causal_wording(submission: Mapping[str, Any], ctx: RenderContext) -> list[Problem]:
    """No causal claim about a change (A4): the platform states what changed, never why, and never that Tivor caused
    it. Runs on every section of a re-check job's playbook; the writer's text is held when one appears."""
    if not getattr(ctx.job, "since_last", None):
        return []
    doc = _Doc(submission, ctx)
    return [doc.problem("SCHEMA", "causal_claim", "Say what changed, never why: remove "
                        f"\"{', '.join(hits)}\". The comparison with last time is printed by code in section 1a.", s)
            for s in doc.sentences if (hits := _has(_words(s.text), CAUSAL_PHRASES))]


def comparison_wording(submission: Mapping[str, Any], ctx: RenderContext) -> list[Problem]:
    """H-9: on a re-check job every sentence that states a change (a direction word such as rose, fell, up or down)
    comes from code's templates (section 1a, block 1b); the writer's text that holds one is held."""
    if not getattr(ctx.job, "since_last", None):
        return []
    doc = _Doc(submission, ctx)
    return [doc.problem("SCHEMA", "comparison_in_ai_text", "On a quarterly re-check, changes are stated only by "
                        f"code (section 1a): remove \"{', '.join(hits)}\" or cite the code block instead.", s)
            for s in doc.sentences if (hits := _has(_words(s.text), DIRECTION_WORDS))]


# =============================================================== Task E1: cites, directions, targets ============

_PREFIX = re.compile(r"^([a-z]+):(.*)$")


def _measurable(row: Mapping[str, Any]) -> bool:
    return row.get("status") != "not_measurable" and row.get("value") is not None


def _metric_status(key: str, ctx: RenderContext) -> str:
    """'ok' | 'not_measurable' | 'unknown' for `<id>@<period>` (that period) or a leaf `<id>` (any period)."""
    mid, _, pid = key.partition("@")
    rows = [m for m in ctx.job.model.get("metrics") or [] if m.get("id") == mid and (not pid or m.get("period") == pid)]
    if not rows:
        return "unknown"
    return "ok" if any(_measurable(r) for r in rows) else "not_measurable"


def _is_metric_id(token: str, ctx: RenderContext) -> bool:
    return any(m.get("id") == token for m in ctx.job.model.get("metrics") or [])


def _lost_figures(cites: Iterable[str], ctx: RenderContext) -> list[str]:
    """A finding's own figures that are not measurable now (Q-E1-1, owner 2026-11-25). A finding that also cites what
    is missing (nr:, schema:) says so itself and keeps its cites."""
    cites = [str(c).strip() for c in cites]
    if any(c.startswith(("nr:", "schema:")) for c in cites):
        return []
    return [c for c in cites if c.startswith("m:") and _metric_status(c[2:], ctx) == "not_measurable"]


def cite_problem(cite: str, ctx: RenderContext, scope: CiteScope | None) -> tuple[str, str] | None:
    """(kind, message) when this cite fails the status rule, else None (Q-B3-3 default: a finding served and not
    withdrawn; a metric in the locked model and not not_measurable; a fact active). Prefixes other than m:, f: and
    pj: (t:, x:, nr:, schema:, …) are judged by their own checks, not here."""
    c = str(cite).strip()
    m = _PREFIX.match(c)
    if m and m.group(1) != "m":
        pre, body = m.groups()
        if pre == "f":
            if scope is None or scope.fact_codes is None or body in scope.fact_codes:
                return None
            return "cite_fact_not_active", f"Fact {body} is not an active fact in the client's fact file."
        if pre == "pj":
            return None if _cite_tag(c, ctx) is not None else ("cite_unknown", f"{c} is not a projection output.")
        if pre == "t":                          # Task E1b: a table cite exists in the current model version
            tid, _, pid = body.partition("@")
            table = (ctx.job.model.get("tables") or {}).get(tid)
            if table is None or (pid and pid not in table):
                return "cite_unknown", f"{c} is not a table of the locked model."
            return None
        if pre == "x":                          # Task E1b: a check cite exists in the current model version
            xid, _, pid = body.partition("@")
            if any(x.get("id") == xid and (not pid or x.get("period") == pid)
                   for x in ctx.job.model.get("xtests") or []):
                return None
            return "cite_unknown", f"{c} is not a check of the locked model."
        return None                             # nr: / schema: are judged by absence_claims (ABSENCE_CLAIM_FALSE)
    key = _cite_key(c)
    if "@" in key or (m and m.group(1) == "m"):
        status = _metric_status(key, ctx)
    elif scope is not None and key in scope.finding_ids:
        lost = _lost_figures(scope.finding_cites.get(key, ()), ctx)
        if lost:
            return "cite_finding_not_measurable", (f"Finding {key} rests on {lost[0]}, which is not measurable from "
                                                   "these files, so nothing may rest on it.")
        return None
    elif scope is not None and key in scope.withdrawn_ids:
        return "cite_withdrawn", f"Finding {key} was withdrawn in the review, so nothing may rest on it."
    elif _is_metric_id(key, ctx):
        status = _metric_status(key, ctx)
    elif scope is None:
        return None
    else:
        return "cite_unknown", f"{key} is not a finding you were served, a metric or a fact."
    if status == "unknown":
        return "cite_unknown", f"{c} is not in the locked model."
    if status == "not_measurable":
        return "cite_not_measurable", f"{c} is not measurable from these files, so it proves nothing."
    return None


def cite_validity(submission: Mapping[str, Any], ctx: RenderContext, scope: CiteScope | None = None) -> list[Problem]:
    """§14.4 first bullet, §6.8 rule 1: every claim cite exists in the current model version or the served inputs
    and has sufficient status; refused, never dropped (reason: writer_rules reasons.claim_cite)."""
    doc = _Doc(submission, ctx)
    problems = []
    for c in doc.claims:
        s = doc.sentence(c.get("sentence_ref"))
        for cite in c.get("cites") or []:
            bad = cite_problem(cite, ctx, scope)
            if bad:
                problems.append(doc.problem(_reason("claim_cite"), bad[0], f"Claim {c.get('claim_id')}: {bad[1]}",
                                            s, str(cite)))
    return problems


def _pkind(period: str) -> str:
    return "quarter" if "Q" in period else "month" if period.startswith("M") else "year"


def _period_end(period: str, ctx: RenderContext):
    from pg.core import periods
    try:
        return periods.resolve(ctx.job.calendar, period)[1]
    except (ValueError, KeyError, TypeError):
        return None


def _value(mid: str, period: str, ctx: RenderContext) -> Decimal | None:
    row = next((m for m in ctx.job.model.get("metrics") or [] if m.get("id") == mid and m.get("period") == period),
               None)
    if row is None or not _measurable(row):
        return None
    try:
        return Decimal(str(row["value"]))
    except (InvalidOperation, TypeError):
        return None


def _sentence_figures(doc: _Doc, s: S.Sentence, scope: CiteScope | None) -> list[tuple[str, str]]:
    """(metric id, period) the sentence rests on, in order: its own figure placeholders, then its claims' metric
    cites, then the metric cites of findings its claims cite."""
    out: list[tuple[str, str]] = []

    def add(key: str) -> None:
        mid, _, pid = _cite_key(key).partition("@")
        if pid and (mid, pid) not in out:
            out.append((mid, pid))

    # Task E1c: in the order the sentence names them, "from …" first and "to …" last ("fell to X from Y" = Y → X);
    # figures with neither word keep their text order.
    def rank(ph) -> tuple[int, int]:
        before = _words(s.text[:ph.start]).split()[-1:] or [""]
        return ({"from": 0, "to": 2}.get(before[0], 1), ph.start)

    for ph in sorted(_phs(s.text), key=rank):
        if ph.kind == "m" and ph.period:
            add(f"{ph.id}@{ph.period}")
    cites = [str(c) for cl in doc.claimed().get(s.n, []) for c in cl.get("cites") or []]
    for c in cites:
        if "@" in c and not (_PREFIX.match(c) and not c.startswith("m:")):
            add(c)
    for c in cites:
        for fc in (scope.finding_cites.get(c, ()) if scope else ()):
            if "@" in fc:
                add(str(fc))
    return out


MIXED = "mixed"      # _direction_ok: the cited periods are of different kinds (a year against a quarter)
# a sentence that opens on "Whether …" and says it is not known / cannot be told / cannot be shown or settled
_UNKNOWN_DIRECTION = re.compile(r"^\W*whether\b[^.;:]*\b(?:is|are|was|were)\s+not\s+known\b|^\W*whether\b[^.;:]*"
                                r"\bcan(?:not|'t)\s+be\s+(?:known|told|shown|settled|seen)\b", re.IGNORECASE)


def _moved(group: str, first: Decimal, last: Decimal) -> bool | None:
    """up / down between two values; equal values follow writer_rules `equal_values` (default `mismatch`)."""
    if first == last:
        return False if writer_rules().get("equal_values", "mismatch") == "mismatch" else None
    return last > first if group == "up" else last < first


def _direction_ok(group: str, figures: list[tuple[str, str]], ctx: RenderContext) -> bool | None | str:
    """True / False when the numbers prove / contradict the word; None when they cannot tell (unproven); MIXED when
    an up/down word compares periods of different kinds (Task E1b: only periods of the same kind are compared)."""
    valued = [(mid, pid, _value(mid, pid, ctx)) for mid, pid in figures]
    valued = [(mid, pid, v) for mid, pid, v in valued if v is not None]
    if group in ("up", "down"):
        mixed = False
        for mid in dict.fromkeys(x[0] for x in valued):
            cited = [(pid, v) for m_, pid, v in valued if m_ == mid]
            for kind in dict.fromkeys(_pkind(pid) for pid, _ in cited):
                pts = [(pid, v) for pid, v in cited if _pkind(pid) == kind]     # in the order the sentence names them
                if len({pid for pid, _ in pts}) >= 2:
                    return _moved(group, pts[0][1], pts[-1][1])
            if len({_pkind(pid) for pid, _ in cited}) > 1:
                mixed = True
        if mixed:
            return MIXED
        if len(valued) >= 2:
            if _pkind(valued[0][1]) != _pkind(valued[1][1]):
                return MIXED
            return _moved(group, valued[0][2], valued[1][2])
        return None
    if group in ("more", "less"):
        if len(valued) < 2:
            return None
        a, b = valued[0][2], valued[1][2]
        return a > b if group == "more" else a < b
    if group in ("highest", "lowest"):
        for mid in dict.fromkeys(x[0] for x in valued):
            cited = [(e, pid) for m_, pid, _ in valued if m_ == mid and (e := _period_end(pid, ctx)) is not None]
            if not cited:
                continue
            latest = max(cited)[1]
            same = [m for m in ctx.job.model.get("metrics") or [] if m.get("id") == mid and _measurable(m)
                    and _pkind(m["period"]) == _pkind(latest)]
            if len(same) < 2:
                return None
            vals = [Decimal(str(m["value"])) for m in same]
            mine = _value(mid, latest, ctx)
            others = [v for m, v in zip(same, vals) if m["period"] != latest]
            return all(mine > v for v in others) if group == "highest" else all(mine < v for v in others)
        return None
    return None


def directions(submission: Mapping[str, Any], ctx: RenderContext, scope: CiteScope | None = None) -> list[Problem]:
    """§14.3: a direction or comparison word sits in a claim citing the metrics that prove it, and the direction
    matches those numbers (word groups and reason: registry/writer_rules.yaml). Headings the writer types are checked
    the same way (owner answer W2-Q1, 2026-11-26): a heading that gives a direction cites its figures, in the heading
    or through a claim on it, or is refused."""
    doc = _Doc(submission, ctx)
    groups = writer_rules()["direction_words"]
    problems = []
    for s in doc.sentences:
        words = _words(s.text)
        hit = [g for g, terms in groups.items() if _has(words, terms)]
        if not hit:
            continue
        # D184: "Whether profit fell is not known …" states no direction, it says the direction is unknown
        # (J-2026-41D95A 2026-12-08, section 9 refused as direction_unproven)
        if _UNKNOWN_DIRECTION.search(s.text):
            continue
        figures = _sentence_figures(doc, s, scope)
        if not figures:
            problems.append(doc.problem(_reason("direction"), "direction_unproven", "This sentence compares or gives "
                                        "a direction; cite the figures that prove it.", s))
            continue
        if len(hit) > 1 or hit[0] == "proof_only":
            continue
        ok = _direction_ok(hit[0], figures, ctx)
        if ok == MIXED:
            if writer_rules().get("mixed_period_kinds", "refuse") == "refuse":
                problems.append(doc.problem(_reason("direction"), "direction_mixed_periods", "This sentence compares "
                                            "periods of different kinds (for example a year and a quarter); compare "
                                            "periods of the same kind.", s))
            continue
        if ok is None:
            problems.append(doc.problem(_reason("direction"), "direction_unproven", "The figures this sentence cites "
                                        "cannot show the direction it states; cite both figures being compared.",
                                        s))
        elif not ok:
            problems.append(doc.problem(_reason("direction"), "direction_contradicts", "The direction in this "
                                        "sentence does not match the figures it cites.", s))
    return problems


def section9_targets(submission: Mapping[str, Any], ctx: RenderContext) -> list[Problem]:
    """§17.1 section 9 (Q-B3-1 default): the figure nearest a target word comes from {{tg:…}} or
    {{block:target_and_date:…}}, because targets are computed by code."""
    rule = writer_rules()["target_rule"]
    if ctx.section_id not in rule["sections"]:
        return []
    doc = _Doc(submission, ctx)
    word = re.compile(r"(?<![A-Za-z_])(?:" + "|".join(re.escape(w) for w in rule["words"]) + r")(?![A-Za-z_])",
                      re.IGNORECASE)
    problems = []
    for s in doc.sentences:
        phs = [ph for ph in _phs(s.text) if ph.kind in FIGURE_KINDS or ph.kind == "block"]
        masked = _PH.sub(lambda m: " " * len(m.group(0)), s.text)
        for w in word.finditer(masked):
            if not phs:
                break
            near = min(phs, key=lambda ph: min(abs(ph.start - w.end()), abs(w.start() - ph.end)))
            if near.kind == "tg" or (near.kind == "block" and near.body.startswith("target_and_date")):
                continue
            problems.append(doc.problem(_reason("section9_target"), "target_not_from_code", "A target here must be "
                                        "code's target ({{tg:…}} or the target block), not another figure.", s,
                                        near.raw))
            break
    return problems


def _absence_re() -> "re.Pattern":
    from pg.diagnose.analysis import ABSENCE     # the one absence-wording pattern (step 10 uses the same)
    return ABSENCE


def absence_claims(submission: Mapping[str, Any], ctx: RenderContext, scope: CiteScope | None = None) -> list[Problem]:
    """04 §12.3 (Task E1b): a sentence saying the files cannot show something cites nr:<item_id> or
    schema:<record_type>.<field>; code refuses an nr: item that was received and a schema: field the job's records
    carry, checked against what the job served (scope.not_received / scope.record_schema). Reason ABSENCE_CLAIM_FALSE
    (02 §19.4)."""
    if scope is None:
        return []
    from pg.analysis.step10_data import schema_field_absent

    doc = _Doc(submission, ctx)
    claimed = doc.claimed()
    absence = _absence_re()
    problems = []
    for s in doc.sentences:
        if s.kind == "heading":
            continue
        cites = [str(c).strip() for cl in claimed.get(s.n, []) for c in cl.get("cites") or []]
        absent = [c for c in cites if c.startswith(("nr:", "schema:"))]
        if absence.search(_PH.sub(" ", s.text)) and not absent:
            problems.append(doc.problem("ABSENCE_CLAIM_FALSE", "absence_uncited", "This sentence says the files "
                                        "cannot show something; cite what is missing (nr:<item> or "
                                        "schema:<record type>.<field>).", s))
        for c in absent:
            if c.startswith("nr:"):
                if scope.not_received is not None and c[3:] not in scope.not_received:
                    problems.append(doc.problem("ABSENCE_CLAIM_FALSE", "absence_received", f"{c}: that item is not "
                                                "on the job's Not received line (it was received or is unknown).",
                                                s, c))
            elif scope.record_schema is not None:
                ok, why = schema_field_absent(dict(scope.record_schema), c[7:])
                if not ok:
                    problems.append(doc.problem("ABSENCE_CLAIM_FALSE", "absence_field_present", f"{c}: {why}.", s, c))
    return problems


def owner_formula(submission: Mapping[str, Any], ctx: RenderContext) -> list[Problem]:
    """R-103 (Task E2; owner's rule 2026-11-21, writer_rules `owner_formula`): a section citing a profit metric for a
    period also cites the owner's own P/L for that period when it is measurable; where the model flags the two as
    differing for that period, one sentence cites both the owner's P/L and the standard margin."""
    if ctx.family in ("s12_intro", "s12_solution"):
        return []
    rule = writer_rules()["owner_formula"]
    own, std = rule["metric"], rule["standard_metric"]
    profit = set(rule["profit_metrics"])
    doc = _Doc(submission, ctx)
    per_sentence = [(s, {(ph.id, ph.period) for ph in _phs(s.text) if ph.kind == "m"}) for s in doc.sentences]
    cited = set().union(*(c for _, c in per_sentence)) if per_sentence else set()
    flagged = {c.get("period") for c in ctx.job.model.get("caveats") or [] if c.get("kind") == rule["conflict_caveat"]}
    problems: list[Problem] = []
    for period in sorted({p for mid, p in cited if mid in profit and p}):
        first = next(s for s, c in per_sentence if any(mid in profit and p == period for mid, p in c))
        if _metric_status(f"{own}@{period}", ctx) != "ok":
            continue
        if (own, period) not in cited:
            problems.append(doc.problem(_reason("owner_formula"), "owner_formula_missing",
                                        f"This section discusses profit for {period} but leaves out the owner's own "
                                        f"P/L: cite {{{{m:{own}@{period}}}}} (R-103).", first))
        elif period in flagged and not any({(own, period), (std, period)} <= c for _, c in per_sentence):
            problems.append(doc.problem(_reason("owner_formula"), "owner_formula_conflict_unstated",
                                        f"The owner's own P/L differs from the standard margin for {period}: one "
                                        f"sentence must show both {{{{m:{own}@{period}}}}} and "
                                        f"{{{{m:{std}@{period}}}}} (R-103).", first))
    return problems


# §17 plain English: a business term is explained the first time it is used, in the same sentence (in brackets,
# after a dash or a comma, or with "means", "is", "which", "where"). The list grows as reviews find new terms.
GLOSSARY = ("packing credit", "related party", "related-party", "sanction letter", "working capital", "ebitda",
            "overdraft", "cash credit", "letter of credit", "bill discounting", "debtor days", "creditor days",
            "inventory days", "gross margin", "contribution margin", "drawing power", "fcl", "incoterm", "fob", "cif",
            "realisation", "realization", "forex", "hedging", "forward contract")
_EXPLAINED = re.compile(r"\(|[—–-]\s|,\s|\b(?:means|meaning|is|are|which|where|that is|i\.e\.)\b", re.IGNORECASE)


def explain_terms(submission: Mapping[str, Any], ctx: RenderContext) -> list[Problem]:
    """§17: each business term is explained the first time a section uses it, in that sentence."""
    doc = _Doc(submission, ctx)
    seen: set[str] = set()
    problems = []
    for s in doc.sentences:
        if s.kind == "heading":
            continue
        low = _words(s.text)
        for term in GLOSSARY:
            if term in seen or not re.search(rf"\b{re.escape(term)}\b", low):
                continue
            seen.add(term)
            after = s.text[low.find(term) + len(term):]
            if not _EXPLAINED.search(after[:80]):
                problems.append(doc.problem("SCHEMA", "term_unexplained", f"Explain '{term}' in plain words the "
                                            "first time you use it (e.g. in brackets right after it).", s))
    return problems


def plain_metric_names(submission: Mapping[str, Any], ctx: RenderContext) -> list[Problem]:
    """§17 plain English: a metric's registry name pasted mid-sentence with its capitals ("the Money in (bank)
    was") reads as a label, not a sentence. Mid-sentence, write it in ordinary words, lower case."""
    doc = _Doc(submission, ctx)
    names = [str(d["display_name"]) for d in ctx.job.metric_defs.values()
             if d.get("display_name") and str(d["display_name"])[:1].isupper() and " " in str(d["display_name"])]
    problems = []
    for s in doc.sentences:
        if s.kind in ("heading", "row"):
            continue
        for name in names:
            i = s.text.find(name)
            # only list and emphasis markers before it ("- ", "1. ", "**"): the name opens the sentence, so its
            # capital is ordinary (J-2026-41D95A 2026-12-05: "- Money to the related party was …" was refused)
            # D182: a leading bold label ("**Why:** ", "Proof: ") also opens the sentence (2026-12-08: section 9
            # "**Why:** Money to the related party was …" was refused)
            if i > 0 and not re.fullmatch(r"[\s\-*+>#\d.)]*(\*\*[A-Z][^*:\n]{0,30}:\*\*\s*|[A-Z][A-Za-z ]{0,30}:\s+)?",
                                          s.text[:i]):
                problems.append(doc.problem("SCHEMA", "metric_name_pasted", f"'{name}' is a metric's label; write it "
                                            "in plain words in the sentence (lower case).", s))
                break
    return problems


def run_all(submission: Mapping[str, Any], ctx: RenderContext, *, carried: Mapping[str, CarriedRecommendation],
            open_reading_cites: Iterable[str] = (), extra_headline_refs: Iterable[str] = (),
            cite_scope: CiteScope | None = None) -> list[Problem]:
    """Every §14.4 / §17.1a code check for one section, in a fixed order."""
    opened = list(open_reading_cites)
    return (assumption_in_headline(submission, ctx, extra_headline_refs) + internal_ids(submission, ctx)
            + tag_lint(submission, ctx) + open_reading_as_fact(submission, ctx, opened)
            + no_selling(submission, ctx) + section12_story(submission, ctx) + section12_wording(submission, ctx)
            + actions(submission, ctx, carried) + vague_nouns(submission, ctx) + labels(submission, ctx)
            + claims_cover_assertions(submission, ctx) + cite_validity(submission, ctx, cite_scope)
            + directions(submission, ctx, cite_scope) + section9_targets(submission, ctx)
            + absence_claims(submission, ctx, cite_scope) + owner_formula(submission, ctx)
            + explain_terms(submission, ctx) + plain_metric_names(submission, ctx)
            + causal_wording(submission, ctx) + comparison_wording(submission, ctx))


__all__ = ["CarriedRecommendation", "CiteScope", "writer_rules", "cite_problem", "cite_validity", "absence_claims",
           "directions", "section9_targets", "assumption_in_headline", "internal_ids", "tag_lint", "open_reading_as_fact",
           "no_selling", "section12_story", "section12_wording", "actions", "vague_nouns", "labels",
           "claims_cover_assertions", "owner_formula", "run_all", "section_family"]
