"""Which fiscal years the job's files cover in full, from approved coverage evidence only (the owner's decision of
2026-10-23 on partial years, `build/DECISIONS.md`; option B: build now, strictly).

    evidence = read_evidence(job_dir)          # step 1's per-file covered period, as recorded (files.period_from/to)
    years = full_years(inputs, evidence, metric_id)
    note = coverage_note(inputs, evidence, metric_id, period)

The evidence is step 1's covered period of each original file (02 `files.period_from` / `period_to`, joined to the
locked data by the original's fingerprint `source_sha256` = `files.sha256`). When the job engine runs step 8 it writes
the rows it read to `coverage_evidence.json` in the job's folder; a file with no recorded period has unproven
coverage. Completeness is never worked out from the records' own dates (decision point 4).

A fiscal year is complete for a figure when, for every document kind the figure needs (its `sources_required`, and
those of every metric it is built from), the recorded periods of that kind's files together cover the year from its
first day to its last day with no gap (decision point 1). Quarters and months make no full-year claim and get no note.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

from pg.compute.formula import metric_refs
from pg.core import canonical

EVIDENCE = "coverage_evidence.json"
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def read_evidence(job_dir: Path) -> dict[str, tuple[date, date] | None]:
    """original's sha256 (hex) -> (period_from, period_to), or None when step 1 recorded no period for it."""
    path = job_dir / EVIDENCE
    if not path.exists():
        return {}
    out: dict[str, tuple[date, date] | None] = {}
    for sha, rec in canonical.read(path)["files"].items():
        a, b = rec.get("period_from"), rec.get("period_to")
        out[sha] = (date.fromisoformat(a), date.fromisoformat(b)) if a and b else None
    return out


def write_evidence(job_dir: Path, rows: list[tuple[str, date | None, date | None]]) -> None:
    """The job engine's step 8: the `files` rows it read (sha256 hex, period_from, period_to)."""
    canonical.write(job_dir / EVIDENCE, {"files": {sha: {"period_from": a.isoformat() if a else None,
                                                         "period_to": b.isoformat() if b else None}
                                                   for sha, a, b in sorted(rows)}})


def source_kinds(registry, metric_id: str) -> set[str]:
    """Every document kind a metric needs: its own sources_required and those of every metric it is built from."""
    seen, kinds, todo = set(), set(), [metric_id]
    while todo:
        mid = todo.pop()
        if mid in seen or mid not in registry.metrics:
            continue
        seen.add(mid)
        md = registry.metrics[mid]
        kinds |= set(md.sources_required)
        todo.extend(metric_refs(md.ast))
    return kinds


def _covered(files: list[dict], evidence: dict, start: date, end: date) -> tuple[bool, list[tuple[date, date]], bool]:
    """(the year is covered in full, the covered pieces inside it, every file's period is recorded)."""
    known, recorded = [], True
    for f in files:
        span = evidence.get(f["source_sha256"])
        if span is None:
            recorded = False
            continue
        a, b = max(span[0], start), min(span[1], end)
        if a <= b:
            known.append((a, b))
    pieces: list[tuple[date, date]] = []
    for a, b in sorted(known):
        if pieces and a <= pieces[-1][1] + timedelta(days=1):
            pieces[-1] = (pieces[-1][0], max(pieces[-1][1], b))
        else:
            pieces.append((a, b))
    return pieces == [(start, end)], pieces, recorded


def year_state(inputs, evidence: dict, metric_id: str, fy: str) -> dict[str, Any]:
    """{"full": bool, "pieces": [(from, to)] covered inside the year, "recorded": every needed file has a period}."""
    start, end = inputs.period_range(fy)
    full, recorded, pieces = True, True, None
    for kind in sorted(source_kinds(inputs.registry, metric_id)):
        files = [f for f in inputs.manifest["files"] if f["doc_type"] == kind]
        ok, got, rec = _covered(files, evidence, start, end)
        full, recorded = full and ok, recorded and rec
        pieces = got if pieces is None else _intersect(pieces, got)
    return {"full": full and pieces is not None, "pieces": pieces or [], "recorded": recorded}


def _intersect(a: list[tuple[date, date]], b: list[tuple[date, date]]) -> list[tuple[date, date]]:
    out = []
    for x0, x1 in a:
        for y0, y1 in b:
            lo, hi = max(x0, y0), min(x1, y1)
            if lo <= hi:
                out.append((lo, hi))
    return out


def full_years(inputs, evidence: dict, metric_id: str) -> list[str]:
    return [fy for fy in inputs.table_periods if fy != "ALL" and year_state(inputs, evidence, metric_id, fy)["full"]]


def fy_label(inputs, fy: str) -> str:
    """CLAUDE.md §9.3 display labels: FY24-25 -> "FY 2024-25"; FY2025 -> "FY 2025"."""
    if "-" in fy:
        start = inputs.period_range(fy)[0]
        return f"FY {start.year}-{fy.split('-')[1]}"
    return f"FY {fy[2:]}"


def _day(d: date) -> str:
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def year_note(inputs, evidence: dict, metric_id: str, fy: str) -> str | None:
    """The coverage note of one fiscal year's figure (decision point 2), or None when the year is covered in full."""
    s = year_state(inputs, evidence, metric_id, fy)
    if s["full"]:
        return None
    label = fy_label(inputs, fy)
    if not s["recorded"] and not s["pieces"]:
        return f"{label}: the period these files cover is not recorded yet; this is not proven to be a full-year total."
    if not s["pieces"]:
        return f"{label}: the files do not cover any part of this year that is recorded; this is not a full-year total."
    covered = ", ".join(f"{_day(a)} to {_day(b)}" for a, b in s["pieces"])
    return f"{label}: the files cover {covered} only; this is not a full-year total."


def coverage_note(inputs, evidence: dict, metric_id: str, period: str) -> str | None:
    """A fiscal year's figure: its year's note. ALL (all years combined): a note naming every year not covered in
    full. Quarters and months make no full-year claim: None."""
    if period == "ALL":
        partial = [fy for fy in inputs.table_periods if fy != "ALL"
                   and not year_state(inputs, evidence, metric_id, fy)["full"]]
        if not partial:
            return None
        return ("All years combined, including " + ", ".join(fy_label(inputs, fy) for fy in partial)
                + ", which the files are not proven to cover in full; this is not a total of full years.")
    if period in inputs.table_periods:
        return year_note(inputs, evidence, metric_id, period)
    return None


def model_notes(inputs, evidence: dict, periods: list[str]) -> dict[tuple[str, str], str]:
    """(metric id, period) -> its coverage note, for every figure the model builder writes. A metric that sums full
    years (`sum_full_years`) gets, at ALL, a note naming the years it left out ("partial year excluded and said so",
    04 §12); every other figure gets coverage_note's note."""
    from pg.compute.formula import walk
    out: dict[tuple[str, str], str] = {}
    for mid, md in inputs.registry.metrics.items():
        sums = [n for n in walk(md.ast) if n.get("op") == "func" and n.get("fn") == "sum_full_years"]
        for period in periods:
            if sums:
                if period == "ALL":
                    named = sums[0]["args"][0]["id"]
                    left = [fy for fy in inputs.table_periods if fy != "ALL" and fy not in inputs.full_years.get(named, [])]
                    if left:
                        out[(mid, period)] = ("Full years only: " + ", ".join(fy_label(inputs, fy) for fy in left)
                                              + " left out, because the files are not proven to cover the whole year.")
                continue
            text = coverage_note(inputs, evidence, mid, period)
            if text:
                out[(mid, period)] = text
    return out
