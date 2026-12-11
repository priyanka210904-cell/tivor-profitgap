"""Sub-step 10b Solutions, the AI part: "Making the fixes stick" (04 step 10b, §6.7a.2-3, gate G10b;
10-TIVOR-SOLUTIONS §2-§6; CLAUDE.md §0 items 3-6 and 16, §9.2 items 107, 114, 118-121, 128, 129; NN-10, NN-11,
NN-13).

    from pg.prescribe import solutions
    block = solutions.prepare_job(conn, job_id, efm_version)     # code matches registered patterns to problems
    solutions.ensure_solution_rows(conn, job_id, efm_version, block)   # one `solutions` row per main problem
    solutions.handle_solution(conn, ctx)                          # owner handler of pg_submit_solution (#114)
    solutions.handle_build_spec(conn, ctx)                        # owner handler of pg_submit_build_spec (#115)
    solutions.open_build_check(conn, solution_id)                 # G10b opens the human build check
    solutions.apply_build_check_answer(conn, build_check_id)      # buildcheck.apply after a builder's answer
    solutions.list_solutions(conn, job_id, viewer_roles=..., include_unconfirmed=...)
    solutions.get_solution(conn, solution_id, viewer_roles=...)

What code does and what it never does:
- Code picks the candidate patterns (registry/solution_patterns.yaml) for each main problem from the problem types
  its cited metrics match, the job's industry pack and the formula sets the locked model can bind; at most
  `serve_limits.candidates_per_problem` (3), then "manual only". A real client is refused while either registry is
  a draft, and a pattern that is not `approved` is never served to one (CLAUDE.md §9.2 item 129; 10 §4.3).
- The AI (design_solution) chooses an option, writes story parts 1-4 with placeholders only and names the formula
  set, the metric bindings and the lever ranges by id. Code checks every id against what it served and the
  registries, lints the wording (no typed number, no Tivor or price, no hype, no staff cuts, no solution named
  before part 4), confirms every proof item, and works out every projected figure (pg.prescribe.projection).
- build_spec writes the builder's question with no client or party name and no estimate; code scans for both.
- G10b (services/orchestrator/prescribe/solutions_step.py) passes on the AI part, then `open_build_check` opens
  each human build check. The build check never blocks steps 11-12; only a builder's `yes` makes a solution
  client-visible, and client views never carry the build price, payback or the 24-month curve (C7 #2).

Spec points decided here (reported in the P3-a report):
- "Main problems" = every finding of the accepted step-10 hand-over, in hand-over order (the analyst_tree.v2
  contract has no "main" flag).
- A finding matches a problem type through the metric ids it cites (m:<metric_id>@<period>); findings carry no
  leaf_ref of their own in analyst_tree.v2.
- The build check's recommendation needs build_checks.id as its subject before the row exists (the row is opened at
  G10b): the id is derived from the solution id (uuid5), so the build_spec handler stores the confirmed
  recommendation and open_build_check finds it.
- `projection_input` facts (10 §5.2) have no fact kind in the DDL yet: work_hours_month stays unbound and the hours
  and people outputs show `hours_unknown`.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable, Mapping

from pg.audit import append
from pg.core.errors import TivorError
from pg.core.format import fmt
from pg.core.log import get_logger
from pg.prescribe import projection as proj
from pg.prescribe.projection_formulas import ProjectionError

log = get_logger(__name__)

REGISTRY = Path(__file__).resolve().parents[4] / "registry"
PATTERNS_FILE = REGISTRY / "solution_patterns.yaml"
PROJECTIONS_FILE = REGISTRY / "projections.yaml"
PURPOSE = "prescribe.solutions"
MANUAL = "manual_only"
MANUAL_LABEL = "The plan without software"
OPTION_KEYS = ("A", "B", "C", "D")
PACKS = ("agro_exports", "textiles", "manufacturing", "wholesale", "restaurants", "retail_ecom", "hospitality",
         "healthcare", "services", "construction", "logistics", "saas", "generic")              # CLAUDE.md item 115
TEAM_ROLES = frozenset({"admin", "analyst", "reviewer"})
KINDS = ("software", "ai_assistant", "automation", "hardware", "connection")
AI_KINDS = frozenset({"ai_assistant", "automation"})
CHECKLIST = ("story_order", "not_abrupt", "proof_per_claim", "registered_formulas", "sourced_assumptions",
             "fair_note", "no_hype", "staff_wording", "honest_without_software", "rec_follows_evidence",
             "rec_strongest", "rec_counter_evidence", "rec_options_neutral")                    # solution_test [5]
STORY_ORDER = ("why_it_keeps_happening", "cost_of_waiting", "without_software", "how_it_would_work", "projection",
               "build_confirmed", "fair_note", "next_step")                                    # SPEC §4, 10 §3.1
STORY_TITLES = {"why_it_keeps_happening": "Why this keeps happening", "cost_of_waiting": "What waiting costs",
                "without_software": "What you can do without any software",
                "how_it_would_work": "How software and AI would handle it",
                "projection": "See the difference for your business", "build_confirmed": "We can build this",
                "fair_note": "A fair note", "next_step": "Next step"}                            # 10 §2.2
AI_PARTS = STORY_ORDER[:5]
STATUS_LABEL = {"draft": "being checked", "tested": "tested", "waiting_build_check": "waiting for build check",
                "confirmed": "confirmed", "not_now": "not now", "shown": "shown", "superseded": "replaced"}  # #111
LEFT_OUT_LABEL = {"manual_only": "No software suggested for this problem",
                  "not_tested": "Not shown: it did not pass its check",
                  "not_now": "Not shown: Tivor engineering said not now",
                  "no_answer_in_time": "Not shown: no answer in time"}
CONFIDENCE_RANK = {"strong_evidence": 0, "some_evidence": 1, "vendor_claim_only": 2, "unsupported": 3,
                   "client_choice": 4}
SOURCE_LABEL = {"vendor_claim": "the seller's own claim", "vendor_data": "the seller's own figures",
                "vendor_commissioned": "a study paid for by the seller", "client_choice": "Your choice",
                "client_own_data": "Capped by your own numbers",
                "tivor_assumption": "Our assumption: change it to your own"}                     # 10 §4.4
DEFAULT_WAIT_HOURS = 24
DEFAULT_QUOTE_TO = "info@tivor.us"
SOLUTIONS_KEY = "solution_candidates"
BUILD_SPEC_KEY = "build_spec_inputs"
_BC_NAMESPACE = uuid.UUID("5e1c7a0e-10b0-4b1d-8c4e-b0ca5e7c4ec1")

# registry/copy.yaml keys of 10 §3.3 (05 owns the final wording; code's fixed text, never AI-written)
COPY = {
    "projection_note": "Projection, not a promise. Worked out from your verified {period} numbers and the "
                       "assumptions listed.",
    "build_confirmed": "Confirmed by Tivor engineering on {date}.",
    "build_includes_heading": "What's included",
    "fair_note": "Tivor builds this. The plan above works without it. Software makes the fixes stick and saves "
                 "staff time. You're free to use any provider.",
    "request_quote_button": "Request a quote",
    "request_quote_fallback": "or email {email}",
    "redeploy_or_reduce": "Redeploy or reduce: your choice",
    "cash_once_note": "Cash comes in sooner once; it is not counted as profit.",
    "hours_unknown": "We don't know how many hours this takes today, so we haven't worked this out.",
    "waiting_estimate": "Waits for Tivor engineering's estimate",
    "waiting_build_check": "Waiting for Tivor engineering to confirm it can build this.",
    "cost_of_waiting_not_measurable": "We can't put a yearly money amount on this problem from these records.",
    "cost_of_waiting_basis": "The measured yearly cost of this problem, carried a year forward at today's rate.",
    "cannot_compute": "Can't work this out",
}

# --- wording lints (10 §3.2, §3.5; P-00 NN-10, NN-11, NN-13) -------------------------------------------------
SELLING = ("tivor", "buy", "purchase", "subscribe", "subscription", "price", "pricing", "cost to build",
           "talk to us", "we can build", "our product", "can be built")
PROBLEM_WORDS_EXEMPT = frozenset({"buy", "purchase", "price", "pricing"})      # E2E G3: parts 1 and 3 may describe
SOLUTION_WORDS = ("software", "app", "platform", "automate", "automated", "automation", "ai assistant", "assistant",
                  "sensor", "sensors", "device", "devices", "tool", "system that", "dashboard", "tivor")
FIXED_PHRASES = re.compile(r"what you can do without any software|without any software|without software",
                           re.IGNORECASE)
# Names of the client's own records are not selling: "the purchase register was not received" is evidence, and the
# selling check refused it four times in step 10b of J-2026-41D95A (2026-12-03). Only these record names are cleared.
RECORD_NAMES = re.compile(r"\bpurchase\s+(?:register|registers|ledger|ledgers|book|books|invoice|invoices|order|"
                          r"orders|returns?|bills?|records?|day\s?book)\b|\bprice\s+(?:list|lists)\b",
                          re.IGNORECASE)
HYPE = ("guarantee", "guaranteed", "guarantees", "promise", "promises", "ensure", "ensures", "best", "unbeatable",
        "revolutionary", "transform", "transforms", "skyrocket", "game-changer", "will")
STAFF = ("fire", "firing", "fired", "lay off", "layoff", "layoffs", "let go", "cut staff", "cut jobs", "headcount",
         "replace people", "replace staff", "redundancy", "redundancies", "downsize")
AGENT = ("agent", "agents")
CONFIRM_WORDS = ("confirmed", "can be built", "will be built", "we can build", "able to build")      # NN-13

_PH = re.compile(r"\{\{([^{}]*)\}\}")
_PJ = re.compile(r"\{\{pj:([^{}]*)\}\}")
_MREF = re.compile(r"^([a-z][a-z0-9_]*(?:\[[^\]\s]+\])?)@([A-Za-z0-9-]+)$")
_CITE = re.compile(r"^m:([a-z][a-z0-9_]*)(?:\[[^\]\s]+\])?@([A-Za-z0-9-]+)$")
UNIT_TYPES = {"money": frozenset({"money", "per_unit"}), "pct": frozenset({"ratio", "pct"}),
              "days": frozenset({"count"}), "count": frozenset({"count"}), "hours": frozenset({"count"})}
TYPE_FAMILY = {"money": "money", "per_unit": "per_unit", "ratio": "pct", "pct": "pct", "count": "count"}


# =============================================================== small helpers ================================

def _schema(message: str, fix: str = "Fix the listed items, then submit again.", **details: Any) -> TivorError:
    return TivorError("invalid", "SCHEMA", message, fix, details=details or None)


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _text(value) -> str | None:
    return bytes(value).decode("utf-8", "replace") if value is not None else None


def _json(value) -> Any:
    return json.loads(bytes(value)) if value is not None else None


def _is_uuid(value: Any) -> bool:
    try:
        uuid.UUID(str(value))
        return True
    except ValueError:
        return False


def _strip(text: str) -> str:
    return _PH.sub(" ", text or "")


def _words(text: str, terms: Iterable[str]) -> list[str]:
    low = _strip(text).lower()
    return [t for t in terms if re.search(r"(?<![a-z])" + re.escape(t.lower()) + r"(?![a-z])", low)]


def _digits(text: str) -> list[str]:
    from services.mcp.submit import numeral_scan            # the one numeral rule of the submit path (04 §14.3)
    from pg.prescribe.radar import number_words

    return list(numeral_scan(text or "")) + number_words(text or "")


def _banned() -> tuple[str, ...]:
    from pg.prescribe.radar import BANNED_WORDS              # 05-UI §3.2, the only list (kept in step there)
    return BANNED_WORDS


def build_check_id_for(solution_id: str) -> str:
    """The one build check a solution can have (build_checks UNIQUE (solution_id)); known before the row exists."""
    return str(uuid.uuid5(_BC_NAMESPACE, f"build_check:{solution_id}"))


# =============================================================== registries ===================================

def registry_statuses() -> dict[str, str]:
    return {"registry/solution_patterns.yaml": str(proj.load_patterns().get("status") or "draft"),
            "registry/projections.yaml": str(proj.load_projections().get("status") or "draft")}


def registry_shas() -> dict[str, str]:
    return {"solution_patterns": _sha(PATTERNS_FILE.read_bytes()), "projections": _sha(PROJECTIONS_FILE.read_bytes())}


def require_registries_allowed(is_synthetic: Any) -> None:
    """CLAUDE.md §9.2 items 101, 129; 10 §4.3: a real client is refused while either registry is a draft."""
    if is_synthetic is True:
        return
    drafts = sorted(k for k, v in registry_statuses().items() if v != "approved")
    if drafts:
        raise TivorError(
            "refused", "REFUSED_PREFLIGHT",
            f"Solutions for a real client need owner-approved rules, and {', '.join(drafts)} "
            f"{'is' if len(drafts) == 1 else 'are'} still a draft.",
            "Ask the owner to approve the solution rules. Until then, only synthetic clients get solutions.",
            details={"refusal": "REGISTRY_NOT_APPROVED", "drafts": drafts})


def pack_of(industry_group: str | None) -> str:
    return industry_group if industry_group in PACKS else "generic"


def _pattern_allowed(pattern: dict, is_synthetic: bool) -> bool:
    status = pattern.get("status")
    return status == "approved" or (is_synthetic is True and status == "draft")


def _patterns() -> dict[str, dict]:
    return {p["id"]: p for p in proj.load_patterns()["patterns"]}


def _problem_types() -> list[dict]:
    return list(proj.load_patterns().get("problem_types") or [])


def _metric_aliases() -> dict[str, str]:
    """registry/metrics.yaml `aliases` (pack KPI name -> metric id), e.g. days_in_ar -> days_sales_outstanding."""
    from pg.compute.registry import load_metrics
    return dict(load_metrics().aliases)


def _sources() -> dict[str, dict]:
    return dict(proj.load_patterns().get("sources") or {})


def _source_view(source_id: str) -> dict:
    s = _sources().get(source_id) or {}
    kind = s.get("kind")
    return {"source_id": source_id, "title": s.get("title"), "publisher": s.get("publisher"), "url": s.get("url"),
            "kind": kind, "label": SOURCE_LABEL.get(kind) or s.get("publisher") or s.get("title")}


def _set_decl(fs_id: str) -> dict:
    reg = proj.load_projections()
    fs = reg["formula_sets"][fs_id]
    inputs = [dict(i) for i in fs["inputs"]] + [dict(i) for i in reg["standard_inputs"]]
    levers = [dict(lv) for lv in fs["levers"]]
    standard = [dict(lv) for lv in reg["standard_levers"]]
    return {"label": fs.get("label"), "use_when": fs.get("use_when"), "inputs": inputs,
            "levers": levers + [lv for lv in standard if lv["id"] not in {x["id"] for x in levers}],
            "outputs": [{"id": o["id"], "label": o.get("label"), "before": o.get("before"), "after": o.get("after"),
                         "formula": o.get("formula")} for o in fs["outputs"]]}


def _required_metric_inputs(decl: dict) -> list[dict]:
    return [i for i in decl["inputs"] if i["class"] == "metric" and not i.get("optional")
            and i["id"] != "problem_cost_year"]


def _set_bindable(fs_id: str, units: set[str]) -> bool:
    """Every metric input has a proved metric of its unit in the locked model; every required fact exists (no
    fact kind for projection inputs exists yet, so a set that needs one is not offered; 10 §4.2)."""
    decl = _set_decl(fs_id)
    for i in decl["inputs"]:
        if i["class"] == "fact" and not i.get("optional"):
            return False
    for i in _required_metric_inputs(decl):
        unit = i.get("unit", "any")
        if unit == "any":
            if not units:
                return False
        elif unit not in units:
            return False
    return True


def _ranges(pattern: dict, lever_id: str) -> list[dict]:
    out = []
    for entry in (pattern.get("levers") or {}).get(lever_id) or []:
        row = proj._resolve_range(entry, lever_id)
        out.append(row)
    return out


def _range_fits(row: dict, fs_id: str) -> bool:
    return row.get("formula_sets") is None or fs_id in row["formula_sets"]      # shared ranges fit every set


def _range_view(row: dict) -> dict:
    return {"range_id": row["range_id"], "formula_sets": row.get("formula_sets"), "unit": row.get("unit"),
            "min": row["min"], "max": row["max"], "step": row["step"], "presets": dict(row["presets"]),
            "confidence": row.get("confidence"), "sources": [_source_view(s) for s in row.get("sources") or []]}


def _effect_rank(pattern: dict, fs_ids: list[str]) -> int:
    ranks = [CONFIDENCE_RANK.get(r.get("confidence"), 9) for r in _ranges(pattern, "effect")
             if any(_range_fits(r, fs) for fs in fs_ids)]
    return min(ranks) if ranks else 9


def candidate_patterns(metric_ids: Iterable[str], *, pack: str, units: Iterable[str], is_synthetic: bool,
                       limit: int | None = None) -> list[dict]:
    """The registered patterns served for one problem (10 §4.2): problem types the cited metrics match; the
    industry filter (the pack or `any`); approved only for real clients; a formula set the model can bind; order
    pack, then the effect range's confidence, then id; at most `serve_limits.candidates_per_problem`."""
    mids = {re.sub(r"\[.*\]$", "", m) for m in metric_ids}
    units = set(units)
    aliases = _metric_aliases()        # a pack KPI name in metrics_any matches the live metric it names
    types = [t["id"] for t in _problem_types()
             if mids & {aliases.get(m, m) for m in t.get("metrics_any") or []}]
    if not types:
        return []
    cap = limit or int((proj.load_patterns().get("serve_limits") or {}).get("candidates_per_problem", 3))
    out = []
    for p in proj.load_patterns()["patterns"]:
        matched = [t for t in p.get("problem_types") or [] if t in types]
        industries = p.get("industries") or []
        if not matched or not _pattern_allowed(p, is_synthetic):
            continue
        if pack not in industries and "any" not in industries:                         # E2E G1, ST-44
            continue
        sets = [fs for fs in proj.allowed_formula_sets(p) if fs in proj.load_projections()["formula_sets"]
                and _set_bindable(fs, units)]
        if not sets:
            continue
        out.append(_candidate_view(p, matched, sets, pack))
    out.sort(key=lambda c: (0 if pack in c["industries"] else 1, c["_rank"], c["pattern_id"]))
    for c in out:
        c.pop("_rank")
    return out[:cap]


def _candidate_view(p: dict, matched: list[str], sets: list[str], pack: str) -> dict:
    """What design_solution is served about one pattern (never its build-effort bands: builders only)."""
    kind_labels = proj.load_patterns().get("kinds") or {}
    levers: dict[str, list[dict]] = {}
    for lid in (p.get("levers") or {}):
        rows = [_range_view(r) for r in _ranges(p, lid) if any(_range_fits(r, fs) for fs in sets)]
        if rows:
            levers[lid] = rows
    return {"pattern_id": p["id"], "name": p.get("name"), "problem_types": matched, "industries": p.get("industries"),
            "kinds": list(p.get("kinds") or []), "kind_labels": {k: kind_labels.get(k, k) for k in p.get("kinds") or []},
            "hardware": dict(p.get("hardware") or {}), "what_it_does": list(p.get("what_it_does") or []),
            "lever_labels": dict(p.get("lever_labels") or {}), "levers": levers,
            "formula_sets": {fs: _set_decl(fs) for fs in sets}, "_rank": _effect_rank(p, sets)}


# =============================================================== the job's problems ==========================

def _job_row(conn, job_id: str) -> dict:
    row = conn.execute(
        """SELECT j.client_id::text, j.settings_snapshot, c.country::text, c.industry_group, c.currency,
                  c.is_synthetic, c.code, c.name, c.dashboard_pack
           FROM jobs j JOIN clients c ON c.id = j.client_id WHERE j.id = %s""", (job_id,)).fetchone() \
        if _is_uuid(job_id) else None
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That job was not found.", "Check the job code.")
    out = dict(zip(("client_id", "settings", "country", "industry", "currency", "is_synthetic", "client_code",
                    "client_name", "dashboard_pack"), row))
    out["settings"] = out["settings"] or {}
    out["pack"] = pack_of(out.pop("dashboard_pack"))          # the client's confirmed style (09 §4.5)
    return out


def _not_ready(message: str) -> TivorError:
    return TivorError("refused", "INPUTS_NOT_READY", message,
                      "Wait until the analysis (step 10) has accepted findings for this version.")


def _units(figures) -> set[str]:
    """Unit families the locked model holds a proved figure for (projection input units, registry `unit`)."""
    out: set[str] = set()
    for f in figures:
        if not f.proved or f.amount() is None:
            continue
        for unit, types in UNIT_TYPES.items():
            if f.type in types:
                out.add(unit)
    return out


def _cited(cites: Iterable[str]) -> list[str]:
    out = []
    for c in cites:
        m = _CITE.match(c) if isinstance(c, str) else None
        if m and m.group(1) not in out:
            out.append(m.group(1))
    return out


MAX_PROBLEMS = 5   # schemas/ai/solution.v1.json: solutions maxItems (one entry per main problem served)


def prepare_job(conn, job_id: str, efm_version: int) -> dict:
    """What `design_solution` is served (04 step 10b worker 1; 10 §4.2, §4.5): per main problem the finding, the
    analyst's actions, code's candidate patterns plus manual_only (option keys A-D in order), and the problem's
    measured yearly cost. Runs the analysis input gate (its own connection), so call it before this transaction
    writes the audit log. Raises REFUSED_PREFLIGHT (real client, draft registries), INPUTS_NOT_READY and the
    input gate's REFUSED_STAGE_LOCKED. `solution_id`s are added by ensure_solution_rows."""
    from pg.analysis.input_gate import require_admitted
    from pg.prescribe import impact
    from pg.prescribe.inputs import read_inputs
    from services.orchestrator import hooks

    job = _job_row(conn, job_id)
    require_registries_allowed(job["is_synthetic"])
    if hooks.get("step10_findings") is None:
        raise _not_ready(f"Solutions need the step-10 analysis: {hooks.missing('step10_findings')}.")
    from pg.analysis import input_gate as gate
    if gate.holds_chain_lock(conn):   # the engine's tick has already written to the audit log
        admitted = gate.require_admitted_in_transaction(conn, job_id, efm_version, purpose=PURPOSE)
    else:
        admitted = require_admitted(conn, job_id, efm_version, purpose=PURPOSE)
    inputs = read_inputs(conn, job_id, efm_version, admitted=admitted)
    if inputs.step10 is None:
        raise _not_ready("The step-10 analysis has no accepted findings for this version yet.")
    units = _units(inputs.model.figures)
    problems, seen = [], set()
    for f in inputs.step10.findings:
        if f.finding_id in seen:
            continue
        seen.add(f.finding_id)
        if len(problems) >= MAX_PROBLEMS:   # solution.v1 takes at most this many solutions: the analyst's first ones
            break
        cands = candidate_patterns(_cited(f.cites), pack=job["pack"], units=units, is_synthetic=job["is_synthetic"])
        options = [{"option_key": OPTION_KEYS[n], "pattern_id": c["pattern_id"], "label": c["name"]}
                   for n, c in enumerate(cands)]
        options.append({"option_key": OPTION_KEYS[len(options)], "pattern_id": MANUAL, "label": MANUAL_LABEL})
        cost = impact.problem_cost_year(inputs, f, is_synthetic=job["is_synthetic"])
        problems.append({
            "problem_id": f.finding_id, "area_key": f.area_key,
            "finding": {"claim_template": f.claim_template, "cites": list(f.cites), "tag": f.tag},
            "matched_metrics": _cited(f.cites), "options": options, "candidates": cands,
            "actions": [{"action_id": a.action_id, "owner_role": a.owner_role, "target_metric": a.target_metric,
                         "by": a.by} for a in inputs.step10.actions if a.area_key == f.area_key],
            "problem_cost_year": {"status": cost["status"], "metric_ref": (cost.get("provenance") or {}).get(
                "metric_ref") if cost["status"] == "measured" else None, "display": cost.get("display"),
                "tag": cost.get("tag"), "reason": cost.get("reason")}})
    proved = [{"metric_ref": f"{x.metric_id}@{x.period}", "type": x.type, "tag": x.tag}
              for x in inputs.model.figures if x.proved and x.amount() is not None]
    return {"job_id": job_id, "efm_version": efm_version, "pack": job["pack"], "country": job["country"],
            "currency": inputs.model.currency, "registry_sha": registry_shas(), "problems": problems,
            "proved_metrics": proved}


def ensure_solution_rows(conn, job_id: str, efm_version: int, block: dict) -> dict:
    """One `solutions` row per main problem (created by code before design_solution runs). A row left from an
    earlier try that never reached a build check is reset to draft, with its projection removed. Adds each
    `solution_id` to the block (in place) and returns it."""
    job = _job_row(conn, job_id)
    for n, p in enumerate(block["problems"], start=1):
        options = [{"option_key": o["option_key"], "pattern_id": o["pattern_id"]} for o in p["options"]]
        row = conn.execute(
            """INSERT INTO solutions (job_id, client_id, efm_version, problem_id, ordinal, options, status)
               VALUES (%s, %s, %s, %s, %s, %s::jsonb, 'draft')
               ON CONFLICT (job_id, efm_version, problem_id) DO NOTHING RETURNING id::text""",
            (job_id, job["client_id"], efm_version, p["problem_id"], n, json.dumps(options))).fetchone()
        if row is None:
            sid, status = conn.execute(
                """SELECT id::text, status FROM solutions WHERE job_id = %s AND efm_version = %s AND problem_id = %s""",
                (job_id, efm_version, p["problem_id"])).fetchone()
            has_check = conn.execute("SELECT 1 FROM build_checks WHERE solution_id = %s", (sid,)).fetchone()
            if status in ("draft", "tested") and has_check is None:
                conn.execute("DELETE FROM projections WHERE solution_id = %s", (sid,))
                conn.execute(
                    """UPDATE solutions SET ordinal = %s, options = %s::jsonb, pattern_id = NULL, kinds = '{}',
                              hardware_needed = false, name_enc = NULL, story_enc = NULL, claims_enc = NULL,
                              proof_enc = NULL, proof_confirmed = false, rec_id = NULL, created_by_task = NULL,
                              tester_task = NULL, status = 'draft', left_out_reason = NULL WHERE id = %s""",
                    (n, json.dumps(options), sid))
        else:
            sid = row[0]
        p["solution_id"] = sid
    return block


def candidates_slice(block: dict) -> str:
    return json.dumps({SOLUTIONS_KEY: block}, sort_keys=True, ensure_ascii=False)


def _slice_text(conn, slice_id) -> str:
    from pg.storage import get_bytes

    row = conn.execute("SELECT r2_key FROM slices WHERE id = %s", (slice_id,)).fetchone()
    return get_bytes(row[0]).decode("utf-8") if row else ""


def _served(conn, task_id: str, key: str) -> dict | None:
    row = conn.execute("SELECT input_slice_ids FROM tasks WHERE id = %s", (task_id,)).fetchone()
    for sid in (row[0] if row else []) or []:
        kind = conn.execute("SELECT kind FROM slices WHERE id = %s", (sid,)).fetchone()
        if not kind or kind[0] != "fact_sheet":
            continue
        try:
            doc = json.loads(_slice_text(conn, sid))
        except ValueError:
            continue
        if isinstance(doc, dict) and key in doc:
            return doc[key]
    return None


def served_block(conn, task_id: str) -> dict | None:
    """The candidates block served to a design_solution task ({problems, pack, ...}); None if absent."""
    return _served(conn, task_id, SOLUTIONS_KEY)


def served_build_block(conn, task_id: str) -> dict | None:
    """The inputs served to a build_spec task; None if absent."""
    return _served(conn, task_id, BUILD_SPEC_KEY)


# =============================================================== the design_solution checks ==================

def _err(kind: str, message: str, solution_id: str | None = None, fld: str | None = None) -> dict:
    return {"kind": kind, "solution_id": solution_id, "field": fld, "message": message}


def _texts(item: dict) -> list[tuple[str, str, str]]:
    """(part, field path, text) for every piece of AI prose in one solution entry."""
    out: list[tuple[str, str, str]] = []
    rec = item.get("recommendation") or {}
    for f in ("reasoning_tpl", "counter_evidence_tpl", "would_change_if_tpl"):
        out.append(("rec", f"recommendation.{f}", rec.get(f) or ""))
    if item.get("name_tpl"):
        out.append(("name", "name_tpl", item["name_tpl"]))
    if item.get("tab_tpl"):
        out.append(("tab", "tab_tpl", item["tab_tpl"]))
    story = item.get("story") or {}
    if story:
        out.append(("1", "story.why_it_keeps_happening.text_tpl",
                    (story.get("why_it_keeps_happening") or {}).get("text_tpl") or ""))
        out.append(("2", "story.cost_of_waiting.text_tpl", (story.get("cost_of_waiting") or {}).get("text_tpl") or ""))
        for n, s in enumerate(story.get("without_software") or []):
            out.append(("3", f"story.without_software[{n}].text_tpl", s.get("text_tpl") or ""))
        how = story.get("how_it_would_work") or {}
        for n, s in enumerate(how.get("what_it_does_tpl") or []):
            out.append(("4", f"story.how_it_would_work.what_it_does_tpl[{n}]", s or ""))
        out.append(("4", "story.how_it_would_work.before_tpl", how.get("before_tpl") or ""))
        out.append(("4", "story.how_it_would_work.after_tpl", how.get("after_tpl") or ""))
        for n, lv in enumerate((story.get("projection") or {}).get("levers") or []):
            out.append(("5", f"story.projection.levers[{n}].why_this_range_tpl", lv.get("why_this_range_tpl") or ""))
        if story.get("fair_note_extra_tpl"):
            out.append(("7", "story.fair_note_extra_tpl", story["fair_note_extra_tpl"]))
    return out


def _lint(item: dict, sid: str | None) -> list[dict]:
    errors: list[dict] = []
    name = (item.get("name_tpl") or "").strip()
    banned = _banned()
    for part, fld, text in _texts(item):
        if _digits(text):
            errors.append(_err("numeral", "A number is typed in the text; numbers come only from code placeholders.",
                               sid, fld))
        clean = FIXED_PHRASES.sub(" ", text)
        selling = _words(RECORD_NAMES.sub(" ", clean), SELLING)
        if part in ("1", "3", "tab"):
            selling = [w for w in selling if w not in PROBLEM_WORDS_EXEMPT]
        if selling:
            errors.append(_err("selling_out_of_place", "The text sells (Tivor, a price, buying or building); code "
                               "adds the build line and the next step only after a builder confirms.", sid, fld))
        if part == "rec":
            continue
        if _words(text, HYPE):
            errors.append(_err("overclaim", "No promise, guarantee, superlative or 'will': say 'would' or 'could'.",
                               sid, fld))
        if _words(text, STAFF):
            errors.append(_err("staff_wording", "Staff effect is hours freed only; never firing, cutting or "
                               "replacing people.", sid, fld))
        if _words(text, AGENT) or (part != "5" and _words(text, [w for w in banned if w not in AGENT])):
            errors.append(_err("wording", "The text uses a word the client must not see.", sid, fld))
        if part == "tab" and _PH.search(text):
            errors.append(_err("wording", "The tab names the problem in plain words, without a placeholder.", sid,
                               fld))
        if part in ("1", "2", "3", "tab"):
            hits = _words(clean, SOLUTION_WORDS)
            if name and len(name) > 3 and name.lower() in _strip(clean).lower():
                hits.append(name)
            if hits:
                errors.append(_err("story_rule", "The tab and parts 1 to 3 name the problem; they never name or hint at the "
                                   "solution (it first appears in part 4).", sid, fld))
    return errors


def _pj_errors(item: dict, sid: str) -> list[dict]:
    errors: list[dict] = []
    wanted = f"{sid}.cost_of_waiting"
    for part, fld, text in _texts(item):
        for body in _PJ.findall(text):
            if part != "2" or body.strip() != wanted:
                errors.append(_err("unregistered_projection", "A projected figure appears outside part 2, or is not "
                                   "this solution's cost of waiting; code works out and places every other "
                                   "projected figure.", sid, fld))
    story = item.get("story") or {}
    cow = (story.get("cost_of_waiting") or {}).get("text_tpl") or ""
    if story and cow.count("{{pj:" + wanted + "}}") != 1:
        errors.append(_err("story_rule", "Part 2 uses {{pj:<solution_id>.cost_of_waiting}} exactly once.", sid,
                           "story.cost_of_waiting.text_tpl"))
    return errors


def _metric(doc: dict | None, ref: str) -> dict | None:
    m = _MREF.match(ref or "")
    if not m or doc is None:
        return None
    return next((x for x in doc.get("metrics") or [] if x.get("id") == m.group(1) and x.get("period") == m.group(2)),
                None)


def _proved(fig: dict | None) -> bool:
    return bool(fig) and fig.get("tag") in ("V", "D") and isinstance(fig.get("value"), str) \
        and fig.get("status") != "not_measurable"


def _projection_errors(item: dict, problem: dict, cand: dict, doc: dict | None, sid: str) -> list[dict]:
    errors: list[dict] = []
    p = (item.get("story") or {}).get("projection") or {}
    fs_id = p.get("formula_set_id")

    def bad(msg: str, fld: str = "story.projection") -> None:
        errors.append(_err("unregistered_projection", msg, sid, fld))

    if fs_id not in cand["formula_sets"]:
        bad(f"Formula set {fs_id!r} is not one this pattern was served with.", "story.projection.formula_set_id")
        return errors
    decl = cand["formula_sets"][fs_id]
    metric_inputs = {i["id"]: i for i in decl["inputs"] if i["class"] == "metric"}
    required = {i["id"] for i in _required_metric_inputs(decl)}
    bound: dict[str, str] = {}
    for b in p.get("baseline") or []:
        iid, ref = b.get("input_id"), b.get("metric_ref")
        if iid in bound:
            bad(f"Input {iid!r} is bound twice.")
        elif iid not in metric_inputs:
            bad(f"{iid!r} is not a metric input of {fs_id}; facts and constants are bound by code.")
        bound[iid] = ref
    for iid in sorted(required - set(bound)):
        bad(f"Metric input {iid!r} of {fs_id} is not bound.")
    for iid, ref in bound.items():
        if iid not in metric_inputs:
            continue
        fig = _metric(doc, ref)
        if not _proved(fig):
            bad(f"{ref} is not a verified or derived figure of this job's locked numbers.")
            continue
        unit = metric_inputs[iid].get("unit", "any")
        if unit != "any" and fig.get("type") not in UNIT_TYPES.get(unit, frozenset()):
            bad(f"{ref} is a {fig.get('type')} figure; input {iid!r} needs {unit}.")
        if iid == "problem_cost_year" and not re.fullmatch(r"FY(\d{4}|\d{2}-\d{2})", ref.split("@", 1)[1]):
            bad("The yearly cost of the problem must be a full fiscal year's figure.")
    lever_ids = {lv["id"] for lv in decl["levers"]}
    needed = (lever_ids - {"months", "hours_saved_share"})
    seen: set[str] = set()
    for lv in p.get("levers") or []:
        lid, rid = lv.get("lever_id"), lv.get("range_id")
        if lid in seen:
            bad(f"Lever {lid!r} is given twice.")
        seen.add(lid)
        if lid == "months":
            bad("Months to go live come from the builder's answer, never from a range.")
            continue
        if lid not in lever_ids:
            bad(f"{lid!r} is not a lever of {fs_id}.")
            continue
        rows = [r for r in cand["levers"].get(lid) or [] if _range_fits(r, fs_id)]
        if rid not in {r["range_id"] for r in rows}:
            bad(f"Range {rid!r} is not registered for lever {lid!r} of this pattern and set.")
    for lid in sorted(needed - seen):
        bad(f"Lever {lid!r} of {fs_id} has no range chosen.")
    return errors


def check_solution_submission(payload: dict, block: dict, *, doc: dict | None) -> list[dict]:
    """The code checks a solution.v1 submission must pass before anything is stored (04 §6.7a.2; 10 §4.5).
    Pure apart from reading the locked model `doc`. Returns one error per problem: {kind (schema | numeral |
    unregistered_projection | selling_out_of_place | overclaim | staff_wording | wording | story_rule |
    unsupported_claim), solution_id, field, message}; [] = every check passed. Proof confirmation needs the
    database and runs in handle_solution."""
    errors: list[dict] = []
    problems = {p["solution_id"]: p for p in block.get("problems") or []}
    items = payload.get("solutions") or []
    ids = [i.get("solution_id") for i in items]
    if sorted(ids) != sorted(problems) or len(set(ids)) != len(ids):
        errors.append(_err("schema", "Give exactly one entry per main problem served, with its solution id."))
    for item in items:
        sid = item.get("solution_id")
        p = problems.get(sid)
        if p is None:
            continue
        if item.get("problem_id") != p["problem_id"]:
            errors.append(_err("schema", "The problem id is not the one served with this solution.", sid))
        served_opts = [(o["option_key"], o["pattern_id"]) for o in p["options"]]
        got_opts = [(o.get("option_key"), o.get("pattern_id")) for o in item.get("options") or []]
        if got_opts != served_opts:
            errors.append(_err("schema", "The options must be exactly the ones served, in the order served "
                               "(code's candidate patterns, then manual_only).", sid, "options"))
            continue
        rec = item.get("recommendation") or {}
        by_key = dict(served_opts)
        chosen = by_key.get(rec.get("recommended_option_key"))
        if chosen is None:
            errors.append(_err("schema", "The recommended option is not one of the options.", sid, "recommendation"))
            continue
        evidence = rec.get("evidence") or []
        patterns_cited = [e.get("ref") for e in evidence if e.get("kind") == "pattern"]
        served_patterns = {c["pattern_id"] for c in p["candidates"]}
        if any(r not in served_patterns for r in patterns_cited):
            errors.append(_err("unsupported_claim", "A pattern cited as proof was not served for this problem.", sid,
                               "recommendation.evidence"))
        parts = ("name_tpl", "kinds", "story", "hardware")
        if chosen == MANUAL:
            if any(item.get(k) is not None for k in (*parts, "tab_tpl")):
                errors.append(_err("schema", "With manual_only recommended, name, tab, kinds, story and hardware are "
                                   "null.", sid))
            errors.extend(_lint(item, sid))
            continue
        if any(item.get(k) is None for k in parts):
            errors.append(_err("schema", "A recommended pattern needs its name, kinds, story and hardware.", sid))
            continue
        # tab_tpl is optional (add-only contract; owner, 2026-11-25): without it the solution prints as older ones do.
        if item.get("tab_tpl") is not None and not item["tab_tpl"].strip():
            errors.append(_err("schema", "tab_tpl, when given, is the problem in a few plain words.", sid, "tab_tpl"))
        cand = next(c for c in p["candidates"] if c["pattern_id"] == chosen)
        if chosen not in patterns_cited or not any(e.get("kind") in ("metric", "file_locator") for e in evidence):
            errors.append(_err("unsupported_claim", "A recommended pattern needs its pattern proof item and at least "
                               "one figure from this job.", sid, "recommendation.evidence"))
        kinds = item.get("kinds") or []
        if not kinds or any(k not in cand["kinds"] for k in kinds):
            errors.append(_err("schema", "Kinds must come from the pattern's own kinds.", sid, "kinds"))
        hw = item.get("hardware") or {}
        pat_hw = cand.get("hardware") or {}
        if hw.get("needed") != pat_hw.get("needed", "no") or any(k not in (pat_hw.get("kinds") or [])
                                                                 for k in hw.get("kinds") or []) \
                or (hw.get("needed") == "no" and hw.get("kinds")):
            errors.append(_err("schema", "Hardware must follow the pattern: whether it is needed and which kinds.",
                               sid, "hardware"))
        story = item["story"]
        if {k for k in story if k in AI_PARTS} != set(AI_PARTS):     # code always shows them in the fixed order
            errors.append(_err("story_rule", "The story needs every one of parts 1 to 5; code shows them in the "
                               "fixed order.", sid, "story"))
        actions = {a["action_id"] for a in p.get("actions") or []}
        for n, s in enumerate(story.get("without_software") or []):
            if s.get("action_id") is not None and s["action_id"] not in actions:
                errors.append(_err("unsupported_claim", "A manual step cites an action that is not the analyst's.",
                                   sid, f"story.without_software[{n}].action_id"))
        errors.extend(_projection_errors(item, p, cand, doc, sid))
        errors.extend(_pj_errors(item, sid))
        errors.extend(_lint(item, sid))
        for part, fld, text in _texts(item):
            for body in _PH.findall(text):
                body = body.strip()
                if body.startswith("m:") and not _proved(_metric(doc, body[2:])):
                    errors.append(_err("unsupported_claim", f"{{{{{body}}}}} is not a proved figure of this job.",
                                       sid, fld))
    return errors


def _refuse(errors: list[dict]) -> TivorError:
    if any(e["kind"] == "numeral" for e in errors):
        return TivorError("invalid", "NUMERAL_SCAN", "The text has typed numbers; numbers come only from code "
                          "placeholders.", "Replace each typed number or number word with a placeholder, then "
                          "submit again.", details={"field_errors": errors, "reaskable": True})
    return _schema("The solutions break the solution rules: " + "; ".join(dict.fromkeys(e["message"]
                                                                                       for e in errors[:5])),
                   "Fix the listed items (registered ids only, the story order, no selling, no typed numbers), then "
                   "submit again.", field_errors=errors, reaskable=True)


# =============================================================== proof confirmation ==========================

def _confirmer(conn, *, served_patterns: Iterable[str] = (), served_components: Iterable[str] = (),
               served_builds: Iterable[str] = ()):
    """Confirms pattern / component / past_build proof items for pg.prescribe.recommend (04 §6.8 rule 1): a
    pattern served for this problem (its cited sources are its printed value; tag A: a registered range is an
    assumption); a component of the reusable-components list (none exists yet: 10 O-12); a past build served
    (a build check answered yes, or an opportunity in building, live or closed)."""
    patterns, components, builds = set(served_patterns), set(served_components), set(served_builds)

    def confirm(item: dict) -> dict:
        kind, ref = item["kind"], item["ref"]
        if kind == "pattern":
            p = _patterns().get(ref)
            if p is None or ref not in patterns:
                return {"reason": f"pattern {ref} was not served here"}
            srcs = sorted({s for rows in (p.get("levers") or {}).values() for e in rows
                           for s in (proj._resolve_range(e, "?").get("sources") or [])})
            return {"confirmed": True, "tag": "A",
                    "printed_value": f"{p.get('name')}: ranges from " + ", ".join(srcs)}
        if kind == "component":
            if ref not in components:
                return {"reason": f"component {ref} is not in the reusable-components list"}
            return {"confirmed": True, "tag": "V", "printed_value": f"Component {ref}"}
        if ref not in builds:
            return {"reason": f"past build {ref} was not served here"}
        return {"confirmed": True, "tag": "V", "printed_value": f"Past build {ref}"}
    return confirm


def _confirm_or_refuse(conn, job_id: str, efm_version: int, evidence: list[dict], *, admitted, kinds,
                       confirm_other) -> list[dict]:
    from pg.prescribe.recommend import confirm_evidence

    items = confirm_evidence(conn, job_id, efm_version, evidence, admitted=admitted, kinds=kinds,
                             confirm_other=confirm_other)
    bad = [i for i in items if not i["confirmed"]]
    if bad:
        raise TivorError("invalid", "EVIDENCE_UNCONFIRMED",
                         "A figure behind this could not be confirmed: " + "; ".join(str(i["reason"]) for i in bad),
                         "Cite only figures and ids from your inputs, then submit again.",
                         details={"unconfirmed": [{"kind": i["kind"], "ref": i["ref"], "reason": i["reason"]}
                                                  for i in bad]})
    return items


# =============================================================== the owner handlers ==========================

def _unpack(task_or_ctx: Any, payload: dict | None) -> tuple[dict, dict]:
    if payload is None:
        return getattr(task_or_ctx, "task"), getattr(task_or_ctx, "payload")
    return task_or_ctx, payload


def _task_row(conn, task_id: str, kind: str) -> dict:
    row = conn.execute("""SELECT id::text, job_id::text, client_id::text, kind, efm_version FROM tasks
                          WHERE id = %s""", (task_id,)).fetchone() if _is_uuid(task_id) else None
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That piece of AI work was not found.",
                         "List your work with pg_tasks_list.")
    t = dict(zip(("id", "job_id", "client_id", "kind", "efm_version"), row))
    if t["kind"] != kind or t["efm_version"] is None:
        raise _schema(f"This piece of AI work is not a {kind} task.", "Use the submit tool the brief names.")
    return t


def _validate(schema: str, payload: Any) -> None:
    from pg.schemas import validate

    problems = validate(schema, payload)
    if problems:
        # the schema itself forbids {{pj:…}} outside part 2 (ST-20): name that the way the code checks do
        errs = [_err("unregistered_projection", "A projected figure appears outside part 2; code works out and "
                     "places every other projected figure.", fld=p.split(":", 1)[0]) for p in problems if "{{pj:" in p]
        raise _schema("The submission is not in the agreed shape: " + "; ".join(problems[:5]),
                      "Send it again in the shape the brief gives.", problems=problems[:20],
                      **({"field_errors": errs} if errs else {}))


def _binding(doc: dict, decl_inputs: list[dict], baseline: list[dict], problem_cost: dict | None
             ) -> tuple[dict, str | None]:
    """The projection baseline from the locked figures (decimal strings, never typed), plus the yearly cost of the
    problem: the AI's binding when given, else the finding's own measured figure; None when not measurable."""
    by_id = {i["id"]: i for i in decl_inputs}
    out: dict[str, dict] = {}
    cost_ref = None
    for b in baseline:
        fig = _metric(doc, b["metric_ref"])
        decl = by_id.get(b["input_id"], {})
        entry = {"value": fig["value"], "tag": fig["tag"], "ratio": fig.get("type") in ("ratio", "pct")}
        if decl.get("unit") == "any":
            entry["family"] = TYPE_FAMILY.get(fig.get("type"), "count")
        if b["input_id"] == "problem_cost_year":
            cost_ref = b["metric_ref"]
        out[b["input_id"]] = entry
    if "problem_cost_year" not in out:
        ref = (problem_cost or {}).get("metric_ref")
        fig = _metric(doc, ref) if ref else None
        if _proved(fig) and fig.get("type") == "money":
            out["problem_cost_year"] = {"value": fig["value"], "tag": "D"}
            cost_ref = ref
    return out, cost_ref


def build_spec_for(doc: dict, *, pattern_id: str, formula_set_id: str, baseline: list[dict],
                   levers: list[dict], problem_cost: dict | None, country: str, currency: str,
                   estimate: dict | None = None) -> dict:
    """The projection spec (pg.prescribe.projection.prepare) from stored ids: registered set and ranges, values
    from the locked model, the builder's estimate when a builder answered yes. A problem cost that is not
    measurable leaves `problem_cost_year` empty: cost_of_waiting then shows its not-measurable copy."""
    decl = _set_decl(formula_set_id)
    values, cost_ref = _binding(doc, decl["inputs"], baseline, problem_cost)
    missing_cost = "problem_cost_year" not in values
    if missing_cost:
        values["problem_cost_year"] = {"value": "0", "tag": "D"}      # placeholder for prepare only; cleared below
    spec = proj.prepare(pattern_id, baseline=values, builder_estimate=estimate, facts={}, country=country,
                        currency=currency, formula_set_id=formula_set_id,
                        ranges={lv["lever_id"]: lv["range_id"] for lv in levers})
    if missing_cost:
        spec["inputs"]["problem_cost_year"] = None
    spec["problem_cost_ref"] = cost_ref
    return spec


def _compute_all(spec: dict) -> dict:
    out = {}
    for sc in proj.SCENARIOS:
        res = proj.compute(spec, proj.scenario_values(spec, sc))
        for o in res["outputs"]:
            if o["id"] == "cost_of_waiting" and spec["inputs"].get("problem_cost_year") is None:
                o.update(state="not_available", copy_key="cost_of_waiting_not_measurable", value=None, display=None)
        out[sc] = res
    return out


def handle_solution(conn, task_or_ctx: Any, payload: dict | None = None) -> dict:
    """The owner handler of pg_submit_solution (#114, solution.v1): handler(conn, ctx) with ctx.task and ctx.payload,
    or handle_solution(conn, task, payload). Runs the checks of 04 §6.7a.2 and 10 §4.5, confirms every proof item
    (EVIDENCE_UNCONFIRMED otherwise), then stores each solution as draft with its recommendation (subject_type
    'solution') and, for a pattern, its projection (registered ids only; outputs worked out by code). A refusal
    raises a TivorError and nothing is stored. Returns {"solutions": {status, stored, solution_ids, patterns}}."""
    from pg.analysis.input_gate import read_admitted_model, require_admitted
    from pg.prescribe.recommend import SUBJECT_EVIDENCE_KINDS, store_recommendation

    task, payload = _unpack(task_or_ctx, payload)
    t = _task_row(conn, str(task["id"]), "design_solution")
    job = _job_row(conn, t["job_id"])
    require_registries_allowed(job["is_synthetic"])
    block = served_block(conn, t["id"])
    if block is None:
        raise _schema("No solution candidates were served for this work.", "Stop now; the person will see why.")
    _validate("ai/solution.v1", payload)
    admitted = require_admitted(conn, t["job_id"], t["efm_version"], purpose=PURPOSE)   # before any audit write
    doc = read_admitted_model(admitted)
    errors = check_solution_submission(payload, block, doc=doc)
    if errors:
        raise _refuse(errors)
    problems = {p["solution_id"]: p for p in block["problems"]}
    kinds = SUBJECT_EVIDENCE_KINDS["solution"]

    prepared = []
    for item in payload["solutions"]:
        sid = item["solution_id"]
        p = problems[sid]
        confirm = _confirmer(conn, served_patterns=[c["pattern_id"] for c in p["candidates"]])
        _confirm_or_refuse(conn, t["job_id"], t["efm_version"], item["recommendation"]["evidence"],
                           admitted=admitted, kinds=kinds, confirm_other=confirm)
        chosen = dict((o["option_key"], o["pattern_id"]) for o in p["options"])[
            item["recommendation"]["recommended_option_key"]]
        proof, spec = None, None
        if chosen != MANUAL:
            proof = _confirm_or_refuse(conn, t["job_id"], t["efm_version"],
                                       item["story"]["why_it_keeps_happening"]["proof"], admitted=admitted,
                                       kinds=kinds, confirm_other=confirm)
            pr = item["story"]["projection"]
            try:
                spec = build_spec_for(doc, pattern_id=chosen, formula_set_id=pr["formula_set_id"],
                                      baseline=pr["baseline"], levers=pr["levers"],
                                      problem_cost=p.get("problem_cost_year"), country=job["country"],
                                      currency=doc["currency"])
            except ProjectionError as e:
                raise _refuse([_err("unregistered_projection", f"The projection can't be bound: {e}", sid,
                                    "story.projection")]) from None
        state = conn.execute("""SELECT status, (SELECT count(*) FROM build_checks b WHERE b.solution_id = s.id)
                                FROM solutions s WHERE id = %s AND job_id = %s AND efm_version = %s""",
                             (sid, t["job_id"], t["efm_version"])).fetchone()
        if state is None or state[0] != "draft" or state[1]:
            raise TivorError("changed", "VERSION_MOVED", "These solutions are already past their check.",
                             "Stop now; nothing needs redoing.")
        prepared.append((item, p, chosen, confirm, proof, spec))

    stored = []
    for item, p, chosen, confirm, proof, spec in prepared:
        sid = item["solution_id"]
        rec = item["recommendation"]
        options = [{"key": o["option_key"], "label": o["label"], "effect_none_reason": "no_figure_yet"}
                   for o in p["options"]]
        made = store_recommendation(
            conn, job_id=t["job_id"], efm_version=t["efm_version"], subject_type="solution", subject_id=sid,
            options=options, recommended_option_key=rec["recommended_option_key"], strength=rec["strength"],
            reasoning_tpl=rec["reasoning_tpl"], counter_evidence_tpl=rec["counter_evidence_tpl"],
            would_change_if_tpl=rec["would_change_if_tpl"], evidence=rec["evidence"], created_by_task=t["id"],
            admitted=admitted, confirm_other=confirm)
        if made.status != "shown":
            raise TivorError("invalid", "EVIDENCE_UNCONFIRMED", made.block_reason or "A proof item failed.",
                             "Cite only figures and ids from your inputs, then submit again.")
        if chosen == MANUAL:
            conn.execute(
                """UPDATE solutions SET pattern_id = NULL, kinds = '{}', hardware_needed = false, name_enc = NULL,
                          story_enc = NULL, claims_enc = %s, proof_enc = NULL, proof_confirmed = true, rec_id = %s,
                          created_by_task = %s, status = 'draft', left_out_reason = 'manual_only' WHERE id = %s""",
                (json.dumps(item.get("claims") or []).encode(), made.rec_id, t["id"], sid))
            conn.execute("DELETE FROM projections WHERE solution_id = %s", (sid,))
        else:
            story = dict(item["story"])
            proof_items = [{"kind": i["kind"], "ref": i["ref"], "printed_value": i["printed_value"], "tag": i["tag"],
                            "confirmed": i["confirmed"]} for i in proof]
            conn.execute(
                """UPDATE solutions SET pattern_id = %s, kinds = %s, hardware_needed = %s, name_enc = %s,
                          story_enc = %s, claims_enc = %s, proof_enc = %s, proof_confirmed = true, rec_id = %s,
                          created_by_task = %s, status = 'draft', left_out_reason = NULL WHERE id = %s""",
                (chosen, item["kinds"], item["hardware"]["needed"] == "yes", item["name_tpl"].encode(),
                 json.dumps({"story": story, "hardware": item["hardware"], "tab": (item.get("tab_tpl") or "").strip() or None},
                            sort_keys=True).encode(),
                 json.dumps(item.get("claims") or []).encode(), json.dumps(proof_items).encode(), made.rec_id,
                 t["id"], sid))
            pr = item["story"]["projection"]
            baseline = list(pr["baseline"])
            if spec.get("problem_cost_ref") and not any(b["input_id"] == "problem_cost_year" for b in baseline):
                baseline.append({"input_id": "problem_cost_year", "metric_ref": spec["problem_cost_ref"]})
            conn.execute(
                """INSERT INTO projections (solution_id, job_id, client_id, formula_set_id, registry_sha, efm_version,
                                            baseline, levers, why_ranges_enc, outputs_enc, computed_at)
                   VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, now())
                   ON CONFLICT (solution_id, efm_version) DO UPDATE SET formula_set_id = EXCLUDED.formula_set_id,
                     registry_sha = EXCLUDED.registry_sha, baseline = EXCLUDED.baseline, levers = EXCLUDED.levers,
                     why_ranges_enc = EXCLUDED.why_ranges_enc, outputs_enc = EXCLUDED.outputs_enc,
                     build_check_id = NULL, computed_at = now()""",
                (sid, t["job_id"], job["client_id"], pr["formula_set_id"], block["registry_sha"]["projections"],
                 t["efm_version"], json.dumps(baseline),
                 json.dumps([{"lever_id": lv["lever_id"], "range_id": lv["range_id"]} for lv in pr["levers"]]),
                 json.dumps({lv["lever_id"]: lv["why_this_range_tpl"] for lv in pr["levers"]}).encode(),
                 json.dumps(_compute_all(spec), sort_keys=True).encode()))
        stored.append((sid, chosen))
    append(conn, actor_kind="code", channel="code", action="solution.store", outcome="ok", job_id=t["job_id"],
           client_id=job["client_id"], task_id=t["id"],
           input_sha256=hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).digest(),
           reason=f"{len(stored)} solution(s) stored as draft; "
                  f"{sum(1 for _, c in stored if c != MANUAL)} recommend a pattern")
    return {"solutions": {"status": "draft", "stored": len(stored), "solution_ids": [s for s, _ in stored],
                          "patterns": {s: (None if c == MANUAL else c) for s, c in stored}}}


# --- tester verdict and the move to 'tested' -----------------------------------------------------------------

def tester_clean(checked: dict | None) -> tuple[bool, list[str]]:
    """G10b's tester rule: every checklist key answered ok or not applicable, and no blocking finding."""
    checked = checked or {}
    checklist = checked.get("checklist") or {}
    problems = []
    missing = [k for k in CHECKLIST if k not in checklist]
    bad = [k for k, v in checklist.items() if (v or {}).get("verdict") not in ("ok", "not_applicable")]
    blocking = [f for f in checked.get("findings") or [] if f.get("severity") == "blocking"]
    if missing:
        problems.append(f"checklist not answered: {', '.join(missing)}")
    if bad:
        problems.append(f"problems: {', '.join(bad)}")
    if blocking:
        problems.append(f"{len(blocking)} blocking finding(s)")
    return not problems, problems


def mark_tested(conn, job_id: str, efm_version: int, worker_task: str, tester_task: str) -> list[str]:
    """solution_test passed with no blocking finding (E2E A1): the worker's solutions become 'tested' and the
    tester's verdict goes on each recommendation. Returns the ids of the tested solutions that recommend a pattern
    (each gets a build_spec)."""
    from pg.prescribe.recommend import record_tester_verdict

    rows = conn.execute(
        """UPDATE solutions SET status = 'tested', tester_task = %s
           WHERE job_id = %s AND efm_version = %s AND created_by_task = %s AND status = 'draft'
           RETURNING id::text, pattern_id, rec_id::text""", (tester_task, job_id, efm_version, worker_task)).fetchall()
    for _, _, rec_id in rows:
        if rec_id:
            record_tester_verdict(conn, rec_id, tester_task=tester_task, finding_kinds=[])
    ids = conn.execute(
        """SELECT id::text FROM solutions WHERE job_id = %s AND efm_version = %s AND created_by_task = %s
             AND status = 'tested' AND pattern_id IS NOT NULL ORDER BY ordinal""",
        (job_id, efm_version, worker_task)).fetchall()
    return [r[0] for r in ids]


# --- build_spec ----------------------------------------------------------------------------------------------

def _solution_row(conn, solution_id: str) -> dict:
    row = conn.execute(
        """SELECT id::text, job_id::text, client_id::text, efm_version, problem_id, ordinal, pattern_id, kinds,
                  hardware_needed, name_enc, story_enc, proof_enc, rec_id::text, created_by_task::text,
                  tester_task::text, status, client_visible, left_out_reason, options
           FROM solutions WHERE id = %s""", (solution_id,)).fetchone() if _is_uuid(solution_id) else None
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That solution was not found.", "Check the solution id.")
    keys = ("id", "job_id", "client_id", "efm_version", "problem_id", "ordinal", "pattern_id", "kinds",
            "hardware_needed", "name", "story", "proof", "rec_id", "created_by_task", "tester_task", "status",
            "client_visible", "left_out_reason", "options")
    out = dict(zip(keys, row))
    out["name"] = _text(out["name"])
    out["story"] = _json(out["story"])
    out["proof"] = _json(out["proof"])
    return out


def _past_builds(conn) -> list[dict]:
    """Similar past builds (10 §6.3): build checks answered yes and opportunities in building, live or closed.
    Served by id, pattern and pack only (never another client's text)."""
    rows = conn.execute(
        """SELECT b.id::text, s.pattern_id, b.industry_pack_id FROM build_checks b JOIN solutions s ON s.id = b.solution_id
           WHERE b.answer = 'yes'
           UNION
           SELECT o.id::text, s.pattern_id, b.industry_pack_id FROM opportunities o
             JOIN solutions s ON s.id = o.solution_id JOIN build_checks b ON b.id = o.build_check_id
           WHERE o.stage IN ('building', 'live', 'closed')
           ORDER BY 1""").fetchall()
    return [{"ref": r[0], "pattern_id": r[1], "industry_pack_id": r[2]} for r in rows]


def build_spec_inputs(conn, solution_id: str) -> dict:
    """What `build_spec` is served (brief build_spec@v1 [3]): the tested solution, its pattern, the industry pack and
    country, the scale metrics a builder may need (ids only; code renders values on the card), similar past builds
    and the reusable components (none yet). Never the client's name, party names or the effort band."""
    sol = _solution_row(conn, solution_id)
    job = _job_row(conn, sol["job_id"])
    pattern = _patterns().get(sol["pattern_id"]) or {}
    story = (sol["story"] or {}).get("story") or {}
    how = story.get("how_it_would_work") or {}
    from pg.prescribe.radar import locked_doc

    doc = locked_doc(conn, sol["job_id"], sol["efm_version"])
    scale = [f"{m['id']}@{m['period']}" for m in doc.get("metrics") or [] if _proved(m)
             and m.get("type") in ("money", "count")]
    return {"job_id": sol["job_id"], "efm_version": sol["efm_version"], "solution_id": solution_id,
            "industry_pack": job["pack"], "country": job["country"],
            "solution": {"name_tpl": sol["name"], "kinds": list(sol["kinds"] or []),
                         "what_it_does_tpl": list(how.get("what_it_does_tpl") or []),
                         "before_tpl": how.get("before_tpl"), "after_tpl": how.get("after_tpl"),
                         "hardware": (sol["story"] or {}).get("hardware")},
            "pattern": {"pattern_id": pattern.get("id"), "name": pattern.get("name"), "kinds": pattern.get("kinds"),
                        "what_it_does": pattern.get("what_it_does"), "hardware": pattern.get("hardware")},
            "client_systems": [], "scale_metrics": scale, "past_builds": _past_builds(conn), "components": []}


def build_spec_slice(inputs: dict) -> str:
    return json.dumps({BUILD_SPEC_KEY: inputs}, sort_keys=True, ensure_ascii=False)


def _names(conn, job: dict, doc: dict | None) -> list[str]:
    """The client's name and every party name of the job (P10b-4 scan)."""
    names = [job["client_name"]]
    for table in ((doc or {}).get("tables") or {}).values():
        rows = table.get("rows") if isinstance(table, dict) else table
        for row in rows if isinstance(rows, list) else []:
            if isinstance(row, dict) and isinstance(row.get("display_name"), str):
                names.append(row["display_name"])
    out = []
    for n in names:
        for v in (n, re.sub(r"\s*\([^)]*\)\s*$", "", n or "")):
            v = (v or "").strip()
            if len(v) >= 4 and v.lower() not in [x.lower() for x in out]:
                out.append(v)
    return out


def _spec_texts(payload: dict) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []

    def walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                if k in ("basis", "model_self_report", "canaries_seen", "notes"):
                    continue
                if isinstance(v, str) and k.endswith("_tpl"):
                    out.append((f"{path}.{k}".lstrip("."), v))
                else:
                    walk(v, f"{path}.{k}")
        elif isinstance(node, list):
            for n, v in enumerate(node):
                if isinstance(v, str) and path.endswith("_tpl"):
                    out.append((f"{path}[{n}]".lstrip("."), v))
                else:
                    walk(v, f"{path}[{n}]")
    walk(payload, "")
    return out


def check_build_spec(payload: dict, served: dict, sol: dict, *, doc: dict | None, names: list[str]) -> list[dict]:
    """The code checks of 04 §6.7a.3 and 10 §6.3 (pure apart from the locked model): the tested solution, hardware
    and AI parts present when needed, reuse ids served, scale refs proved, no typed number, no estimate or
    confirmation, no banned or selling word, and no client or party name. [] = passed."""
    sid = sol["id"]
    errors: list[dict] = []
    if not 3 <= len(payload.get("what_it_does_tpl") or []) <= 6:
        errors.append(_err("schema", "Give three to six 'what it does' bullets.", sid, "what_it_does_tpl"))
    if sol["hardware_needed"] and not payload.get("hardware"):
        errors.append(_err("schema", "The solution needs hardware: list each device.", sid, "hardware"))
    if set(sol["kinds"] or []) & AI_KINDS and not payload.get("ai_parts"):
        errors.append(_err("schema", "Say what the AI parts do and where a person approves.", sid, "ai_parts"))
    for n, part in enumerate(payload.get("ai_parts") or []):
        if not (part.get("person_approves_tpl") or "").strip():
            errors.append(_err("schema", "Every AI part names what a person approves.", sid, f"ai_parts[{n}]"))
    if not payload.get("builder_questions_tpl"):
        errors.append(_err("schema", "Ask the builder at least one question.", sid, "builder_questions_tpl"))
    reuse = payload.get("reuse") or {}
    served_builds = {b["ref"] for b in served.get("past_builds") or []}
    served_components = set(served.get("components") or [])
    if (reuse.get("none_found") == "yes") != (not reuse.get("past_builds") and not reuse.get("components")):
        errors.append(_err("schema", "'none found' is yes exactly when no past build and no component is listed.",
                           sid, "reuse"))
    for b in reuse.get("past_builds") or []:
        if b.get("ref") not in served_builds:
            errors.append(_err("unsupported_claim", "A past build that was not served is cited.", sid, "reuse"))
    for c in reuse.get("components") or []:
        if c.get("ref") not in served_components:
            errors.append(_err("unsupported_claim", "A component that is not in the list is cited.", sid, "reuse"))
    for ref in payload.get("scale_refs") or []:
        if not _proved(_metric(doc, ref)):
            errors.append(_err("unsupported_claim", f"{ref} is not a proved figure of this job.", sid, "scale_refs"))
    rec = payload.get("recommendation") or {}
    if rec.get("recommended_option_key") not in ("yes", "not_now"):
        errors.append(_err("schema", "Recommend yes or not_now.", sid, "recommendation"))
    for e in rec.get("evidence") or []:
        if e.get("kind") == "pattern" and e.get("ref") != sol["pattern_id"]:
            errors.append(_err("unsupported_claim", "Only this solution's own pattern can be cited.", sid,
                               "recommendation.evidence"))
    banned = _banned()
    lowered = [n.lower() for n in names]
    for fld, text in _spec_texts(payload):
        if _digits(text):
            errors.append(_err("numeral", "A number is typed; scale goes in scale_refs and estimates are the "
                               "builder's.", sid, fld))
        plain = _strip(text).lower()
        if any(n in plain for n in lowered):
            errors.append(_err("name", "The text names the client or a party; builders see no client detail.",
                               sid, fld))
        if _words(text, CONFIRM_WORDS):
            errors.append(_err("selling_out_of_place", "Only the builder decides whether it can be built; never "
                               "say it is confirmed or can be built.", sid, fld))
        if _words(text, [w for w in SELLING if w not in ("can be built", "we can build")]) \
                or _words(text, banned) or _words(text, STAFF):
            errors.append(_err("wording", "The text uses a word not allowed on the build-check card.", sid, fld))
    return errors


def handle_build_spec(conn, task_or_ctx: Any, payload: dict | None = None) -> dict:
    """The owner handler of pg_submit_build_spec (#115, build_spec.v1). Checks 04 §6.7a.3 (including the scan for
    the client's name and every party name of the job: P10b-4), confirms the recommendation's proof, caps its
    strength (no past build and no component: weak; SCHEMAS §6) and stores it with subject_type 'build_check'
    under the solution's build-check id. The build check itself is opened by G10b (open_build_check). Returns
    {"build_spec": {status, solution_id, build_check_id, strength}}."""
    from pg.analysis.input_gate import read_admitted_model, require_admitted
    from pg.prescribe.recommend import STRENGTHS, SUBJECT_EVIDENCE_KINDS, store_recommendation

    task, payload = _unpack(task_or_ctx, payload)
    t = _task_row(conn, str(task["id"]), "build_spec")
    job = _job_row(conn, t["job_id"])
    require_registries_allowed(job["is_synthetic"])
    served = served_build_block(conn, t["id"])
    if served is None:
        raise _schema("No solution was served for this build question.", "Stop now; the person will see why.")
    _validate("ai/build_spec.v1", payload)
    sid = payload["solution_id"]
    if sid != served["solution_id"]:
        raise _schema("This build question is for a different solution than the one served.",
                      "Write the question for the solution in your inputs.")
    sol = _solution_row(conn, sid)
    if sol["status"] != "tested" or sol["pattern_id"] is None:
        raise _schema("Only a tested solution that recommends a pattern gets a build question.",
                      "Stop now; the person will see why.")
    bc_id = build_check_id_for(sid)
    if conn.execute("SELECT 1 FROM build_checks WHERE id = %s", (bc_id,)).fetchone():
        raise TivorError("changed", "VERSION_MOVED", "The build check for this solution is already open.",
                         "Stop now; nothing needs redoing.")
    admitted = require_admitted(conn, t["job_id"], t["efm_version"], purpose=PURPOSE)    # before any audit write
    doc = read_admitted_model(admitted)
    errors = check_build_spec(payload, served, sol, doc=doc, names=_names(conn, job, doc))
    if errors:
        raise _refuse(errors)
    rec = payload["recommendation"]
    confirm = _confirmer(conn, served_patterns=[sol["pattern_id"]],
                         served_components=served.get("components") or [],
                         served_builds=[b["ref"] for b in served.get("past_builds") or []])
    kinds = SUBJECT_EVIDENCE_KINDS["build_check"]
    _confirm_or_refuse(conn, t["job_id"], t["efm_version"], rec["evidence"], admitted=admitted, kinds=kinds,
                       confirm_other=confirm)
    strength, note = rec["strength"], None
    if not any(e["kind"] in ("component", "past_build") for e in rec["evidence"]) \
            and STRENGTHS.index(strength) > STRENGTHS.index("weak"):
        strength, note = "weak", "no similar past build and no reusable part is cited"
    made = store_recommendation(
        conn, job_id=t["job_id"], efm_version=t["efm_version"], subject_type="build_check", subject_id=bc_id,
        options=[{"key": "yes", "label": "Yes, we can build it", "effect_none_reason": "not_a_number"},
                 {"key": "not_now", "label": "Not now", "effect_none_reason": "not_a_number"}],
        recommended_option_key=rec["recommended_option_key"], strength=strength, reasoning_tpl=rec["reasoning_tpl"],
        counter_evidence_tpl=rec["counter_evidence_tpl"], would_change_if_tpl=rec["would_change_if_tpl"],
        evidence=rec["evidence"], created_by_task=t["id"], admitted=admitted, confirm_other=confirm)
    if made.status != "shown":
        raise TivorError("invalid", "EVIDENCE_UNCONFIRMED", made.block_reason or "A proof item failed.",
                         "Cite only ids from your inputs, then submit again.")
    audit = {"job_id": t["job_id"], "client_id": job["client_id"], "task_id": t["id"]}
    if note:
        append(conn, actor_kind="code", channel="code", action="recommendation.strength_lowered", outcome="ok",
               reason=f"strength lowered from {rec['strength']} to weak: {note}", **audit)
    append(conn, actor_kind="code", channel="code", action="build_spec.store", outcome="ok",
           input_sha256=hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).digest(),
           reason=f"build question for solution {sid} accepted; the build check opens when G10b passes", **audit)
    return {"build_spec": {"status": "accepted", "solution_id": sid, "build_check_id": bc_id,
                           "strength": made.strength}}


# =============================================================== the build check ==============================

def _wait_hours(settings: Mapping[str, Any]) -> int | None:
    if "build_check_wait_hours" not in (settings or {}):
        return DEFAULT_WAIT_HOURS
    v = settings["build_check_wait_hours"]
    if v is None:
        return None
    try:
        n = int(str(v))
    except ValueError:
        return DEFAULT_WAIT_HOURS
    return n if 1 <= n <= 168 else DEFAULT_WAIT_HOURS


def suggested_weeks(conn, pattern_id: str, currency: str) -> dict:
    """The code-suggested build time (C7 #19, #20; CLAUDE.md §0 item 6): from the pattern's registered effort bands
    and similar past builds answered yes (their weeks), labelled as a suggestion with its basis. Never AI-typed."""
    p = _patterns().get(pattern_id) or {}
    bands = [b for b in p.get("build_effort_bands") or [] if b.get("currency") == currency] \
        or list(p.get("build_effort_bands") or [])
    past = conn.execute(
        """SELECT b.weeks_low, b.weeks_high FROM build_checks b JOIN solutions s ON s.id = b.solution_id
           WHERE b.answer = 'yes' AND s.pattern_id = %s AND b.weeks_low IS NOT NULL""", (pattern_id,)).fetchall()
    lows = [int(b["weeks_low"]) for b in bands] + [int(r[0]) for r in past]
    highs = [int(b["weeks_high"]) for b in bands] + [int(r[1]) for r in past]
    if not lows:
        return {"weeks_low": None, "weeks_high": None, "basis": "no effort band and no similar build",
                "similar_builds": 0, "label": "No suggestion: we found no effort band and no similar build."}
    lo, hi = min(lows), max(highs)
    return {"weeks_low": lo, "weeks_high": hi, "similar_builds": len(past),
            "basis": f"{p.get('name') or pattern_id} effort band and {len(past)} similar builds",
            "label": f"Suggested: {lo}–{hi} weeks (from the {p.get('name') or pattern_id} effort band and "
                     f"{len(past)} similar builds)"}


def _typical_band(pattern_id: str, currency: str) -> list[dict]:
    p = _patterns().get(pattern_id) or {}
    out = []
    for b in p.get("build_effort_bands") or []:
        if b.get("currency") != currency:
            continue
        out.append({"cost_low": fmt(b["cost_low"], "money", currency=currency),
                    "cost_high": fmt(b["cost_high"], "money", currency=currency),
                    "running_monthly": fmt(b["running_monthly"], "money", currency=currency),
                    "weeks_low": b["weeks_low"], "weeks_high": b["weeks_high"],
                    "label": "a starting point, not a quote"})
    return out


def _card_text(render, text: Any) -> Any:
    """Code fills every figure; a party is never named on a builder's card (least client detail, P10b-4)."""
    if not isinstance(text, str):
        return text
    out = render(text)
    out = re.sub(r"\{\{p:[^{}]*\}\}", "a business partner", out)
    return _PH.sub(COPY["cannot_compute"].lower(), out)


def _card_rendered(node: Any, render) -> Any:
    """The build-check card as stored: every AI `*_tpl` text kept as written, plus a code-rendered copy under the
    same name without `_tpl` (e.g. problem_summary_tpl -> problem_summary) for the card to show."""
    if isinstance(node, list):
        return [_card_rendered(v, render) for v in node]
    if not isinstance(node, dict):
        return node
    out = {}
    for k, v in node.items():
        out[k] = _card_rendered(v, render)
        if k.endswith("_tpl") and k[:-4] not in node:
            out[k[:-4]] = [_card_text(render, x) for x in v] if isinstance(v, list) else _card_text(render, v)
    return out


def open_build_check(conn, solution_id: str) -> str:
    """Opens the human `build_check` row for a tested pattern solution whose build_spec was accepted (buildcheck.open,
    02 §11.2; 10 §6.3): the accepted spec, the scale figures rendered by code, the code-suggested build time and the
    pattern's typical band (both for builders only), the recommendation, wait_until = now + the job's
    build_check_wait_hours (default 24; null = wait). The solution moves to waiting_build_check. Idempotent: an
    existing check's id is returned. The answer fields stay empty for the builder (tool #118)."""
    from pg.prescribe.radar import Renderer, locked_doc
    from services.orchestrator.queue.results import accepted_payload

    existing = conn.execute("SELECT id::text FROM build_checks WHERE solution_id = %s", (solution_id,)).fetchone()
    if existing:
        return existing[0]
    sol = _solution_row(conn, solution_id)
    if sol["pattern_id"] is None:
        raise _schema("A solution with no pattern (the plan without software) has no build check.",
                      "Nothing to open.")
    if sol["status"] != "tested":
        raise TivorError("changed", "VERSION_MOVED", "This solution has not passed its check, so no build check opens.",
                         "Wait for step 10b's checks.")
    bc_id = build_check_id_for(solution_id)
    rec = conn.execute(
        """SELECT id::text, created_by_task::text FROM recommendations WHERE subject_type = 'build_check'
           AND subject_id = %s AND status = 'shown' ORDER BY created_at DESC LIMIT 1""", (bc_id,)).fetchone()
    if rec is None:
        raise TivorError("refused", "INPUTS_NOT_READY", "No accepted build question exists for this solution yet.",
                         "Wait for the build_spec work to be accepted.")
    payload = accepted_payload(conn, rec[1])
    if payload is None or payload.get("solution_id") != solution_id:
        raise TivorError("refused", "INPUTS_NOT_READY", "The build question for this solution is not accepted yet.",
                         "Wait for the build_spec work to be accepted.")
    job = _job_row(conn, sol["job_id"])
    doc = locked_doc(conn, sol["job_id"], sol["efm_version"])
    render = Renderer(doc, parties=False)
    spec = _card_rendered({k: v for k, v in payload.items()
                           if k not in ("basis", "model_self_report", "canaries_seen", "notes")}, render)
    spec["code"] = {"suggested_weeks": suggested_weeks(conn, sol["pattern_id"], doc["currency"]),
                    "typical_band": _typical_band(sol["pattern_id"], doc["currency"]),
                    "pattern_id": sol["pattern_id"], "kinds": list(sol["kinds"] or []),
                    "name": render(sol["name"] or ""), "industry_pack_id": job["pack"], "country": job["country"]}
    scale = [{"ref": r, **(render.figure(r) or {"display": None, "tag": None})} for r in payload.get("scale_refs") or []]
    hours = _wait_hours(job["settings"])
    row = conn.execute(
        """INSERT INTO build_checks (id, solution_id, job_id, client_id, client_code, industry_pack_id, country,
                                     spec_enc, scale_enc, rec_id, created_by_task, status, opened_at, wait_until)
           VALUES (%s, %s, %s, %s, %s, %s, %s::country_t, %s, %s, %s, %s, 'waiting', now(),
                   CASE WHEN %s::int IS NULL THEN NULL ELSE now() + make_interval(hours => %s::int) END)
           ON CONFLICT (solution_id) DO NOTHING RETURNING id::text""",
        (bc_id, solution_id, sol["job_id"], sol["client_id"], job["client_code"], job["pack"], job["country"],
         json.dumps(spec, sort_keys=True).encode(), json.dumps(scale, sort_keys=True).encode(), rec[0], rec[1],
         hours, hours)).fetchone()
    if row is None:
        return conn.execute("SELECT id::text FROM build_checks WHERE solution_id = %s", (solution_id,)).fetchone()[0]
    conn.execute("UPDATE solutions SET status = 'waiting_build_check' WHERE id = %s", (solution_id,))
    append(conn, actor_kind="code", channel="code", action="buildcheck.open", outcome="ok", job_id=sol["job_id"],
           client_id=sol["client_id"], task_id=rec[1],
           reason=f"build check {bc_id} opened for solution {solution_id}; "
                  + (f"waits up to {hours} hours" if hours else "waits for the answer"))
    return bc_id


def build_checks_open(conn, job_id: str) -> list[dict]:
    """The job's build checks still waiting for a builder (for sign-off and delivery: 04 step 10b, 10 §6.6)."""
    rows = conn.execute(
        """SELECT id::text, solution_id::text, status, opened_at, wait_until, last_reminded_at FROM build_checks
           WHERE job_id = %s AND status = 'waiting' ORDER BY opened_at, id""", (job_id,)).fetchall()
    return [{"build_check_id": r[0], "solution_id": r[1], "status": r[2], "opened_at": r[3].isoformat(),
             "wait_until": r[4].isoformat() if r[4] else None,
             "last_reminded_at": r[5].isoformat() if r[5] else None} for r in rows]


def _estimate(row: Mapping[str, Any]) -> dict | None:
    if row.get("answer") != "yes":
        return None
    return {"weeks_low": int(row["weeks_low"]), "weeks_high": int(row["weeks_high"]),
            "cost_low": proj.canon(Decimal(row["cost_low"])), "cost_high": proj.canon(Decimal(row["cost_high"])),
            "running_monthly": proj.canon(Decimal(row["running_monthly"]))}


def _build_check(conn, solution_id: str) -> dict | None:
    row = conn.execute(
        """SELECT id::text, status, answer, weeks_low, weeks_high, currency, cost_low, cost_high, running_monthly,
                  opened_at, wait_until, answered_at, last_reminded_at, rec_id::text
           FROM build_checks WHERE solution_id = %s""", (solution_id,)).fetchone()
    if row is None:
        return None
    return dict(zip(("id", "status", "answer", "weeks_low", "weeks_high", "currency", "cost_low", "cost_high",
                     "running_monthly", "opened_at", "wait_until", "answered_at", "last_reminded_at", "rec_id"), row))


def _projection_row(conn, solution_id: str) -> dict | None:
    row = conn.execute(
        """SELECT formula_set_id, baseline, levers, efm_version, why_ranges_enc FROM projections
           WHERE solution_id = %s ORDER BY efm_version DESC LIMIT 1""", (solution_id,)).fetchone()
    if row is None:
        return None
    return {"formula_set_id": row[0], "baseline": row[1], "levers": row[2], "efm_version": row[3],
            "why": _json(row[4]) or {}}


def projection_spec(conn, solution_id: str, *, doc: dict | None = None) -> dict | None:
    """The full projection spec of a pattern solution (team view; the browser and #113 compute from it), with the
    builder's estimate once a builder answered yes; None for manual only."""
    from pg.prescribe.radar import locked_doc

    sol = _solution_row(conn, solution_id)
    pr = _projection_row(conn, solution_id)
    if sol["pattern_id"] is None or pr is None:
        return None
    job = _job_row(conn, sol["job_id"])
    doc = doc or locked_doc(conn, sol["job_id"], pr["efm_version"])
    bc = _build_check(conn, solution_id)
    baseline = [b for b in pr["baseline"] if b["input_id"] != "problem_cost_year"]
    cost = next((b for b in pr["baseline"] if b["input_id"] == "problem_cost_year"), None)
    return build_spec_for(doc, pattern_id=sol["pattern_id"], formula_set_id=pr["formula_set_id"], baseline=baseline,
                          levers=pr["levers"], problem_cost={"metric_ref": cost["metric_ref"]} if cost else None,
                          country=job["country"], currency=doc["currency"],
                          estimate=_estimate(bc) if bc else None)


def apply_build_check_answer(conn, build_check_id: str) -> dict:
    """buildcheck.apply (0002 comment after build_checks; 10 §6.4): after part b's answer flow wrote the builder's
    answer, code sets the solution's status and client_visible, gives the projection the builder's estimate and,
    for yes, creates the Opportunities entry (stage proposed). Not now keeps it internal, ever."""
    row = conn.execute("SELECT solution_id::text, answer FROM build_checks WHERE id = %s",
                       (build_check_id,)).fetchone() if _is_uuid(build_check_id) else None
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That build check was not found.", "Check its id.")
    sid, answer = row
    if answer not in ("yes", "not_now"):
        raise _schema("This build check has no answer yet.", "Wait for the builder's answer.")
    sol = _solution_row(conn, sid)
    if sol["status"] not in ("waiting_build_check", "confirmed", "not_now"):
        raise TivorError("changed", "VERSION_MOVED", "This solution can no longer take a build answer.",
                         "Read the solution again.")
    opp_id = None
    if answer == "yes":
        conn.execute("""UPDATE solutions SET status = 'confirmed', client_visible = true, left_out_reason = NULL
                        WHERE id = %s""", (sid,))
        spec = projection_spec(conn, sid)
        if spec is None:                       # no projection stored: record the answer, show nothing projected
            projected = {"label": "Extra profit per year (expected)", "display": None, "value": None, "tag": "A",
                         "state": "not_available", "copy_key": "cannot_compute",
                         "note": "No projection is stored for this solution yet."}
        else:
            results = _compute_all(spec)
            conn.execute("""UPDATE projections SET build_check_id = %s, outputs_enc = %s, computed_at = now()
                            WHERE solution_id = %s""",
                         (build_check_id, json.dumps(results, sort_keys=True).encode(), sid))
            gain = next((o for o in results["expected"]["outputs"] if o["id"] == "gain"), {})
            projected = {"label": "Extra profit per year (expected)", "display": gain.get("display"),
                         "value": gain.get("value"), "tag": "A", "state": gain.get("state"),
                         "note": "Projection, not a promise."}
        got = conn.execute(
            """INSERT INTO opportunities (build_check_id, solution_id, job_id, client_id, stage, projected_enc)
               VALUES (%s, %s, %s, %s, 'proposed', %s) ON CONFLICT (build_check_id) DO NOTHING RETURNING id::text""",
            (build_check_id, sid, sol["job_id"], sol["client_id"], json.dumps(projected).encode())).fetchone()
        opp_id = got[0] if got else conn.execute("SELECT id::text FROM opportunities WHERE build_check_id = %s",
                                                 (build_check_id,)).fetchone()[0]
        status, visible = "confirmed", True
    else:
        conn.execute("""UPDATE solutions SET status = 'not_now', client_visible = false, left_out_reason = 'not_now'
                        WHERE id = %s""", (sid,))
        status, visible = "not_now", False
    append(conn, actor_kind="code", channel="code", action="buildcheck.apply", outcome="ok", job_id=sol["job_id"],
           client_id=sol["client_id"], reason=f"build check {build_check_id}: {answer}; solution {sid} {status}")
    return {"build_check_id": build_check_id, "solution_id": sid, "answer": answer, "status": status,
            "client_visible": visible, "opportunity_id": opp_id}


def solution_client_visible(conn, solution_id: str) -> bool:
    """True only after a builder answered yes (CLAUDE.md §9.2 item 121; P10b-5)."""
    row = conn.execute(
        """SELECT s.client_visible AND EXISTS (SELECT 1 FROM build_checks b WHERE b.solution_id = s.id
                                                 AND b.answer = 'yes')
           FROM solutions s WHERE s.id = %s""", (solution_id,)).fetchone() if _is_uuid(solution_id) else None
    return bool(row and row[0])


# =============================================================== the display shape ==========================

def _viewer(viewer_roles: Iterable[str]) -> str:
    roles = {str(r) for r in viewer_roles or ()}
    if roles & TEAM_ROLES:
        return "team"
    if "builder" in roles:
        raise TivorError("refused", "REFUSED_ROLE", "Tivor engineering sees build checks, never the solutions "
                         "themselves.", "Open the build check instead.")
    return "client"


def _rows(conn, job_id: str) -> list[str]:
    rows = conn.execute(
        """SELECT id::text FROM solutions WHERE job_id = %s AND status <> 'superseded'
             AND efm_version = (SELECT max(efm_version) FROM solutions WHERE job_id = %s) ORDER BY ordinal""",
        (job_id, job_id)).fetchall() if _is_uuid(job_id) else []
    return [r[0] for r in rows]


def _client_result(res: dict) -> dict:
    out = {k: v for k, v in res.items() if k not in ("curve", "payback_from_curve")}
    out["outputs"] = [o for o in res["outputs"] if not o.get("internal")]
    return out


def _client_spec(spec: dict) -> dict:
    out = {k: v for k, v in spec.items() if k not in ("build", "curve")}
    out["outputs"] = [o for o in spec["outputs"] if not o.get("internal")]
    return out


def _quote_to(conn) -> str:
    try:
        row = conn.execute("SELECT value FROM settings WHERE key = 'quote_request_to'").fetchone()
    except Exception:                                           # pragma: no cover - the table always exists
        row = None
    value = row[0] if row else None
    return value if isinstance(value, str) and "@" in value else DEFAULT_QUOTE_TO


def _period_of(spec: dict | None, pr: dict | None) -> str:
    refs = [b["metric_ref"] for b in (pr or {}).get("baseline") or [] if b.get("metric_ref")]
    return refs[0].split("@", 1)[1] if refs else "locked"


def _expected_gain(results: dict | None) -> dict | None:
    if not results:
        return None
    gain = next((o for o in results["expected"]["outputs"] if o["id"] == "gain"), None)
    if not gain:
        return None
    return {"label": "Extra profit per year (expected)", "display": gain.get("display"), "tag": gain.get("tag"),
            "note": "Projection, not a promise."}


def list_solutions(conn, job_id: str, *, viewer_roles: tuple, include_unconfirmed: bool) -> list[dict]:
    """Tool #111 / action solutions.list: the job's solutions in tab order. Team members (admin, analyst, reviewer)
    see every status when include_unconfirmed, with the build-check status; anyone else sees client-visible
    solutions only (a builder's yes), never a build price, payback or curve. Builders are refused (10 §6.8)."""
    who = _viewer(viewer_roles)
    out = []
    for sid in _rows(conn, job_id):
        sol = _solution_row(conn, sid)
        visible = solution_client_visible(conn, sid)
        if (who == "client" or not include_unconfirmed) and not visible:
            continue
        from pg.prescribe.radar import Renderer, locked_doc
        doc = locked_doc(conn, job_id, sol["efm_version"])
        render = Renderer(doc, parties=True)
        kind_labels = proj.load_patterns().get("kinds") or {}
        pr = conn.execute("SELECT outputs_enc FROM projections WHERE solution_id = %s ORDER BY efm_version DESC "
                          "LIMIT 1", (sid,)).fetchone()
        item = {"solution_id": sid, "problem_id": sol["problem_id"], "ordinal": sol["ordinal"],
                "name": render(sol["name"]) if sol["name"] else None, "kinds": list(sol["kinds"] or []),
                "kind_labels": [kind_labels.get(k, k) for k in sol["kinds"] or []], "client_visible": visible,
                "expected_gain": _expected_gain(_json(pr[0]) if pr else None)}
        if who == "team":
            bc = _build_check(conn, sid)
            item.update({"status": sol["status"], "status_label": STATUS_LABEL.get(sol["status"], sol["status"]),
                         "pattern_id": sol["pattern_id"], "hardware_needed": sol["hardware_needed"],
                         "left_out_reason": sol["left_out_reason"],
                         "left_out_label": LEFT_OUT_LABEL.get(sol["left_out_reason"]),
                         "build_check": None if bc is None else {
                             "build_check_id": bc["id"], "status": bc["status"], "answer": bc["answer"],
                             "opened_at": bc["opened_at"].isoformat(),
                             "wait_until": bc["wait_until"].isoformat() if bc["wait_until"] else None}})
        out.append(item)
    return out


def _assumptions(spec: dict, pattern: dict, why: dict) -> list[dict]:
    labels = dict(proj.load_patterns().get("fixed_lever_labels") or {})
    labels.update({k: v for k, v in (pattern.get("lever_labels") or {}).items()})
    rows_by_id = {}
    for lid in (pattern.get("levers") or {}):
        for r in _ranges(pattern, lid):
            rows_by_id[r["range_id"]] = r
    out = []
    for lid, lv in spec["levers"].items():
        row = rows_by_id.get(lv["range_id"], {})
        sources = [_source_view(s) for s in row.get("sources") or []]
        label = "Months to go live" if lid == "months" else labels.get(lid, lid)
        out.append({"lever_id": lid, "label": label, "min": lv["min"], "max": lv["max"], "step": lv["step"],
                    "presets": lv["presets"], "display": lv["display"], "tag": "A",
                    "sources": sources if lid != "months" else [{"label": "Tivor engineering's estimate"}],
                    "why": why.get(lid)})
    return out


def get_solution(conn, solution_id: str, *, viewer_roles: tuple) -> dict:
    """Tool #112 / action solutions.get: one solution as the client would see it: the 8-part story in the fixed
    order (parts 6-8 only after a builder's yes), the recommendation with proof, the projection spec for the
    browser (pg.prescribe.projection.prepare) and the three scenarios, the note line and the assumptions with their
    sources. Team members also get the build-check status and the internal outputs (payback, curve) once an
    estimate exists. A client never sees an unconfirmed solution (NOT_FOUND), a build price, payback or the curve."""
    from pg.prescribe.radar import Renderer, locked_doc
    from pg.prescribe.recommend import view

    who = _viewer(viewer_roles)
    sol = _solution_row(conn, solution_id)
    visible = solution_client_visible(conn, solution_id)
    if who == "client" and not visible:
        raise TivorError("not_found", "NOT_FOUND", "That solution was not found.", "Check the solution id.")
    job = _job_row(conn, sol["job_id"])
    doc = locked_doc(conn, sol["job_id"], sol["efm_version"])
    render = Renderer(doc, parties=True)
    pattern = _patterns().get(sol["pattern_id"] or "") or {}
    pr = _projection_row(conn, solution_id)
    spec = projection_spec(conn, solution_id, doc=doc) if sol["pattern_id"] else None
    results = _compute_all(spec) if spec else None
    bc = _build_check(conn, solution_id)
    labels = dict(zip([o["option_key"] for o in sol["options"]],
                      [(pattern_label if o["pattern_id"] != MANUAL else MANUAL_LABEL)
                       for o in sol["options"]
                       for pattern_label in [(_patterns().get(o["pattern_id"]) or {}).get("name")]]))
    rec = None
    if sol["rec_id"]:
        try:
            rec = view(conn, sol["rec_id"], options=[{"key": k, "label": v, "effect_none_reason": "no_figure_yet"}
                                                     for k, v in labels.items()])
            if rec.get("status") == "shown":                     # code fills every figure in the AI's wording
                rec["why"] = render(rec.get("why") or "")
                mind = rec.get("what_would_change_our_mind") or {}
                rec["what_would_change_our_mind"] = {k: render(v or "") for k, v in mind.items()}
        except TivorError:
            rec = None
    cow = next((o for o in (results or {}).get("expected", {}).get("outputs", []) if o["id"] == "cost_of_waiting"),
               None)
    cow_text = (cow or {}).get("display") or COPY["cost_of_waiting_not_measurable"]

    def fill(text: str | None) -> str | None:
        if text is None:
            return None
        text = text.replace("{{pj:" + solution_id + ".cost_of_waiting}}", cow_text)
        return render(text)

    story = (sol["story"] or {}).get("story") or {}
    confirmed = visible
    period = _period_of(spec, pr)
    note = COPY["projection_note"].format(period=period)
    parts = []
    if story:
        how = story.get("how_it_would_work") or {}
        parts = [
            {"key": "why_it_keeps_happening", "text": fill(story["why_it_keeps_happening"]["text_tpl"]),
             "proof": [{"kind": p["kind"], "display": p["printed_value"], "tag": p.get("tag"), "link": p["ref"]}
                       for p in sol["proof"] or []]},
            {"key": "cost_of_waiting", "text": fill(story["cost_of_waiting"]["text_tpl"]),
             "basis": COPY["cost_of_waiting_basis"] if cow and cow.get("display") else None, "tag": "D"},
            {"key": "without_software", "steps": [fill(s["text_tpl"]) for s in story.get("without_software") or []]},
            {"key": "how_it_would_work", "name": render(sol["name"] or ""),
             "kinds": [(proj.load_patterns().get("kinds") or {}).get(k, k) for k in sol["kinds"] or []],
             "what_it_does": [fill(x) for x in how.get("what_it_does_tpl") or []],
             "before": fill(how.get("before_tpl")), "after": fill(how.get("after_tpl")), "recommendation": rec},
            {"key": "projection", "note": note, "default_scenario": "expected"},
        ]
        hardware = (sol["story"] or {}).get("hardware") or {}
        if confirmed:
            date = bc["answered_at"].date().isoformat() if bc and bc.get("answered_at") else ""
            weeks = f"Live in {bc['weeks_low']}–{bc['weeks_high']} weeks" if bc and bc.get("weeks_low") else None
            parts += [
                {"key": "build_confirmed", "text": COPY["build_confirmed"].format(date=date), "live_in": weeks,
                 "whats_included_heading": COPY["build_includes_heading"],
                 "whats_included": [fill(x) for x in how.get("what_it_does_tpl") or []]
                 + [f"Hardware: {k}" for k in hardware.get("kinds") or []]},
                {"key": "fair_note", "text": COPY["fair_note"], "extra": fill(story.get("fair_note_extra_tpl"))},
                {"key": "next_step", "button": COPY["request_quote_button"],
                 "fallback": COPY["request_quote_fallback"].format(email=_quote_to(conn))}]
        else:
            parts += [{"key": k, "waiting": COPY["waiting_build_check"]} for k in STORY_ORDER[5:]]
        for n, p in enumerate(parts):
            p.update(number=n + 1, title=STORY_TITLES[p["key"]], shown=(n < 5 or confirmed))
    out = {"solution_id": solution_id, "job_id": sol["job_id"], "problem_id": sol["problem_id"],
           "name": render(sol["name"]) if sol["name"] else None, "tab": (sol["story"] or {}).get("tab"),
           "kinds": list(sol["kinds"] or []), "manual_only": sol["pattern_id"] is None, "client_visible": visible, "story": parts,
           "recommendation": rec, "projection": None}
    if spec:
        shown_spec = spec if who == "team" else _client_spec(spec)
        proj_view = {"spec": shown_spec, "note": note,
                     "assumptions": _assumptions(spec, pattern, (pr or {}).get("why") or {}),
                     "redeploy_or_reduce": COPY["redeploy_or_reduce"]}
        for sc in proj.SCENARIOS:
            proj_view[sc] = results[sc] if who == "team" else _client_result(results[sc])
        if who == "client":
            proj_view["assumptions"] = [a for a in proj_view["assumptions"] if a["lever_id"] != "months"]
        out["projection"] = proj_view
    if who == "team":
        out.update({"status": sol["status"], "status_label": STATUS_LABEL.get(sol["status"], sol["status"]),
                    "pattern_id": sol["pattern_id"], "left_out_reason": sol["left_out_reason"],
                    "build_check": None if bc is None else {
                        "build_check_id": bc["id"], "status": bc["status"], "answer": bc["answer"],
                        "opened_at": bc["opened_at"].isoformat(),
                        "wait_until": bc["wait_until"].isoformat() if bc["wait_until"] else None,
                        "answered_at": bc["answered_at"].isoformat() if bc["answered_at"] else None,
                        "estimate": None if bc["answer"] != "yes" else {
                            "weeks_low": bc["weeks_low"], "weeks_high": bc["weeks_high"],
                            "cost_low": fmt(bc["cost_low"], "money", currency=bc["currency"]),
                            "cost_high": fmt(bc["cost_high"], "money", currency=bc["currency"]),
                            "running_monthly": fmt(bc["running_monthly"], "money", currency=bc["currency"])}}})
    else:
        out["client"] = {"country": job["country"]}
    return out
