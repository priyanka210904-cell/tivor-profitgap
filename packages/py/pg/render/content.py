"""Playbook content code prints itself, and the checks on it (Task F; 02-ARCHITECTURE.md §12.3; 04-PIPELINE.md §6.8,
§16 group 10, §17.1; 11-PROACTIVE.md §3.11 "Playbook"; 06-TESTING.md W-21, U-REC-10).

The writer chain writes none of this. Code prints it from records:

    actions          `playbook_action` recommendation rows (02 §12.3): an action is rendered only when its row is
                     confirmed (status `shown`: every proof row confirmed by code); otherwise the render is refused
                     (placeholders.Resolver.block, kind `action_unconfirmed`, reason EVIDENCE_UNCONFIRMED; W-21).
    radar_part       the end of section 2: "Also worth your attention (you did not ask about these)", the tested
                     radar items exactly as dashboard block 6 shows them (the block-6 data of
                     pg.prescribe.handoff.writer_data["block6_radar"]); an item that was not tested and shown is
                     refused (kind `radar_not_tested`).
    section11_parts  appended to section 11 before the disclaimer: "How we checked this" (one line per file from
                     `file_verification.summary_text`, plus the two-versions sentence when a file came in one
                     version only); the decisions that differed from our recommendation, with the person's reason
                     (from the answers record: `recommendations.followed = false`, 04 §16 group 10); the assumptions
                     of every forecast shown (radar items and section 2a impacts).

Checks against an independent source (N9), run on the filled text after the render:
    decisions_problems(filled, decisions)   every differing decision of the answers record is printed in section 11
    radar_problems(filled, block6)          the section-2 part shows the same items and figures as block 6

Every fixed text comes from registry/copy.yaml. Pure: no database (pg.render.load reads the records).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

from pg.render.problems import Problem

SHOWN = "shown"


@dataclass(frozen=True)
class PlaybookAction:
    """One `playbook_action` recommendation row as code stored it (02 §12.3)."""
    action_id: str
    status: str                          # shown | blocked | pending_confirm | missing
    strength: str | None = None
    rank: int | None = None
    proof: tuple[str, ...] = ()          # printed values code confirmed, in order
    reason: str | None = None            # why it is blocked, when it is

    @property
    def confirmed(self) -> bool:
        return self.status == SHOWN


@dataclass(frozen=True)
class DifferingDecision:
    """A person's decision against our recommendation, from the answers record (04 §16 group 10)."""
    what: str                            # the decision, in plain words (code's label of the subject)
    recommended: str                     # the option we recommended, in plain words
    chosen: str                          # the option the person chose
    reason: str                          # the person's reason (required when they chose differently)


@dataclass(frozen=True)
class FileCheck:
    """One file's line for "How we checked this" (02 §12.3): `file_verification.summary_text`."""
    summary_text: str
    one_source: bool                     # the file came in one version only (no twin, item 106)
    name: str | None = None              # the file name (client render only)


@dataclass(frozen=True)
class Content:
    """Everything this module prints, as JobData carries it."""
    radar: Mapping[str, Any] | None = None                   # block-6 data: {"include", "reason", "items", ...}
    decisions: tuple[DifferingDecision, ...] = ()
    file_checks: tuple[FileCheck, ...] = ()
    forecast_assumptions: tuple[str, ...] = field(default_factory=tuple)   # shown section 2a impacts' lines


def _slots(text: str, **values: str) -> str:
    for k, v in values.items():
        text = text.replace(f"‹{k}›", str(v))
    return text


def _problem(kind: str, message: str, section_id: str, reason: str = "SCHEMA") -> Problem:
    return Problem(reason, kind, message, section_id)


# =============================================================== the radar part (end of section 2) ==============

def radar_items(radar: Mapping[str, Any] | None) -> list[Mapping[str, Any]]:
    if not radar or not radar.get("include"):
        return []
    return list(radar.get("items") or [])


def radar_part(radar: Mapping[str, Any] | None, copy: Mapping[str, str]) -> tuple[str | None, list[Problem]]:
    """The section-2 radar part, or None when the radar was switched off or left out (block 6 is not drawn then).
    An item that is not `shown` (tested by radar_test and passed G10a) is refused, never printed."""
    if radar is None:
        return None, []
    if not radar.get("include") and radar.get("reason") not in ("no_items",):
        return None, []                                               # radar off / skipped: no part, as block 6
    problems = [_problem("radar_not_tested", f"Radar item {i.get('candidate_id') or i.get('order')} was not tested "
                         "and shown (status " + str(i.get("status")) + "); only tested items are printed.", "s2")
                for i in radar.get("items") or [] if i.get("status") != SHOWN]
    if problems:
        return None, problems
    out = [f"### {copy['radar_part_heading']}", ""]
    items = radar_items(radar)
    if not items:
        n = radar.get("checked_count")
        out.append(_slots(copy["radar_empty"], checked_count=str(n)) if n else copy["radar_empty_no_count"])
        return "\n".join(out), []
    for item in sorted(items, key=lambda i: int(i.get("order") or 0)):
        fig = item.get("figure") or {}
        head = f"**{item.get('severity_label') or ''}.** {item.get('headline') or ''}".strip()
        if item.get("forecast"):
            head += f" ({copy['radar_forecast_word']})"
        out += [f"#### {head}", ""]
        if fig.get("display"):
            out.append(f"- {copy['radar_figure']}: `{fig['display']}`" + (f" ({fig['tag']})" if fig.get("tag") else ""))
        if item.get("why"):
            out.append(f"- {copy['radar_why']}: {item['why']}")
        proof = [f"`{p['display']}` ({p.get('where') or ''})" for p in item.get("proof") or [] if p.get("display")]
        if proof:
            out.append(f"- {copy['radar_proof']}: " + "; ".join(proof))
        if item.get("next"):
            nxt = f"- {copy['radar_next']}: {item['next']}"
            if item.get("who"):
                nxt += " " + _slots(copy["radar_who"], who=item["who"])
            out.append(nxt)
        out.append("")
    return "\n".join(out).rstrip("\n"), []


def radar_assumptions(radar: Mapping[str, Any] | None) -> list[str]:
    return [a for i in radar_items(radar) if i.get("forecast") for a in i.get("assumptions") or []]


# =============================================================== section 11 parts ===============================

def how_we_checked(file_checks: Iterable[FileCheck], copy: Mapping[str, str]) -> str:
    checks = list(file_checks)
    out = [f"### {copy['how_checked_heading']}", ""]
    if not checks:
        out.append(copy["how_checked_none"])
        return "\n".join(out)
    for fc in checks:
        line = _slots(copy["how_checked_file_line"], file=fc.name, summary=fc.summary_text) if fc.name \
            else fc.summary_text
        out.append(f"- {line}")
    if any(fc.one_source for fc in checks):
        out += ["", copy["best_practice_two_versions"]]
    return "\n".join(out)


def decision_line(d: DifferingDecision, copy: Mapping[str, str]) -> str:
    return _slots(copy["decision_line"], what=d.what, recommended=d.recommended, chosen=d.chosen, reason=d.reason)


def decisions_part(decisions: Iterable[DifferingDecision], copy: Mapping[str, str]) -> str:
    items = list(decisions)
    out = [f"### {copy['decisions_heading']}", ""]
    out += [f"- {decision_line(d, copy)}" for d in items] if items else [copy["decisions_none"]]
    return "\n".join(out)


def assumptions_part(lines: Iterable[str], copy: Mapping[str, str]) -> str | None:
    lines = [ln for ln in lines if ln]
    if not lines:
        return None
    return "\n".join([f"### {copy['forecast_assumptions_heading']}", ""] + [f"- {ln}" for ln in lines])


def section11_parts(content: Content, copy: Mapping[str, str]) -> str:
    parts = [how_we_checked(content.file_checks, copy), decisions_part(content.decisions, copy)]
    extra = assumptions_part(list(radar_assumptions(content.radar)) + list(content.forecast_assumptions), copy)
    if extra:
        parts.append(extra)
    return "\n\n".join(parts)


# =============================================================== checks on the filled text ======================

def _section(filled: str, title: str) -> str:
    """The text of the level-2 section headed `title` (up to the next level-2 heading)."""
    m = re.search(rf"(?m)^## {re.escape(title)}\s*$", filled)
    if not m:
        return ""
    nxt = re.search(r"(?m)^## ", filled[m.end():])
    return filled[m.end(): m.end() + nxt.start()] if nxt else filled[m.end():]


def _plain(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("`", "")).strip()


def decisions_problems(filled: str, decisions: Iterable[DifferingDecision], copy: Mapping[str, str],
                       s11_title: str) -> list[Problem]:
    """Every decision that differed from our recommendation (from the answers record, not from the playbook) is
    printed in section 11 with the person's reason (04 §17.1; §16 group 10)."""
    s11 = _plain(_section(filled, s11_title))
    return [_problem("differing_decision_missing", f"Section 11 does not list the decision \"{d.what}\" that "
                     "differed from our recommendation, with its reason.", "s11")
            for d in decisions if _plain(decision_line(d, copy)) not in s11]


def radar_problems(filled: str, block6: Mapping[str, Any] | None, copy: Mapping[str, str],
                   s2_title: str) -> list[Problem]:
    """The section-2 radar part shows exactly what dashboard block 6 shows (11 §3.11; step 13 G6): the same items
    in the same order, each with the same headline, figure, proof values and next step; nothing more."""
    s2 = _section(filled, s2_title)
    head = f"### {copy['radar_part_heading']}"
    items = radar_items(block6)
    if block6 is None or (not block6.get("include") and block6.get("reason") != "no_items"):
        return [_problem("radar_part_unexpected", "Section 2 prints a radar part, but block 6 is not drawn.", "s2")] \
            if head in s2 else []
    if head not in s2:
        return [_problem("radar_part_missing", "Section 2 has no radar part, but block 6 shows one.", "s2")]
    part = _plain(s2[s2.index(head):])
    problems = []
    pos = 0
    for item in sorted(items, key=lambda i: int(i.get("order") or 0)):
        wants = [item.get("headline") or "", (item.get("figure") or {}).get("display") or "", item.get("next") or ""]
        wants += [p.get("display") or "" for p in item.get("proof") or []]
        at = part.find(_plain(wants[0]), pos)
        if at < 0:
            problems.append(_problem("radar_item_differs", f"Block 6 item {item.get('order')} is not in section 2 "
                                     "in the same order.", "s2"))
            continue
        nxt = min([part.find(_plain(i.get("headline") or ""), at + 1) for i in items
                   if part.find(_plain(i.get("headline") or ""), at + 1) > at] or [len(part)])
        body = part[at:nxt]
        for w in wants[1:]:
            if w and _plain(w) not in body:
                problems.append(_problem("radar_item_differs", f"Block 6 item {item.get('order')}: \"{w}\" is not "
                                         "in its section-2 entry.", "s2"))
        pos = at + 1
    printed = len(re.findall(r"(?m)^#### ", s2[s2.index(head):]))
    if printed != len(items):
        problems.append(_problem("radar_item_differs", f"Section 2 prints {printed} radar items, block 6 shows "
                                 f"{len(items)}.", "s2"))
    return problems
