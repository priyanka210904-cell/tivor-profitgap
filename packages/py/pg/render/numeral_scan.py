"""The numeral scan: 04-PIPELINE.md §14.3, the ONLY definition (CLAUDE.md N2, §9.2 item 80). 04 §14.3 rule 5 names
this module as the fixed place of the regexes and the exception list; test U-RND-02 runs them.

    hits = scan(text, inputs_text=..., quote_corpus=[...], context="prose")
    hits == []   -> clean; otherwise every hit says what (`rule`, `token`) and where (`start`, `line`, `column`)

The four steps, in the spec's order, on one character mask (offsets always point into the original text):

1. Remove every placeholder `{{<kind>:…}}` of the §14.2 grammar (including the forecast and Live kinds of chapters
   15 and 16), every fixed text code inserted (`fixed_texts`, e.g. the best-practice sentence of registry/copy.yaml),
   and every QUOTED span copied byte for byte from the quote corpus (the frozen records' printed strings, the locked
   model's display strings, the fact file's quoted client statements). The caller builds the corpus; earlier AI
   submissions (analysis, red team, replies, drafts) are never in it, so a number an AI typed earlier never passes
   as a quote (U-RND-06).
2. Remove the allow-list tokens, by the exact regexes of §14.3 (anchored on word boundaries). Locators, voucher
   references, ids and dates are removed only when the same token also appears in `inputs_text`.
3. Any remaining Unicode digit (\\p{Nd}; Python's `\\d` on str) -> hit `digit`.
4. Number words -> hit `number_word`, with the exact case-insensitive regex of §14.3 and its exception phrases removed
   first. Two exceptions depend on where the text is: "the last three years" (step-0 checklist email only) and "two
   versions", "two formats", "second version" (step-0 checklist email and the fixed copy of registry/copy.yaml only).

Choices this module makes where §14.3 is open (default — owner can change; listed in the step-12 report):
- A `{{…}}` whose kind is not in the §14.2 grammar is NOT removed (its digits then fail): only real placeholders go.
- Quoted span = text between "…", “…” or ‘…’ on one line. It passes when it equals a corpus entry, or is a part of one
  that starts and ends on word boundaries and contains a letter (so a bare number passes only as a whole printed or
  display string, never as a fragment of a longer one).
- "first quarter" … "fourth quarter" followed by a period placeholder: the placeholder may follow directly or after
  "of" ("the first quarter of {{m:…@FY2025Q1}}").
- Week ids (`W2026-46`) are allowed only with `live=True` (chapter 16 §11.5: Live only).
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Iterable

from pg.core import grammar

REASON = "NUMERAL_SCAN"
CONTEXTS = ("prose", "step0_email", "registry_copy")

# --- step 1: placeholders (04 §14.2; chapters 15 §7.9 and 16 §11.6) ----------------------------------------------
# The kinds and the token come from the generated config/placeholder_grammar.v1.json (02 §12.1), never a coded list:
# the token's kind group is narrowed to the known kinds, so an unknown {{zz:…}} is not removed and its digits are caught.
PLACEHOLDER_KINDS = tuple(grammar.placeholder()["kinds"])
PLACEHOLDER_RE = re.compile(grammar.placeholder()["token"].replace(
    "([a-z]+)", "(?:" + "|".join(sorted(PLACEHOLDER_KINDS, key=lambda k: (-len(k), k))) + ")", 1))
QUOTE_RES = (re.compile(r'"([^"\n]+)"'), re.compile(r"“([^”\n]+)”"), re.compile(r"‘([^’\n]+)’"))

# --- step 2: the allow-list (exact regexes of §14.3) ---------------------------------------------------------------
_MON = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
# Always allowed: section and list labels, period labels and ids as the bundle spells them (CLAUDE.md §9.3).
# Period ids first, so "FY26-27Q1" leaves "Q1" for the quarter label and "M2026-04" is never read as area "M20".
ALLOW_ALWAYS = (
    re.compile(r"\bFY\d{2}-\d{2}(?!\d)"),
    re.compile(r"\bFY \d{4}(?:-\d{2})?(?!\d)"),
    re.compile(r"\bFY\d{4}(?!\d)"),
    re.compile(r"\bM\d{4}-\d{2}(?!\d)"),
    re.compile(r"§\d+(?:\.\d+)*"),
    re.compile(r"\b(?:Section|Fix|Step|Problem|Area) \d{1,2}\b"),
    re.compile(r"\bM\d{1,2}\b"),
    re.compile(r"\bQ[1-4]\b"),
    re.compile(r"\bYear [1-3]\b"),
)
ALLOW_LIVE = (re.compile(r"\bW\d{4}-\d{2}(?!\d)"),)
# Allowed only when the same token also appears in the inputs: dates, ids, locators and voucher references.
ALLOW_IF_IN_INPUTS = (
    re.compile(r"\b\d{4}-\d{2}-\d{2}(?!\d)"),
    re.compile(r"\b\d{1,2} " + _MON + r" \d{4}(?!\d)"),
    re.compile(r"\b" + _MON + r" \d{4}(?!\d)"),
    re.compile(r"\b(?:F|Q|CL|FND|T|TF|PK|R|D|X)-\d+\b"),
    re.compile(r"\bX-\d{2}\b"),
    re.compile(r"\b(?:Receipt|Payment|Journal|Contra|Sales|Purchase) \d+\b"),
    re.compile(r"\b[A-Z]{1,3}\d{1,7}\b"),
    re.compile(r"\bp\.?\s?\d+\b"),
)

# --- step 3 ---------------------------------------------------------------------------------------------------------
DIGIT_TOKEN_RE = re.compile(r"\S*\d\S*")

# --- step 4: number words (exact regex of §14.3) and the exceptions removed before it ---------------------------------
NUMBER_WORDS_RE = re.compile(
    r"\b(zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|"
    r"sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|"
    r"thousand|million|billion|lakh|lakhs|crore|crores|dozen|percent|per cent|half|halved|double|doubled|"
    r"triple|tripled|twice|thrice)\b", re.IGNORECASE)
FRACTION_RE = re.compile(r"\b(?:third|quarter)s?\b(?=\s+of\b)", re.IGNORECASE)
EXCEPTIONS_ALWAYS = tuple(re.compile(p, re.IGNORECASE) for p in (
    r"\bquarter by quarter\b", r"\bquarter-on-quarter\b", r"\bone of\b", r"\bno one\b", r"\banyone\b",
    r"\bsomeone\b", r"\bone-off\b", r"\bone-time\b"))
# "first quarter" … "fourth quarter" when a period placeholder follows (checked on the original text).
QUARTER_ORDINAL_RE = re.compile(r"\b(?:first|second|third|fourth) quarter\b(?=\s*(?:of\s+)?\{\{)", re.IGNORECASE)
EXCEPTIONS_BY_CONTEXT = {
    "prose": (),
    "step0_email": tuple(re.compile(p, re.IGNORECASE) for p in (
        r"\bthe last three years\b", r"\btwo versions\b", r"\btwo formats\b", r"\bsecond version\b")),
    "registry_copy": tuple(re.compile(p, re.IGNORECASE) for p in (
        r"\btwo versions\b", r"\btwo formats\b", r"\bsecond version\b")),
}


@dataclass(frozen=True)
class ScanHit:
    """One typed number. `rule` is `digit` or `number_word`; offsets are into the scanned text."""
    rule: str
    token: str
    start: int
    end: int
    line: int
    column: int
    reason: str = REASON

    def as_dict(self) -> dict:
        return asdict(self)


class _Mask:
    """The text with removed spans blanked to spaces (same length, newlines kept), so offsets never move."""

    def __init__(self, text: str) -> None:
        self.original = text
        self.chars = list(text)

    @property
    def text(self) -> str:
        return "".join(self.chars)

    def blank(self, start: int, end: int) -> None:
        for i in range(start, end):
            if self.chars[i] != "\n":
                self.chars[i] = " "


def _in_inputs(token: str, inputs_text: str) -> bool:
    return bool(inputs_text) and re.search(r"(?<![0-9A-Za-z])" + re.escape(token) + r"(?![0-9A-Za-z])",
                                           inputs_text) is not None


def _quote_in_corpus(content: str, corpus: list[str]) -> bool:
    if not content.strip():
        return False
    has_letter = any(ch.isalpha() for ch in content)
    pattern = re.compile(r"(?<![0-9A-Za-z])" + re.escape(content) + r"(?![0-9A-Za-z])")
    for entry in corpus:
        if content == entry:
            return True
        if has_letter and pattern.search(entry):
            return True
    return False


def _where(text: str, start: int) -> tuple[int, int]:
    line = text.count("\n", 0, start) + 1
    column = start - (text.rfind("\n", 0, start) + 1) + 1
    return line, column


def scan(text: str, *, inputs_text: str = "", quote_corpus: Iterable[str] = (), context: str = "prose",
         fixed_texts: Iterable[str] = (), live: bool = False) -> list[ScanHit]:
    """Run the §14.3 numeral scan over one piece of AI-written text. Returns the hits in text order ([] = clean).

    inputs_text:  the task's inputs as served (a locator, id or date passes only if it appears here).
    quote_corpus: the job's quote corpus: frozen records' printed strings, the locked model's display strings, the
                  fact file's quoted client statements. Never earlier AI submissions.
    context:      "prose" (every AI prose submission), "step0_email" (the step-0 checklist email) or
                  "registry_copy" (the fixed copy of registry/copy.yaml).
    fixed_texts:  exact fixed texts code inserted (removed before the scan like a placeholder).
    live:         True only for Tivor Live text (week ids allowed).
    """
    if context not in CONTEXTS:
        raise ValueError(f"context must be one of {CONTEXTS}, got {context!r}")
    text = text or ""
    mask = _Mask(text)
    corpus = [c for c in quote_corpus if c]

    # step 4's placeholder-dependent exception is decided on the original text, before placeholders are blanked
    quarter_spans = [m.span() for m in QUARTER_ORDINAL_RE.finditer(text)]

    # step 1: placeholders, fixed texts, quoted corpus spans
    for m in PLACEHOLDER_RE.finditer(text):
        mask.blank(*m.span())
    for fixed in fixed_texts:
        if fixed:
            for m in re.finditer(re.escape(fixed), text, re.IGNORECASE):   # "the three largest …" mid-sentence
                mask.blank(*m.span())
    for rx in QUOTE_RES:
        for m in rx.finditer(mask.text):
            if _quote_in_corpus(m.group(1), corpus):
                mask.blank(*m.span())

    # step 2: allow-list
    for rx in ALLOW_ALWAYS + (ALLOW_LIVE if live else ()):
        for m in rx.finditer(mask.text):
            mask.blank(*m.span())
    for rx in ALLOW_IF_IN_INPUTS:
        for m in rx.finditer(mask.text):
            if _in_inputs(m.group(0), inputs_text):
                mask.blank(*m.span())

    hits: list[ScanHit] = []
    # step 3: any digit left
    masked = mask.text
    for m in DIGIT_TOKEN_RE.finditer(masked):
        line, col = _where(text, m.start())
        hits.append(ScanHit("digit", m.group(0), m.start(), m.end(), line, col))

    # step 4: number words, exceptions removed first
    for start, end in quarter_spans:
        mask.blank(start, end)
    for rx in EXCEPTIONS_ALWAYS + EXCEPTIONS_BY_CONTEXT[context]:
        for m in rx.finditer(mask.text):
            mask.blank(*m.span())
    masked = mask.text
    for rx in (NUMBER_WORDS_RE, FRACTION_RE):
        for m in rx.finditer(masked):
            line, col = _where(text, m.start())
            hits.append(ScanHit("number_word", text[m.start():m.end()], m.start(), m.end(), line, col))
    hits.sort(key=lambda h: (h.start, h.rule))
    return hits


def tokens(hits: Iterable[ScanHit]) -> list[str]:
    """The typed tokens, for a short error message ("typed numbers: 12%, doubled")."""
    return [h.token for h in hits]
