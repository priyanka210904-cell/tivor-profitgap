"""Account numbers in step-12 text and rendered output (04 §14.4 "bank account numbers redacted", §15 S-5; 02 §12.2
"account numbers masked"). Task C, 2026-11-20; known numbers first since Task C2.

    RD.find(text, known)    -> [Found(start, end, digits, known)]   account numbers in a text
    RD.mask(text, known)    -> the job's KNOWN account numbers printed as copy.yaml `account_number_masked`
                               (last four characters only), whatever their grouping
    RD.backstop(text, known)-> runs that look like an account number but are not known to the job (not masked)
    RD.problems(md, section_id, known) -> the writer-gate refusals (reason: writer_rules.yaml reasons.account_number)
    RD.output_problems(text, ...)       -> a KNOWN account still printed in full in output: a hard S-5 failure
    RD.signoff_items(text, section_id, known) -> the sign-off "Things to look at" items for unknown runs (Task C3)

1. **Known numbers first** (Task C2): the job's own account numbers (pg.render.load.known_accounts: the frozen
   files' `account` controls) are matched digit for digit, ignoring spaces and dashes between digits
   ("0045 1234 5678", "0045-1234-5678" and "004512345678" are one number), at any length, and masked.
2. **Backstop**: any other run of `min_digits` or more digits (writer_rules.yaml `account_numbers`, default, owner can
   change), with the same grouping rule, is never masked silently. Task C3 (`account_numbers.unknown_run`, default
   `signoff`, owner can change): it is not an S-5 failure; it is listed on the sign-off "Things to look at" list for
   a person to check (`signoff_items`). A mobile number is not an account the job knows, so it is listed, not masked.
A run inside a word, a placeholder or a formatted figure ("3,078,720", "1,250.00") is never an account number.
When the text just before a masked number already ends with the mask's first word ("to account 0045…"), that word is
not printed twice. Pure: no database.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Iterable

from pg.core.registry import load_yaml
from pg.render.problems import Problem

_PH = re.compile(r"\{\{[^{}]*\}\}")
# digits with at most one space or dash between two digits; not glued to a word or to a formatted figure
_RUN = re.compile(r"(?<![\w.,])\d(?:[ \-]?\d)*(?![\w]|[.,]\d)")


@dataclass(frozen=True)
class Found:
    start: int
    end: int
    digits: str
    known: bool


@lru_cache(maxsize=1)
def min_digits() -> int:
    return int(load_yaml("writer_rules.yaml")["account_numbers"]["min_digits"])


@lru_cache(maxsize=1)
def _mask_text() -> str:
    return str(load_yaml("copy.yaml")["account_number_masked"])


def digits_of(text: str) -> str:
    return re.sub(r"\D", "", str(text or ""))


def _known(known: Iterable[str] | None) -> frozenset[str]:
    return frozenset(d for d in (digits_of(k) for k in known or ()) if len(d) >= 4)


def find(text: str, known: Iterable[str] | None = ()) -> list[Found]:
    text = text or ""
    blanked = _PH.sub(lambda m: "\x00" * len(m.group(0)), text)      # placeholders are code's, never an account
    known_set = _known(known)
    out = []
    for m in _RUN.finditer(blanked):
        d = digits_of(m.group(0))
        if d in known_set:
            out.append(Found(m.start(), m.end(), d, True))
        elif len(d) >= min_digits():
            out.append(Found(m.start(), m.end(), d, False))
    return out


def backstop(text: str, known: Iterable[str] | None = ()) -> list[Found]:
    return [f for f in find(text, known) if not f.known]


def masked(digits: str) -> str:
    return _mask_text().replace("‹last4›", digits[-4:])


def mask(text: str, known: Iterable[str] | None = ()) -> str:
    text = text or ""
    hits = [f for f in find(text, known) if f.known]
    if not hits:
        return text
    word = _mask_text().split(" ", 1)[0]
    out, last = [], 0
    for h in hits:
        before = text[last:h.start]
        shown = masked(h.digits)
        if re.search(r"(?i)\b" + re.escape(word) + r"\s+$", before) and shown.lower().startswith(word.lower() + " "):
            shown = shown[len(word) + 1:]
        out += [before, shown]
        last = h.end
    out.append(text[last:])
    return "".join(out)


def _reason() -> str:
    from pg.render.lints import writer_rules

    return writer_rules()["reasons"]["account_number"]


def unknown_run() -> str:
    """writer_rules.yaml `account_numbers.unknown_run`: `signoff` (default) or `refuse` (Task C3)."""
    from pg.render.lints import writer_rules

    value = str(writer_rules()["account_numbers"].get("unknown_run", "signoff"))
    if value not in ("signoff", "refuse"):
        raise ValueError(f"writer_rules.yaml account_numbers.unknown_run: {value!r} is not signoff or refuse")
    return value


def _refused(text: str, known: Iterable[str] | None) -> list[Found]:
    """The hits that fail S-5: every known account; unknown runs only when the setting says `refuse`."""
    return [h for h in find(text, known) if h.known or unknown_run() == "refuse"]


def problems(markdown: str, section_id: str | None, known: Iterable[str] | None = ()) -> list[Problem]:
    """S-5 on the writer's prose: a known account number is refused (the writer writes it as its last four
    characters). An unknown run is refused only when `unknown_run` is `refuse`; by default it goes to sign-off."""
    return [Problem(_reason(), "account_number",
                    "An account number is in the text; account numbers are never printed in full (S-5).",
                    section_id, None, masked(h.digits) if h.known else f"…{h.digits[-4:]}")
            for h in _refused(markdown, known)]


def output_problems(text: str, section_id: str | None, known: Iterable[str] | None = ()) -> list[Problem]:
    """S-5 on rendered output: a known account number still printed in full is a hard failure (masking runs first,
    so this catches a path that skipped it). Unknown runs fail only when `unknown_run` is `refuse`."""
    return [Problem(_reason(), "account_number",
                    ("An account number of this job is printed in full in the output (S-5)." if h.known else
                     "A number that may be an account number is in the output and is not one of the job's known "
                     "accounts, so it was not masked; a person must check it (S-5)."),
                    section_id, None, masked(h.digits) if h.known else f"…{h.digits[-4:]}")
            for h in _refused(text, known)]


def _place(section_id: str | None) -> str:
    copy = load_yaml("copy.yaml")
    sid = str(section_id or "")
    if sid == "panel":
        return str(copy["signoff_place_panel"])
    m = re.match(r"s(\d+)", sid)
    return str(copy["signoff_place_section"]).replace("‹n›", m.group(1) if m else sid)


def signoff_items(text: str, section_id: str | None, known: Iterable[str] | None = ()) -> list[dict]:
    """Task C3: each unknown account-like run, as a sign-off "Things to look at" item (04 §16) under check S-5.
    Only the last four characters are shown. [] when `unknown_run` is `refuse` (those fail S-5 instead)."""
    if unknown_run() != "signoff":
        return []
    words = str(load_yaml("copy.yaml")["account_number_signoff"])
    return [{"group": "final_checks", "check_id": "S-5", "section": section_id,
             "text": words.replace("‹where›", _place(section_id)).replace("‹last4›", h.digits[-4:])}
            for h in backstop(text, known)]
