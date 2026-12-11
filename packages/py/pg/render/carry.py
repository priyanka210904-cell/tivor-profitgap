"""Carry an unchanged section to a new locked version (04 §10.4 rule 4; CLAUDE.md §9.2 items 93 and 95; Task H).

A section written on locked version N is taken over by version N+1 only when every value it cites is unchanged.
"Cites" means every placeholder in its text and every figure its claims cite. "Value" means two things, compared
exactly:

  * the locked model's own row behind the placeholder (a metric row with its value, status, tag and alternatives;
    a table; a fact; a gate difference; a cross-check; a target), as canonical JSON, so a change hidden by display
    rounding still counts as a change;
  * the text code prints for the placeholder on that version (catches what has no model row, such as `LATESTQ`
    resolving to another quarter, a projection output or a party name).

A placeholder that does not resolve on either version counts as changed. The findings the section relies on are
compared by the caller (pg.render.load.findings_fingerprint). Pure code: no AI, no database.
"""

from __future__ import annotations

import json
from typing import Any, Mapping

from pg.render.placeholders import JobData, RenderContext, _Resolver, parse, placement_problem

UNRESOLVED = "<does not resolve>"


def _row(ph, job: JobData, resolver: _Resolver) -> Any:
    model = job.model
    if ph.kind == "m":
        pid, prob = resolver.period(ph.period, ph.raw)
        return None if prob else resolver.metric_row(ph.id, pid)
    if ph.kind == "t" and not ph.id.startswith("projection_"):
        return (model.get("tables") or {}).get(ph.id)
    if ph.kind in ("f", "d"):
        key = "facts_cited" if ph.kind == "f" else "gate_deltas"
        return next((x for x in model.get(key) or [] if x.get("id") == ph.id), None)
    if ph.kind == "x":
        return next((x for x in model.get("xtests") or [] if x.get("id") == ph.id and x.get("period") == ph.period),
                    None)
    if ph.kind == "tg":
        return resolver._target(ph.id)
    if ph.kind == "block" and ph.arg:
        return [t for t in model.get("targets") or [] if t.get("action_id") == ph.arg] or None
    return None


def _printed(ph, ctx: RenderContext) -> str:
    resolver = _Resolver(ctx, "plain")
    prob = placement_problem(ph, ctx)
    out = prob if prob else resolver.resolve(ph)
    return UNRESOLVED if not isinstance(out, str) else out


def cited_values(markdown: str, claims: list[Mapping[str, Any]] | None, job: JobData,
                 section_id: str) -> dict[str, str]:
    """{placeholder as written: canonical JSON of (model row, printed text)} for one section on one version."""
    ctx = RenderContext(job, section_id, "ai")
    found, _ = parse(markdown or "")
    extra = [str(c) for cl in claims or [] for c in cl.get("cites") or [] if ":" in str(c)]
    if extra:
        more, _ = parse(" ".join("{{" + c + "}}" for c in extra))
        found = list(found) + list(more)
    out: dict[str, str] = {}
    for ph in found:
        if ph.raw in out:
            continue
        resolver = _Resolver(ctx, "plain")
        try:
            row = _row(ph, job, resolver)
            printed = _printed(ph, ctx)
        except (KeyError, ValueError, TypeError, AttributeError):
            row, printed = None, UNRESOLVED
        out[ph.raw] = json.dumps({"row": row, "printed": printed}, sort_keys=True, default=str, ensure_ascii=False)
    return out


def changed_cites(record: Mapping[str, Any], old: JobData, new: JobData) -> list[str]:
    """The placeholders of a section record whose value differs between two versions ([] = carry it)."""
    sid = record.get("section_id") or "s1"
    md, claims = record.get("markdown_with_placeholders") or "", record.get("claims") or []
    before, after = cited_values(md, claims, old, sid), cited_values(md, claims, new, sid)
    return sorted(k for k in set(before) | set(after)
                  if before.get(k) != after.get(k) or UNRESOLVED in (after.get(k) or UNRESOLVED))
