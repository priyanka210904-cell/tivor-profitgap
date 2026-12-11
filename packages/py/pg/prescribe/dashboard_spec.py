"""Step 12b, the dashboard composed per question (09 §5; 04 step 12b, §6.7a.1; CLAUDE.md §9.2 items 116, 117).
One shared module, so the MCP tools (#107-#110) and the web twins (`modules.list`, `dashboard.spec`,
`dashboard.edit`) run the same code (U7):

    reg = Registry.load()                        # registry/modules.yaml + registry/industries/<id>.yaml
    ctx = context_for_job(conn, job)             # the allowed list, the locked figures, the issue tree (09 §5.2)
    checks = validate(spec, ctx)                 # V-02 ... V-18 (09 §5.5), each {check_id, pass, note}
    new_spec = apply_edits(spec, edits, ctx)     # add | remove | reorder | retitle | pin_hero (09 §5.9)
    handle_dashboard_spec(conn, submit_ctx)      # the owner hook of pg_submit_dashboard_spec (#110)

Honest state (2026-10-30):
- (2026-12-02) `registry/modules.yaml` and `registry/industries/` are copied from the seeds in
  `build/registry-drafts/` (CLAUDE.md §9.2 item 129) and read only from `registry/`; the build pack is never read at
  run time. The owner approved them on 2026-11-27 (`status: approved`).
- (2026-12-01) The client's confirmed pack is `clients.dashboard_pack` (09 §4.5, migration 0031). `suggest_pack`
  makes the suggestion the person confirms at client creation; a job keeps the pack its first step-12b spec used.
- (2026-11-20, step 12b built: services/orchestrator/dashboard_step.py) A composer submission that passes V-02 ...
  V-18 is built by code into the client-facing instance (pg.prescribe.dashspec.build) and self-tested by code
  (pg.prescribe.dashspec.self_test); a failing self-test rule rejects it like a failing check. It is stored as a
  **draft** version; gate G12b makes it `current` after `dashboard_test`. The layout (dashboard_spec.v1 shape, what
  the editor edits) stays at `spec_r2_key`; the built instance is stored beside it (`built_key`). The browser run
  of the self-test and the chart data per module type are not built: they are recorded in `validation` with
  `not_run: true` and `self_test_passed` stays NULL (never true). `passed()` counts only the checks that ran.
- The issue tree comes from step 10's hand-over (hook `step10_findings`); when it is missing, the checks that need
  it (V-04, V-08, V-12, V-17) fail with that reason, never pass.
"""

from __future__ import annotations

import copy
import functools
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

import yaml

from pg.core.errors import TivorError

REPO = Path(__file__).resolve().parents[4]
REGISTRY = REPO / "registry"
OPS = ("add", "remove", "reorder", "retitle", "pin_hero")
PROVED = ("verified", "single_source", "repaired", "derived")       # modules.yaml defaults.proved_statuses
TITLE_MIN, TITLE_MAX = 3, 80
_PH = re.compile(r"\{\{[^{}]*\}\}")
_DIGIT = re.compile(r"\d")
_TOKEN = re.compile(r"\{([a-z_]+)\}")

# 09 §5.7 (registry/copy.yaml key `selling_terms`, proposed; the owner can change it).
SELLING_TERMS = (
    "tivor", "software", "app", "platform", "ai", "artificial intelligence", "assistant", "chatbot", "agent",
    "automation", "automate", "automated", "sensor", "sensors", "iot", "rfid", "barcode scanner", "integration",
    "connector", "we can build", "build with", "built for you", "talk to us", "contact us", "book a demo",
    "free trial", "sign up", "subscribe", "subscription", "pricing", "buy", "purchase", "install", "deploy",
)
PROSE = ("label_tpl", "title_tpl", "subtitle_tpl", "finding_tpl", "missing_tpl")


def _bad(message: str, fix: str, reason: str = "SCHEMA", **details: Any) -> TivorError:
    return TivorError("invalid", reason, message, fix, details=details or {})


# =============================================================== registry ======================================

def _file(rel: str) -> tuple[Path, str]:
    """registry/<rel> (item 129). The build pack's seeds are never read at run time."""
    return REGISTRY / rel, "registry"


@functools.lru_cache(maxsize=32)
def _yaml(path: str, sha: str) -> Any:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def _load(rel: str) -> tuple[dict, str, str]:
    path, where = _file(rel)
    if not path.is_file():
        raise TivorError("server", "INTERNAL", f"The dashboard catalogue file {rel} is missing.",
                         "Tell an admin: the registry seeds are not in place.")
    raw = path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    return _yaml(str(path), sha), where, sha


@dataclass(frozen=True)
class Registry:
    modules: dict[str, dict]
    types: frozenset[str]
    defaults: dict
    status: str
    where: str
    sha: str

    @classmethod
    def load(cls) -> "Registry":
        doc, where, sha = _load("modules.yaml")
        return cls(modules={m["id"]: m for m in doc.get("modules") or []},
                   types=frozenset(t["id"] for t in doc.get("types") or []), defaults=doc.get("defaults") or {},
                   status=str(doc.get("status") or "draft"), where=where, sha=sha)


MIN_KEY_NUMBERS = 4        # V-03: the usual count, and the count below which the generic set is added
MAX_KEY_NUMBERS = 6        # V-03
# Owner item J2 (build/E2E-REQUIRED-CHANGES.md, PD-16; approved 2026-12-03): when fewer than four key numbers can be
# shown, the page shows fewer tiles and code prints this fixed line under them (never AI text).
FEWER_KEY_NUMBERS = "Fewer key numbers: the others are not measurable from these files."
LABEL_ISSUE = "label_issue_open"             # a served key number's status: proved, but a red-team label issue is open


def pack_ids() -> list[str]:
    return sorted(p.stem for p in (REGISTRY / "industries").glob("*.yaml"))


def load_pack(pack_id: str) -> tuple[dict, str, str]:
    if pack_id not in pack_ids():
        raise _bad("That industry design is not known.", "Use one of the 13 industry designs.")
    return _load(f"industries/{pack_id}.yaml")


# The 10 industry groups as the add-client form shows them (apps/web copy.en.ts `industries`) -> the group keys the
# packs' `selection.suggest_for_groups` use (09 §4.5).
GROUP_KEYS = {
    "advanced industries": "advanced_industries", "consumer": "consumer",
    "energy & materials": "energy_materials", "financial services": "financial_services",
    "insurance": "insurance", "life sciences": "life_sciences",
    "private equity & principal investors": "private_equity",
    "social, healthcare & public entities": "social_healthcare_public",
    "technology, media & telecom": "tmt", "travel, logistics & infrastructure": "travel_logistics_infrastructure",
}


def group_key(industry_group: str | None) -> str:
    g = (industry_group or "").strip().lower()
    return GROUP_KEYS.get(g, g.replace(" ", "_"))


def _wordline(text: str | None) -> str:
    return " " + re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip() + " "


def suggest_pack(industry_group: str | None, what_they_do: str | None = None) -> str:
    """The suggested pack (09 §4.5 step 1): among the packs whose `suggest_for_groups` include the client's group, the
    one with the most whole-word `match_keywords` in the sub-industry text; a tie or no match gives `generic`. A
    group given as a pack id (test data) suggests that pack. A suggestion only: the person confirms it."""
    ids = pack_ids()
    key = group_key(industry_group)
    if key in ids:
        return key
    text = _wordline(what_they_do)
    scores: dict[str, int] = {}
    for pid in ids:
        if pid == "generic":
            continue
        sel = load_pack(pid)[0].get("selection") or {}
        if key not in (sel.get("suggest_for_groups") or []):
            continue
        n = sum(1 for kw in sel.get("match_keywords") or [] if _wordline(kw).strip() and _wordline(kw) in text)
        if n:
            scores[pid] = n
    if not scores:
        return "generic"
    best = max(scores.values())
    top = [pid for pid, n in scores.items() if n == best]
    return top[0] if len(top) == 1 else "generic"


def pack_for(industry_group: str | None) -> str:
    """Kept for old callers: the suggestion with no sub-industry text."""
    return suggest_pack(industry_group)


def dashboard_styles() -> list[dict]:
    """Every pack the person may choose, `generic` last (09 §4.5 step 2)."""
    out = [{"id": pid, "label": str(load_pack(pid)[0].get("label") or pid)} for pid in pack_ids() if pid != "generic"]
    return out + [{"id": "generic", "label": str(load_pack("generic")[0].get("label") or "generic")}]


def check_pack(pack_id: str) -> str:
    if pack_id not in pack_ids():
        raise TivorError("invalid", "SCHEMA", "That dashboard style is not known.", "Choose one of the 13 styles.")
    return pack_id

def _fill(text: str, vocab: dict) -> str:
    return _TOKEN.sub(lambda m: str(vocab.get(m.group(1), m.group(0))), text or "")


def key_number_set(pack: dict, figs: Figures) -> list[dict]:
    """The key numbers a job may show: the pack's own, then, only when fewer than four of them are proved in the main
    period, the generic pack's (owner, 2026-11-24; widens V-03's "pack's KPI set")."""
    own = [_stand_in(k, figs) for k in pack.get("kpis") or []]
    if sum(1 for k in own if figs.status(k["metric"], figs.main_period) == "proved") >= MIN_KEY_NUMBERS:
        return own
    have = {k["metric"] for k in own}
    generic, _warn, _sha = load_pack("generic")
    out = own + [k for k in generic.get("kpis") or [] if k["metric"] not in have]
    # Bank-only key numbers (owner, 2026-12-03): a job with bank records only proves none of the pack's or the
    # generic key numbers (J-2026-41D95A); the proved bank figures come last, so they never displace those.
    have |= {k["metric"] for k in out}
    return out + [k for k in generic.get("fallback_kpis") or [] if k["metric"] not in have]


def _stand_in(kpi: dict, figs: Figures) -> dict:
    """A tile with a second figure (`second`, od-1203-1): when its own figure is not proved in the main period but the
    second one is, the second figure takes the tile's place, alone (U-RND-04: invoiced stands alone when cash is not
    measurable)."""
    second = kpi.get("second")
    if not second or figs.status(kpi["metric"], figs.main_period) == "proved" \
            or figs.status(second["metric"], figs.main_period) != "proved":
        return kpi
    return {k: v for k, v in kpi.items() if k != "second"} | {
        "metric": second["metric"], "label": second.get("label"), "definition": second.get("definition")}


AFTER_INTEREST_CASH, AFTER_INTEREST_INVOICED = "after_interest_cash", "after_interest_invoiced"
AFTER_INTEREST_ORDER = ("the profit after interest is key number 1: cash received, with invoiced as the same tile's "
                        "second line when both are proved; invoiced alone only when the cash figure is not measurable")


def after_interest_order_problem(refs: list[str], figs: Figures) -> str:
    """U-RND-04 (ledger D-62, R-097; owner 2026-12-02, U4-2): when a layout shows an after-interest money tile, the
    cash-received figure is key number 1 and the invoiced figure key number 2. When the cash figure is not proved for
    that period, the invoiced figure stands alone as key number 1 (block 8 says why). The reason, or "" when kept."""
    ids = [r.partition("@")[0] for r in refs]
    if AFTER_INTEREST_CASH not in ids and AFTER_INTEREST_INVOICED not in ids:
        return ""
    ref = refs[ids.index(AFTER_INTEREST_INVOICED if AFTER_INTEREST_INVOICED in ids else AFTER_INTEREST_CASH)]
    period = ref.partition("@")[2]
    cash = figs.status(AFTER_INTEREST_CASH, period) == "proved"
    invoiced = figs.status(AFTER_INTEREST_INVOICED, period) == "proved"
    if cash and invoiced:
        # od-1203-1 (owner 2026-12-03): one tile, cash first; the invoiced figure is that tile's second line
        ok = ids[:1] == [AFTER_INTEREST_CASH] and AFTER_INTEREST_INVOICED not in ids
    elif invoiced:
        ok = ids[:1] == [AFTER_INTEREST_INVOICED] and AFTER_INTEREST_CASH not in ids
    else:
        ok = ids[:1] == [AFTER_INTEREST_CASH] and AFTER_INTEREST_INVOICED not in ids
    return "" if ok else AFTER_INTEREST_ORDER


def module_metrics(module: dict, pack: dict) -> list[str]:
    metrics = (module.get("draws") or {}).get("metrics") or []
    if metrics == "pack:kpis":
        return [k["metric"] for k in pack.get("kpis") or []]
    return [m for m in metrics if isinstance(m, str)] if isinstance(metrics, list) else []


# =============================================================== figures =======================================

_FISCAL_YEAR = re.compile(r"FY(\d{4}|\d{2}-\d{2})")        # CLAUDE.md §9.3


@dataclass(frozen=True)
class Figures:
    """The locked model's figures (04 §10.3), keyed by (metric_id, period). Empty when no model is locked."""
    by_ref: dict[tuple[str, str], dict]
    periods: tuple[str, ...]
    tables: frozenset[str]
    efm_version: int | None
    rows: dict = field(default_factory=dict)          # the model's tables as locked: table id -> period -> rows
    caveats: tuple = ()                               # the model's caveats (pg.efm.build), shown in block 8 (09 §5)
    main: str | None = None                           # steps 10-11's main period (locked_view), when known

    @classmethod
    def from_doc(cls, doc: dict | None, efm_version: int | None = None, *, main: str | None = None) -> "Figures":
        if not doc:
            return cls({}, (), frozenset(), None)
        return cls({(m.get("id"), m.get("period")): m for m in doc.get("metrics") or []},
                   tuple(doc.get("periods") or ()), frozenset((doc.get("tables") or {}).keys()), efm_version,
                   dict(doc.get("tables") or {}), tuple(doc.get("caveats") or ()), main)

    @property
    def main_period(self) -> str | None:
        """The main period of steps 9 to 11 (locked_view.main_period: the latest FULL fiscal year) when the caller
        knows the client's fiscal year; else the latest fiscal year the model declares; with none, the last period.
        J-2026-41D95A (2026-12-02): records Aug 2024 - Jul 2026, so the latest year FY26-27 holds four months and
        the dashboard's key numbers came from it while the findings used FY25-26."""
        if self.main and self.main in self.periods:
            return self.main
        years = [p for p in self.periods if _FISCAL_YEAR.fullmatch(p)]
        return max(years, key=lambda p: p[-2:]) if years else (self.periods[-1] if self.periods else None)

    def status(self, metric_id: str, period: str | None) -> str:
        """proved | assumption | not_measurable | missing (09 §5.2 step 2)."""
        m = self.by_ref.get((metric_id, period))
        if m is None:
            return "missing"
        if m.get("value") is None or m.get("status") == "not_measurable":
            return "not_measurable"
        if m.get("status") in PROVED and m.get("tag") in ("V", "D"):
            return "proved"
        if m.get("status") == "assumption" or m.get("tag") == "A":
            return "assumption"
        return "not_measurable"

    def ref_status(self, ref: str) -> str:
        metric_id, _, period = (ref or "").partition("@")
        return self.status(metric_id, period) if metric_id and period else "missing"


STATUS_WORDS = {"proved": "proved", "assumption": "an assumption", "not_measurable": "not measurable from these files",
                "missing": "not in the locked numbers"}


# =============================================================== the allowed list (09 §5.2) ====================

# Sections whose data the pack does not define (D148; owner, 2026-11-25): not offered until it is defined.
UNDEFINED_DATA = {"base.money_purpose": "which total the rows add to",
                  "base.payments_to_individuals": "the question link and the person's records"}


def _missing_month_columns(module: dict, tables: list[str], figs: Figures) -> list[str]:
    """Columns the section draws from the month table that no row of the locked model's table has (D148)."""
    rows = [r for rs in (figs.rows.get("month_wise") or {}).values() for r in rs or [] if isinstance(r, dict)]
    metrics = (module.get("draws") or {}).get("metrics")
    if "month_wise" not in tables or not rows or not isinstance(metrics, list):
        return []
    return [m for m in metrics if not any(m in r for r in rows)]


def allowed_modules(reg: Registry, pack: dict, figs: Figures) -> dict[str, Any]:
    """The rows #107 serves: every pool binding and every `also_allowed` module, offered or not, with the reason."""
    vocab = pack.get("vocabulary") or {}
    hero_ids = set(((pack.get("look") or {}).get("hero") or {}).get("modules") or [])
    hero_type = (pack.get("composition") or {}).get("hero_must_be_type")
    entries = [(e.get("module"), e.get("section"), bool(e.get("hero"))) for e in pack.get("module_pool") or []]
    entries += [(m, "default", False) for m in pack.get("also_allowed") or []]
    period = figs.main_period
    rows, seen = [], set()
    for module_id, binding, hero in entries:
        if not module_id or module_id in seen:
            continue
        seen.add(module_id)
        mod = reg.modules.get(module_id)
        if mod is None or mod.get("frame_only") or mod.get("composable") is False or mod.get("tier") == "frame":
            continue
        metrics = []
        for mid in module_metrics(mod, pack):
            st = figs.status(mid, period)
            metrics.append({"metric_id": mid, "status": st, "status_text": STATUS_WORDS[st]})
        tables = [t for t in (mod.get("draws") or {}).get("tables") or []]
        missing_tables = [t for t in tables if t not in figs.tables]
        month_columns = _missing_month_columns(mod, tables, figs)
        allow_a = bool(mod.get("allow_assumption"))
        blocked = [m for m in metrics if m["status"] in ("missing", "not_measurable")
                   or (m["status"] == "assumption" and not allow_a)]
        reason = None
        if mod.get("status") == "new":
            reason = "This section is not built yet."
        elif module_id in UNDEFINED_DATA:
            reason = f"This section's data is not defined yet: {UNDEFINED_DATA[module_id]}."
        elif isinstance((mod.get("draws") or {}).get("metrics"), str) and not metrics:
            reason = "The locked numbers hold no month or quarter values for this section yet."
        elif not metrics and not tables:
            reason = "This section draws nothing from the locked numbers yet."
        elif blocked:
            reason = "Not measurable from these files: " + ", ".join(m["metric_id"] for m in blocked) + "."
        elif missing_tables:
            reason = "Not measurable from these files: " + ", ".join(missing_tables) + "."
        elif month_columns:
            reason = "The month table does not hold " + ", ".join(month_columns) + " yet."
        rows.append({"module_id": module_id, "binding": binding, "type": mod.get("type"), "tier": mod.get("tier"),
                     "title_default": _fill(mod.get("title_default") or "", vocab),
                     "description": _fill(mod.get("description") or "", vocab),
                     "allow_assumption": allow_a, "metrics": metrics, "tables": tables,
                     "hero_candidate": bool(hero or (module_id in hero_ids and mod.get("type") == hero_type)),
                     "offered": reason is None, "reason": reason, "empty_rule": mod.get("empty")})
    comp = pack.get("composition") or {}
    return {"modules": rows, "max_modules": int(comp.get("max_modules") or reg.defaults.get("max_modules") or 8),
            "max_tables": int(reg.defaults.get("max_tables") or 1), "main_period": period,
            "kpis": [{"metric_id": k["metric"], "label": k.get("label"),
                      "status": figs.status(k["metric"], period)} for k in key_number_set(pack, figs)]}


# =============================================================== the checks (09 §5.5) ==========================

@dataclass
class Context:
    pack_id: str
    pack: dict
    reg: Registry
    figs: Figures
    allowed: dict[str, dict]                     # offered rows by module_id
    max_modules: int
    max_tables: int
    top_nodes: list[str] | None = None           # top-level node ids of the issue tree, in tree order
    node_top: dict[str, str] | None = None       # every node id -> its top-level node id (the root maps to "root")
    root_id: str | None = None
    finding_ids: set[str] | None = None
    branch_metrics: dict[str, list[str]] | None = None    # top-level branch -> metric ids of its leaves (m:...)
    finding_tags: dict[str, str] | None = None           # finding id -> VERIFIED / DERIVED / ASSUMPTION, "+m" = measures a figure
    solution_ids: set[str] = field(default_factory=set)
    banned: tuple[str, ...] = ()
    confirm_proof: Callable[[list[dict]], list[str | None]] | None = None   # per item: None = confirmed, else why
    label_issue_metrics: frozenset[str] = frozenset()   # metrics an open red-team label issue names (J2, PD-16)
    tree_missing: str = "the question's issue tree from the analysis step is not available yet"


def _words(text: str, terms: Iterable[str], skip: Iterable[str] = ()) -> list[str]:
    low = _PH.sub(" ", text or "").lower()
    skip = {s.lower() for s in skip}
    return [t for t in terms if t not in skip and re.search(r"(?<![a-z])" + re.escape(t) + r"(?![a-z])", low)]


def numerals(text: str) -> list[str]:
    from pg.prescribe.radar import _digits, number_words       # the one numeral rule (04 §14.3)
    return list(_digits(text or "")) + number_words(text or "")


def title_problems(title: Any, ctx: Context) -> list[str]:
    """V-11 for a title (also used by the editor's retitle): plain words, no digit, no placeholder."""
    if not isinstance(title, str):
        return ["a title must be text"]
    out = []
    if not TITLE_MIN <= len(title.strip()) <= TITLE_MAX:
        out.append(f"a title is {TITLE_MIN} to {TITLE_MAX} characters")
    if _PH.search(title) or "{" in title or "}" in title:
        out.append("a title has no placeholder or code")
    if _DIGIT.search(title) or numerals(title):
        out.append("a title has no digit or number word")
    banned = _words(title, ctx.banned)
    if banned:
        out.append("a title avoids these words: " + ", ".join(banned))
    selling = _words(title, SELLING_TERMS, _selling_skip(ctx))
    if selling:
        out.append("a title never sells (only the 'Making the fixes stick' part may): " + ", ".join(selling))
    return out


def _selling_skip(ctx: Context) -> list[str]:
    vocab = [str(v) for v in (ctx.pack.get("vocabulary") or {}).values()]
    labels = [str(k.get("label") or "") for k in ctx.pack.get("kpis") or []]
    return [t for t in SELLING_TERMS if any(re.search(r"(?<![a-z])" + re.escape(t) + r"(?![a-z])", w.lower())
                                            for w in vocab + labels)]


def min_sections(ctx: Context) -> int:
    """V-05's lower bound: two for a split layout, else the pack's composition.min_modules (default one)."""
    return 2 if (ctx.pack.get("look") or {}).get("layout") == "split" else int(
        (ctx.pack.get("composition") or {}).get("min_modules") or 1)


def usable_key_numbers(ctx: Context) -> list[str]:
    """The key numbers that may be tiles (J2, PD-16): in the job's key-number set, proved in the main period, and not
    named by an open red-team label issue."""
    period = ctx.figs.main_period
    return [k["metric"] for k in key_number_set(ctx.pack, ctx.figs)
            if ctx.figs.status(k["metric"], period) == "proved" and k["metric"] not in ctx.label_issue_metrics]


def key_number_range(ctx: Context) -> tuple[int, int]:
    """V-03's tile count (J2, owner 2026-12-03): 4 to 6, or, when fewer than four key numbers are usable, every one
    of them (at least one) up to 6. With none usable there is no valid count: 12b goes to a person."""
    n = len(set(usable_key_numbers(ctx)))
    return max(1, min(MIN_KEY_NUMBERS, n)), MAX_KEY_NUMBERS


def _top_of(ctx: Context, node_id: str | None) -> str | None:
    return None if ctx.node_top is None or node_id is None else ctx.node_top.get(node_id)


def validate(spec: dict, ctx: Context, *, edit: bool = False) -> list[dict]:
    """V-02 ... V-18. `edit=True` re-runs what a person's edit can break (09 §5.9: V-05 to V-13 and V-16, plus the
    pack, proof-count and solution-order checks); the AI-written parts an edit cannot change keep their results."""
    out: list[dict] = []

    def add(cid: str, ok: bool, note: str = "") -> None:
        out.append({"check_id": cid, "pass": bool(ok), "note": note})

    modules = spec.get("modules") or []
    tree_ok = ctx.top_nodes is not None and ctx.node_top is not None

    add("V-02", spec.get("industry_pack_id") == ctx.pack_id,
        "" if spec.get("industry_pack_id") == ctx.pack_id else f"the job's industry design is {ctx.pack_id}")

    if not edit:
        kpis = [k.get("metric_ref", "") for k in spec.get("kpis") or []]
        kpi_set = {k["metric"] for k in key_number_set(ctx.pack, ctx.figs)}
        bad = [r for r in kpis if r.partition("@")[0] not in kpi_set or ctx.figs.ref_status(r) != "proved"]
        flagged = [r for r in kpis if r.partition("@")[0] in ctx.label_issue_metrics]
        lo, hi = key_number_range(ctx)
        count_ok = lo <= len(kpis) <= hi and len({r.partition("@")[0] for r in kpis}) == len(kpis)
        order = after_interest_order_problem(kpis, ctx.figs) if not bad and count_ok else ""
        why = ([f"not usable: {', '.join(bad)}"] if bad else []) + (
            [f"an open red-team label issue names: {', '.join(flagged)}"] if flagged else []) + (
            [] if count_ok else [f"{len(kpis)} given"])
        if order:                                     # U-RND-04 (dev2): cash received first, invoiced second
            add("V-03", False, order)
        else:
            add("V-03", not why, "" if not why else
                f"key numbers are {lo} to {hi} different proved figures from the industry's set"
                + (" (fewer than four can be proved, so use every one that can)" if lo < MIN_KEY_NUMBERS else "")
                + "; " + "; ".join(why))
        chips = spec.get("branch_chips") or []
        if not tree_ok:
            add("V-04", False, ctx.tree_missing)
        else:
            order_ok = [c.get("node_id") for c in chips] == ctx.top_nodes
            backed = all((c.get("finding_ids") if c.get("status") in ("proved", "disproved") else c.get("missing_tpl"))
                         for c in chips)
            add("V-04", order_ok and backed, "" if order_ok and backed else
                "one chip per top-level part of the question, in order; proved or disproved needs a finding, "
                "can't tell needs the missing records")

    lo = min_sections(ctx)
    add("V-05", lo <= len(modules) <= ctx.max_modules,
        "" if lo <= len(modules) <= ctx.max_modules else f"between {lo} and {ctx.max_modules} sections")

    unknown = [m.get("module_id") for m in modules if m.get("module_id") not in ctx.allowed]
    add("V-06", not unknown, "" if not unknown else "not allowed for this job now: " + ", ".join(map(str, unknown)))

    types = {m.get("module_id"): (ctx.reg.modules.get(m.get("module_id")) or {}).get("type") for m in modules}
    bad_types = [mid for mid, t in types.items() if t not in ctx.reg.types]
    heroes = [i for i, m in enumerate(modules) if m.get("role") == "hero"]
    hero_ok = heroes == [0] and not bad_types
    hero_type = (ctx.pack.get("composition") or {}).get("hero_must_be_type")
    flag = (bool(modules) and hero_type and types.get(modules[0].get("module_id")) != hero_type)
    add("V-07", hero_ok, ("exactly one main picture, and it comes first" if heroes != [0] else
                          ("unknown section type: " + ", ".join(map(str, bad_types))) if bad_types else
                          ("flag: the main picture is not the industry's usual one" if flag else "")))

    if not tree_ok:
        add("V-08", False, ctx.tree_missing)
    else:
        rank = {n: i for i, n in enumerate(ctx.top_nodes)}
        seq, summary_ok, seen_branch = [], True, False
        for m in modules[1:]:
            top = _top_of(ctx, m.get("node_id"))
            if top == "root":
                summary_ok = summary_ok and not seen_branch
                continue
            seen_branch = True
            seq.append(rank.get(top, -1))
        ordered = seq == sorted(seq) and -1 not in seq
        add("V-08", ordered and summary_ok, "" if ordered and summary_ok else
            "sections follow the question's order after the main picture (module_order)")

    v9, v13 = [], []
    for i, m in enumerate(modules):
        mod = ctx.reg.modules.get(m.get("module_id")) or {}
        drawable = set(module_metrics(mod, ctx.pack))
        allow_a = bool(mod.get("allow_assumption"))
        for ref in m.get("metric_refs") or []:
            st = ctx.figs.ref_status(ref)
            if ref.partition("@")[0] not in drawable:
                v9.append(f"{ref} is not a figure this section draws")
            elif st in ("missing", "not_measurable"):
                v9.append(f"{ref} is {STATUS_WORDS[st]}")
            elif st == "assumption" and (i == 0 or not allow_a):
                v13.append(f"{ref} is an assumption and cannot be shown here")
    add("V-09", not v9, "; ".join(v9))

    tables = [mid for mid, t in types.items() if t == "table"]
    n_tables = sum(1 for m in modules if types.get(m.get("module_id")) == "table")
    add("V-10", n_tables <= ctx.max_tables, "" if n_tables <= ctx.max_tables else
        f"at most {ctx.max_tables} table: {', '.join(tables)}")

    words: list[str] = []
    for m in modules:
        words += [f"title '{m.get('title_tpl')}': {p}" for p in title_problems(m.get("title_tpl"), ctx)]
    for item in modules + (spec.get("branch_chips") or []) + (spec.get("branch_gaps") or []):
        for key in PROSE:
            if key != "title_tpl" and isinstance(item.get(key), str):
                hit = _words(item[key], ctx.banned)
                if hit:
                    words.append(f"{key}: avoid " + ", ".join(hit))
    add("V-11", not words, "; ".join(words))

    if not tree_ok:
        add("V-12", False, ctx.tree_missing)
    else:
        covered = {_top_of(ctx, m.get("node_id")) for m in modules}
        gaps = {g.get("node_id") for g in spec.get("branch_gaps") or []}
        uncovered = [n for n in ctx.top_nodes if n not in covered and n not in gaps]
        both = [n for n in gaps if n in covered]
        add("V-12", not uncovered and not both, "" if not uncovered and not both else
            ("not answered: " + ", ".join(uncovered) if uncovered else "") +
            ("; a gap is listed for a part that has a section: " + ", ".join(both) if both else ""))

    add("V-13", not v13, "; ".join(v13))

    if not edit:
        hits = [h for item in modules + (spec.get("branch_chips") or []) + (spec.get("branch_gaps") or [])
                for k in PROSE if isinstance(item.get(k), str) for h in numerals(item[k])]
        add("V-14", not hits, "" if not hits else f"{len(hits)} typed number(s) outside placeholders")

    counts_ok = all(1 <= len(m.get("proof") or []) <= 4 for m in modules)
    reasons: list[str] = []
    if counts_ok:
        if edit:                                    # composer items were confirmed at submit; person-added = metrics
            for m in modules:
                for p in m.get("proof") or []:
                    if p.get("kind") == "metric" and ctx.figs.ref_status(str(p.get("ref"))) != "proved":
                        reasons.append(f"{p.get('ref')} is {STATUS_WORDS[ctx.figs.ref_status(str(p.get('ref')))]}")
        elif ctx.confirm_proof is None:
            reasons.append("proof confirmation is not available")
        else:
            items = [p for m in modules for p in m.get("proof") or []]
            reasons = [r for r in ctx.confirm_proof(items) if r]
    add("V-15", counts_ok and not reasons, "1 to 4 proof items per section" if not counts_ok else "; ".join(reasons))

    sell = []
    skip = _selling_skip(ctx)
    for item in modules + (spec.get("branch_chips") or []) + (spec.get("branch_gaps") or []):
        for key in PROSE:
            if isinstance(item.get(key), str):
                sell += _words(item[key], SELLING_TERMS, skip)
    add("V-16", not sell, "" if not sell else "selling words outside 'Making the fixes stick': " + ", ".join(sorted(set(sell))))

    if not edit:
        if not tree_ok or ctx.finding_ids is None:
            add("V-17", False, ctx.tree_missing)
        else:
            bad_nodes = [m.get("node_id") for m in modules if m.get("node_id") not in ctx.node_top]
            fids = [f for item in modules + (spec.get("branch_chips") or []) for f in item.get("finding_ids") or []]
            bad_f = [f for f in fids if f not in ctx.finding_ids]
            add("V-17", not bad_nodes and not bad_f, "" if not bad_nodes and not bad_f else
                "unknown ids: " + ", ".join(map(str, bad_nodes + bad_f)))

    order = spec.get("solution_order") or []
    bad_s = [s for s in order if s not in ctx.solution_ids]
    dup = len(order) != len(set(order))
    add("V-18", not bad_s and not dup, "" if not bad_s and not dup else
        ("not offered for this job: " + ", ".join(bad_s) if bad_s else "a solution is listed twice"))
    return out


def passed(checks: list[dict]) -> bool:
    """Every check that ran passed. Entries marked `not_run` (pass null) are left out: never counted as passed."""
    return all(c["pass"] for c in checks if not c.get("not_run"))


def failures(checks: list[dict]) -> list[dict]:
    return [c for c in checks if not c.get("not_run") and not c["pass"]]


# =============================================================== the person's edits (09 §5.9) =================

def _groups(spec: dict, ctx: Context) -> list[str | None]:
    return [_top_of(ctx, m.get("node_id")) for m in spec["modules"]]


def _index(spec: dict, module_id: str) -> int:
    for i, m in enumerate(spec["modules"]):
        if m.get("module_id") == module_id:
            return i
    raise _bad("That section is not on this dashboard.", "Pick a section that is shown now.")


def _new_module(row: dict, node_id: str, ctx: Context, title: str | None) -> dict:
    period = ctx.figs.main_period
    refs = [f"{m['metric_id']}@{period}" for m in row["metrics"] if m["status"] == "proved"][:8]
    if not refs and row["metrics"]:                 # a table-only section (no figures of its own) is added as offered
        raise _bad(f"'{row['title_default']}' can't be added: none of its figures is proved in the locked numbers.",
                   "Ask the client for the missing records in two versions (for example PDF and Excel).",
                   reason="INPUTS_NOT_READY", missing=[m["metric_id"] for m in row["metrics"]])
    tags = {(ctx.figs.by_ref.get((r.partition("@")[0], period)) or {}).get("tag") for r in refs}
    return {"module_id": row["module_id"], "role": "evidence", "node_id": node_id, "metric_refs": refs,
            "title_tpl": title or row["title_default"], "subtitle_tpl": row["description"],
            "finding_tpl": row["description"], "finding_ids": [], "tag": "VERIFIED" if tags == {"V"} else "DERIVED",
            "proof": [{"kind": "metric", "ref": r} for r in refs[:4]], "added_by_person": True}


def apply_edits(spec: dict, edits: list[dict], ctx: Context) -> tuple[dict, list[dict]]:
    """Apply a person's edits to a copy (09 §5.9). Refuses a malformed or impossible edit with the plain reason;
    the caller then validates the whole result. Returns (new spec, the edits as recorded, with positions)."""
    if not isinstance(edits, list) or not edits:
        raise _bad("There is no change to make.", "Name at least one change.")
    if ctx.node_top is None:
        raise J_tree_missing(ctx)
    new = copy.deepcopy(spec)
    done: list[dict] = []
    for e in edits:
        if not isinstance(e, dict) or e.get("op") not in OPS or not isinstance(e.get("module_id"), str):
            raise _bad("A change must say what to do (add, remove, reorder, retitle or pin_hero) and to which "
                       "section.", "Use pg_modules_list for the sections allowed.")
        op, mid = e["op"], e["module_id"]
        mods = new["modules"]
        if op == "add":
            row = ctx.allowed.get(mid)
            if row is None:
                raise _bad("That section is not allowed on this dashboard now.", "Pick one from pg_modules_list.")
            if any(m.get("module_id") == mid for m in mods):
                raise _bad("That section is already on the dashboard.", "Reorder or retitle it instead.")
            title = e.get("title")
            if title is not None:
                probs = title_problems(title, ctx)
                if probs:
                    raise _bad("That title can't be used: " + "; ".join(probs) + ".", "Suggest a plain title.")
            groups = _groups(new, ctx)
            pos = e.get("position")
            anchor = mods[min(int(pos), len(mods) - 1)] if isinstance(pos, int) and pos >= 1 and mods else mods[-1]
            node = anchor.get("node_id")
            top = _top_of(ctx, node)
            at = max((i for i, g in enumerate(groups) if g == top), default=len(mods) - 1) + 1
            mods.insert(at, _new_module(row, node, ctx, title))
            done.append({"op": op, "module_id": mid, "position": at, "title": title})
        elif op == "remove":
            i = _index(new, mid)
            if i == 0:
                raise _bad("Can't remove the main picture.", "Make another section the main picture first.")
            groups = _groups(new, ctx)
            if groups[i] not in (None, "root") and groups.count(groups[i]) == 1:
                raise _bad("Can't remove this one: it's the only section that answers its part of the question.",
                           "Add another section for that part first, or keep it.")
            mods.pop(i)
            done.append({"op": op, "module_id": mid, "position": None, "title": None})
        elif op == "reorder":
            i = _index(new, mid)
            pos = e.get("position")
            if not isinstance(pos, int) or pos < 1 or pos >= len(mods):
                raise _bad("Say where to move it (position 1 or later; the main picture stays first).",
                           "Give a position, or use pin_hero to change the main picture.")
            if i == 0:
                raise _bad("The main picture stays first.", "Use pin_hero to change the main picture.")
            mods.insert(pos, mods.pop(i))          # the whole-spec check (V-08) refuses a move out of order
            done.append({"op": op, "module_id": mid, "position": pos, "title": None})
        elif op == "retitle":
            i = _index(new, mid)
            title = e.get("title")
            probs = title_problems(title, ctx)
            if probs:
                raise _bad("That title can't be used: " + "; ".join(probs) + ".", "Suggest a plain title.")
            mods[i]["title_tpl"] = title.strip()
            done.append({"op": op, "module_id": mid, "position": None, "title": title.strip()})
        else:                                       # pin_hero
            i = _index(new, mid)
            if i == 0:
                raise _bad("That section is already the main picture.", "Nothing to change.")
            hero = mods.pop(0)
            target = mods.pop(i - 1)
            hero["role"], target["role"] = "evidence", "hero"
            groups = [_top_of(ctx, m.get("node_id")) for m in mods]
            top = _top_of(ctx, hero.get("node_id"))
            at = max((k for k, g in enumerate(groups) if g == top), default=len(mods) - 1) + 1
            mods.insert(at, hero)
            mods.insert(0, target)
            done.append({"op": op, "module_id": mid, "position": 0, "title": None})
    return new, done


def J_tree_missing(ctx: Context) -> TivorError:
    return TivorError("invalid", "INPUTS_NOT_READY", f"The dashboard can't be changed: {ctx.tree_missing}.",
                      "Try again once the analysis is handed over.")


# =============================================================== the database side =============================

def _job_ctx_rows(conn, job: dict) -> tuple[str, bool]:
    """The job's pack and whether the client is synthetic. Once step 12b has passed, the job keeps its current spec's
    pack, so a later change of the client's style never alters it (09 §4.5 steps 3-4); a send-back that re-runs 12b
    picks up the client's new choice."""
    row = conn.execute("SELECT dashboard_pack, is_synthetic FROM clients WHERE id = %s", (job["client_id"],)).fetchone()
    if not row:
        return "generic", False
    used = conn.execute(
        """SELECT d.industry_pack_id FROM dashboard_specs d JOIN job_steps s ON s.job_id = d.job_id
            WHERE d.job_id = %s AND d.status = 'current' AND s.step_no = 12 AND s.sub_step = 'b'
              AND s.file_id IS NULL AND s.area_key IS NULL AND s.status::text IN ('passed', 'passed_marked')""",
        (job["id"],)).fetchone()
    return (used[0] if used else row[0]) or "generic", bool(row[1])


def _model_doc(conn, job_id: str) -> tuple[dict | None, int | None]:
    """The job's CURRENT locked model (jobs.current_efm_id, the version every step 9+ reads), opened the way the
    analysis steps open it (encrypted with the client's key, or plain) and refused unless it matches its recorded
    fingerprint."""
    from pg.analysis.input_gate import contract
    from pg.analysis.input_gate.evidence import _read

    row = conn.execute("""SELECT e.version, e.r2_key, e.client_id::text, e.sha256 FROM jobs j
                          JOIN efm_versions e ON e.id = j.current_efm_id WHERE j.id = %s""", (job_id,)).fetchone()
    if row is None:
        return None, None
    raw, error = _read(row[1], conn, row[2])
    if raw is None:
        raise TivorError("invalid", "INPUTS_NOT_READY", f"The locked numbers could not be read ({error}).",
                         "Tell an admin: the stored model file is missing.")
    doc = json.loads(raw)
    if contract.model_sha256(doc) != bytes(row[3]).hex():
        raise TivorError("changed", "MODEL_CHANGED", "The stored locked numbers do not match their fingerprint.",
                         "Tell an admin; nothing is shown from them.")
    return doc, int(row[0])


def _tree(conn, job_id: str, efm_version: int | None) -> tuple:
    """(top-level node ids, node -> top-level id, root id, finding id -> tag ("+m" when it cites a figure),
    top-level branch -> its leaves' metric ids) from step 10's hand-over, or Nones."""
    if efm_version is None:
        return None, None, None, None, None
    from services.orchestrator import hooks

    hook = hooks.get("step10_findings")
    subs = hook(conn, job_id, efm_version) if hook else None
    if not subs:
        return None, None, None, None, None
    nodes = [n for s in subs for n in (s["payload"].get("tree") or [])]
    # finding id -> its tag, with "+m" when its claim cites at least one figure of the locked numbers (a measurement)
    leaves = {n["node_id"]: str(n.get("leaf_ref") or "") for n in nodes}
    findings = {f.get("finding_id"): str(f.get("tag") or "")
                + ("+m" if "{{m:" in str(f.get("claim_template_with_placeholders") or "") else "")
                for s in subs for f in (s["payload"].get("findings") or [])}
    roots = [n["node_id"] for n in nodes if n.get("parent") in (None, "")]
    root = roots[0] if len(roots) == 1 else None
    parent = {n["node_id"]: n.get("parent") for n in nodes}
    tops = [n["node_id"] for n in nodes if (n.get("parent") == root if root else n.get("parent") in (None, ""))]
    node_top = {nid: top_level(nid, parent, tops, root) for nid in parent}
    branch_metrics: dict[str, list[str]] = {}
    for nid, ref in leaves.items():
        if ref.startswith("m:") and node_top.get(nid):
            branch_metrics.setdefault(node_top[nid], []).append(ref[2:])
    return tops, node_top, root, findings, branch_metrics


def label_issue_metrics(conn, job_id: str, efm_version: int | None) -> frozenset[str]:
    """The metrics an open red-team label issue names (J2, PD-16): every metric (`m:<id>@<period>`) the claim of an
    issue with finding_kind `label` and status open or replied cites in step 10's hand-over. The issues table keeps
    the claim as `claim:<id>` in figure_refs (pg.attack.pgjob)."""
    claims = {ref[len("claim:"):] for (refs,) in conn.execute(
        """SELECT figure_refs FROM issues WHERE job_id = %s AND finding_kind = 'label'
             AND status IN ('open', 'replied')""", (job_id,)).fetchall() for ref in refs or []
              if ref.startswith("claim:")}
    if not claims or efm_version is None:
        return frozenset()
    from services.orchestrator import hooks

    hook = hooks.get("step10_findings")
    subs = hook(conn, job_id, efm_version) if hook else None
    return frozenset(c[2:].partition("@")[0] for s in subs or [] for f in s["payload"].get("findings") or []
                     if f.get("finding_id") in claims for c in f.get("cites") or []
                     if isinstance(c, str) and c.startswith("m:"))


def top_level(nid: str, parent: dict, tops: list[str], root: str | None) -> str:
    """The top-level node a node falls under; "root" for the root itself (a summary that spans every part)."""
    cur, seen = nid, set()
    while cur is not None and cur not in seen:
        if cur in tops:
            return cur
        if cur == root:
            return "root"
        seen.add(cur)
        cur = parent.get(cur)
    return "root"


def job_main_period(conn, job_id: str, doc: dict | None) -> str | None:
    """The job's main period as steps 10-11 see it (locked_view.main_period, with the client's fiscal year)."""
    if not doc:
        return None
    from pg.analysis import step10_data as D
    from pg.diagnose.locked_view import LockedView

    info = D.client_info(conn, job_id)
    return LockedView(doc, country=info.country, fy_start_month=info.fy_start_month,
                      fy_week_end=info.fy_week_end).main_period()


def context_for_job(conn, job: dict, *, confirm_proof: Callable | None = None) -> tuple[Context, dict]:
    """The validation context of one job and the #107 answer. Real clients are refused while the catalogue is a
    draft (CLAUDE.md §9.2 items 101, 129)."""
    from pg.prescribe.radar import BANNED_WORDS

    pid, synthetic = _job_ctx_rows(conn, job)
    reg = Registry.load()
    pid = pid if pid in pack_ids() else "generic"
    pack, pack_where, pack_sha = load_pack(pid)
    if not synthetic and (reg.status != "approved" or str(pack.get("status") or "draft") != "approved"):
        raise TivorError("refused", "REFUSED_PREFLIGHT", "The dashboard catalogue is still a draft, so it can't be "
                         "used for a real client yet.", "Ask the owner to approve the dashboard catalogue.")
    doc, efm_version = _model_doc(conn, job["id"])
    figs = Figures.from_doc(doc, efm_version, main=job_main_period(conn, job["id"], doc))
    served = allowed_modules(reg, pack, figs)
    tops, node_top, root, findings, branch_metrics = _tree(conn, job["id"], efm_version)
    from pg.render.load import TESTED_STATUSES          # V-18: only the tested solutions are served (04 step 12b)
    sols = {r[0] for r in conn.execute(
        """SELECT id::text FROM solutions WHERE job_id = %s AND status = ANY(%s) AND tester_task IS NOT NULL
             AND pattern_id IS NOT NULL""", (job["id"], list(TESTED_STATUSES))).fetchall()}
    ctx = Context(pack_id=pid, pack=pack, reg=reg, figs=figs,
                  allowed={r["module_id"]: r for r in served["modules"] if r["offered"]},
                  max_modules=served["max_modules"], max_tables=served["max_tables"], top_nodes=tops,
                  node_top=node_top, root_id=root, finding_ids=set(findings) if findings is not None else None,
                  finding_tags=dict(findings) if findings is not None else None,
                  branch_metrics=branch_metrics, solution_ids=sols, banned=BANNED_WORDS,
                  confirm_proof=confirm_proof, label_issue_metrics=label_issue_metrics(conn, job["id"], efm_version))
    for k in served["kpis"]:                         # J2: never a tile while a red-team label issue is open on it
        if k["status"] == "proved" and k["metric_id"] in ctx.label_issue_metrics:
            k["status"] = LABEL_ISSUE
    served |= {"industry_pack_id": pid, "pack_label": pack.get("label"),
               "catalogue": f"{reg.where} ({reg.status}); industry design {pack_where} ({pack.get('status')})",
               "pack_note": "The client's confirmed dashboard style.",
               "registry_sha": hashlib.sha256((reg.sha + pack_sha).encode()).hexdigest(),
               "top_level_parts": tops, "locked_version": None if efm_version is None else str(efm_version)}
    return ctx, served


def _spec_key(client_id: str, job_id: str, version: int) -> str:
    return f"c/{client_id}/j/{job_id}/dashboard/spec-v{version}.json"


def built_key(client_id: str, job_id: str, version: int) -> str:
    """The client-facing dashboard.spec.v1 instance code built from version `version` of the layout."""
    return f"c/{client_id}/j/{job_id}/dashboard/built-v{version}.json"


def store_version(conn, job: dict, spec: dict, checks: list[dict], *, source: str, efm_version: int,
                  pack_id: str, registry_sha: str, status: str, task_id: str | None = None,
                  user_id: str | None = None, build_fn: Callable[[int], dict] | None = None) -> dict:
    """One dashboard_specs row. `build_fn(version)` returns the built client-facing instance, stored encrypted at
    built_key (its `version` is the row's version, so it is built once the version number is known)."""
    from pg import storage
    from pg.crypto.envelope import encrypt_object
    from pg.crypto.keys import client_dek

    version = int(conn.execute("SELECT coalesce(max(version), 0) + 1 FROM dashboard_specs WHERE job_id = %s",
                               (job["id"],)).fetchone()[0])
    body = json.dumps(spec, sort_keys=True, ensure_ascii=False).encode("utf-8")
    key = _spec_key(job["client_id"], job["id"], version)
    dek, key_version = client_dek(conn, job["client_id"])
    storage.put_bytes(key, encrypt_object(dek, body, key_version=key_version, bind=key))
    if build_fn is not None:
        from pg.prescribe.dashspec import dumps
        bkey = built_key(job["client_id"], job["id"], version)
        storage.put_bytes(bkey, encrypt_object(dek, dumps(build_fn(version)), key_version=key_version, bind=bkey))
    if status == "current":
        conn.execute("UPDATE dashboard_specs SET status = 'superseded' WHERE job_id = %s AND status = 'current'",
                     (job["id"],))
    spec_id = conn.execute(
        """INSERT INTO dashboard_specs (job_id, client_id, version, efm_version, industry_pack_id, registry_sha, source,
                                        created_by_task, created_by, ai_spec_r2_key, spec_r2_key, spec_sha256,
                                        validation, valid, self_test_passed, status)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NULL, %s) RETURNING id::text""",
        (job["id"], job["client_id"], version, efm_version, pack_id, registry_sha, source, task_id, user_id,
         key if source == "composer" else None, key, hashlib.sha256(body).digest(), json.dumps(checks),
         passed(checks), status)).fetchone()[0]
    return {"spec_id": spec_id, "version": version}


def read_built(conn, job: dict, version: int) -> dict | None:
    """The built client-facing instance of a version, or None when none was built for it."""
    try:
        return read_spec(conn, job, built_key(job["client_id"], job["id"], int(version)))
    except (OSError, KeyError, ValueError):
        return None


def read_spec(conn, job: dict, row_key: str) -> dict:
    from pg import storage
    from pg.crypto.envelope import decrypt_object
    from pg.crypto.keys import client_dek

    dek, _ = client_dek(conn, job["client_id"], create=False)
    return json.loads(decrypt_object(dek, storage.get_bytes(row_key), bind=row_key))


SPEC_COLS = ("id", "version", "source", "status", "valid", "self_test_passed", "validation", "spec_r2_key",
             "tester_task", "created_at", "efm_version")


def spec_rows(conn, job_id: str) -> list[dict]:
    return [dict(zip(SPEC_COLS, r)) for r in conn.execute(
        """SELECT id::text, version, source, status, valid, self_test_passed, validation, spec_r2_key,
                  tester_task::text, created_at, efm_version FROM dashboard_specs WHERE job_id = %s ORDER BY version""",
        (job_id,)).fetchall()]


def get_spec(conn, job: dict, version: int | None) -> dict:
    rows = spec_rows(conn, job["id"])
    if not rows:
        return {"job_id": job["id"], "ready": False, "spec": None, "version": None, "validation": [],
                "dashboard_check": None, "edits": [],
                "note": "There is no dashboard layout for this job yet: the dashboard step has not composed one."}
    if version is None:
        row = next((r for r in rows if r["status"] == "current"), rows[-1])
    else:
        row = next((r for r in rows if r["version"] == version), None)
        if row is None:
            raise TivorError("not_found", "NOT_FOUND", "That version of the dashboard layout was not found.",
                             f"Versions 1 to {rows[-1]['version']} exist.")
    test = None
    if row["tester_task"]:
        test = [{"severity": s, "kind": c, "status": st} for s, c, st in conn.execute(
            "SELECT severity, category, status FROM findings WHERE task_id = %s", (row["tester_task"],)).fetchall()]
    edits = [{"op": r[0], "section": r[1], "position": None if r[2] is None else str(r[2]), "by": r[3],
              "via": r[4], "at": r[5].isoformat(), "version": str(r[6])} for r in conn.execute(
        """SELECT e.op, e.module_id, e.position, u.display_name, e.via, e.edited_at, d.version
           FROM dashboard_spec_edits e JOIN users u ON u.id = e.edited_by JOIN dashboard_specs d ON d.id = e.to_spec_id
           WHERE e.job_id = %s ORDER BY e.edited_at""", (job["id"],)).fetchall()]
    state = {"draft": "a draft: not checked on the page yet", "current": "the current layout",
             "superseded": "an older layout", "rejected": "refused"}.get(row["status"], row["status"])
    return {"job_id": job["id"], "ready": True, "version": str(row["version"]), "state": state,
            "spec": read_spec(conn, job, row["spec_r2_key"]), "validation": row["validation"],
            "valid": bool(row["valid"]), "page_self_test": "not run: no headless browser here"
            if row["self_test_passed"] is None
            else ("passed" if row["self_test_passed"] else "did not pass"),
            "dashboard_check": test if test is not None else "not run yet", "edits": edits,
            "versions": [str(r["version"]) for r in rows],
            "note": "Figures are placeholders; Tivor fills them on the dashboard page after sign-in."}


# --- #109 the person's edit: check and apply -------------------------------------------------------------------

def _analyst_on_job(conn, user_id: str, job_id: str) -> bool:
    return conn.execute(
        """SELECT 1 FROM tasks t WHERE t.job_id = %s AND (
             EXISTS (SELECT 1 FROM submissions s WHERE s.task_id = t.id AND s.user_id = %s)
             OR EXISTS (SELECT 1 FROM leases l WHERE l.task_id = t.id AND l.user_id = %s)) LIMIT 1""",
        (job_id, user_id, user_id)).fetchone() is not None


def edit_check(conn, user, args: dict) -> dict:
    from pg.outputs import jobs as J

    job = J.load_job(conn, args.get("job_id"))
    if user.user_id != job["owner_id"] and not ("analyst" in user.roles and _analyst_on_job(conn, user.user_id,
                                                                                            job["id"])):
        raise TivorError("refused", "REFUSED_ROLE", "Only the person running this job, or an analyst working on it, "
                         "can change its dashboard.", "Ask the person running the job.")
    if job["status"] in J.AFTER_APPROVAL:
        raise J.stage_locked("The dashboard is locked after approval.",
                             "To change it, the reviewer sends the job back first.")
    if not J.step_done(conn, job["id"], "12b"):
        raise J.stage_locked("The dashboard has not passed its checks yet, so it can't be changed.",
                             "Changes open once the dashboard step has passed.")
    current = next((r for r in spec_rows(conn, job["id"]) if r["status"] == "current"), None)
    if current is None:
        raise J.not_ready("There is no checked dashboard layout to change yet.", "Try again after the dashboard step.")
    if str(args.get("spec_version")) != str(current["version"]):
        raise TivorError("changed", "VERSION_MOVED", "Someone else changed the dashboard. Look at the latest version.",
                         f"Prepare the change again on version {current['version']}.")
    ctx, served = context_for_job(conn, job)
    spec = read_spec(conn, job, current["spec_r2_key"])
    new, done = apply_edits(spec, args.get("edits"), ctx)
    checks = validate(new, ctx, edit=True)
    if passed(checks):                              # 09 §5.9: rebuilt and self-tested before it is saved
        checks += build_and_test(conn, job, new, ctx, served, version=int(current["version"]) + 1)[1]
    if not passed(checks):
        fails = failures(checks)
        raise TivorError("invalid", "SCHEMA", "That change can't be made: " + "; ".join(
            c["note"] or c["check_id"] for c in fails) + ".", "Change it so the checks pass; nothing was stored.",
            details={"checks": fails})
    words = ", ".join(f"{d['op'].replace('_', ' ')} {d['module_id']}" for d in done)
    return {"client_id": job["client_id"], "job": job, "from": current, "spec": new, "edits": done,
            "checks": checks, "served": served, "ctx": ctx,
            "summary": f"Change the dashboard of job {job['code']}: {words}. Code checked the whole layout."}


def edit_apply(conn, user, args: dict, via: str) -> dict:
    from pg.audit import append
    from pg.crypto.envelope import encrypt_value
    from pg.crypto.keys import client_dek

    from pg.prescribe import dashdata

    info = edit_check(conn, user, args)
    job, served = info["job"], info["served"]
    pages: list[dict] = []

    def build_page(v: int) -> dict:
        pages.append(build_and_test(conn, job, info["spec"], info["ctx"], served, version=v)[0])
        return pages[-1]

    out = store_version(conn, job, info["spec"], info["checks"], source="person_edit",
                        efm_version=int(info["from"]["efm_version"]), pack_id=served["industry_pack_id"],
                        registry_sha=served["registry_sha"], status="current", user_id=user.user_id,
                        build_fn=build_page)
    files, problems = dashdata.make(conn, job, info["ctx"], pages[-1])
    if problems:
        raise _bad("The page's files could not be made for this edit: " + "; ".join(problems[:5]) + ".",
                   "Undo the edit and tell an admin.")
    dashdata.write(conn, job, int(info["from"]["efm_version"]), files)
    dek, _ = client_dek(conn, job["client_id"])
    for e in info["edits"]:
        eid = conn.execute("SELECT gen_random_uuid()::text").fetchone()[0]
        title = None if e["title"] is None or e["op"] != "retitle" else encrypt_value(
            dek, e["title"].encode("utf-8"), table="dashboard_spec_edits", column="title_enc", row_id=eid)
        conn.execute(
            """INSERT INTO dashboard_spec_edits (id, job_id, client_id, from_spec_id, to_spec_id, op, module_id,
                                                 position, title_enc, edited_by, via)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (eid, job["id"], job["client_id"], info["from"]["id"], out["spec_id"], e["op"], e["module_id"],
             e["position"] if e["op"] in ("add", "reorder", "pin_hero") else None, title, user.user_id, via))
    append(conn, actor_kind="person", channel="web" if via == "web" else "mcp", action="dashboard.edit",
           outcome="ok", user_id=user.user_id, job_id=job["id"], client_id=job["client_id"],
           reason=f"version {out['version']}: " + ", ".join(e["op"] for e in info["edits"]))
    return {"job_id": job["id"], "version": str(out["version"]), "changes": [
        {k: v for k, v in e.items() if v is not None} | ({"position": str(e["position"])} if e["position"] is not None
                                                          else {}) for e in info["edits"]],
            "note": "Saved as a new version and listed for the reviewer. Code rebuilt the page and ran its checks; "
                    "the check in a browser did not run here."}


# --- #110 the owner hook of pg_submit_dashboard_spec ------------------------------------------------------------

def _confirm_with(conn, job_id: str, figs: Figures) -> Callable[[list[dict]], list[str | None]]:
    """Why each proof item is not confirmed (None = confirmed). A place in a file follows the one rule of
    pg.prescribe.recommend (gap 3, option A): found in exactly one of the job's files, else refused."""
    from pg.prescribe.recommend import _confirm_locator

    def confirm(items: list[dict]) -> list[str | None]:
        out: list[str | None] = []
        for p in items:
            if p.get("kind") == "metric":
                st = figs.ref_status(str(p.get("ref")))
                out.append(None if st == "proved" else f"{p.get('ref')} is {STATUS_WORDS[st]}")
            elif not isinstance(p.get("ref"), dict):
                out.append("the proof names no place in a file")
            else:
                got = _confirm_locator(conn, job_id, p["ref"])
                out.append(None if got["confirmed"] else got["reason"])
        return out
    return confirm


def build_and_test(conn, job: dict, layout: dict, ctx: Context, served: dict, *,
                   version: int) -> tuple[dict, list[dict]]:
    """dashspec.build + the code self-test of one layout: (built instance, self-test entries for `validation`)."""
    from pg.prescribe import dashspec

    inputs = dashspec.load_inputs(conn, job, ctx, registry_sha=served["registry_sha"])
    built = dashspec.build(layout, ctx, inputs, version=version)
    return built, dashspec.as_checks(dashspec.self_test(built, ctx))


def build_aliased(conn, job: dict, layout: dict, ctx: Context, served: dict, *,
                  version: int) -> tuple[dict | None, set[str], str | None]:
    """The same instance built a second time from the same layout with only the names swapped, for the AI tester of
    12b (02 §14.2: AI tasks of steps 9 to 13 see aliases; as step 12's copy for the visual tester, D147): every party's
    printed name becomes its pseudonym and the client's name "The client" (a category label printed in place of a
    name stays). (built, the real names it must not print, why there is none). Never stored, never delivered."""
    from dataclasses import replace

    from pg.labels.registry import load_labels
    from pg.prescribe import dashspec
    from pg.render.alias_copy import CLIENT
    from pg.render.load import load_world

    inputs = dashspec.load_inputs(conn, job, ctx, registry_sha=served["registry_sha"])
    labels = {c.label for c in load_labels().categories.values()}
    ai = load_world(conn, job["id"], ctx.figs.efm_version, mode="ai").job.parties
    names, real = {}, {inputs.client_name} - {""}
    swaps = {inputs.client_name: CLIENT} if _is_name(inputs.client_name) else {}
    for key, name in inputs.names.items():
        if name in labels:
            names[key] = name
            continue
        alias = (ai.get(key) or {}).get("pseudonym") or ""
        if not alias:
            return None, real, f"party {key} has no pseudonym, so its name cannot be swapped"
        names[key] = alias
        if _is_name(name):
            real, swaps = real | {name}, swaps | {name: alias}
    built = dashspec.build(layout, ctx, replace(inputs, names=names, client_name=CLIENT), version=version)
    return _swap_names(built, swaps), {n for n in real if _is_name(n)}, None


def _is_name(name: str | None) -> bool:
    """A party "name" of fewer than three letters (for example "TO", read out of a "TRANSFER TO …" narration) names
    nobody and matches ordinary words, so it is neither swapped nor looked for (J-2026-41D95A, 2026-12-04)."""
    return sum(ch.isalnum() for ch in (name or "")) >= 3


def _swap_names(node, swaps: dict[str, str]):
    """Every printed real name in the aliased copy becomes its alias, also inside free text such as a bank
    narration shown in the voucher column (J-2026-41D95A: a payee's name in a narration blocked 12b's check)."""
    import re

    if not swaps:
        return node
    by_key = {" ".join(k.split()).lower(): v for k, v in swaps.items()}
    body = "|".join(r"\s+".join(map(re.escape, k.split()))
                    for k in sorted(by_key, key=lambda k: (-len(k), k)))
    pattern = re.compile(rf"(?<!\w)(?:{body})(?!\w)", re.IGNORECASE)

    def walk(o):
        if isinstance(o, str):
            return pattern.sub(lambda m: by_key[" ".join(m.group(0).split()).lower()], o)
        if isinstance(o, dict):
            return {k: walk(v) for k, v in o.items()}
        if isinstance(o, list):
            return [walk(v) for v in o]
        return o

    return walk(node)


def assumption_refs(ctx) -> dict[str, list[str]]:
    """Metric id -> the full-year periods (and ALL) where its figure is an assumption, served to compose_dashboard as
    `not_for_proof`: V-15 refuses such a figure as proof, and the AI could not see that for a metric no section lists
    (J-2026-41D95A: two tries refused for citing unsorted_out, a figure the Solution panel cites)."""
    out: dict[str, list[str]] = {}
    for mid, per in ctx.figs.by_ref:
        if ("Q" in per or per.startswith("M")) and per != "ALL":
            continue
        if ctx.figs.ref_status(f"{mid}@{per}") == "assumption":
            out.setdefault(mid, []).append(per)
    return {k: sorted(v) for k, v in sorted(out.items())}


def drop_assumption_proof(spec: dict, ctx) -> list[str]:
    """Take out of a section's proof any metric item whose figure is an assumption, when the section keeps at least
    one other proof item; returns the refs taken out. A section left with no proof is untouched, so V-15 still
    refuses it. What stays is still confirmed by code (V-15); nothing is added (J-2026-41D95A)."""
    dropped: list[str] = []
    for m in spec.get("modules") or []:
        proof = m.get("proof")
        if not isinstance(proof, list):
            continue
        bad = [p for p in proof if isinstance(p, dict) and p.get("kind") == "metric"
               and ctx.figs.ref_status(str(p.get("ref"))) == "assumption"]
        if bad and len(bad) < len(proof):
            m["proof"] = [p for p in proof if p not in bad]
            dropped += [str(p.get("ref")) for p in bad]
    return dropped


def drop_own_table_refs(spec: dict, ctx: Context) -> None:
    """A section that draws only a table has no figures of its own; a composer that names that table
    ("sources_uses@FY25-26" on base.sources_uses) means the table, which the section draws anyway. Such refs are
    dropped before V-09, so they are neither refused nor printed as figures (J-2026-41D95A, 2026-12-04: three tries
    refused because the only offered sections were table-only)."""
    for m in spec.get("modules") or []:
        draws = (ctx.reg.modules.get(m.get("module_id")) or {}).get("draws") or {}
        tables = set(draws.get("tables") or [])
        if not tables or not isinstance(m.get("metric_refs"), list):
            continue
        if not draws.get("metrics"):          # table-only: it can show no figure, so none is listed (proof still is)
            m["metric_refs"] = []
        else:
            m["metric_refs"] = [r for r in m["metric_refs"]
                                if not (isinstance(r, str) and r.partition("@")[0] in tables)]


def handle_dashboard_spec(conn, sctx) -> dict:
    """Runs V-02 ... V-18 on the composer's submission, then builds the client-facing instance and runs the code
    self-test; any failure rejects it (a try). A clean one is stored as a draft version; gate G12b makes it current
    after the separate check (dashboard_test)."""
    from pg.outputs import jobs as J

    job = J.load_job(conn, sctx.task["job_id"])
    ctx, served = context_for_job(conn, job)
    ctx.confirm_proof = _confirm_with(conn, job["id"], ctx.figs)
    drop_own_table_refs(sctx.payload, ctx)
    drop_assumption_proof(sctx.payload, ctx)
    checks = validate(sctx.payload, ctx)
    fails = failures(checks)
    if fails:
        reason = ("EVIDENCE_UNCONFIRMED" if any(c["check_id"] == "V-15" for c in fails) and len(fails) == 1 else
                  "NUMERAL_SCAN" if [c["check_id"] for c in fails] == ["V-14"] else "SCHEMA")
        raise TivorError("invalid", reason, "The dashboard layout did not pass code's checks: " + "; ".join(
            f"{c['check_id']} {c['note']}".strip() for c in fails) + ".", "Fix each failing check and send it again.",
            details={"checks": fails, "reaskable": True})
    if ctx.figs.efm_version is None:
        raise J.stage_locked("There are no locked numbers for this job.", "Wait for the numbers to be put together.")
    nxt = int(conn.execute("SELECT coalesce(max(version), 0) + 1 FROM dashboard_specs WHERE job_id = %s",
                           (job["id"],)).fetchone()[0])
    built, st = build_and_test(conn, job, sctx.payload, ctx, served, version=nxt)
    bad = failures(st)
    if bad:
        raise TivorError("invalid", "SCHEMA", "The dashboard built from this layout did not pass its self-test: " +
                         "; ".join(f"{c['check_id']} {c['note']}".strip() for c in bad) + ".",
                         "Fix the layout so each rule holds and send it again.", details={"checks": bad, "reaskable": True})
    out = store_version(conn, job, sctx.payload, checks + st, source="composer", efm_version=ctx.figs.efm_version,
                        pack_id=ctx.pack_id, registry_sha=served["registry_sha"], status="draft",
                        task_id=sctx.task["id"], build_fn=lambda v: dict(built, version=v))
    return {"dashboard_spec_version": str(out["version"]),
            "note": "Code's checks and the page's code checks passed; the page is built. It now goes to a separate "
                    "check before it becomes the job's dashboard."}
