"""Sub-step 10a Opportunity radar: the rules engine, the submit checks and the item store (04 step 10a, §6.7a.4,
gate G10a; 11-PROACTIVE §3, §2.3 noise budget, §9.1; CLAUDE.md §9.2 items 107, 122, 128, 129; NN-10..NN-12).

    from pg.prescribe.radar import candidates, handle_radar, list_items
    served = candidates(conn, job_id, efm_version)      # code runs registry/radar_rules.yaml over the locked model
    handle_radar(conn, ctx)                              # the owner handler of pg_submit_radar (radar.v1)
    list_items(conn, job_id, include_proposed=False)     # the display shape (shown items only by default)

What code does and what it never does:
- `scan` reads locked figures (metrics and forecasts of the model), rule params and the job's facts; it adds,
  divides and compares them with exact decimals to decide whether a rule fires and to rank candidates. It never
  makes a new figure a person sees: every number shown is a locked figure or a rule param, formatted by
  pg.core.format. A rule that lacks a figure, a document type, an x-test or enough periods "could not run" and
  is counted, never guessed.
- Suppression before the AI sees anything (11 §3.3): asked_about (an issue-tree leaf or a finding cite), repeat
  not worse, muted, in_whats_coming, overlaps (higher severity kept), subject cap.
- `check_submission` is the pure part of the code checks C-R1..C-R12 (11 §3.8); `handle_radar` adds C-R9 (proof
  confirmed by pg.prescribe.recommend.confirm_evidence) and C-R10, then stores each chosen item in `radar_items`
  as proposed (DDL status 'draft'). G10a (services/orchestrator/prescribe/radar_step.py) makes them 'shown'.
- Real clients are refused while registry/radar_rules.yaml is a draft (CLAUDE.md §9.2 items 101, 129).

Spec points decided here (reported in the P2-a report):
- radar_items (02 DDL, db/migrations/0002_contract.sql) holds chosen items only, with statuses draft / tested /
  shown / rejected / superseded; "proposed" (11 §3.8) is stored as 'draft'. Candidates and held-back candidates
  live in the task's candidates slice and the G10a evidence, not in radar_items (the DDL needs the AI's texts).
- Proof: the DDL keeps a radar item's proof in `proof_enc` with `proof_confirmed` (0002 line 313), and
  `recommendations.subject_type` has no 'radar_item'; so each item's proof goes through recommend.confirm_evidence
  and recommend.cap_strength (the one confirmation code), and is stored in proof_enc with the code strength.
- Model forecasts: the EFM contract has no `forecasts` section yet; a rule whose figure is a forecast reads
  `doc["forecasts"]` when present ({id, subject, format, fields{"middle@<period>": "<decimal>", ...}}) and
  otherwise could not run.
"""

from __future__ import annotations

import functools
import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable, Mapping

import yaml

from pg.analysis.input_gate import contract
from pg.audit import append
from pg.core.errors import TivorError
from pg.core.format import fmt
from pg.core.log import get_logger

log = get_logger(__name__)

REGISTRY = Path(__file__).resolve().parents[4] / "registry"
RULES_FILE = REGISTRY / "radar_rules.yaml"
PURPOSE = "prescribe.radar"
SEVERITIES = ("high", "medium", "low")
TAG_WORD = {"V": "VERIFIED", "D": "DERIVED", "A": "ASSUMPTION"}
STATUS_TAGS = {"verified": {"V"}, "derived": {"D"}, "assumption": {"A"}}
NOT_CHOSEN = ("covered_by_question", "not_material", "weaker", "cannot_follow_proof")
DISPLAY_STATUS = {"draft": "proposed", "tested": "tested", "shown": "shown"}
DEFAULT_MAX_ITEMS = 3
CANDIDATES_KEY = "radar_candidates"

# 05-UI §3.2, the only banned-word list (dashboard scope applies to block 6); kept in step with
# services/api/routes/activity.py BANNED_WORDS.
BANNED_WORDS = (
    "gate", "layer", "tester", "test agent", "route", "vendor", "model", "llm", "lane", "recipe", "template",
    "parser", "locator", "schema", "extraction", "extract", "reconciliation", "reconcile", "mcp", "connector",
    "task", "lease", "worker", "provenance", "pipeline", "g5", "g14", "unproven", "proved", "needs review",
    "confidence", "accuracy", "agent", "orchestrator", "hash", "efm", "freeze", "override", "accept anyway",
    "radar", "module", "registry", "lever", "guarantee", "guaranteed", "back-test", "backtest", "champion",
    "challenger", "drift", "structural break", "interval", "quantile", "probability", "token", "oauth", "api",
)

# 04 §14.3 rule 4: number words (with its exception phrases removed first).
_NUMBER_WORDS = re.compile(
    r"\b(zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|"
    r"seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|"
    r"billion|lakh|lakhs|crore|crores|dozen|percent|per cent|half|halved|double|doubled|triple|tripled|twice|"
    r"thrice)\b|\b(third|quarter)s?\s+of\b", re.IGNORECASE)
_NUMBER_WORD_EXCEPTIONS = re.compile(
    r"\b(quarter by quarter|quarter-on-quarter|one of|no one|anyone|someone|one-off|one-time)\b", re.IGNORECASE)

_PH = re.compile(r"\{\{([^{}]*)\}\}")
_SLOT = re.compile(r"\$([a-z_]+)")
_MREF = re.compile(r"^m:([a-z][a-z0-9_]*)(?:\[([^\]\s]+)\])?@(\$?[A-Za-z0-9_-]+)$")
_FCREF = re.compile(r"^fc:([a-z][a-z0-9_]*)(?:\[([^\]\s]+)\])?\.([a-z_]+)(?:@(\$?[A-Za-z0-9_-]+))?$")
_SERIES = re.compile(r"^m:([a-z][a-z0-9_]*)(?:\[([^\]\s]+)\])?$")
_REF = re.compile(r"^([a-z][a-z0-9_]*(?:\[[^\]\s]+\])?)@([A-Za-z0-9-]+)$")
_TABLE = re.compile(r"table\s+([a-z_]+)")
_CID_BAD = re.compile(r"[^A-Za-z0-9_.:-]")
_SENTENCE_END = re.compile(r"[.!?](?=\s|$)")
PER_SLOT = {"category": ("category", "category"), "currency": ("currency", "currency"),
            "covenant": ("fact", "fact"), "kpi": ("kpi", "kpi")}          # per -> (slot name, subject kind)
OP_WORDS = {"lt": "is below", "le": "is at or below", "gt": "is above", "ge": "is at or above", "eq": "equals",
            "is_set": "has a date"}


class _Missing(Exception):
    """A figure the rule needs is not in the locked model (or not measured): the rule could not run."""


# --- the catalogue ----------------------------------------------------------------------------------------------

@functools.lru_cache(maxsize=4)
def _load(path: str, sha: str) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def registry_sha(path: Path | None = None) -> str:
    return hashlib.sha256((path or RULES_FILE).read_bytes()).hexdigest()


def load_rules(path: Path | None = None) -> dict:
    """registry/radar_rules.yaml, parsed (cached by content hash)."""
    path = path or RULES_FILE
    return _load(str(path), registry_sha(path))


def rules_status(path: Path | None = None) -> str:
    return str((load_rules(path) or {}).get("status") or "draft")


def band_params(rule: dict) -> list[str]:
    """Every param name the rule's bands, materiality and repeat setting refer to (registry lint PR-38)."""
    names: list[str] = []
    for band in ((rule.get("test") or {}).get("bands") or {}).values():
        for clause in (band.get("all") or band.get("any") or []):
            (kind, body), = clause.items()
            if kind in ("cmp", "share") and body.get("param"):
                names.append(body["param"])
            elif kind == "trend":
                names += [body["consecutive"], body["min_total_change"]]
            elif kind == "below_year_ago":
                names += [body["consecutive"]] + ([body["min_drop"]] if body.get("min_drop") else [])
            elif kind == "spike":
                names += [body["factor"], body["history_periods"]]
    mat = (rule.get("minimum_evidence") or {}).get("materiality")
    if mat:
        names.append(mat["min_param"])
    if rule.get("repeat_if_worse_by"):
        names.append(rule["repeat_if_worse_by"])
    return names


def max_items(settings: Mapping[str, Any] | None) -> int:
    """Setting radar_max_items (02 §5.6, snapshot; 1-3, default 3, owner can change)."""
    raw = (settings or {}).get("radar_max_items", DEFAULT_MAX_ITEMS)
    try:
        value = int(str(raw))
    except ValueError:
        return DEFAULT_MAX_ITEMS
    return min(max(value, 1), DEFAULT_MAX_ITEMS)


# --- the scan context and result -------------------------------------------------------------------------------

@dataclass(frozen=True)
class ScanContext:
    """Everything a scan reads. `metrics` are figure objects of the locked model (04 §10.3), unchanged."""
    country: str
    industry: str | None
    currency: str
    fy_start_month: int
    metrics: list[dict]
    tables: Mapping[str, Any] = field(default_factory=dict)
    xtests: list[dict] = field(default_factory=list)
    forecasts: list[dict] = field(default_factory=list)
    fact_kinds: frozenset[str] = frozenset()       # kinds and subjects of the client's active facts
    doc_types: frozenset[str] = frozenset()        # 04 §6.3 doc types of the job's readable files
    asked_about: frozenset[str] = frozenset()      # metric ids the issue tree or a finding already covers
    previous: Mapping[str, str] = field(default_factory=dict)   # candidate_id -> figure value shown last job
    muted: frozenset[str] = frozenset()            # candidate ids muted for this client
    whats_coming: frozenset[str] = frozenset()     # subject keys shown in block 5b on this job
    pack: str | None = None                        # the client's dashboard style (clients.dashboard_pack, 09 §4.5)
    fy_week_end: str | None = None                 # a 52/53-week year (pg.core.periods)
    benchmarks: Mapping[str, dict] = field(default_factory=dict)   # metric id -> industry range (pg.ext.compare)


@dataclass
class ScanResult:
    served: list[dict]
    suppressed: list[dict]
    could_not_run: list[dict]
    rules_total: int
    rules_disabled: int
    rules_applicable: int
    rules_evaluated: int
    fired: int

    def stats(self) -> dict[str, Any]:
        by_reason: dict[str, int] = {}
        for s in self.suppressed:
            by_reason[s["reason"]] = by_reason.get(s["reason"], 0) + 1
        return {"rules_total": self.rules_total, "rules_disabled": self.rules_disabled,
                "rules_applicable": self.rules_applicable, "rules_evaluated": self.rules_evaluated,
                "could_not_run": len(self.could_not_run), "fired": self.fired, "served": len(self.served),
                "suppressed": len(self.suppressed), "suppressed_by_reason": by_reason}


# --- periods ------------------------------------------------------------------------------------------------------

class _Periods:
    def __init__(self, ids: Iterable[str], country: str, fy_start_month: int, fy_week_end: str | None = None) -> None:
        self.parsed: dict[str, contract.Period] = {}
        for pid in set(ids):
            p = contract.parse_period(pid, country=country, fy_start_month=fy_start_month, fy_week_end=fy_week_end)
            if p is not None and p.kind != "all":
                self.parsed[pid] = p
        self.by_kind: dict[str, list[str]] = {}
        for pid, p in sorted(self.parsed.items(), key=lambda kv: kv[1].start):
            self.by_kind.setdefault(p.kind, []).append(pid)

    def series(self, grain: str) -> list[str]:
        return list(self.by_kind.get(grain, []))

    def year_ago(self, pid: str) -> str | None:
        p = self.parsed.get(pid)
        if p is None:
            return None
        start = p.start
        target = start.replace(year=start.year - 1, day=min(start.day, 28)) if start.month == 2 and start.day == 29 \
            else start.replace(year=start.year - 1)
        return next((q for q in self.by_kind.get(p.kind, []) if self.parsed[q].start == target), None)

    def consecutive(self, a: str, b: str) -> bool:
        return self.parsed[a].end + timedelta(days=1) == self.parsed[b].start


# --- one rule, one subject ----------------------------------------------------------------------------------------

def _dec(value: Any) -> Decimal:
    if isinstance(value, float):
        raise TypeError("a float reached the radar; every value must be a decimal string")
    try:
        return Decimal(str(value))
    except InvalidOperation as err:
        raise _Missing(f"{value!r} is not a decimal") from err


class _Env:
    """One rule evaluated for one subject: slot bindings, figure lookups and what was read."""

    def __init__(self, ctx: ScanContext, figs: dict, periods: _Periods, rule: dict, slots: dict[str, str],
                 allowed_tags: set[str]) -> None:
        self.ctx, self.figs, self.periods, self.rule, self.slots = ctx, figs, periods, rule, slots
        self.allowed_tags = allowed_tags
        self.params = rule.get("params") or {}
        self.used: list[str] = []                   # bound metric refs read ("id@period")
        self.values: dict[str, str] = {}             # ref -> exact value read
        self.outside: list[dict] = []                # industry ranges a benchmark clause compared with (proof)

    def bind(self, text: str) -> str:
        return _SLOT.sub(lambda m: self.slots.get(m.group(1), m.group(0)), text)

    def param(self, name: str) -> Decimal:
        if name not in self.params:
            raise _Missing(f"the rule names a param {name} it does not declare")
        return _dec(self.params[name]["value"])

    def count(self, name: str) -> int:
        return int(self.param(name))

    def metric(self, metric_id: str, period: str, *, record: bool = True) -> Decimal:
        fig = self.figs.get((metric_id, period))
        if fig is None:
            raise _Missing(f"{metric_id} for {period} is not in the locked model")
        if fig.get("status") == "not_measurable" or not isinstance(fig.get("value"), str):
            raise _Missing(f"{metric_id} for {period} is not measurable from these files")
        if fig.get("tag") not in self.allowed_tags:
            raise _Missing(f"{metric_id} for {period} is not a verified or derived figure")
        ref = f"{metric_id}@{period}"
        if record and ref not in self.used:
            self.used.append(ref)
        value = _dec(fig["value"])
        self.values[ref] = fig["value"]
        return value

    def forecast(self, fid: str, field_name: str, period: str | None) -> Decimal:
        fc = _forecast(self.ctx, fid)
        if fc is None:
            raise _Missing(f"the forecast {fid} is not in the locked model")
        key = f"{field_name}@{period}" if period else field_name
        raw = (fc.get("fields") or {}).get(key)
        if raw is None:
            raise _Missing(f"the forecast {fid} has no {key}")
        self.values[f"fc:{fid}.{key}"] = str(raw)
        return _dec(raw)

    def ref(self, ref: str) -> Decimal:
        bound = self.bind(ref)
        m = _MREF.match(bound)
        if m:
            mid = f"{m.group(1)}[{m.group(2)}]" if m.group(2) else m.group(1)
            if m.group(3).startswith("$"):
                raise _Missing(f"the period {m.group(3)} has no value for this job")
            return self.metric(mid, m.group(3))
        f = _FCREF.match(bound)
        if f:
            fid = f"{f.group(1)}[{f.group(2)}]" if f.group(2) else f.group(1)
            if f.group(4) and f.group(4).startswith("$"):
                raise _Missing(f"the period {f.group(4)} has no value for this job")
            return self.forecast(fid, f.group(3), f.group(4))
        raise _Missing(f"the reference {ref} is not one the radar can read")

    def series_values(self, series: str, grain: str, n: int) -> list[tuple[str, Decimal]]:
        m = _SERIES.match(self.bind(series))
        if not m:
            raise _Missing(f"the series {series} is not one the radar can read")
        mid = f"{m.group(1)}[{m.group(2)}]" if m.group(2) else m.group(1)
        pids = self.periods.series(grain)
        if len(pids) < n:
            raise _Missing(f"{mid} needs {n} periods at the {grain} level")
        picked = pids[-n:]
        return [(p, self.metric(mid, p)) for p in picked]


def _forecast(ctx: ScanContext, fid: str) -> dict | None:
    return next((f for f in ctx.forecasts if f.get("id") == fid and f.get("status", "forecast") == "forecast"), None)


_OPS = {"lt": lambda v, p: v < p, "le": lambda v, p: v <= p, "gt": lambda v, p: v > p, "ge": lambda v, p: v >= p,
        "eq": lambda v, p: v == p}


def _clear(v: Decimal, p: Decimal, holds: bool) -> bool:
    """11 §3.8 strength: "the value is beyond the band by its own size again"."""
    return holds and (abs(v - p) >= abs(p) if p != 0 else True)


def _clause(clause: dict, env: _Env) -> tuple[bool, bool]:
    """(holds, clear margin). Raises _Missing when a needed figure is not there (is_set: False instead)."""
    (kind, body), = clause.items()
    if kind == "cmp":
        if body["op"] == "is_set":
            try:
                env.ref(body["ref"])
                return True, False
            except _Missing:
                return False, False
        v, p = env.ref(body["ref"]), env.param(body["param"])
        holds = _OPS[body["op"]](v, p)
        return holds, _clear(v, p, holds)
    if kind == "share":
        num, den = env.ref(body["ref"]), env.ref(body["of"])
        if den == 0:
            return False, False
        v, p = num / den, env.param(body["param"])
        holds = _OPS[body["op"]](v, p)
        return holds, _clear(v, p, holds)
    if kind == "trend":
        n = env.count(body["consecutive"])
        pts = env.series_values(body["series"], body["grain"], n + 1)
        vals = [v for _, v in pts]
        up = body["direction"] == "up"
        steps = all((b > a) if up else (b < a) for a, b in zip(vals, vals[1:]))
        total = (vals[-1] - vals[0]) if up else (vals[0] - vals[-1])
        need = env.param(body["min_total_change"])
        holds = steps and total >= need
        return holds, holds and total >= 2 * need
    if kind == "below_year_ago":
        n = env.count(body["consecutive"])
        pts = env.series_values(body["series"], body["grain"], n)
        drop = env.param(body["min_drop"]) if body.get("min_drop") else None
        holds, clear = True, True
        m = _SERIES.match(env.bind(body["series"]))
        mid = f"{m.group(1)}[{m.group(2)}]" if m.group(2) else m.group(1)
        for pid, v in pts:
            ya = env.periods.year_ago(pid)
            if ya is None:
                raise _Missing(f"{mid} has no figure a year before {pid}")
            before = env.metric(mid, ya)
            if not v < before:
                holds = False
            elif drop is not None and (before <= 0 or (before - v) / before < drop):
                holds = False
            clear = clear and before > 0 and (before - v) / before >= 2 * (drop or Decimal("0"))
        return holds, holds and clear
    if kind == "spike":
        h = env.count(body["history_periods"])
        pts = env.series_values(body["series"], body["grain"], h + 1)
        latest, history = pts[-1][1], [v for _, v in pts[:-1]]
        factor = env.param(body["factor"])
        top = max(history)
        holds = latest > factor * top
        return holds, holds and latest > 2 * factor * top
    if kind == "fact_absent":
        return body["kind"] not in env.ctx.fact_kinds, False
    if kind == "benchmark":
        # A pack value the owner confirmed (09 §4.7) is used first; else an owner-approved range from a public
        # source (add-on C-10, pg.ext.compare). Merged 2026-12-02: both ways were built on separate branches.
        if _benchmark(env.ctx, env.slots.get("kpi")) is None:
            return _ext_benchmark(body, env)
        # 09 §4.7: the pack's owner-confirmed reference value for this KPI and the client's country. "outside" holds
        # when the latest full year is on the worse side; clear when it is beyond it by a fifth or more.
        mid = env.slots.get("kpi")
        bm = _benchmark(env.ctx, mid)
        if mid is None or bm is None:
            raise _Missing("the client's industry has no confirmed reference value for this number")
        year = env.slots.get("fy")
        if not year:
            raise _Missing("there is no full year to compare")
        v, ref = env.metric(mid, year), _dec(bm["reference_value"])
        env.values[f"benchmark:{mid}"] = str(bm["reference_value"])
        worse_below = bm["worse_when"] == "below"
        holds = v < ref if worse_below else v > ref
        margin = abs(ref) / 5
        return holds, holds and (v <= ref - margin if worse_below else v >= ref + margin)
    raise _Missing(f"the clause {kind} is not one the radar knows")


def _pack_doc(pack: str | None) -> dict:
    if not pack:
        return {}
    from pg.prescribe.dashboard_spec import load_pack, pack_ids
    return load_pack(pack)[0] if pack in pack_ids() else {}


def _benchmark(ctx: ScanContext, metric_id: str | None) -> dict | None:
    """The pack's benchmark for one KPI and the client's country, only when the owner confirmed it."""
    for b in _pack_doc(ctx.pack).get("benchmarks") or []:
        if b.get("metric") == metric_id and b.get("country") == ctx.country and b.get("confirmed_by"):
            return b
    return None


def _ext_benchmark(body: dict, env: _Env) -> tuple[bool, bool]:
    """rr_industry_benchmark (add-on C-10 §4): the client's figure for its latest full year against an industry range
    a publisher gives for the same calendar year (pg.ext.compare.ranges_for_job). Same terms only (H-11): a client
    whose year is not the calendar year, or a range of another year, cannot be compared, and the rule says so."""
    mid = env.bind("$kpi") if body.get("metric_from_pack") else str(body.get("metric") or "")
    rng = env.ctx.benchmarks.get(mid)
    if rng is None:
        raise _Missing(f"no owner-approved industry range from a public source for {mid} yet")
    if env.ctx.fy_start_month != 1:
        raise _Missing("the industry range covers a calendar year; this client's year starts in another month")
    fy = env.slots.get("fy")
    if not fy:
        raise _Missing(f"{mid} has no full year in the locked model")
    if fy != f"FY{rng['year']}":
        raise _Missing(f"the industry range is for {rng['year']}; the client's latest full year is {fy}")
    v = env.metric(mid, fy)
    low, high = Decimal(str(rng["low"])), Decimal(str(rng["high"]))
    side = body.get("side", "outside")
    below, above = v < low, v > high
    holds = (below or above) if side == "outside" else below if side == "below" else above
    if holds:
        env.outside.append(dict(rng, low=str(low), high=str(high)))
    bound = low if below else high
    return holds, _clear(v, bound, holds) if bound != 0 else holds


def _band(band: dict, env: _Env) -> tuple[bool, bool]:
    if "all" in band:
        results = [_clause(c, env) for c in band["all"]]
        return all(h for h, _ in results), all(c for _, c in results)
    missing: _Missing | None = None
    for clause in band.get("any") or []:
        try:
            holds, clear = _clause(clause, env)
        except _Missing as err:
            missing = err
            continue
        if holds:
            return True, clear
    if missing is not None:
        raise missing
    return False, False


def _severity(rule: dict, env: _Env) -> tuple[str | None, bool, str | None, list[str]]:
    """(severity, clear margin, the first clause of the band that held, notes on bands that could not be checked).
    Bands are tried high first; a band that cannot be checked is skipped (and noted) so a lower band may hold."""
    bands = (rule.get("test") or {}).get("bands") or {}
    notes: list[str] = []
    for sev in SEVERITIES:
        if sev not in bands:
            continue
        try:
            holds, clear = _band(bands[sev], env)
        except _Missing as err:
            notes.append(f"{sev}: {err}")
            continue
        if holds:
            clauses = bands[sev].get("all") or bands[sev].get("any") or []
            return sev, clear, (clauses[0] if clauses else None), notes
    return None, False, None, notes


def _applies(rule: dict, ctx: ScanContext) -> bool:
    aw = rule.get("applies_when") or {}
    if ctx.country not in (aw.get("countries") or []):
        return False
    inds = aw.get("industries", "all")
    if inds != "all" and ctx.industry not in (inds or []):
        return False
    if ctx.industry in (aw.get("exclude_industries") or []):
        return False
    if any(f not in ctx.fact_kinds for f in aw.get("facts_required") or []):
        return False
    if any(d not in ctx.doc_types for d in aw.get("doc_types_required") or []):
        return False
    groups = aw.get("doc_types_required_any_of")
    if groups and not any(all(d in ctx.doc_types for d in g) for g in groups):
        return False
    return True


def _base(metric: str) -> str:
    return metric.split("[", 1)[0]


def _table_rows(ctx: ScanContext, name: str) -> list[dict] | None:
    """A table's rows: `{"rows": [...]}`, a plain list, or the locked model's own layout (04 §10.3), rows per period
    `{"<period id>": [...], "ALL": [...]}`, of which the latest fiscal year with rows is read. Found 2026-11-30 (0-10
    job run): the model's top_customers is per period, so the concentration rule could never run."""
    table = ctx.tables.get(name)
    if isinstance(table, dict):
        table = table["rows"] if "rows" in table else _latest_year_rows(ctx, table)
    return table if isinstance(table, list) else None


def _latest_year_rows(ctx: ScanContext, by_period: Mapping[str, Any]) -> list | None:
    years = []
    for pid, rows in by_period.items():
        p = contract.parse_period(str(pid), country=ctx.country, fy_start_month=ctx.fy_start_month,
                                  fy_week_end=ctx.fy_week_end)
        if p is not None and p.kind == "year" and isinstance(rows, list) and rows:
            years.append((p.start, pid))
    return by_period[max(years)[1]] if years else None


def _row_party(row: Any) -> str | None:
    """A row's party key: `party_key`, or `key` as the locked model's party tables name it."""
    if not isinstance(row, dict):
        return None
    key = row.get("party_key") or row.get("key")
    return str(key) if key else None


def _party_table(rule: dict) -> str | None:
    slot = (rule.get("subject_slots") or {}).get("party")
    if slot:
        m = _TABLE.search(slot)
        return m.group(1) if m else None
    metric = str(rule.get("metric") or "")
    if (rule.get("minimum_evidence") or {}).get("parties_min"):
        return "top_customers" if "customer" in metric else "top_suppliers" if "supplier" in metric else None
    return None


def _subjects(rule: dict, ctx: ScanContext, figs: dict) -> list[tuple[str | None, str, dict[str, str]]]:
    """[(subject kind, subject value, extra slots)]; [(None, '', {})] for a rule with no subject.
    Raises _Missing when the rule needs subjects and has none."""
    per = rule.get("per")
    if per == "kpi":
        # one subject per KPI of the client's pack that has a confirmed benchmark for the client's country (09 §4.7),
        # then each client metric with an owner-approved industry range from a public source (add-on C-10)
        kpis = {k["metric"]: k for k in _pack_doc(ctx.pack).get("kpis") or []}
        from pg.prescribe.recommend import _TYPE_FORMAT       # a KPI whose figure cannot be shown is never a subject
        shown = {mid for (mid, _p), f in figs.items() if f.get("type") in _TYPE_FORMAT}
        found = [(m, str(kpis[m].get("label") or m)) for m in kpis if _benchmark(ctx, m) is not None and m in shown]
        if _uses_pack_benchmark(rule):
            have = {m for m, _ in found}
            found += [(m, m.replace("_", " ")) for m in sorted(ctx.benchmarks)
                      if m not in have and any(mid == m for mid, _ in figs)]
        if not found:
            raise _Missing("no key number of this industry has both a confirmed reference value and a figure, and "
                           "there is no owner-approved industry range from a public source for this client yet")
        return [("kpi", m, {"kpi": m, "kpi_label": label}) for m, label in found]
    if per:
        slot, kind = PER_SLOT.get(per, (per, per))
        base = _base(str(rule["metric"]))
        found = sorted({mid[len(base) + 1:-1] for mid, _ in figs if mid.startswith(base + "[") and mid.endswith("]")})
        found = [s for s in found if s not in (rule.get("exclude_subjects") or [])]
        if not found:
            raise _Missing(f"there is no {per} in the locked model for {base}")
        return [(kind, s, {slot: s, f"{slot}_label": s.replace("_", " ")}) for s in found]
    if (rule.get("subject_slots") or {}).get("party"):
        name = _party_table(rule)
        rows = _table_rows(ctx, name) if name else None
        key = _row_party(rows[0]) if rows else None
        if not key:
            raise _Missing(f"the table {name} with its parties is not in the locked model")
        return [("party", key, {"party": key})]
    return [(None, "", {})]


def _uses_pack_benchmark(rule: dict) -> bool:
    return any("benchmark" in c and (c["benchmark"] or {}).get("metric_from_pack")
               for band in ((rule.get("test") or {}).get("bands") or {}).values()
               for c in band.get("all") or band.get("any") or [])


def _slots(rule: dict, periods: _Periods, extra: dict[str, str]) -> dict[str, str]:
    grain = rule.get("grain", "year")
    s = periods.series(grain)
    q, y = periods.series("quarter"), periods.series("year")
    out = dict(extra)
    if s:
        out["latest"] = s[-1]
        if len(s) > 1:
            out["prev"] = s[-2]
        ya = periods.year_ago(s[-1])
        if ya:
            out["year_ago"] = ya
        window = None
        for band in ((rule.get("test") or {}).get("bands") or {}).values():
            for clause in band.get("all") or band.get("any") or []:
                if "trend" in clause:
                    try:
                        window = int(Decimal(str(rule["params"][clause["trend"]["consecutive"]]["value"]))) + 1
                    except (KeyError, InvalidOperation):
                        window = None
        if window is None:
            window = int((rule.get("minimum_evidence") or {}).get("periods_min") or 1)
        if len(s) >= window:
            out["first"] = s[-window]
    if q:
        out["latest_q"] = q[-1]
        if len(q) > 1:
            out["prev_q"] = q[-2]
    if y:
        out["fy"] = y[-1]
    out["all"] = "ALL"
    return out


def _evidence(rule: dict, env: _Env, subject: str) -> None:
    """minimum_evidence (11 §3.4). Raises _Missing with the plain reason when the rule cannot run."""
    me = rule.get("minimum_evidence") or {}
    grain = rule.get("grain", "year")
    series = env.periods.series(grain)
    need = int(me.get("periods_min") or 1)
    inputs = [i.replace("[*]", f"[{subject}]") if subject else i for i in (rule.get("inputs") or [])]
    if rule.get("per") == "kpi" and subject:      # "the pack's KPI metric" is the bound subject (rr_industry_benchmark)
        inputs = [subject if i == rule.get("metric") else i for i in inputs]
    inputs = [env.bind(i) for i in inputs if not i.startswith("fc_") and "[*]" not in i]
    run = 0
    for i, pid in enumerate(reversed(series)):
        if i and not env.periods.consecutive(pid, series[len(series) - i]):
            break
        try:
            for mid in inputs:
                env.metric(mid, pid, record=False)
        except _Missing:
            break
        run += 1
    if run < need:
        raise _Missing(f"needs {need} {grain} periods in a row with every figure it reads; the model has {run}")
    passed = {str(x.get("id")) for x in env.ctx.xtests if x.get("passed") is True
              or str(x.get("status", "")).lower() in ("pass", "passed")}
    for xt in me.get("xtests_ok") or []:
        if xt not in passed:
            raise _Missing(f"the cross-check {xt} has not passed")
    if me.get("parties_min"):
        name = _party_table(rule)
        rows = _table_rows(env.ctx, name) if name else None
        if rows is None or len(rows) < int(me["parties_min"]):
            raise _Missing(f"needs at least {me['parties_min']} parties in the table {name}")
    if me.get("records_min"):
        primary = _figure_choice(rule, env)
        fig = env.figs.get(tuple(primary[1].split("@", 1))) if primary and primary[0] == "m" else None
        count = ((fig or {}).get("provenance") or {}).get("record_count")
        if not isinstance(count, int) or count < int(me["records_min"]):
            raise _Missing(f"needs at least {me['records_min']} records behind its figure")
    if rule.get("calendar_entries"):
        raise _Missing("needs verified statutory calendar entries (registry/followup_rules.yaml)")


def _material(rule: dict, env: _Env) -> bool:
    mat = (rule.get("minimum_evidence") or {}).get("materiality")
    if not mat:
        return True
    num, den = env.ref(mat["ref"]), env.ref(mat["share_of"])
    return den != 0 and num / den >= env.param(mat["min_param"])


def _placeholders(text: str) -> list[str]:
    return [m.group(1).strip() for m in _PH.finditer(text or "")]


def _figure_choice(rule: dict, env: _Env) -> tuple[str, str] | None:
    """The candidate's figure: the headline placeholder of the rule's own metric, preferring the forecast's middle
    and the latest period. Returns ('m', 'id@period') or ('fc', 'fc:id.field@period')."""
    base = _base(env.bind(str(rule.get("metric") or "")))
    found: list[tuple[int, int, str, str]] = []
    for n, body in enumerate(_placeholders(env.bind((rule.get("copy") or {}).get("headline", "")))):
        m, f = _MREF.match(body), _FCREF.match(body)
        if m and not m.group(3).startswith("$"):
            mid = f"{m.group(1)}[{m.group(2)}]" if m.group(2) else m.group(1)
            rank = 0 if m.group(1) == base and m.group(3) in (env.slots.get("latest"), env.slots.get("fy")) else \
                1 if m.group(1) == base else 3
            found.append((rank, n, "m", f"{mid}@{m.group(3)}"))
        elif f and f.group(4) and not f.group(4).startswith("$"):
            rank = 0 if f.group(1) == base and f.group(3) == "middle" else 1 if f.group(1) == base else 3
            found.append((rank, n, "fc", body))
    if not found:
        return None
    _, _, kind, ref = min(found)
    return kind, ref


def _metric_display(fig: dict, currency: str) -> str:
    from pg.prescribe import recommend       # the one display rule of the proof items (recommend._display)

    return recommend._display(fig, currency, recommend._definitions())


def _number(value: Decimal | str, fmt_id: str, currency: str, precision: int = 1) -> str:
    v = Decimal(str(value))
    if fmt_id == "months":
        shown = v.quantize(Decimal("0.1")) if v != v.to_integral_value() else v.quantize(Decimal("1"))
        return f"{shown} month" + ("" if shown == 1 else "s")
    if fmt_id == "period":
        return str(value)
    if fmt_id == "pct":
        return fmt(v, "pct", precision=precision)
    if fmt_id in ("money", "money_short", "money_full"):
        return fmt(v, fmt_id, currency=currency)
    if fmt_id in ("count", "days", "ratio"):
        return fmt(v, fmt_id, currency=currency)
    return fmt(v, "count", currency=currency)


def _forecast_display(ctx: ScanContext, fid: str, key: str) -> str | None:
    fc = _forecast(ctx, fid)
    raw = ((fc or {}).get("fields") or {}).get(key)
    if raw is None:
        return None
    if key.startswith(("basis_", "crossing_")):
        return str(raw)
    try:
        return _number(raw, str(fc.get("format") or "count"), ctx.currency)
    except (InvalidOperation, ValueError):
        return str(raw)


def _param_display(rule: dict, name: str, currency: str) -> str | None:
    p = (rule.get("params") or {}).get(name)
    if not p or p.get("value") is None:
        return None
    return _number(p["value"], str(p.get("format") or "count"), currency, int(p.get("precision", 1)))


def _proof_refs(rule: dict, env: _Env) -> list[dict]:
    out: list[dict] = []
    for raw in rule.get("proof_refs") or []:
        try:
            env.ref(raw)
        except _Missing:
            continue
        m = _MREF.match(env.bind(raw))
        if m:
            mid = f"{m.group(1)}[{m.group(2)}]" if m.group(2) else m.group(1)
            item = {"kind": "metric", "ref": f"{mid}@{m.group(3)}"}
            if item not in out:
                out.append(item)
    return out


def _fired_because(rule: dict, clause: dict | None, env: _Env, figure_ph: str) -> str:
    rid = rule["id"]
    if not clause:
        return f"{figure_ph} fired the rule"
    (kind, body), = clause.items()
    if kind == "cmp":
        ref = env.bind(body["ref"])
        ph = "{{" + ref + "}}"
        if body["op"] == "is_set":
            return f"{ph} {OP_WORDS['is_set']}"
        return f"{ph} {OP_WORDS[body['op']]} {{{{rp:{rid}.{body['param']}}}}}"
    if kind == "share":
        return (f"{{{{{env.bind(body['ref'])}}}}} as a share of {{{{{env.bind(body['of'])}}}}} "
                f"{OP_WORDS[body['op']]} {{{{rp:{rid}.{body['param']}}}}}")
    if kind == "trend":
        return f"{figure_ph} moved {body['direction']} for {{{{rp:{rid}.{body['consecutive']}}}}} periods in a row"
    if kind == "below_year_ago":
        return f"{figure_ph} was below the same period a year earlier, {{{{rp:{rid}.{body['consecutive']}}}}} times"
    if kind == "spike":
        return (f"{figure_ph} is more than {{{{rp:{rid}.{body['factor']}}}}} times the highest of the "
                f"{{{{rp:{rid}.{body['history_periods']}}}}} periods before")
    if kind == "benchmark":
        who = env.outside[0]["publisher"] if env.outside else "a public source"
        return f"{figure_ph} is outside the industry range published by {who} for the same year"
    return f"{figure_ph} fired the rule ({kind})"


def _cid(rule_id: str, kind: str | None, subject: str) -> str:
    raw = rule_id if not kind else f"{rule_id}:{kind}:{subject}"
    return _CID_BAD.sub("-", raw)[:120]


def _evaluate(rule: dict, ctx: ScanContext, figs: dict, periods: _Periods, sev_labels: dict
              ) -> tuple[list[dict], list[str]]:
    """Every subject of one applicable rule: ([fired candidate], [why it could not run])."""
    allowed: set[str] = set()
    for st in (rule.get("minimum_evidence") or {}).get("statuses") or ["verified", "derived"]:
        allowed |= STATUS_TAGS.get(st, set())
    out, cannot = [], []
    for kind, subject, extra in _subjects(rule, ctx, figs):
        env = _Env(ctx, figs, periods, rule, _slots(rule, periods, extra), allowed)
        try:
            _evidence(rule, env, subject)
            sev, clear, clause, notes = _severity(rule, env)
            if sev is None:
                if notes:
                    cannot.append("; ".join(notes))
                continue
            if not _material(rule, env):
                continue
            choice = _figure_choice(rule, env)
            if choice is None:
                raise _Missing("the rule's headline names no figure")
            env.ref("m:" + choice[1] if choice[0] == "m" else choice[1])
        except _Missing as err:
            cannot.append(str(err))
            continue
        out.append(_candidate(rule, ctx, env, figs, kind, subject, sev, clear, clause, choice, sev_labels))
    return out, cannot


def _candidate(rule: dict, ctx: ScanContext, env: _Env, figs: dict, kind: str | None, subject: str, sev: str,
               clear: bool, clause: dict | None, choice: tuple[str, str], sev_labels: dict) -> dict:
    copy_ = rule.get("copy") or {}
    is_fc = choice[0] == "fc"
    if is_fc:
        f = _FCREF.match(choice[1])
        fid = f"{f.group(1)}[{f.group(2)}]" if f.group(2) else f.group(1)
        key = f"{f.group(3)}@{f.group(4)}"
        display, tag, figure_ref, ph = _forecast_display(ctx, fid, key), "A", choice[1], "{{" + choice[1] + "}}"
        value = (( _forecast(ctx, fid) or {}).get("fields") or {}).get(key)
    else:
        mid, period = choice[1].split("@", 1)
        fig = figs[(mid, period)]
        display, tag, figure_ref, ph = _metric_display(fig, ctx.currency), fig["tag"], choice[1], \
            "{{m:" + choice[1] + "}}"
        value = fig["value"]
    proof = _proof_refs(rule, env)
    if not proof:
        raise _Missing("none of the rule's proof figures is in the locked model")
    headline = env.bind(copy_.get("headline", ""))
    steps = [{"key": s["key"], "text_tpl": env.bind(s["text"]), "owner_role_tpl": s.get("owner_role", "")}
             for s in copy_.get("next_steps") or []]
    assumptions = [env.bind(a) for a in copy_.get("forecast_assumptions") or []] if is_fc else []
    if is_fc and not any("forecast" in a.lower() for a in assumptions):
        assumptions.append("A forecast, not a promise.")
    input_refs = list(dict.fromkeys(env.used))
    allowed = {ph[2:-2]} | {"m:" + r for r in input_refs} | {"m:" + p["ref"] for p in proof}
    for text in [headline, *(s["text_tpl"] for s in steps), *assumptions]:
        allowed |= set(_placeholders(text))
    allowed |= {f"rp:{rule['id']}.{p}" for p in (rule.get("params") or {})}
    if kind == "party":
        allowed.add(f"p:{subject}")
    if kind == "fact":
        allowed.add(f"f:{subject}")
    impact = Decimal(0)
    try:
        imp = env.ref(rule["impact_ref"]) if rule.get("impact_ref") else Decimal(0)
        for base_ref in ("m:revenue_invoiced@$fy", "m:money_out@$fy", "m:revenue_invoiced@$latest",
                         "m:money_out@$latest"):
            try:
                den = env.ref(base_ref)
            except _Missing:
                continue
            if den:
                impact = abs(imp / den)
                break
    except _Missing:
        impact = Decimal(0)
    must = (rule.get("severity") or {}).get("must_show_at") == sev
    return {
        "candidate_id": _cid(rule["id"], kind, subject), "rule_id": rule["id"], "rule_version": rule.get("version", 1),
        "title": rule.get("title", ""), "family": rule.get("family", ""), "comparison": rule.get("comparison", ""),
        "severity": sev, "severity_label": (sev_labels.get(sev) or {}).get("label", sev),
        "must_show": must, "code_rank": 0,
        "figure_ref": figure_ref, "figure_placeholder": ph, "figure_display": display,
        "tag": tag, "tag_word": TAG_WORD[tag], "is_forecast": "yes" if is_fc else "no",
        "number": {"ref": figure_ref, "display": display, "tag": tag},
        "forecast": {"assumptions_tpl": assumptions} if is_fc else None,
        "fired_because_tpl": _fired_because(rule, clause, env, ph),
        "input_refs": input_refs, "proof_refs": proof,
        "suggested_headline_tpl": headline, "suggested_next_steps": steps,
        "next_step_ids": [s["key"] for s in steps],
        "outside_proof": [{"publisher": o["publisher"], "series": list(o["series"]), "year": o["year"],
                           "low_printed": o["low_printed"], "high_printed": o["high_printed"],
                           "vintage": o["vintage"], "notice": o["notice"], "tag": o["tag"]} for o in env.outside],
        "counter_evidence": list(rule.get("counter_evidence") or []),
        "would_change_if": list(rule.get("would_change_if") or []),
        "subject": {"kind": kind, "key": subject} if kind else None,
        "subject_key": f"{kind}:{subject}" if kind else "",
        "allowed_placeholders": sorted(allowed),
        "clear_margin": clear,
        "_figure_value": None if value is None else str(value),
        "_impact": str(impact),
        "_repeat_dir": _worse_direction(rule, clause),
    }


def _worse_direction(rule: dict, clause: dict | None) -> str:
    if clause:
        (kind, body), = clause.items()
        if kind in ("cmp", "share") and body.get("op") in ("lt", "le"):
            return "lower"
        if kind == "trend" and body.get("direction") == "down":
            return "lower"
    return "higher"


def _rank_key(c: dict) -> tuple:
    return (SEVERITIES.index(c["severity"]), 0 if c["must_show"] else 1, -Decimal(c["_impact"]), c["rule_id"],
            c["subject_key"])


def scan(ctx: ScanContext, rules: dict | None = None) -> ScanResult:
    """Run every enabled rule over the figures (11 §3.3). Pure: no database, no clock."""
    rules = rules or load_rules()
    defaults = rules.get("defaults") or {}
    sev_labels = rules.get("severity") or {}
    figs = {(m["id"], m["period"]): m for m in ctx.metrics if isinstance(m, dict)}
    # only periods with at least one figure: the model also declares the quarters after the files end (not
    # measurable), and a run counted back from those found none (found 2026-11-30, 0-10 job run)
    periods = _Periods((p for (_, p), m in figs.items() if m.get("value") is not None), ctx.country,
                       ctx.fy_start_month, ctx.fy_week_end)
    fired: list[dict] = []
    could_not: list[dict] = []
    disabled = applicable = evaluated = 0
    by_id = {r["id"]: r for r in rules.get("rules") or []}
    for rule in rules.get("rules") or []:
        if not rule.get("enabled", False):
            disabled += 1
            continue
        if not _applies(rule, ctx):
            continue
        applicable += 1
        try:
            got, cannot = _evaluate(rule, ctx, figs, periods, sev_labels)
        except _Missing as err:
            could_not.append({"rule_id": rule["id"], "reason": str(err)})
            continue
        if cannot and not got:
            could_not.append({"rule_id": rule["id"], "reason": "; ".join(dict.fromkeys(cannot))})
        else:
            evaluated += 1
        fired += got

    fired.sort(key=_rank_key)
    suppressed: list[dict] = []
    live: list[dict] = []
    wc = rules.get("whats_coming_overlap") or {}
    unmute = defaults.get("unmute_if_severity", "high")
    for c in fired:
        rule = by_id[c["rule_id"]]
        keys = rule.get("asked_about_keys") or [_base(str(rule.get("metric") or "").replace("$kpi", c.get("subject_key") or ""))]
        reason = None
        if any(k in ctx.asked_about for k in keys):
            reason = "asked_about"
        elif c["candidate_id"] in ctx.muted and c["severity"] != unmute:
            reason = "muted"
        elif _repeat_not_worse(rule, c, ctx):
            reason = "repeat_not_worse"
        elif c["family"] in (wc.get("families") or []) and c["subject_key"] in ctx.whats_coming:
            reason = "in_whats_coming"
        if reason:
            suppressed.append({"candidate_id": c["candidate_id"], "rule_id": c["rule_id"], "reason": reason})
        else:
            live.append(c)
    kept: list[dict] = []
    for c in live:
        rule = by_id[c["rule_id"]]
        better = [o for o in live if o["rule_id"] in (rule.get("overlaps") or []) and o is not c
                  and _rank_key(o) < _rank_key(c)]
        if better and not c["must_show"]:
            suppressed.append({"candidate_id": c["candidate_id"], "rule_id": c["rule_id"],
                               "reason": "overlaps_other_item"})
        else:
            kept.append(c)
    cap = int(defaults.get("max_subjects_per_rule", 2))
    per_rule: dict[str, int] = {}
    served: list[dict] = []
    for c in kept:
        n = per_rule.get(c["rule_id"], 0)
        if c["subject"] and n >= cap:
            suppressed.append({"candidate_id": c["candidate_id"], "rule_id": c["rule_id"], "reason": "subject_cap"})
            continue
        per_rule[c["rule_id"]] = n + 1
        served.append(c)
    for rank, c in enumerate(served, start=1):
        c["code_rank"] = rank
    return ScanResult(served=served, suppressed=suppressed, could_not_run=could_not,
                      rules_total=len(rules.get("rules") or []), rules_disabled=disabled,
                      rules_applicable=applicable, rules_evaluated=evaluated, fired=len(fired))


def _repeat_not_worse(rule: dict, c: dict, ctx: ScanContext) -> bool:
    prior = ctx.previous.get(c["candidate_id"])
    param = rule.get("repeat_if_worse_by")
    if prior is None or not param or c["_figure_value"] is None:
        return False
    try:
        now, before = Decimal(c["_figure_value"]), Decimal(str(prior))
        need = Decimal(str(rule["params"][param]["value"]))
    except (InvalidOperation, KeyError):
        return False
    worse_by = (before - now) if c["_repeat_dir"] == "lower" else (now - before)
    return worse_by < need


def public(candidate: dict) -> dict:
    """The candidate as served to the AI and to callers (code-only fields removed)."""
    return {k: v for k, v in candidate.items() if not k.startswith("_")}


# --- the submission checks (pure; 11 §3.8 C-R1..C-R12) -----------------------------------------------------------

def _strip(text: str) -> str:
    return _PH.sub(" ", text or "")


def number_words(text: str) -> list[str]:
    """04 §14.3 rule 4: number words left in prose (placeholders and the exception phrases removed first)."""
    clean = _NUMBER_WORD_EXCEPTIONS.sub(" ", _strip(text))
    return [m.group(0) for m in _NUMBER_WORDS.finditer(clean)]


def _digits(text: str) -> list[str]:
    try:
        from services.mcp.submit import numeral_scan     # the one numeral rule of the submit path (04 §14.3)
    except ImportError:                                   # pragma: no cover - the MCP package is always there
        return re.findall(r"\S*\d\S*", _strip(text))
    return numeral_scan(text)


def _words(text: str, terms: Iterable[str]) -> list[str]:
    low = _strip(text).lower()
    return [t for t in terms if re.search(r"(?<![a-z])" + re.escape(t.lower()) + r"(?![a-z])", low)]


def _err(check: str, kind: str, message: str, candidate_id: str | None = None, fld: str | None = None) -> dict:
    return {"check": check, "kind": kind, "candidate_id": candidate_id, "field": fld, "message": message}


def check_submission(payload: dict, served: list[dict], *, max_items: int, rules: dict | None = None) -> list[dict]:
    """The code checks a radar.v1 submission must pass before anything is stored (11 §3.8). Pure. Returns one
    error per problem: {check (C-R1..C-R12), kind (proactive_rule | selling_out_of_place | wording | numeral |
    unsupported_claim), candidate_id, field, message}; [] = every check passed. C-R9's confirmation and C-R10
    need the locked model and run in handle_radar."""
    rules = rules or load_rules()
    copy_rules = rules.get("copy_rules") or {}
    selling = list(copy_rules.get("selling_terms_blocked") or [])
    alarm = list(copy_rules.get("alarm_terms_blocked") or [])
    never = [w for w in copy_rules.get("never") or [] if "(" not in w]
    verbs = set(copy_rules.get("verbs_allowed_first") or [])
    by_id = {c["candidate_id"]: c for c in served}
    items = payload.get("items") or []
    not_chosen = payload.get("not_chosen") or []
    errors: list[dict] = []

    if len(items) > max_items:                                                                    # C-R2
        errors.append(_err("C-R2", "proactive_rule", f"{len(items)} items; at most {max_items} may be raised."))
    seen: dict[str, int] = {}
    for x in [*items, *not_chosen]:
        seen[x.get("candidate_id")] = seen.get(x.get("candidate_id"), 0) + 1
    for cid, n in seen.items():                                                                   # C-R4
        if n > 1:
            errors.append(_err("C-R4", "proactive_rule", "A candidate appears more than once.", cid))
        if cid not in by_id:
            errors.append(_err("C-R1", "proactive_rule", "This candidate was not served.", cid))
    for cid in by_id:
        if cid not in seen:
            errors.append(_err("C-R4", "proactive_rule", "A served candidate is neither raised nor explained.", cid))
    for x in not_chosen:
        if x.get("reason") not in NOT_CHOSEN:
            errors.append(_err("C-R4", "proactive_rule", "The reason for leaving it out is not one of the list.",
                               x.get("candidate_id"), "reason"))

    chosen = {x.get("candidate_id") for x in items}
    must_chosen = sorted((by_id[i] for i in chosen if i in by_id and by_id[i]["must_show"]),
                         key=lambda c: c["code_rank"])
    for x in not_chosen:                                                                          # C-R3
        c = by_id.get(x.get("candidate_id"))
        if not c or not c["must_show"]:
            continue
        reason = x.get("reason")
        if reason in ("covered_by_question", "cannot_follow_proof"):
            continue
        if reason == "weaker" and len([m for m in must_chosen if m["code_rank"] < c["code_rank"]]) >= max_items:
            continue
        errors.append(_err("C-R3", "proactive_rule", "A must-show candidate was left out without an allowed reason.",
                           c["candidate_id"], "not_chosen"))

    for x in items:
        cid = x.get("candidate_id")
        c = by_id.get(cid)
        if c is None:
            continue
        if x.get("rule_id") != c["rule_id"] or x.get("figure_ref") != c["figure_ref"]:              # C-R1
            errors.append(_err("C-R1", "proactive_rule", "The rule or the figure is not the candidate's.", cid))
        if x.get("tag") != c["tag_word"] or x.get("is_forecast") != c["is_forecast"]:
            errors.append(_err("C-R1", "proactive_rule", "The tag or the forecast flag is not the candidate's.", cid))
        texts = {f: x.get(f) or "" for f in ("headline_tpl", "why_tpl", "next_step_tpl", "owner_role_tpl")}
        if c["figure_placeholder"] not in texts["headline_tpl"]:                                     # C-R5
            errors.append(_err("C-R5", "unsupported_claim", "The headline does not carry the candidate's figure.",
                               cid, "headline_tpl"))
        allowed = set(c["allowed_placeholders"])
        for f, text in texts.items():
            for body in _placeholders(text):
                if body not in allowed:
                    errors.append(_err("C-R5", "unsupported_claim",
                                       f"{{{{{body}}}}} is not one of this candidate's figures.", cid, f))
        for f, text in texts.items():                                                               # C-R6
            if _digits(text) or number_words(text):
                errors.append(_err("C-R6", "numeral", "A number is typed in the text; numbers come only from "
                                   "placeholders.", cid, f))
        for f, text in texts.items():                                                               # C-R7
            if _words(text, selling):
                errors.append(_err("C-R7", "selling_out_of_place", "The text sells (software, Tivor, building or "
                                   "buying); a next step is the client's own action.", cid, f))
            if _words(text, alarm) or _words(text, BANNED_WORDS) or _words(text, never):
                errors.append(_err("C-R7", "wording", "The text uses a word the client must not see.", cid, f))
        if c["is_forecast"] == "yes" and not re.search(r"forecast", texts["headline_tpl"] + " " + texts["why_tpl"],
                                                       re.IGNORECASE):                              # C-R8
            errors.append(_err("C-R8", "proactive_rule", "A forecast must be called a forecast.", cid, "why_tpl"))
        proof = x.get("proof") or []
        served_refs = {p["ref"] for p in c["proof_refs"]}
        if not 1 <= len(proof) <= 4 or not any(isinstance(p, dict) and p.get("kind") == "metric"       # C-R9
                                               and p.get("ref") in served_refs for p in proof):
            errors.append(_err("C-R9", "proactive_rule", "Give 1 to 4 proof items, at least one of the candidate's.",
                               cid, "proof"))
        step = texts["next_step_tpl"].strip()                                                       # C-R11
        first = re.split(r"\s+", _strip(step).strip())[0] if _strip(step).strip() else ""
        if first not in verbs or len(_SENTENCE_END.findall(_strip(step))) > 1:
            errors.append(_err("C-R11", "proactive_rule", "The next step must be one sentence that starts with a "
                               "plain verb.", cid, "next_step_tpl"))
        if not texts["owner_role_tpl"].strip():
            errors.append(_err("C-R11", "proactive_rule", "Say who would do the next step.", cid, "owner_role_tpl"))
        if len(_SENTENCE_END.findall(_strip(texts["why_tpl"]))) > 2:
            errors.append(_err("C-R11", "wording", "Why it matters takes one or two sentences.", cid, "why_tpl"))
    return errors


# --- the database side --------------------------------------------------------------------------------------------

def _job_row(conn, job_id: str) -> dict:
    row = conn.execute(
        """SELECT j.client_id::text, j.settings_snapshot, c.country, c.industry_group, c.currency, c.fy_start_month,
                  c.is_synthetic, c.dashboard_pack, c.fy_week_end
           FROM jobs j JOIN clients c ON c.id = j.client_id WHERE j.id = %s""", (job_id,)).fetchone()
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That job was not found.", "Check the job code.")
    keys = ("client_id", "settings", "country", "industry", "currency", "fy_start_month", "is_synthetic", "pack",
            "fy_week_end")
    out = dict(zip(keys, row))
    out["settings"] = out["settings"] or {}
    return out


def require_rules_allowed(is_synthetic: bool, path: Path | None = None) -> None:
    """CLAUDE.md §9.2 items 101, 129: a real client is refused while registry/radar_rules.yaml is a draft."""
    if is_synthetic is True:
        return
    if rules_status(path) != "approved":
        raise TivorError(
            "refused", "REFUSED_PREFLIGHT",
            "The radar for a real client needs owner-approved rules, and registry/radar_rules.yaml is still a draft.",
            "Ask the owner to approve the radar rules. Until then, only synthetic clients get a radar.",
            details={"refusal": "REGISTRY_NOT_APPROVED", "drafts": ["registry/radar_rules.yaml"]})


def _not_ready(message: str) -> TivorError:
    return TivorError("refused", "INPUTS_NOT_READY", message,
                      "Wait until the analysis (step 10) has accepted findings for this version.")


def asked_about(step10_raw: list[dict] | None) -> frozenset[str]:
    """Metric ids the client already asked about: issue-tree leaf_refs and finding cites (11 §3.3)."""
    out: set[str] = set()
    for sub in step10_raw or []:
        payload = (sub or {}).get("payload") or {}
        for node in payload.get("tree") or []:
            leaf = (node or {}).get("leaf_ref")
            if isinstance(leaf, str) and leaf.startswith("m:"):
                out.add(leaf[2:])
        for f in payload.get("findings") or []:
            for cite in (f or {}).get("cites") or []:
                if isinstance(cite, str) and cite.startswith("m:"):
                    out.add(cite[2:].split("@", 1)[0])
    return frozenset(out)


def _tree_labels(step10_raw: list[dict] | None) -> list[str]:
    labels: list[str] = []
    for sub in step10_raw or []:
        for node in ((sub or {}).get("payload") or {}).get("tree") or []:
            text = (node or {}).get("text")
            if isinstance(text, str) and text not in labels:
                labels.append(text)
    return labels


def _doc_types(conn, job_id: str) -> frozenset[str]:
    rows = conn.execute(
        """SELECT DISTINCT kind_detected FROM files WHERE job_id = %s AND kind_detected IS NOT NULL
             AND status::text NOT IN ('excluded', 'excluded_unproven', 'accepted_not_read')""", (job_id,)).fetchall()
    return frozenset(r[0] for r in rows)


def _fact_kinds(conn, client_id: str) -> frozenset[str]:
    rows = conn.execute("SELECT kind, subject FROM client_facts_current WHERE client_id = %s AND status = 'active'",
                        (client_id,)).fetchall()
    return frozenset(x for r in rows for x in r)


def _previous(conn, client_id: str, job_id: str) -> dict[str, str]:
    """The figure each candidate showed in this client's earlier delivered jobs (latest first wins)."""
    rows = conn.execute(
        """SELECT r.candidate_id, r.proof_enc FROM radar_items r JOIN jobs j ON j.id = r.job_id
           WHERE r.client_id = %s AND r.job_id <> %s AND r.status = 'shown' AND j.status::text = 'delivered'
           ORDER BY r.created_at""", (client_id, job_id)).fetchall()
    out: dict[str, str] = {}
    for cid, proof in rows:
        try:
            value = json.loads(bytes(proof)).get("figure_value")
        except (ValueError, TypeError):
            continue
        if isinstance(value, str):
            out[cid] = value
    return out


def _benchmarks(conn, job_id: str) -> dict[str, dict]:
    """Industry ranges from the outside-data store (rr_industry_benchmark). An unreadable registry or store gives none:
    the rule then says it could not run, and nothing else in the radar changes."""
    try:
        from pg.ext.compare import ranges_for_job
        with conn.transaction():                          # a savepoint: a failure here leaves the scan's work intact
            return ranges_for_job(conn, job_id)
    except Exception:                                     # the store is optional context, never a blocker
        log.warning("industry ranges could not be read for job %s; rr_industry_benchmark cannot run", job_id)
        return {}


def _whats_coming(conn, job_id: str, efm_version: int) -> frozenset[str]:
    rows = conn.execute("""SELECT subject_key FROM forecast_impacts WHERE job_id = %s AND efm_version = %s
                           AND status = 'shown'""", (job_id, efm_version)).fetchall()
    return frozenset(r[0] for r in rows)


def scan_job(conn, job_id: str, efm_version: int) -> tuple[ScanResult, dict]:
    """Run the radar over one job's admitted locked model. Returns (result, info) where info holds what the step
    serves next to the candidates (asked_about, tree labels, max_items, registry hash). Runs the analysis input
    gate on its own connection, or inside this transaction when it already holds the audit lock (the engine's tick).
    Raises REFUSED_PREFLIGHT (real client, draft rules), INPUTS_NOT_READY (no step-10 hand-over yet) and the
    input gate's REFUSED_STAGE_LOCKED."""
    from pg.analysis.input_gate import read_admitted_model, require_admitted
    from pg.prescribe.inputs import read_inputs
    from services.orchestrator import hooks          # the plug-in points live with the orchestrator (02 §9.3)

    rules = load_rules()
    job = _job_row(conn, job_id)
    require_rules_allowed(job["is_synthetic"])
    hook = hooks.get("step10_findings")
    if hook is None:
        raise _not_ready(f"The radar needs the step-10 analysis: {hooks.missing('step10_findings')}.")
    from pg.analysis import input_gate as gate
    if gate.holds_chain_lock(conn):   # the engine's tick has already written to the audit log (as solutions.prepare)
        admitted = gate.require_admitted_in_transaction(conn, job_id, efm_version, purpose=PURPOSE)
    else:
        admitted = require_admitted(conn, job_id, efm_version, purpose=PURPOSE)
    inputs = read_inputs(conn, job_id, efm_version, admitted=admitted)
    if inputs.step10 is None:
        raise _not_ready("The step-10 analysis has no accepted findings for this version yet.")
    doc = read_admitted_model(admitted)
    raw = hook(conn, job_id, efm_version) or []
    ctx = ScanContext(
        country=job["country"], industry=job["industry"], currency=doc["currency"],
        fy_start_month=int(job["fy_start_month"] or 1), fy_week_end=job.get("fy_week_end"), metrics=list(doc["metrics"]),
        tables=doc.get("tables") or {}, xtests=list(doc.get("xtests") or []),
        forecasts=list(doc.get("forecasts") or []), fact_kinds=_fact_kinds(conn, job["client_id"]),
        doc_types=_doc_types(conn, job_id), asked_about=asked_about(raw),
        previous=_previous(conn, job["client_id"], job_id), whats_coming=_whats_coming(conn, job_id, efm_version),
        pack=job.get("pack"), benchmarks=_benchmarks(conn, job_id))
    result = scan(ctx, rules)
    info = {"asked_about": sorted(ctx.asked_about), "tree_labels": _tree_labels(raw),
            "max_items": max_items(job["settings"]), "registry_sha": registry_sha(), "currency": doc["currency"]}
    return result, info


def candidates(conn, job_id: str, efm_version: int) -> list[dict]:
    """The candidates served to the `radar` task, in code-rank order (each: rule_id, number {ref, display, tag},
    proof_refs, next_step_ids, ...). Every fired, unsuppressed candidate is served: the cap (setting
    radar_max_items, default 3) limits the items the AI may raise (C-R2), not the candidates it chooses from
    (11 §3.7.2, PR-07)."""
    result, _ = scan_job(conn, job_id, efm_version)
    return [public(c) for c in result.served]


def candidates_slice(result: ScanResult, info: dict, job_id: str, efm_version: int) -> str:
    """The text of the `radar` task's candidates slice (route fact_sheet): what was served, exactly."""
    defs = None
    try:
        from pg.prescribe import recommend
        defs = recommend._definitions()
    except Exception:                                     # pragma: no cover - definitions are optional here
        defs = None
    cited = sorted({r.split("@", 1)[0] for c in result.served for r in c["input_refs"]})
    definitions = {}
    for mid in cited:
        d = defs.by_id.get(_base(mid)) if defs is not None else None
        definitions[mid] = getattr(d, "display_name", None) if d is not None else None
    body = {CANDIDATES_KEY: {
        "job_id": job_id, "efm_version": efm_version, "max_items": info["max_items"],
        "registry_sha": info["registry_sha"], "candidates": [public(c) for c in result.served],
        "asked_about": info["asked_about"], "metric_definitions": definitions, "stats": result.stats()}}
    return json.dumps(body, sort_keys=True, ensure_ascii=False)


def _slice_text(conn, slice_id) -> str:
    from pg.storage import get_bytes

    row = conn.execute("SELECT r2_key FROM slices WHERE id = %s", (slice_id,)).fetchone()
    return get_bytes(row[0]).decode("utf-8") if row else ""


def served_block(conn, task_id: str) -> dict | None:
    """The candidates slice of a radar task, parsed ({candidates, max_items, stats, ...}); None if absent."""
    row = conn.execute("SELECT input_slice_ids FROM tasks WHERE id = %s", (task_id,)).fetchone()
    for sid in (row[0] if row else []) or []:
        kind = conn.execute("SELECT kind FROM slices WHERE id = %s", (sid,)).fetchone()
        if not kind or kind[0] != "fact_sheet":
            continue
        try:
            doc = json.loads(_slice_text(conn, sid))
        except ValueError:
            continue
        if isinstance(doc, dict) and CANDIDATES_KEY in doc:
            return doc[CANDIDATES_KEY]
    return None


def served_candidates(conn, task_id: str) -> list[dict]:
    block = served_block(conn, task_id)
    return list(block["candidates"]) if block else []


# --- the owner handler of pg_submit_radar --------------------------------------------------------------------------

def _task_row(conn, task_id: str) -> dict:
    row = conn.execute(
        """SELECT t.id::text, t.job_id::text, t.client_id::text, t.kind, t.efm_version, j.settings_snapshot
           FROM tasks t JOIN jobs j ON j.id = t.job_id WHERE t.id = %s""", (task_id,)).fetchone()
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That piece of AI work was not found.",
                         "List your work with pg_tasks_list.")
    return dict(zip(("id", "job_id", "client_id", "kind", "efm_version", "settings"), row))


def _refuse(errors: list[dict]) -> TivorError:
    if any(e["kind"] == "numeral" for e in errors):
        return TivorError("invalid", "NUMERAL_SCAN", "The text has typed numbers; numbers come only from code "
                          "placeholders.", "Replace each typed number or number word with the candidate's "
                          "placeholder, then submit again.", details={"field_errors": errors, "reaskable": True})
    return TivorError("invalid", "SCHEMA", "The radar items break the radar rules: "
                      + "; ".join(dict.fromkeys(e["message"] for e in errors[:5])),
                      "Fix the listed items (number, proof, why, one next step, no selling, at most the cap), "
                      "then submit again.", details={"field_errors": errors, "reaskable": True})


def _strength(c: dict, confirmed: list[dict], rule: dict | None) -> tuple[str, str | None]:
    from pg.prescribe.recommend import STRENGTHS, cap_strength

    tags = [i["tag"] if i["kind"] == "metric" else "V" for i in confirmed]
    if c["is_forecast"] == "yes":
        tags.append("A")                          # 11 §3.8: a forecast figure counts as A
    base = "strong" if c.get("clear_margin") and all(t in ("V", "D") for t in tags) else "moderate"
    final, why = cap_strength(base, tags)
    cap = (rule or {}).get("strength_cap")
    if cap in STRENGTHS and STRENGTHS.index(final) > STRENGTHS.index(cap):
        final, why = cap, f"the rule caps its strength at {cap}"
    return final, why


def handle_radar(conn, task_or_ctx: Any, payload: dict | None = None) -> dict:
    """The owner handler the submit pipeline calls for radar.v1 (services/mcp/submit.py: handler(conn, ctx) with
    ctx.task and ctx.payload; also callable as handle_radar(conn, task, payload)). Runs C-R1..C-R12, confirms every
    proof item (EVIDENCE_UNCONFIRMED otherwise), then stores each chosen item in radar_items as proposed ('draft').
    A refusal raises a TivorError (the pipeline rejects the submission; a rejection counts as a try) and nothing is
    stored. Returns {"radar": {status, items_stored, not_chosen, candidate_ids}}."""
    from pg.prescribe.recommend import confirm_evidence

    if payload is None:
        task, payload = getattr(task_or_ctx, "task"), getattr(task_or_ctx, "payload")
    else:
        task = task_or_ctx
    t = _task_row(conn, str(task["id"]))
    if t["kind"] != "radar" or t["efm_version"] is None:
        raise TivorError("invalid", "SCHEMA", "This piece of AI work is not a radar task.",
                         "Use the submit tool the brief names.")
    block = served_block(conn, t["id"])
    if block is None:
        raise TivorError("invalid", "SCHEMA", "No radar candidates were served for this work.",
                         "Stop now; the person will see why.")
    served = block["candidates"]
    cap = min(int(block.get("max_items") or DEFAULT_MAX_ITEMS), max_items(t["settings"]))
    rules = load_rules()
    errors = check_submission(payload, served, max_items=cap, rules=rules)
    if errors:
        raise _refuse(errors)

    by_id = {c["candidate_id"]: c for c in served}
    items = payload.get("items") or []
    proofs = [p for x in items for p in x["proof"]]
    confirmed = confirm_evidence(conn, t["job_id"], t["efm_version"], proofs) if proofs else []
    bad = [i for i in confirmed if not i["confirmed"]]
    if bad:
        raise TivorError("invalid", "EVIDENCE_UNCONFIRMED",
                         "A figure behind a radar item could not be confirmed: " + "; ".join(
                             str(i["reason"]) for i in bad),
                         "Cite only figures from the candidate's proof or its inputs, then submit again.",
                         details={"unconfirmed": [{"kind": i["kind"], "ref": i["ref"], "reason": i["reason"]}
                                                  for i in bad]})
    assumed = [i for i in confirmed if i["kind"] == "metric" and i["tag"] == "A"]
    if assumed:                                                                                   # C-R10
        raise _refuse([_err("C-R10", "proactive_rule", "A proof item is an assumption; radar proof must be "
                            "verified or derived figures.", None, "proof")])

    rule_by_id = {r["id"]: r for r in rules.get("rules") or []}
    render = Renderer(locked_doc(conn, t["job_id"], t["efm_version"]), rules)
    rows, pos = [], 0
    for rank, x in enumerate(items, start=1):
        c = by_id[x["candidate_id"]]
        mine = confirmed[pos:pos + len(x["proof"])]
        pos += len(x["proof"])
        strength, note = _strength(c, mine, rule_by_id.get(c["rule_id"]))
        envelope = {"items": [{"kind": i["kind"], "ref": i["ref"], "printed_value": i["printed_value"],
                               "tag": i["tag"], "confirmed": i["confirmed"]} for i in mine],
                    "strength": strength, "strength_note": note, "severity": c["severity"],
                    "severity_label": c.get("severity_label"), "must_show": c["must_show"],
                    "figure_value": render.value(c["figure_ref"]), "figure_display": c["figure_display"],
                    "rule_version": c["rule_version"], "title": c["title"], "family": c["family"],
                    "subject": c["subject"], "code_rank": c["code_rank"],
                    "assumptions_tpl": (c.get("forecast") or {}).get("assumptions_tpl") or [],
                    "counter_evidence": c["counter_evidence"], "would_change_if": c["would_change_if"],
                    "registry_sha": block.get("registry_sha")}
        rows.append((x, c, rank, envelope))

    chosen_ids = [x["candidate_id"] for x in items]
    conn.execute("""UPDATE radar_items SET status = 'superseded' WHERE job_id = %s AND efm_version = %s
                      AND status IN ('draft', 'tested') AND NOT (candidate_id = ANY(%s))""",
                 (t["job_id"], t["efm_version"], chosen_ids))
    for x, c, rank, envelope in rows:
        stored = conn.execute(
            """INSERT INTO radar_items (job_id, client_id, efm_version, candidate_id, rule_id, rank, figure_ref, tag,
                                        is_forecast, headline_enc, why_enc, next_step_enc, owner_role_enc, proof_enc,
                                        proof_confirmed, created_by_task, status)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, true, %s, 'draft')
               ON CONFLICT (job_id, efm_version, candidate_id) DO UPDATE SET
                 rank = EXCLUDED.rank, figure_ref = EXCLUDED.figure_ref, tag = EXCLUDED.tag,
                 is_forecast = EXCLUDED.is_forecast, headline_enc = EXCLUDED.headline_enc, why_enc = EXCLUDED.why_enc,
                 next_step_enc = EXCLUDED.next_step_enc, owner_role_enc = EXCLUDED.owner_role_enc,
                 proof_enc = EXCLUDED.proof_enc, proof_confirmed = true, created_by_task = EXCLUDED.created_by_task,
                 tester_task = NULL, status = 'draft'
               WHERE radar_items.status <> 'shown'
               RETURNING id""",
            (t["job_id"], t["client_id"], t["efm_version"], c["candidate_id"], c["rule_id"], rank, c["figure_ref"],
             c["tag"], c["is_forecast"] == "yes", x["headline_tpl"].encode(), x["why_tpl"].encode(),
             x["next_step_tpl"].encode(), x["owner_role_tpl"].encode(),
             json.dumps(envelope, sort_keys=True).encode(), t["id"])).fetchone()
        if stored is None:
            raise TivorError("changed", "VERSION_MOVED", "These radar items are already shown for this version.",
                             "Stop now; nothing needs redoing.")
    append(conn, actor_kind="code", channel="code", action="radar.store", outcome="ok", job_id=t["job_id"],
           client_id=t["client_id"], task_id=t["id"],
           input_sha256=hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).digest(),
           reason=f"{len(items)} item(s) proposed, {len(payload.get('not_chosen') or [])} left out")
    return {"radar": {"status": "proposed", "items_stored": len(items),
                      "not_chosen": len(payload.get("not_chosen") or []), "candidate_ids": chosen_ids}}


# --- rendering and the display shape ------------------------------------------------------------------------------

def locked_doc(conn, job_id: str, efm_version: int) -> dict:
    """The locked model file of one version, re-verified against its recorded fingerprint (read-only; no new
    admission: it renders items whose figures were confirmed when they were stored)."""

    from pg.analysis.input_gate.evidence import _read as read_model   # step 8 stores it encrypted (S3)

    row = conn.execute("SELECT r2_key, sha256, client_id::text FROM efm_versions WHERE job_id = %s AND version = %s",
                       (job_id, efm_version)).fetchone()
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That locked model version was not found.", "Check the job.")
    raw, error = read_model(row[0], conn, row[2])
    if raw is None:
        raise TivorError("not_found", "NOT_FOUND", f"The locked model file could not be read ({error}).",
                         "Check the job.")
    doc = contract.parse_strict(raw)
    if not isinstance(doc, dict) or contract.model_sha256(doc) != bytes(row[1]).hex():
        raise TivorError("changed", "VERSION_MOVED", "The locked model file no longer matches its version.",
                         "Stop. Tell an admin: a locked model must never change.")
    return doc


class Renderer:
    """Fills placeholders from the locked model (code makes every number; 04 §14.2)."""

    def __init__(self, doc: dict, rules: dict | None = None, *, parties: bool = True) -> None:
        self.doc, self.rules = doc, rules or load_rules()
        self.parties = parties
        self.figs = {(m["id"], m["period"]): m for m in doc.get("metrics") or []}
        self.ctx = ScanContext(country="US", industry=None, currency=doc["currency"], fy_start_month=1,
                               metrics=[], forecasts=list(doc.get("forecasts") or []))
        self.rule_by_id = {r["id"]: r for r in self.rules.get("rules") or []}

    def figure(self, ref: str) -> dict | None:
        m = _REF.match(ref)
        if m:
            fig = self.figs.get((m.group(1), m.group(2)))
            if fig is None or not isinstance(fig.get("value"), str):
                return None
            return {"ref": ref, "display": _metric_display(fig, self.doc["currency"]), "tag": fig.get("tag")}
        f = _FCREF.match(ref)
        if f:
            fid = f"{f.group(1)}[{f.group(2)}]" if f.group(2) else f.group(1)
            key = f"{f.group(3)}@{f.group(4)}" if f.group(4) else f.group(3)
            shown = _forecast_display(self.ctx, fid, key)
            return None if shown is None else {"ref": ref, "display": shown, "tag": "A"}
        return None

    def value(self, ref: str) -> str | None:
        """The exact stored value behind a figure reference (kept for the repeat rule; never shown)."""
        m = _REF.match(ref)
        if m:
            fig = self.figs.get((m.group(1), m.group(2)))
            return fig.get("value") if fig and isinstance(fig.get("value"), str) else None
        f = _FCREF.match(ref)
        if f:
            fid = f"{f.group(1)}[{f.group(2)}]" if f.group(2) else f.group(1)
            key = f"{f.group(3)}@{f.group(4)}" if f.group(4) else f.group(3)
            raw = ((_forecast(self.ctx, fid) or {}).get("fields") or {}).get(key)
            return None if raw is None else str(raw)
        return None

    def one(self, body: str) -> str | None:
        kind, _, rest = body.partition(":")
        if kind == "m":
            fig = self.figure(rest)
            return fig["display"] if fig else None
        if kind == "fc":
            fig = self.figure(body)
            return fig["display"] if fig else None
        if kind == "rp":
            rid, _, name = rest.partition(".")
            return _param_display(self.rule_by_id.get(rid) or {}, name, self.doc["currency"])
        if kind == "p" and self.parties:
            for table in (self.doc.get("tables") or {}).values():
                rows = table.get("rows") if isinstance(table, dict) else table
                for row in rows if isinstance(rows, list) else []:
                    if isinstance(row, dict) and str(row.get("party_key")) == rest and row.get("display_name"):
                        return str(row["display_name"])
            return None
        return None

    def __call__(self, text: str) -> str:
        def sub(m: re.Match) -> str:
            got = self.one(m.group(1).strip())
            return got if got is not None else m.group(0)
        return _PH.sub(sub, text or "")


def _current_efm(conn, job_id: str) -> int | None:
    row = conn.execute("""SELECT e.version FROM jobs j JOIN efm_versions e ON e.id = j.current_efm_id
                          WHERE j.id = %s""", (job_id,)).fetchone()
    return row[0] if row else None


def _proof_where(item: dict, efm_version: int) -> str:
    ref = item["ref"]
    if item["kind"] == "metric":
        return f"{ref['metric_id']}, {ref['period_id']}, in the locked numbers (version {efm_version})"
    return f"file {ref.get('file_id')}"


def list_items(conn, job_id: str, *, include_proposed: bool = False, efm_version: int | None = None) -> list[dict]:
    """The radar items of a job in the display shape (11 §3.11), strongest first: severity, the rendered headline
    with its figure and V/D/A tag, why, proof (printed values and where they come from), next step and who,
    forecast assumptions. Shown items only unless include_proposed (then proposed and tested too, for the team)."""
    efm_version = efm_version if efm_version is not None else _current_efm(conn, job_id)
    if efm_version is None:
        return []
    statuses = ["shown"] + (["draft", "tested"] if include_proposed else [])
    rows = conn.execute(
        """SELECT candidate_id, rule_id, rank, figure_ref, tag, is_forecast, headline_enc, why_enc, next_step_enc,
                  owner_role_enc, proof_enc, status, created_by_task::text, tester_task::text
           FROM radar_items WHERE job_id = %s AND efm_version = %s AND status = ANY(%s) ORDER BY rank""",
        (job_id, efm_version, statuses)).fetchall()
    if not rows:
        return []
    render = Renderer(locked_doc(conn, job_id, efm_version))
    out = []
    for (cid, rule_id, rank, figure_ref, tag, is_fc, head, why, nxt, who, proof, status, by_task, tester) in rows:
        env = json.loads(bytes(proof))
        fig = render.figure(figure_ref) or {"ref": figure_ref, "display": env.get("figure_display"), "tag": tag}
        out.append({
            "candidate_id": cid, "rule_id": rule_id, "title": env.get("title"), "order": rank,
            "status": DISPLAY_STATUS.get(status, status), "severity": env.get("severity"),
            "severity_label": env.get("severity_label"), "must_show": env.get("must_show"),
            "forecast": bool(is_fc), "strength": env.get("strength"),
            "headline": render(bytes(head).decode()), "figure": fig, "why": render(bytes(why).decode()),
            "proof": [{"kind": p["kind"], "display": p["printed_value"], "tag": p.get("tag"),
                       "where": _proof_where(p, efm_version), "link": p["ref"]} for p in env.get("items") or []],
            "next": render(bytes(nxt).decode()), "who": render(bytes(who).decode()),
            "assumptions": [render(a) for a in env.get("assumptions_tpl") or []] if is_fc else [],
            "created_by_task": by_task, "tester_task": tester})
    return out
