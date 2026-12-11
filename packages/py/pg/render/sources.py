"""Provenance links (`{{src:…}}`), the playbook's Sources list and the quote corpus (Task C, 2026-11-20; 04 §14.2,
§14.3 step 1, §14.5 "provenance anchors resolve to the cited locator; a link to any other cell fails"; 06 U-RND-06,
U-RND-07).

    links, entries = SR.build(records)     # records: [{"file_id", "file_name", "locator"}] from the frozen store
    links   {"Sales!G50": "#src-…"}         the place as the writer cites it -> the in-document anchor
    entries {"src-…": "Sales register.xlsx · Sales!G50"}   the Sources list entry each anchor points at
    SR.sources_markdown(text, entries, copy)  the Sources list for the anchors a filled text links to
    SR.anchor_problems(text)               U-RND-07: every [place](#src-…) link lands on the entry of that place
    SR.quote_corpus(printed=, model=, statements=)   04 §14.3 step 1

Owner's answer of 2026-11-20: an in-document anchor into a short Sources list at the end of the playbook (file name ·
page/line or sheet!cell). The anchor is built from the file and the place, letters only (so it is never read as an
account number or a typed figure). The place's wording is copy.yaml `source_place_*` (draft wording). A place printed
in two files gets no plain link: citing it as `{{src:<place>}}` is refused (`unknown_id`), never resolved to one of
them by guess. Owner's answer of 2026-11-23 (D129): `{{src:<file_id>:<place>}}` names the file, so every place has a
link under the key "<file_id>:<place>"; its link text and Sources entry are the same as the plain form's. Pure.
"""

from __future__ import annotations

import hashlib
import re
from functools import lru_cache
from typing import Any, Iterable, Mapping

from pg.core import grammar
from pg.core.registry import load_yaml

ANCHOR_PREFIX = "src-"
LINK_RE = re.compile(r"\[([^\]\n]+)\]\(#(src-[a-z]+)\)")
ENTRY_RE = re.compile(r"\[([^\]\n]+)\]\{#(src-[a-z]+)\}")


def _copy() -> Mapping[str, str]:
    return load_yaml("copy.yaml")


def _slots(text: str, **slots: Any) -> str:
    for k, v in slots.items():
        text = text.replace(f"‹{k}›", str(v))
    return text


def place_text(locator: Mapping[str, Any] | None, copy: Mapping[str, str] | None = None) -> str | None:
    """How a place in a file is printed and cited: sheet!cell, page and line, or line and field. None when the
    locator names no place a reader can open (no link is made)."""
    c = copy or _copy()
    loc = dict(locator or {})
    if loc.get("sheet") and loc.get("cell"):
        return _slots(c["source_place_cell"], sheet=loc["sheet"], cell=loc["cell"])
    if loc.get("page") is not None and loc.get("line") is not None:
        return _slots(c["source_place_page_line"], page=loc["page"], line=loc["line"])
    if loc.get("page") is not None:
        return _slots(c["source_place_page"], page=loc["page"])
    if loc.get("line") is not None and loc.get("field") is not None:
        return _slots(c["source_place_line_field"], line=loc["line"], field=loc["field"])
    if loc.get("line") is not None:
        return _slots(c["source_place_line"], line=loc["line"])
    return None


def anchor(file_id: str, place: str) -> str:
    digest = hashlib.sha256(f"{file_id}\n{place}".encode("utf-8")).digest()
    return ANCHOR_PREFIX + "".join(chr(97 + b % 26) for b in digest[:12])


def build(records: Iterable[Mapping[str, Any]], copy: Mapping[str, str] | None = None
          ) -> tuple[dict[str, str], dict[str, str]]:
    c = copy or _copy()
    files_of: dict[str, set[str]] = {}
    name_of: dict[str, str] = {}
    for r in records:
        place = place_text(r.get("locator"), c)
        if place is None:
            continue
        files_of.setdefault(place, set()).add(str(r["file_id"]))
        name_of[str(r["file_id"])] = str(r.get("file_name") or r["file_id"])
    links: dict[str, str] = {}
    entries: dict[str, str] = {}
    for place, files in sorted(files_of.items()):
        for fid in sorted(files):
            a = anchor(fid, place)
            links[f"{fid}:{place}"] = f"#{a}"            # the file-carrying form: every place (D129, 2026-11-23)
            entries[a] = _slots(c["source_entry"], file=name_of[fid], place=place)
        if len(files) == 1:
            links[place] = links[f"{next(iter(files))}:{place}"]   # the plain form: only a place in one file
    return links, entries


@lru_cache(maxsize=1)
def _src_body() -> "re.Pattern[str]":
    return re.compile(grammar.placeholder()["kinds"]["src"]["body"])


def src_placeholder(file_id: Any, locator: Mapping[str, Any] | None, copy: Mapping[str, str] | None = None
                    ) -> str | None:
    """The exact `{{src:<file_id>:<place>}}` for one place in one file, built with the same `place_text` the Sources
    list uses (gap 2, owner 2026-11-23). None when the locator names no place a reader can open, or the file id and
    place do not read back exactly through the src grammar: then no placeholder is served."""
    place = place_text(locator, copy)
    if place is None or file_id is None:
        return None
    m = _src_body().fullmatch(f"{file_id}:{place}")
    if m is None or m.group("file") != str(file_id) or m.group("id") != place:
        return None
    return "{{src:" + f"{file_id}:{place}" + "}}"


def proof_sources(places: Iterable[Mapping[str, Any]], copy: Mapping[str, str] | None = None
                  ) -> dict[str, str | None]:
    """record_id -> the `{{src:<file_id>:<place>}}` the writer is served for a proof that cites that record, or None
    when the record has no usable place (left out of the writer's inputs and listed for sign-off)."""
    c = copy or _copy()
    return {str(p["record_id"]): src_placeholder(p.get("file_id"), p.get("locator"), c)
            for p in places if p.get("record_id")}


def linked_anchors(text: str) -> list[str]:
    return list(dict.fromkeys(m.group(2) for m in LINK_RE.finditer(text or "")))


def sources_markdown(text: str, entries: Mapping[str, str], copy: Mapping[str, str]) -> str:
    """The Sources list for the anchors `text` links to, in first-use order ("" when it links to none)."""
    used = [a for a in linked_anchors(text) if a in entries]
    if not used:
        return ""
    return f"## {copy['sources_heading']}\n\n" + "\n".join(f"- [{entries[a]}]{{#{a}}}" for a in used)


def anchor_problems(text: str) -> list[str]:
    """U-RND-07: a provenance link whose anchor has no Sources entry, or whose entry is for another place."""
    entries = {m.group(2): m.group(1) for m in ENTRY_RE.finditer(text or "")}
    sep = _slots(_copy()["source_entry"], file="", place="")
    out = []
    for m in LINK_RE.finditer(text or ""):
        place, a = m.group(1), m.group(2)
        entry = entries.get(a)
        if entry is None:
            out.append(f"the link to {place} goes to no source entry")
        elif entry.rsplit(sep, 1)[-1] != place:
            out.append(f"the link to {place} goes to the entry of another place ({entry.rsplit(sep, 1)[-1]})")
    return out


def quote_corpus(*, printed: Iterable[str], model: Mapping[str, Any], statements: Iterable[str]) -> list[str]:
    """04 §14.3 step 1: the frozen records' printed strings, the locked model's display strings and the fact file's
    quoted client statements. Never an AI submission (analysis, red team, replies, drafts)."""
    out = [str(p) for p in printed if p]
    for m in model.get("metrics") or []:
        out += [str(m[k]) for k in ("display", "displayShort") if m.get(k)]
    out += [str(s) for s in statements if s]
    return list(dict.fromkeys(out))
