"""Placeholders: parse and resolve the 04-PIPELINE.md §14.2 grammar against the CURRENT locked model only.

    ctx = RenderContext(job=JobData(model=..., calendar=..., ...), section_id="s3", mode="client")
    out = fill(markdown, ctx)            # out.text (filled), out.problems (reason-coded), out.figures (with V/D/A)
    problems = check(markdown, ctx)      # the same checks without keeping the text

Rules kept here (04 §14.2, §14.5, §17.1a; 15 §7.9; CLAUDE.md N1, N11, §9.2 items 24, 77, 114, 118, 120):
- An unknown id, a period not in the client's form (§9.3, via pg.core.periods) or a figure the model does not hold
  is refused. Nothing is looked up anywhere but the model handed in (the current EFM version).
- `fmt` only from the §14.5 list, and every figure is formatted by pg.core.format (the one formatter), so the same
  figure prints the same characters everywhere (G6-2). An INR-only or USD-only format on the other currency is
  refused, never swapped. Counts must be whole: a count is never rounded (U-FMT-30). Minus is U+2212.
- `{{p:…}}` prints the pseudonym in AI-task mode ("ai") and the real name in client mode ("client").
- Projection placeholders, the projection table and the section-12 blocks only in `s12_<solution_id>`, with that
  solution's id; `pj` only for `cost_of_waiting` (NN-10, NN-11). Elsewhere refused (`unregistered_projection`).
- Forecast kinds (`fc`, `fi`, `fa`, `rp`) and forecast blocks only in section 2a and registry copy (FC-02).
  Live-only kinds (`rk`, `acc`, `pv`) and week periods are refused in the team edition.
- Every rendered figure carries its tag (`Filled.figures`); in the text, a figure that is not V gets its status
  note from registry/copy.yaml ("(calculated)" for D, "(assumption)" for A). A `NONE` sentence has no figure, so
  it gets no label (U-RND-11).

Section ids (default — owner can change; 04 does not name sections 1–11): `s1` … `s11` (04 §17.1), `s2a` (code's
section 2a), `s12_intro`, `s12_<solution_id>`, `panel` (the dashboard Solution panel) and `copy` (registry copy).

Values that are not in the model come from code elsewhere and are handed in on JobData, already worked out:
projection results (pg.prescribe.projection.compute, one per scenario), the solution's tested recommendation text,
forecast strings (pg.prescribe.forecast_impacts), the turnaround line. This module never computes them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field as dc_field
from datetime import date
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from typing import Any, Mapping

from pg.core import format as core_format
from pg.core import grammar
from pg.core import periods
from pg.core.registry import load_yaml
from pg.render.problems import Problem

_G = grammar.placeholder()                      # config/placeholder_grammar.v1.json (04 §14.2; generated, 02 §12.1)
FMT_IDS = tuple(_G["fmt_ids"])                                                     # 04 §14.5, exactly
TYPE_DEFAULT_FMT = {"money": "money", "per_unit": "per_unit", "pct": "pct", "ratio": "ratio", "count": "count",
                    "days": "days"}
TYPE_FMTS = {
    "money": {f for f in FMT_IDS if f.startswith("money")},                     # every money format of 04 §14.5
    "per_unit": {"per_unit", "money", "money_full"},
    "pct": {"pct"},
    "ratio": {"pct", "ratio"},
    "count": {"count"},
    "quantity": {"count"},       # material_quantity, units_sold: shown as a count; a part unit is refused, never rounded
    "days": {"days"},
}
STATUS_TAG = {"verified": "V", "single_source": "V", "repaired": "V", "derived": "D", "unproven": "A",
              "assumption": "A", "projection": "A", "not_measurable": None}       # 04 §7.3
TAG_RANK = {"V": 2, "D": 1, "A": 0}
SCENARIOS = tuple(_G["scenarios"])
EXPECTED = SCENARIOS[1]                                                            # the default scenario (04 §14.2)
MODES = ("ai", "client")

FIGURE_KINDS = frozenset(_G["figure_kinds"])                                       # kinds that print a figure
FORECAST_KINDS = frozenset(_G["forecast_kinds"])
LIVE_KINDS = frozenset(_G["live_kinds"])
_BLOCKS = _G["blocks"]
S12_BLOCKS_WITH_ID = frozenset(_BLOCKS["s12_with_id"])
S12_BLOCKS_PLAIN = frozenset(_BLOCKS["s12_plain"])


@lru_cache(maxsize=1)
def _part8_cached() -> dict:
    return load_yaml("writer_rules.yaml")["part8_block"]


def part8_block() -> dict:
    """registry/writer_rules.yaml part8_block: {use, names} (Task E1c; D152 open for the owner)."""
    return _part8_cached()
FORECAST_BLOCKS = frozenset(_BLOCKS["forecast"])
STEP0_BLOCKS = frozenset(_BLOCKS["step0"])
ACTION_BLOCKS = frozenset(_BLOCKS["actions"])
PANEL_BLOCKS = frozenset(_BLOCKS["panel"])
CAVEAT_BLOCKS = frozenset(_BLOCKS.get("caveats") or ())

_KIND_RE = re.compile(_G["token"])
BODY = {kind: re.compile(spec["body"]) for kind, spec in _G["kinds"].items()}
M_OPTIONS = frozenset(_G["kinds"]["m"].get("options") or ())
SECTION_RE = re.compile(_G["section_id"])
_QUARTER = re.compile(grammar.period()["forms"]["quarter"]["pattern"])
_MONTH = re.compile(grammar.period()["forms"]["month"]["pattern"])


# =============================================================== data handed in =================================

@lru_cache(maxsize=1)
def registry_copy() -> dict[str, str]:
    """registry/copy.yaml (code's fixed texts)."""
    return dict(load_yaml("copy.yaml"))


@lru_cache(maxsize=1)
def registry_metric_defs() -> dict[str, dict]:
    """registry/metrics.yaml by id: display_name, display, display_precision, display_sign, type, unit, if_missing."""
    return {m["id"]: m for m in load_yaml("metrics.yaml").get("metrics") or []}


@lru_cache(maxsize=1)
def registry_table_defs() -> dict[str, dict]:
    """registry/metrics.yaml `tables` by id: group_by, columns (id, type) and the approved `headings`."""
    return {t["id"]: t for t in load_yaml("metrics.yaml").get("tables") or []}


@lru_cache(maxsize=1)
def category_labels() -> dict[str, str]:
    """Category id -> its label in registry/labels.yaml, without the note in brackets meant for the team
    ("Unsorted, assumed (a label question timed out; tagged A)" prints "Unsorted, assumed")."""
    cats = load_yaml("labels.yaml").get("categories") or {}
    return {str(k): re.sub(r"\s*\([^)]*\)\s*$", "", str((v or {}).get("label") or "")).strip()
            for k, v in cats.items() if isinstance(v, Mapping)}


@dataclass(frozen=True)
class SolutionData:
    """One served solution, as code already worked it out (pg.prescribe). `projection` holds one
    pg.prescribe.projection.compute() result per scenario (cautious, expected, ambitious); `recommendation_md` is the
    tested recommendation block already rendered by code (strength, Why, Proof links, what would change our mind)."""
    solution_id: str
    client_visible: bool
    test_verdict: str                                   # "pass" or anything else
    recommendation_md: str | None = None
    confirmed_on: str | None = None                     # ISO date of the builder's "yes"
    weeks_low: int | None = None
    weeks_high: int | None = None
    includes: tuple[str, ...] | list[str] = ()
    projection: Mapping[str, Mapping[str, Any]] = dc_field(default_factory=dict)
    period_label: str | None = None                     # e.g. "FY 2025"
    projection_url: str | None = None                   # link to block 7 on the client's dashboard
    row_labels: Mapping[str, str] = dc_field(default_factory=dict)    # output id -> label (registry/projections.yaml)
    tab: str | None = None                              # the problem in a few words: block 7 tab, section 12 sub-title


@dataclass(frozen=True)
class JobData:
    """Everything the resolver may read for one job. `model` is the CURRENT locked model (04 §10.3)."""
    model: Mapping[str, Any]
    calendar: periods.Calendar
    metric_defs: Mapping[str, Mapping[str, Any]] = dc_field(default_factory=registry_metric_defs)
    parties: Mapping[str, Mapping[str, str]] = dc_field(default_factory=dict)     # party_key -> pseudonym, real_name
    source_links: Mapping[str, str] = dc_field(default_factory=dict)              # locator -> provenance link
    source_entries: Mapping[str, str] = dc_field(default_factory=dict)            # anchor -> Sources list entry (Task C)
    account_numbers: frozenset = frozenset()                                    # the job's known accounts (Task C2)
    solutions: Mapping[str, SolutionData] = dc_field(default_factory=dict)        # solution_id -> served solution
    action_owner_roles: Mapping[str, str] = dc_field(default_factory=dict)        # analyst action id -> owner role
    # analyst action id -> {strength, why_tpl, against_tpl, change_tpl, proof: ["m:<id>@<period>", ...]}: what
    # {{block:action_detail:<action_id>}} prints (owner, 2026-12-09), from the analyst's recommendation it carries
    action_details: Mapping[str, Mapping[str, Any]] = dc_field(default_factory=dict)
    caveats: Mapping[str, str] = dc_field(default_factory=dict)      # finding id -> the required caveat's template
    #                                                                  ({{block:caveat:<finding_id>}}, 2026-12-09)
    turnaround: str | None = None                                              # code's turnaround line, or None
    forecast_values: Mapping[str, str] = dc_field(default_factory=dict)           # fc/fi/fa/rp body or "block:<id>"
    copy: Mapping[str, str] = dc_field(default_factory=registry_copy)
    quote_to: str = "info@tivor.us"                                            # setting quote_request_to
    # Task F (02 §12.3): action id -> pg.render.content.PlaybookAction, the job's `playbook_action` recommendation
    # rows. In a client render an action prints only when its row is confirmed; None (not loaded) blocks every one.
    playbook_actions: Mapping[str, Any] | None = None
    content: Any = None                       # pg.render.content.Content: radar part, section 11 parts (Task F)
    since_last: Mapping[str, Any] | None = None    # pg.rediagnosis.view.since_last_time: re-check jobs only (s1a)

    @property
    def currency(self) -> str:
        return str(self.model.get("currency") or "")


@dataclass(frozen=True)
class RenderContext:
    """Which section is being filled, and for whom: mode "ai" (an AI task reads it: pseudonyms) or "client"."""
    job: JobData
    section_id: str
    mode: str = "client"

    def __post_init__(self) -> None:
        if not SECTION_RE.match(self.section_id or ""):
            raise ValueError(f"unknown section id {self.section_id!r}")
        if self.mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}, got {self.mode!r}")

    @property
    def family(self) -> str:
        return section_family(self.section_id)

    @property
    def solution_id(self) -> str | None:
        return self.section_id[len("s12_"):] if self.family == "s12_solution" else None


def section_family(section_id: str) -> str:
    if section_id == "s12_intro":
        return "s12_intro"
    if section_id.startswith("s12_"):
        return "s12_solution"
    if section_id in ("panel", "s2a", "copy"):
        return section_id
    return "fixed"


# =============================================================== parsing ========================================

@dataclass(frozen=True)
class Placeholder:
    kind: str
    body: str
    raw: str
    start: int
    end: int
    id: str
    period: str | None = None
    field: str | None = None
    arg: str | None = None
    options: Mapping[str, str] = dc_field(default_factory=dict)


@dataclass(frozen=True)
class Figure:
    """One figure as printed, with its tag (V / D / A, or None for "not measurable")."""
    raw: str
    text: str
    tag: str | None


@dataclass(frozen=True)
class Filled:
    text: str
    problems: list[Problem]
    figures: list[Figure]


def rule_reason(kind: str) -> str:
    """The closed 02 §19.4 reason a problem kind is sent back with: registry/writer_rules.yaml `reasons.<kind>` when
    the registry sets one (unknown_id, part8_name, ...), else SCHEMA. The kind itself travels as the detail."""
    from pg.render.lints import writer_rules        # lazy: lints imports this module

    return writer_rules()["reasons"].get(kind, "SCHEMA")


def _p(reason: str, kind: str, message: str, ctx: RenderContext | None = None, excerpt: str | None = None) -> Problem:
    return Problem(reason, kind, message, ctx.section_id if ctx else None, None, excerpt)


def parse(text: str) -> tuple[list[Placeholder], list[Problem]]:
    """Every placeholder in the text, in order, plus a SCHEMA problem for each malformed one."""
    found: list[Placeholder] = []
    problems: list[Problem] = []
    text = text or ""
    for m in _KIND_RE.finditer(text):
        kind, body, raw = m.group(1), m.group(2), m.group(0)
        rx = BODY.get(kind)
        bm = rx.fullmatch(body) if rx else None
        if bm is None:
            why = "an unknown kind" if rx is None else "not in the grammar of 04 §14.2"
            problems.append(Problem("SCHEMA", "placeholder_syntax", f"The placeholder {raw} is {why}.", excerpt=raw))
            continue
        gd = bm.groupdict()
        options: dict[str, str] = {}
        if kind == "m" and gd.get("opts"):
            for part in gd["opts"].strip("|").split("|"):
                key, _, val = part.partition("=")
                options[key] = val
        if kind == "pj" and gd.get("sc"):
            options["sc"] = gd["sc"]
        arg = gd.get("file") if kind == "src" else gd.get("arg")    # src: the file id of the file-carrying form (D129)
        found.append(Placeholder(kind, body, raw, m.start(), m.end(), gd["id"].strip(), gd.get("period"),
                                 gd.get("field"), arg, options))
    leftover = _KIND_RE.sub(" ", text)
    if "{{" in leftover or "}}" in leftover:
        i = leftover.find("{{") if "{{" in leftover else leftover.find("}}")
        problems.append(Problem("SCHEMA", "placeholder_syntax", "A placeholder is broken (unmatched braces).",
                                excerpt=leftover[max(i - 10, 0):i + 40]))
    return found, problems


# =============================================================== placement =======================================

def placement_problem(ph: Placeholder, ctx: RenderContext) -> Problem | None:
    """None when this placeholder may appear in ctx's section, else the refusal (04 §14.2, §17.1a; 15 §7.9)."""
    fam, sid = ctx.family, ctx.solution_id
    if ph.kind in LIVE_KINDS:
        return _p("SCHEMA", "out_of_place", f"{ph.raw} is a Tivor Live placeholder.", ctx, ph.raw)
    if ph.kind in FORECAST_KINDS or (ph.kind == "block" and ph.id in FORECAST_BLOCKS):
        if fam in ("s2a", "copy"):
            return None
        return _p("SCHEMA", "FC-02", f"{ph.raw}: forecast placeholders belong only in section 2a and registry copy.",
                  ctx, ph.raw)
    projection_msg = "Projections and the section 12 blocks appear only in that solution's own section 12 part."
    if ph.kind == "pj":
        if fam == "s12_solution" and ph.id == sid and ph.field == "cost_of_waiting":
            return None
        return _p("SCHEMA", "unregistered_projection", f"{ph.raw}: {projection_msg} AI text may use only "
                  "{{pj:<this solution>.cost_of_waiting}}.", ctx, ph.raw)
    if ph.kind == "t" and ph.id.startswith("projection_"):
        if fam == "s12_solution" and ph.id == f"projection_{sid}":
            return None
        return _p("SCHEMA", "unregistered_projection", f"{ph.raw}: {projection_msg}", ctx, ph.raw)
    if ph.kind == "block":
        p8 = part8_block()
        if ph.id in p8["names"] and ph.id != p8["use"]:
            return _p(rule_reason("part8_name"), "part8_name", f"{ph.raw}: part 8 is written {{{{block:{p8['use']}}}}}.", ctx, ph.raw)
        if ph.id in S12_BLOCKS_WITH_ID or ph.id in S12_BLOCKS_PLAIN:
            if fam != "s12_solution":
                return _p("SCHEMA", "unregistered_projection", f"{ph.raw}: {projection_msg}", ctx, ph.raw)
            if ph.id in S12_BLOCKS_WITH_ID and ph.arg != sid:
                return _p("SCHEMA", "unregistered_projection", f"{ph.raw} names another solution.", ctx, ph.raw)
            if ph.id in S12_BLOCKS_PLAIN and ph.arg is not None:
                return _p("SCHEMA", "placeholder_syntax", f"{ph.raw} takes no argument.", ctx, ph.raw)
            return None
        if ph.id in ACTION_BLOCKS:
            if ph.arg is None:
                return _p("SCHEMA", "placeholder_syntax", f"{ph.raw} needs the action id.", ctx, ph.raw)
            if fam in ("fixed", "panel"):
                return None
            return _p("SCHEMA", "out_of_place", f"{ph.raw}: actions belong in sections 1 to 11 and the panel.",
                      ctx, ph.raw)
        if ph.id in CAVEAT_BLOCKS:
            if ph.arg is None:
                return _p("SCHEMA", "placeholder_syntax", f"{ph.raw} needs the finding id.", ctx, ph.raw)
            return None if fam in ("fixed", "panel") else _p("SCHEMA", "out_of_place", f"{ph.raw}: caveats belong in "
                                                             "sections 1 to 11 and the panel.", ctx, ph.raw)
        if ph.id in PANEL_BLOCKS:
            return None if fam == "panel" else _p("SCHEMA", "out_of_place",
                                                  f"{ph.raw} belongs only in the Solution panel.", ctx, ph.raw)
        if ph.id in STEP0_BLOCKS:
            return _p("SCHEMA", "out_of_place", f"{ph.raw} belongs only in the step-0 checklist email.", ctx, ph.raw)
        return _p(rule_reason("unknown_id"), "unknown_id", f"{ph.raw} is not a known block.", ctx, ph.raw)
    return None


def section_problems(ctx: RenderContext) -> list[Problem]:
    """Problems with the section itself: a section-12 part for a solution that was not served or did not pass its
    test is refused (SOLUTION_NOT_TESTED, 04 step 12)."""
    sid = ctx.solution_id
    if sid is None:
        return []
    sol = ctx.job.solutions.get(sid)
    if sol is None or sol.test_verdict != "pass":
        return [_p("SOLUTION_NOT_TESTED", "solution_not_tested",
                   "This section 12 part is for a solution that did not pass its test.", ctx)]
    return []


# =============================================================== formatting =====================================

def _dec(value: Any) -> Decimal | None:
    if not isinstance(value, str):
        return None
    try:
        return Decimal(value)
    except InvalidOperation:
        return None


def _flag(v: Any) -> bool:
    return str(v).strip().lower() in ("true", "yes", "1")


def format_value(value: Any, mtype: str, fmt_id: str | None, definition: Mapping[str, Any] | None,
                 currency: str) -> tuple[str | None, str | None]:
    """(text, None) or (None, problem message). The only path from a model value to characters: pg.core.format."""
    d = definition or {}
    fmt_id = fmt_id or d.get("display") or TYPE_DEFAULT_FMT.get(mtype)
    if fmt_id not in FMT_IDS:
        return None, f"format {fmt_id!r} is not in the 04 §14.5 list"
    if fmt_id not in TYPE_FMTS.get(mtype, set()):
        return None, f"format {fmt_id!r} does not fit a {mtype} figure"
    v = _dec(value)
    if v is None:
        return None, "the model holds no decimal string for this figure"
    try:
        if fmt_id == "count":
            if v != v.to_integral_value():
                return None, "count_not_whole"
            return core_format.fmt(v, "count", currency=currency), None
        if fmt_id == "pct":
            precision = int(str(d.get("display_precision", "1")))
            return core_format.fmt(v, "pct", precision=precision, sign=_flag(d.get("display_sign", "false"))), None
        if fmt_id == "per_unit":
            places_fmt = "money_full" if currency == "USD" and abs(v) < 100 else "money"
            unit = d.get("unit")
            text = core_format.fmt(v, places_fmt, currency=currency)
            return (f"{text} / {unit}" if unit else text), None
        return core_format.fmt(v, fmt_id, currency=currency), None
    except (ValueError, TypeError) as exc:
        return None, str(exc)


def _note(tag: str | None, copy: Mapping[str, str]) -> str:
    if tag == "D":
        return copy["figure_note_derived"]
    if tag == "A":
        return copy["figure_note_assumption"]
    return ""


def _fill_slots(text: str, **slots: str) -> str:
    for k, v in slots.items():
        text = text.replace(f"‹{k}›", v)
    return text


def _date(iso: Any) -> str | None:
    try:
        d = date.fromisoformat(str(iso))
    except ValueError:
        return None
    return f"{d.day} {d.strftime('%b')} {d.year}"


# =============================================================== the resolver ===================================

class _Resolver:
    def __init__(self, ctx: RenderContext, wrap: str) -> None:
        self.ctx = ctx
        self.job = ctx.job
        self.copy = ctx.job.copy
        self.wrap = wrap
        self.figures: list[Figure] = []

    # --- helpers -------------------------------------------------------------------------------------------------
    def problem(self, kind: str, message: str, raw: str, reason: str | None = None) -> Problem:
        return _p(reason or rule_reason(kind), kind, message, self.ctx, raw)

    def figure(self, raw: str, text: str, tag: str | None) -> str:
        self.figures.append(Figure(raw, text, tag))
        shown = f"`{text}`" if self.wrap == "code" else text
        note = _note(tag, self.copy)
        return f"{shown} {note}" if note else shown

    def period(self, pid: str | None, raw: str) -> tuple[str | None, Problem | None]:
        if pid is None:
            return None, self.problem("placeholder_syntax", f"{raw} needs a period.", raw)
        if pid == periods.ALL:
            return pid, None
        if pid == periods.LATEST_QUARTER:
            # CLAUDE.md §9.3 "the latest quarter the data covers" (pg.diagnose.periods.latest_quarter: fully covers).
            # When the model lists months, a quarter counts only when its three months are all listed, the rule of
            # LockedView.main_period for years. 2026-12-03 (J-2026-41D95A, records Aug 2024 to Jul 2026): the latest
            # quarter holding any row was FY26-27Q4, a quarter with no record at all.
            quarters = {m["period"] for m in self.job.model.get("metrics") or [] if _QUARTER.match(m["period"])}
            months = []
            for p in self.job.model.get("periods") or []:
                try:
                    months += [periods.resolve(self.job.calendar, p)] if _MONTH.match(str(p)) else []
                except ValueError:
                    continue
            valid = []
            for q in quarters:
                try:
                    start, end = periods.resolve(self.job.calendar, q)
                except ValueError:
                    continue
                if not months or sum(1 for s, e in months if start <= s and e <= end) >= 3:
                    valid.append((start, q))
            if not valid:
                return None, self.problem("unknown_id", f"{raw}: the model holds no quarter the records fully cover.",
                                          raw)
            return max(valid)[1], None
        try:
            periods.resolve(self.job.calendar, pid)
        except ValueError as exc:
            return None, self.problem("wrong_period_form", f"{raw}: {exc}", raw)
        return pid, None

    def metric_row(self, mid: str, pid: str) -> dict | None:
        return next((m for m in self.job.model.get("metrics") or [] if m.get("id") == mid and m.get("period") == pid),
                    None)

    def defn(self, mid: str) -> Mapping[str, Any]:
        base = mid.split("[", 1)[0]
        return self.job.metric_defs.get(mid) or self.job.metric_defs.get(base) or {}

    def value_text(self, raw: str, value: Any, mtype: str, status: str | None, tag: str | None,
                   fmt_id: str | None, d: Mapping[str, Any]) -> str | Problem:
        if status == "not_measurable" or value is None:
            text = self.copy["not_measurable"]
            reason = d.get("if_missing")
            return f"{text} ({reason})" if reason else text
        # a figure is shown in its own currency (a per-currency metric, e.g. EUR sales), never the job's by default
        text, err = format_value(value, mtype, fmt_id, d, d.get("currency") or self.job.currency)
        if err == "count_not_whole":
            return self.problem("count_not_whole", f"{raw}: a count must be whole; counts are never rounded.", raw)
        if err:
            return self.problem("bad_format", f"{raw}: {err}.", raw)
        return self.figure(raw, text, tag if tag is not None else STATUS_TAG.get(status or "", None))

    # --- kinds ---------------------------------------------------------------------------------------------------
    def m(self, ph: Placeholder) -> str | Problem:
        pid, prob = self.period(ph.period, ph.raw)
        if prob:
            return prob
        unknown = set(ph.options) - M_OPTIONS
        if unknown:
            return self.problem("placeholder_syntax", f"{ph.raw}: unknown option {sorted(unknown)[0]!r}.", ph.raw)
        row = self.metric_row(ph.id, pid)
        if row is None:
            return self.problem("unknown_id", f"{ph.raw}: the locked model has no such figure.", ph.raw)
        value, status, tag = row.get("value"), row.get("status"), row.get("tag")
        if "alt" in ph.options:
            alt = (row.get("alts") or {}).get(ph.options["alt"])
            if alt is None:
                return self.problem("unknown_id", f"{ph.raw}: the model has no such question branch.", ph.raw)
            value, status, tag = alt.get("value"), alt.get("status"), alt.get("tag")
        if ph.options.get("fmt") is not None and ph.options["fmt"] not in FMT_IDS:
            return self.problem("bad_format", f"{ph.raw}: format {ph.options['fmt']!r} is not in the 04 §14.5 "
                                "list.", ph.raw)
        d = self.defn(ph.id)
        if "alt" not in ph.options and status == "not_measurable" and row.get("if_missing"):
            d = {**d, "if_missing": row["if_missing"]}   # the model's own reason (04 §10.2: the negative-base sentence)
        return self.value_text(ph.raw, value, row.get("type") or "", status, tag, ph.options.get("fmt"), d)

    def f(self, ph: Placeholder) -> str | Problem:
        row = next((x for x in self.job.model.get("facts_cited") or [] if x.get("id") == ph.id), None)
        if row is None:
            return self.problem("unknown_id", f"{ph.raw}: the locked model cites no such fact.", ph.raw)
        if row.get("display") and not row.get("type"):
            return self.figure(ph.raw, str(row["display"]), row.get("tag"))
        return self.value_text(ph.raw, row.get("value"), row.get("type") or "", row.get("status"), row.get("tag"),
                               None, {})

    def d(self, ph: Placeholder) -> str | Problem:
        row = next((x for x in self.job.model.get("gate_deltas") or [] if x.get("id") == ph.id), None)
        if row is None:
            return self.problem("unknown_id", f"{ph.raw}: the locked model has no such difference.", ph.raw)
        return self.value_text(ph.raw, row.get("value"), "money", row.get("status"), row.get("tag"), "money", {})

    def x(self, ph: Placeholder) -> str | Problem:
        row = next((x for x in self.job.model.get("xtests") or []
                    if x.get("id") == ph.id and x.get("period") == ph.period), None)
        if row is None:
            return self.problem("unknown_id", f"{ph.raw}: the locked model has no such cross-check.", ph.raw)
        return self.copy.get(f"xtest_{row.get('result')}") or self.copy["xtest_other"]

    def _target(self, tid: str) -> dict | None:
        return next((t for t in self.job.model.get("targets") or [] if t.get("id") == tid), None)

    def _target_value(self, raw: str, target: dict, which: str) -> str | Problem:
        mid = target.get("metric") or ""
        d = self.defn(mid)
        mtype = d.get("type") or next((m.get("type") for m in self.job.model.get("metrics") or []
                                       if m.get("id") == mid), "") or ""
        return self.value_text(raw, target.get(which), mtype, target.get("status", "projection"),
                               target.get("tag", "A"), None, d)

    def tg(self, ph: Placeholder) -> str | Problem:
        target = self._target(ph.id)
        if target is None:
            return self.problem("unknown_id", f"{ph.raw}: the locked model has no such target.", ph.raw)
        if ph.field in ("from", "to"):
            return self._target_value(ph.raw, target, ph.field)
        if ph.field == "by":
            text = _date(target.get("by"))
            return text or self.problem("unknown_id", f"{ph.raw}: the target has no calendar date.", ph.raw)
        role = target.get("owner_role")
        return str(role) if role else self.problem("unknown_id", f"{ph.raw}: the target has no owner.", ph.raw)

    def src(self, ph: Placeholder) -> str | Problem:
        # {{src:<place>}} (one file only) or {{src:<file_id>:<place>}} (any place, D129); the link text is the place
        href = self.job.source_links.get(f"{ph.arg}:{ph.id}" if ph.arg else ph.id)
        if not href:
            return self.problem("unknown_id", f"{ph.raw}: no provenance link for this place in the files.", ph.raw)
        return f"[{ph.id}]({href})"

    def party(self, key: str, raw: str) -> str | Problem:
        party = self.job.parties.get(key)
        if party is None:
            return self.problem("unknown_id", f"{raw}: unknown party.", raw)
        if party.get("alias_problem"):             # Task C2: step 12 never makes or repairs an alias
            from pg.render.lints import writer_rules   # Task C3: refused as any id the resolver cannot resolve

            return self.problem("unknown_id", f"{raw}: {party['alias_problem']}", raw,
                                writer_rules()["reasons"]["party_alias_missing"])
        if self.ctx.mode == "ai":
            name = party.get("pseudonym") or ""
            if not name or re.search(r"\d", name):
                return self.problem("pseudonym_digit", f"{raw}: a pseudonym must be letters only (§9.2 item 77).",
                                    raw)
            return name
        name = party.get("real_name") or ""
        return name or self.problem("unknown_id", f"{raw}: the party has no name to print.", raw)

    def p(self, ph: Placeholder) -> str | Problem:
        return self.party(ph.id, ph.raw)

    def _cell(self, raw: str, cell: Any) -> str | Problem:
        if isinstance(cell, str):
            return cell.replace("|", "\\|")
        if not isinstance(cell, Mapping):
            return self.problem("unknown_id", f"{raw}: the table has a cell code cannot print.", raw)
        if "party" in cell:
            return self.party(str(cell["party"]), raw)
        if "metric" in cell:
            row = self.metric_row(str(cell["metric"]), str(cell.get("period")))
            if row is None:
                return self.problem("unknown_id", f"{raw}: a table cell names a figure the model lacks.", raw)
            return self.value_text(raw, row.get("value"), row.get("type") or "", row.get("status"), row.get("tag"),
                                   cell.get("fmt"), self.defn(str(cell["metric"])))
        if "value" in cell:
            return self.value_text(raw, cell.get("value"), cell.get("type") or "", cell.get("status"), cell.get("tag"),
                                   cell.get("fmt"), {})
        if "text" in cell:
            return str(cell["text"]).replace("|", "\\|")
        return self.problem("unknown_id", f"{raw}: the table has a cell code cannot print.", raw)

    def _row_name(self, raw: str, group_by: str, key: Any) -> str | Problem:
        """A registered table's row name: a party by the party rule (§9.2 item 77), a category by its label in
        registry/labels.yaml, a month by its period label; a facility or segment name as the model holds it. A key code
        cannot name is refused, never guessed."""
        if key is None or str(key).strip() == "":
            return self.problem("unknown_id", f"{raw}: a table row has no name.", raw)
        key = str(key)
        if group_by == "party_key":
            return self.party(key, raw)
        if group_by == "category":
            label = category_labels().get(key)
            if not label:
                return self.problem("unknown_id", f"{raw}: the table names a category the labels list lacks.", raw)
            return label.replace("|", "\\|")
        if group_by == "month":
            try:
                return periods.label(self.job.calendar, key)
            except (ValueError, KeyError):
                return self.problem("unknown_id", f"{raw}: the table names a month code cannot read.", raw)
        return key.replace("|", "\\|")

    def registered_table(self, ph: Placeholder, rows: list) -> str | Problem:
        """A table as the locked model holds it (both engines: one row per key, the registered columns), printed under
        the owner-approved headings of registry/metrics.yaml (decision 5 of 2026-12-01). The model gives the cells no
        V/D/A tag: they print as D (worked out from the records), and the row of money whose label question timed out
        (`unsorted_assumed`) as A (default, owner can change)."""
        tdef = registry_table_defs().get(ph.id)
        heads = (tdef or {}).get("headings")
        if not isinstance(heads, Mapping) or "key" not in heads:
            return self.problem("unknown_id", f"{ph.raw}: the registry has no headings for that table.", ph.raw)
        types = {str(c["id"]): str(c["type"]) for c in tdef.get("columns") or []}
        cols = [c for c in heads if c != "key"]
        if any(c not in types for c in cols):
            return self.problem("unknown_id", f"{ph.raw}: a heading names a column the table lacks.", ph.raw)
        lines = ["| " + " | ".join(str(heads[c]) for c in ["key", *cols]) + " |", "|" + "---|" * (len(cols) + 1)]
        for row in rows:
            if not isinstance(row, Mapping):
                return self.problem("unknown_id", f"{ph.raw}: the table has a row code cannot print.", ph.raw)
            name = self._row_name(ph.raw, str(tdef.get("group_by")), row.get("key"))
            if isinstance(name, Problem):
                return name
            tag = "A" if row.get("key") == "unsorted_assumed" else "D"
            cells = [name]
            for c in cols:
                out = self.value_text(ph.raw, row.get(c), types[c], None, tag, None, {})
                if isinstance(out, Problem):
                    return out
                cells.append(out)
            lines.append("| " + " | ".join(cells) + " |")
        return "\n".join(lines)

    def t(self, ph: Placeholder) -> str | Problem:
        if ph.id.startswith("projection_"):
            return self.projection_table(ph)
        pid, prob = self.period(ph.period, ph.raw)
        if prob:
            return prob
        table = (self.job.model.get("tables") or {}).get(ph.id)
        if isinstance(table, Mapping) and pid in table and isinstance(table[pid], list):
            return self.registered_table(ph, table[pid])
        if isinstance(table, Mapping) and pid in table and isinstance(table[pid], Mapping):
            table = table[pid]
        elif not (isinstance(table, Mapping) and table.get("period") == pid):
            table = None
        if not table or not table.get("columns"):
            return self.problem("unknown_id", f"{ph.raw}: the locked model has no such table for that period.", ph.raw)
        lines = ["| " + " | ".join(str(c) for c in table["columns"]) + " |",
                 "|" + "---|" * len(table["columns"])]
        for row in table.get("rows") or []:
            cells = []
            for cell in row:
                out = self._cell(ph.raw, cell)
                if isinstance(out, Problem):
                    return out
                cells.append(out)
            lines.append("| " + " | ".join(cells) + " |")
        return "\n".join(lines)

    # --- section 12 ------------------------------------------------------------------------------------------------
    def solution(self, raw: str) -> tuple[Any, Problem | None]:
        sol = self.job.solutions.get(self.ctx.solution_id or "")
        if sol is None:
            return None, self.problem("unknown_id", f"{raw}: no served solution for this section.", raw)
        return sol, None

    def _output(self, sol: SolutionData, scenario: str, oid: str) -> Mapping[str, Any] | None:
        result = sol.projection.get(scenario) or {}
        return next((o for o in result.get("outputs") or [] if o.get("id") == oid), None)

    def _output_text(self, raw: str, out: Mapping[str, Any]) -> str:
        if out.get("state") == "ok" and out.get("display"):
            return self.figure(raw, str(out["display"]), out.get("tag", "A"))
        key = out.get("copy_key") or "cannot_compute"
        return self.copy.get(key) or self.copy["cannot_compute"]

    def pj(self, ph: Placeholder) -> str | Problem:
        sol, prob = self.solution(ph.raw)
        if prob:
            return prob
        out = self._output(sol, ph.options.get("sc", EXPECTED), ph.field or "")
        if out is None:
            return self.problem("unknown_id", f"{ph.raw}: the projection has no such output.", ph.raw)
        if out.get("internal"):
            return self.problem("unregistered_projection", f"{ph.raw} is internal only (C7 #2).", ph.raw)
        return self._output_text(ph.raw, out)

    def projection_table(self, ph: Placeholder) -> str | Problem:
        sol, prob = self.solution(ph.raw)
        if prob:
            return prob
        if any(not sol.projection.get(s) for s in SCENARIOS):
            return self.problem("unknown_id", f"{ph.raw}: code has not worked out all three scenarios.", ph.raw)
        cols = [self.copy[f"projection_col_{s}"] for s in SCENARIOS]
        lines = ["|  | " + " | ".join(cols) + " |", "|" + "---|" * 4]
        rows = (("problem", "projection_row_problem"), ("gain", "projection_row_gain"),
                ("revenue", "projection_row_revenue"), ("cash_once", "projection_row_cash_once"),
                ("hours", "projection_row_hours"))
        notes = []
        for oid, label_key in rows:
            outs = [self._output(sol, s, oid) for s in SCENARIOS]
            if all(o is None for o in outs):
                continue
            cells = []
            tag = None
            for o in outs:
                if o is None or o.get("internal"):
                    cells.append(self.copy["cannot_compute"])
                    continue
                tag = o.get("tag", "A")
                text = str(o["display"]) if o.get("state") == "ok" and o.get("display") else \
                    (self.copy.get(o.get("copy_key") or "") or self.copy["cannot_compute"])
                if oid == "problem" and o.get("before_display") and o.get("state") == "ok":
                    text = f"{o['before_display']} → {text}"
                if oid == "hours":
                    people = self._output(sol, SCENARIOS[outs.index(o)], "people")
                    if people and people.get("state") == "ok" and people.get("display"):
                        text = f"{text} = {people['display']}"
                self.figures.append(Figure(ph.raw, text, o.get("tag", "A")))
                shown = f"`{text}`" if self.wrap == "code" else text    # IBM Plex Mono, like every figure (FU2)
                cells.append(shown.replace("|", "\\|"))
            label = sol.row_labels.get(oid) or self.copy[label_key]
            note = _note(tag, self.copy)
            lines.append(f"| {label}{' ' + note if note else ''} | " + " | ".join(cells) + " |")
            if oid == "hours":
                notes.append(self.copy["redeploy_or_reduce"])
            if oid == "cash_once":
                notes.append(self.copy["cash_once_note"])
        return "\n".join(lines + ([""] + notes if notes else []))

    def nested(self, text: str, raw: str) -> str | Problem:
        """Fill the placeholders inside a code-printed block (the analyst's templates): every one must resolve."""
        found, syntax = parse(text)
        if syntax:
            return self.problem("unknown_id", f"{raw}: the analyst's text has a placeholder that does not parse.", raw)
        out, last = [], 0
        for inner in found:
            out.append(text[last:inner.start])
            last = inner.end
            if inner.kind == "block":
                return self.problem("unknown_id", f"{raw}: the analyst's text holds a block.", raw)
            result = self.resolve(inner)
            if isinstance(result, Problem):
                return result
            out.append(result)
        out.append(text[last:])
        return "".join(out)

    def action_detail(self, ph: Placeholder) -> str | Problem:
        """{{block:action_detail:<action_id>}} (owner, 2026-12-09): the action's strength, Why, Proof, Against this
        and What would change this, printed by code from the analyst's recommendation (checked in steps 10 and 11)
        instead of being rewritten by the writer. In a client render the strength is the confirmed row's."""
        c, d = self.copy, self.job.action_details.get(ph.arg or "")
        if not d:
            return self.problem("unknown_id", f"{ph.raw}: action {ph.arg} carries no analyst recommendation.", ph.raw)
        strength = d.get("strength") or ""
        row = (self.job.playbook_actions or {}).get(ph.arg or "")
        if self.ctx.mode == "client" and getattr(row, "strength", None):
            strength = row.strength
        parts = [_fill_slots(c["action_detail_strength"],
                             strength=c.get(f"action_detail_strength_{strength}") or strength)]
        for key, tpl in (("action_detail_why", d.get("why_tpl")), (None, None),
                         ("action_detail_against", d.get("against_tpl")),
                         ("action_detail_change", d.get("change_tpl"))):
            if key is None:                               # Proof, after Why
                proof = [self.nested("{{" + ref + "}}", ph.raw) for ref in d.get("proof") or []]
                bad = next((x for x in proof if isinstance(x, Problem)), None)
                if bad is not None:
                    return bad
                if proof:
                    parts.append(_fill_slots(c["action_detail_proof"], proof=", ".join(proof)))
                continue
            if not tpl:
                return self.problem("unknown_id", f"{ph.raw}: the analyst's recommendation for {ph.arg} has no "
                                    f"{key.rsplit('_', 1)[1]} text.", ph.raw)
            text = self.nested(tpl, ph.raw)
            if isinstance(text, Problem):
                return text
            parts.append(c[key].replace("‹text›", text))
        return "\n\n".join(parts)

    def block(self, ph: Placeholder) -> str | Problem:
        c = self.copy
        if ph.id in ACTION_BLOCKS:
            known = ph.arg in self.job.action_owner_roles or any(
                t.get("action_id") == ph.arg for t in self.job.model.get("targets") or [])
            if not known:
                return self.problem("unknown_id", f"{ph.raw}: no analyst action with that id.", ph.raw)
            if self.ctx.mode == "client":           # 02 §12.3, W-21: actions only from confirmed rows
                row = (self.job.playbook_actions or {}).get(ph.arg or "")
                if row is None or getattr(row, "status", None) != "shown":
                    why = getattr(row, "reason", None) or ("no recommendation row" if row is None
                                                           else f"its row is {row.status}")
                    return self.problem("action_unconfirmed", f"{ph.raw}: action {ph.arg} has no confirmed "
                                        f"recommendation ({why}), so it is not shown.", ph.raw,
                                        reason="EVIDENCE_UNCONFIRMED")
            if ph.id == "action_detail":
                return self.action_detail(ph)
            target = next((t for t in self.job.model.get("targets") or [] if t.get("action_id") == ph.arg), None)
            if target is not None and target.get("to") is not None and _date(target.get("by")):
                to = self._target_value(ph.raw, target, "to")
                if isinstance(to, Problem):
                    return to
                owner = target.get("owner_role") or self.job.action_owner_roles.get(ph.arg or "") or ""
                return _fill_slots(c["target_and_date"], to=to, by=_date(target.get("by")) or "", owner=owner)
            role = (target or {}).get("owner_role") or self.job.action_owner_roles.get(ph.arg or "")
            if not role:
                return self.problem("unknown_id", f"{ph.raw}: no analyst action with that id.", ph.raw)
            return _fill_slots(c["target_unset"], owner=role)
        if ph.id in CAVEAT_BLOCKS:                    # the caveat a person required for that finding, exactly
            tpl = self.job.caveats.get(ph.arg or "")
            if not tpl:
                return self.problem("unknown_id", f"{ph.raw}: no caveat was required for {ph.arg}.", ph.raw)
            return self.nested(tpl, ph.raw)
        if ph.id in PANEL_BLOCKS:
            return self.job.turnaround or c["turnaround_not_measurable"]
        if ph.id in FORECAST_BLOCKS:
            key = "block:" + ph.id + (f":{ph.arg}" if ph.arg else "")
            text = self.job.forecast_values.get(key)
            return text if text is not None else self.problem("unknown_id", f"{ph.raw}: not worked out.", ph.raw)
        sol, prob = self.solution(ph.raw)
        if prob:
            return prob
        if ph.id == "solution_recommendation":
            if not sol.recommendation_md:
                return self.problem("recommendation_unconfirmed", f"{ph.raw}: the tested recommendation is not "
                                    "confirmed, so it is not shown.", ph.raw, reason="EVIDENCE_UNCONFIRMED")
            return sol.recommendation_md
        if ph.id == "projection_note":
            if not sol.period_label:
                return self.problem("unknown_id", f"{ph.raw}: the projection has no period.", ph.raw)
            return _fill_slots(c["projection_note"], period=sol.period_label)
        if ph.id == "projection_link":
            if not sol.projection_url:
                return self.problem("unknown_id", f"{ph.raw}: no link to the dashboard projection.", ph.raw)
            return f"[{c['projection_link']}]({sol.projection_url})"
        if ph.id == "build_confirmed":
            confirmed = _date(sol.confirmed_on) if sol.client_visible else None
            if confirmed is None:
                if self.ctx.mode == "ai":                     # the tester's preview may come before the build check
                    return c["waiting_build_check"]
                return self.problem("not_confirmed", f"{ph.raw}: no builder has confirmed this solution.", ph.raw,
                                    reason="SOLUTION_NOT_TESTED")
            parts = [_fill_slots(c["build_confirmed"], date=confirmed)]
            if sol.weeks_low is not None and sol.weeks_high is not None:
                parts.append(_fill_slots(c["build_weeks_line"], weeks_low=str(sol.weeks_low),
                                         weeks_high=str(sol.weeks_high)))
            text = " ".join(parts)
            if sol.includes:
                text += "\n\n" + c["build_includes_heading"] + ":\n\n" + "\n".join(f"- {i}" for i in sol.includes)
            return text
        if ph.id == "fair_note":
            return c["fair_note"]
        if ph.id == part8_block()["use"]:                                 # Task E1c: the one registered name
            return _fill_slots(c["request_quote_fallback"], email=self.job.quote_to)
        return self.problem("unknown_id", f"{ph.raw} is not a known block.", ph.raw)

    def forecast(self, ph: Placeholder) -> str | Problem:
        text = self.job.forecast_values.get(ph.body)
        if text is None:
            return self.problem("unknown_id", f"{ph.raw}: code has not worked out this forecast field.", ph.raw)
        if ph.kind not in ("fc", "fi", "fa"):
            return text
        # a forecast figure is tag A; section 2a and its registry copy label it "Forecast" themselves (15 §9), so no
        # extra "(assumption)" note is added here
        self.figures.append(Figure(ph.raw, text, "A"))
        return f"`{text}`" if self.wrap == "code" else text

    def resolve(self, ph: Placeholder) -> str | Problem:
        if ph.kind in FORECAST_KINDS:
            return self.forecast(ph)
        return getattr(self, ph.kind)(ph)


def fill(text: str, ctx: RenderContext, *, wrap: str = "plain") -> Filled:
    """Fill every placeholder of one section. wrap="code" puts figures in `backticks` (rendered in IBM Plex Mono);
    "plain" leaves them bare (the tester's preview). A placeholder that fails stays as written and its problem is
    returned; a caller must never ship text with problems."""
    if wrap not in ("plain", "code"):
        raise ValueError("wrap must be 'plain' or 'code'")
    problems = list(section_problems(ctx))
    found, syntax = parse(text)
    problems += [Problem(p.reason, p.kind, p.message, ctx.section_id, None, p.excerpt) for p in syntax]
    resolver = _Resolver(ctx, wrap)
    out, last = [], 0
    for ph in found:
        out.append(text[last:ph.start])
        last = ph.end
        prob = placement_problem(ph, ctx)
        result = prob if prob else resolver.resolve(ph)
        if isinstance(result, Problem):
            problems.append(result)
            out.append(ph.raw)
        else:
            out.append(result)
    out.append(text[last:])
    # 04 §14.4 / §15 S-5 (Task C, C2): the job's known account numbers are masked; any other run that looks like one
    # is left as printed and reported, never masked silently
    from pg.render.redact import mask, output_problems

    text = mask("".join(out), ctx.job.account_numbers)
    problems += output_problems(text, ctx.section_id, ctx.job.account_numbers)
    return Filled(text, problems, resolver.figures)


def check(text: str, ctx: RenderContext) -> list[Problem]:
    """Every placeholder problem of one section (syntax, placement, resolution), [] when all resolve."""
    return fill(text, ctx).problems


def figure_tag(ph: Placeholder, job: JobData, section_id: str = "s1") -> str | None:
    """The V / D / A tag a figure placeholder will print with (None: not a figure, or it does not resolve). Used by
    the headline and tag lints."""
    if ph.kind not in FIGURE_KINDS:
        return None
    if ph.kind == "tg":
        return "A" if ph.field in ("from", "to") else None
    if ph.kind in ("fc", "fi", "fa"):
        return "A"
    try:
        ctx = RenderContext(job, section_id, "ai")
    except ValueError:
        return None
    resolver = _Resolver(ctx, "plain")
    if placement_problem(ph, ctx) is not None:
        return "A" if ph.kind == "pj" else None
    result = resolver.resolve(ph)
    if isinstance(result, Problem) or not resolver.figures:
        return None
    return resolver.figures[-1].tag
