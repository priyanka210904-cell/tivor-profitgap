"""Sentence counting for `sentence_ref` / `*_sentence_ref` = `markdown_with_placeholders:<n>` (04-PIPELINE.md §6.7
"Sentence counting", E2E F4, PD-25; test U-RND-12). The one counter code and the briefs use:

- count in reading order, from one;
- a heading, a list item and a table row each count as one sentence;
- a list item or table cell with more than one sentence counts each (a row is one sentence plus one for every
  extra sentence in any of its cells);
- a `{{t:…}}` or `{{block:…}}` placeholder standing alone counts as one;
- a table's separator row (|---|) is not a row of text and is not counted.

Placeholders are never split (their dots are inside `{{…}}`). Choices where §6.7 is silent (default — owner can
change): the header row of a table counts as a row; an empty list item counts as one (empty) sentence; "e.g.",
"i.e.", "etc.", "vs." and "approx." never end a sentence; a line that is not a list item, heading or row continues the
paragraph or list item above it; a sentence ends at ". ", "! " or "? " (also before a closing quote or bracket).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_PH = re.compile(r"\{\{[^{}\n]*\}\}")
_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+|^\s*[-*+]\s*$")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s")
_ROW = re.compile(r"^\s*\|")
_SEPARATOR = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")
_ALONE = re.compile(r"^\s*\{\{(?:t|block):[^{}\n]*\}\}\s*$")
_ABBREV = re.compile(r"\b(?:e\.g|i\.e|etc|vs|approx)\.$", re.IGNORECASE)
_END = re.compile(r"[.!?][\"'”’)\]]*(?=\s+|$)")


@dataclass(frozen=True)
class Sentence:
    n: int
    text: str          # the sentence as written (a list item keeps its marker on its first sentence)
    kind: str          # heading | paragraph | item | row | block
    line: int          # 1-based line of the block it belongs to
    block: int         # index of the block (paragraph, list item, row, heading) it belongs to


def _mask(text: str) -> str:
    return _PH.sub(lambda m: "\x00" * len(m.group(0)), text)


def split_text(text: str) -> list[str]:
    """Split running text into sentences, never inside a placeholder."""
    text = text.strip()
    if not text:
        return [""]
    masked = _mask(text)
    out, start = [], 0
    for m in _END.finditer(masked):
        end = m.end()
        if _ABBREV.search(masked[start:end]):
            continue
        piece = text[start:end].strip()
        if piece:
            out.append(piece)
        start = end
    rest = text[start:].strip()
    if rest:
        out.append(rest)
    return out or [""]


def _blocks(markdown: str) -> list[tuple[str, str, int]]:
    """(kind, text, line) for every block in reading order."""
    blocks: list[list] = []
    current = None
    for i, raw in enumerate((markdown or "").splitlines(), start=1):
        line = raw.rstrip()
        if not line.strip():
            current = None
            continue
        if _HEADING.match(line):
            blocks.append(["heading", line.strip(), i])
            current = None
        elif _ROW.match(line):
            if not _SEPARATOR.match(line):
                blocks.append(["row", line.strip(), i])
            current = None
        elif _ITEM.match(line):
            current = ["item", line.strip(), i]
            blocks.append(current)
        elif _ALONE.match(line) and current is None:
            blocks.append(["block", line.strip(), i])
        elif current is not None and current[0] in ("paragraph", "item"):
            current[1] += " " + line.strip()
        else:
            current = ["paragraph", line.strip(), i]
            blocks.append(current)
    return [(k, t, ln) for k, t, ln in blocks]


def _row_sentences(row: str) -> list[str]:
    cells = [c.strip() for c in row.strip().strip("|").split("|")]
    extra = sum(max(len(split_text(c)) - 1, 0) for c in cells if c)
    return [row] + [row] * extra


def split(markdown: str) -> list[Sentence]:
    """Every sentence of a section's markdown, numbered as `markdown_with_placeholders:<n>` counts them."""
    out: list[Sentence] = []
    for b, (kind, text, line) in enumerate(_blocks(markdown)):
        if kind in ("heading", "block"):
            parts = [text]
        elif kind == "row":
            parts = _row_sentences(text)
        elif kind == "item":
            body = _ITEM.sub("", text, count=1)
            marker = text[:len(text) - len(body)] if body else text
            pieces = split_text(body)
            parts = [marker + pieces[0]] + pieces[1:] if body else [text]
        else:
            parts = split_text(text)
        for p in parts:
            out.append(Sentence(len(out) + 1, p, kind, line, b))
    return out


def ref_number(ref: str) -> int | None:
    """`markdown_with_placeholders:<n>` -> n (None if the ref is not in that form)."""
    m = re.fullmatch(r"markdown_with_placeholders:([1-9][0-9]{0,3})", ref or "")
    return int(m.group(1)) if m else None


def strip_markup(sentence: str) -> str:
    """The words of a sentence without its list marker, heading hashes, bold or table pipes (for word checks)."""
    s = _ITEM.sub("", sentence, count=1)
    s = re.sub(r"^\s{0,3}#{1,6}\s+", "", s)
    s = s.replace("**", "").replace("__", "")
    return s.strip().strip("|").strip()
