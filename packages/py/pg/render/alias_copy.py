"""The aliased copy of the playbook that step 13's visual tester looks at (owner, 2026-11-25; D147).

02 §14.2: AI tasks of steps 9 to 13 see aliases. 04 §15: the visual tester looks at every PDF page. So step 12 renders
the same playbook a second time, through the same code, with only the names swapped. The client never gets this copy
and no code check reads it in place of the delivered files.

    job, swaps = aliased(delivered_job, ai_job, {file_id: file name}, client_name)
    differs(delivered_text, copy_text, swaps)     # anything but the swapped names is different
    printed(text, names)                          # is one of these names in the text (whole words, any case)

Swapped: a party's printed name (a category label printed in place of a name stays as it is), file names and the
client's name on the cover. Pure.
"""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Iterable, Mapping

CLIENT = "The client"                       # the cover of the copy; internal, never delivered


def _letters(n: int) -> str:
    out = ""
    n += 26                                 # two letters or more, no digit (§9.2 item 77)
    while n >= 0:
        out, n = chr(65 + n % 26) + out, n // 26 - 1
    return out


def aliased(delivered, ai, files: Mapping[str, str], client_name: str):
    """(the job to render the copy from, [(name in the delivered copy, name in this one)])."""
    from pg.labels.registry import load_labels

    labels = {c.label for c in load_labels().categories.values()}
    parties, swaps = {}, [(client_name, CLIENT)]
    for key, p in delivered.parties.items():
        name = p.get("real_name") or ""
        if name and name not in labels:
            alias = (ai.parties.get(key) or {}).get("pseudonym") or ""    # "": the render refuses it, no copy is made
            swaps.append((name, alias))
            p = dict(p, real_name=alias)
        parties[key] = p
    alias_of = {}
    for n, (fid, name) in enumerate(sorted(files.items())):
        alias_of[fid] = f"File {_letters(n)}"
        swaps.append((name, alias_of[fid]))
    entries = {}
    for anchor, text in ai.source_entries.items():                        # ai mode: the file's id in place of its name
        for fid, alias in alias_of.items():
            text = text.replace(fid, alias)
        entries[anchor] = text
    by_name = {name: alias_of[fid] for fid, name in files.items()}
    content = delivered.content
    if content is not None:
        content = replace(content, file_checks=tuple(
            replace(f, name=by_name.get(f.name, "File") if f.name else f.name) for f in content.file_checks))
    return replace(delivered, parties=parties, source_entries=entries, content=content), [s for s in swaps if all(s)]


def _pattern(names: Iterable[str]) -> "re.Pattern[str] | None":
    body = "|".join(re.escape(n) for n in sorted(set(names), key=lambda n: (-len(n), n)) if n)
    return re.compile(rf"(?<!\w)(?:{body})(?!\w)") if body else None


def differs(delivered: str, copy: str, swaps: Iterable[tuple[str, str]]) -> bool:
    pattern = _pattern(n for pair in swaps for n in pair)
    if pattern is None:
        return delivered != copy
    return pattern.sub("\x00", delivered) != pattern.sub("\x00", copy)


def printed(text: str, names: Iterable[str]) -> bool:
    flat = " ".join((text or "").split())
    pattern = _pattern(" ".join(n.split()) for n in names if n)
    return bool(pattern and re.search(pattern.pattern, flat, re.IGNORECASE))
