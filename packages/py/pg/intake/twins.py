"""Step 1, across the files of a job (04 step 1 "Twin pairing" and "Gate: periods cover the scope"):

    pairing = pair(files)      # {"pairs": [(a, b)], "unsure": [(a, [b, c])], "one_version": [ids]}
    missing = gaps(files)      # [{"kind", "account_last4", "month": "2024-03"}]

`files` are the facts step 1 found, one dict per readable file: file_id, format, kind, account_last4,
period_from, period_to (ISO dates). Pure functions: no database, no client value beyond what the facts hold.

Twins (owner decision 2026-10-02): the same records in two different formats. Two files pair when they have the
same kind, the same account (or no account on either), overlapping periods and different formats. A file with two
candidates, or a pair whose periods overlap only in part, is `unsure`: a person says (an intake question). Every
readable file with no twin is `one_version` and gets the "Send the same records as Excel too" item.

Gaps: only the months inside the span the files of one kind and account already cover, for the kinds sent one
file a month (statements). The job's 3-year scope is not stored yet, so months before the first file or after the
last one are not counted here; that check needs the scope period (open: build/PROGRESS.md).
"""

from __future__ import annotations

from datetime import date
from fractions import Fraction

from pg.intake.identify import MONTHLY_KINDS

FULL_OVERLAP = Fraction(9, 10)   # a pair whose periods share less than this part of the shorter one is "unsure"


def _span(f: dict) -> tuple[date, date] | None:
    if not f.get("period_from") or not f.get("period_to"):
        return None
    return date.fromisoformat(f["period_from"]), date.fromisoformat(f["period_to"])


def _overlap(a: dict, b: dict) -> Fraction:
    """The shared part of the two periods, as a part of the shorter one (0 when they do not meet)."""
    sa, sb = _span(a), _span(b)
    if sa is None or sb is None:
        return Fraction(0)
    start, end = max(sa[0], sb[0]), min(sa[1], sb[1])
    if end < start:
        return Fraction(0)
    shorter = min((sa[1] - sa[0]).days, (sb[1] - sb[0]).days) + 1
    return Fraction((end - start).days + 1, shorter)


def _candidates(f: dict, files: list[dict]) -> list[dict]:
    return [g for g in files if g["file_id"] != f["file_id"] and f.get("kind") and g.get("kind") == f["kind"]
            and g.get("account_last4") == f.get("account_last4") and g.get("format") != f.get("format")
            and _overlap(f, g) > 0]


def pair(files: list[dict]) -> dict:
    pairs, unsure, paired, asked = [], [], set(), set()
    for f in sorted(files, key=lambda x: x["file_id"]):
        if f["file_id"] in paired or f["file_id"] in asked:      # one question per group, never one per side
            continue
        cands = [g for g in _candidates(f, files) if g["file_id"] not in paired]
        if len(cands) == 1 and len(_candidates(cands[0], files)) == 1 and _overlap(f, cands[0]) >= FULL_OVERLAP:
            pairs.append((f["file_id"], cands[0]["file_id"]))
            paired |= {f["file_id"], cands[0]["file_id"]}
        elif cands:
            unsure.append((f["file_id"], sorted(g["file_id"] for g in cands)))
            asked |= {f["file_id"], *(g["file_id"] for g in cands)}
    in_question = {f for a, bs in unsure for f in [a, *bs]}
    one_version = sorted(f["file_id"] for f in files if f["file_id"] not in paired and f["file_id"] not in in_question)
    return {"pairs": pairs, "unsure": unsure, "one_version": one_version}


def _months(start: date, end: date) -> list[str]:
    out, y, m = [], start.year, start.month
    while (y, m) <= (end.year, end.month):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def gaps(files: list[dict]) -> list[dict]:
    groups: dict[tuple, list[tuple[date, date]]] = {}
    for f in files:
        if f.get("kind") in MONTHLY_KINDS and _span(f):
            groups.setdefault((f["kind"], f.get("account_last4")), []).append(_span(f))
    missing = []
    for (kind, account), spans in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1] or "")):
        covered = {m for s, e in spans for m in _months(s, e)}
        first, last = min(s for s, _ in spans), max(e for _, e in spans)
        missing += [{"kind": kind, "account_last4": account, "month": m}
                    for m in _months(first, last) if m not in covered]
    return missing
