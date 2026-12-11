"""Load and lint `registry/metrics.yaml` (04-PIPELINE.md §10.2, §10.2a; 06 U-CMPT-03).

    reg = load_metrics()            # raises RegistryError listing every problem
    reg.order                       # metric ids, dependencies first
    reg.metrics["revenue_invoiced"].ast
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pg.compute.formula import FormulaError, metric_refs, parse, parse_rows, walk
from pg.core.registry import load_yaml
from pg.labels.registry import LabelsRegistry, load_labels

TYPES_SCALE = {"money": 6, "ratio": 10, "pct": 10, "per_unit": 10, "count": 0, "days": 10,   # days: v13
               "quantity": 6}   # quantity: contract v25
FIELDS = {"doc_type", "category", "direction", "party_key", "facility_type", "matched", "month", "account_class",
          "payee_kind", "facility_id", "segment", "section", "age_band", "past_terms"}   # past_terms: v35   # age_band: v34   # payee_kind: v19; facility_id: v21; segment: v23;
#                                                                     section: v30/v31
FLAGS = {"label_flag:operating", "label_flag:variable", "label_flag:sensitive"}
VALUES = {
    "doc_type": {"bank", "sales", "lender", "tb", "ledger", "gl", "purchase", "card",   # tb: v5; ledger, gl: v6;
                 "pl", "bs",                                     # purchase: v10; card: v29; pl: v30; bs: v31
                 "fs", "payment", "payroll", "ageing"},           # v34; `gov` and `sefa` rows are records only:
                                                                  # no formula may select them
    "section": {"income", "cogs", "expenses", "other_income", "other_expenses",   # contract v30 (04 §6.3 P&L)
                "assets", "liabilities", "equity", "",                           # contract v31 (04 §6.3 BS)
                "balance_sheet", "income_statement", "cash_flow"},               # v34 financial_statements
    "direction": {"in", "out"},
    "matched": {"invoice", "none"},
    "facility_type": {"none", "line_of_credit", "term_loan", "packing_credit"},
    "payee_kind": {"person", "not_person", "unconfirmed", "n/a"},   # contract v19
    "past_terms": {"yes", "no"},                                    # contract v35
}
AGG_FIELDS = {"count_distinct": {"invoice_no", "party_key", "record_id", "date"},   # date: v35
              "sum_of": {"units", "overtime"},                                       # overtime: v35
              "top_sum": {"party_key", "category"},
              "top_net_sum": {"party_key", "category"}}
GROUP_BY = {"category", "party_key", "month", "facility_id", "segment"}   # facility_id: v21; segment: v23
DOC_KINDS = {"bank_statement", "sales_register", "lender_statement", "account_ledger", "general_ledger",
             "trial_balance", "purchase_register", "payroll_register",
             "profit_and_loss", "balance_sheet",   # contract v30, v31
             "financial_statements", "payment_register", "ageing"}   # v34 (not government_tables, sefa)


# Owner decision 2026-11-14 (audited statements vs P&L / balance sheet): no formula may read audited-statement rows
# together with P&L or balance-sheet rows, directly or through a metric it refers to, so the same year is never counted
# twice; both stay separate figures. Combined access needs the owner's explicit approval and a contract/registry change.
APART = ("fs", {"pl", "bs"})
APART_KINDS = ("financial_statements", {"profit_and_loss", "balance_sheet"})
# contract v36 (owner 2026-11-14, B1): the money totals printed_total() may read (04 §6.3; eps are per share, not money)
PRINTED_TOTALS = {"total_assets", "total_liabilities", "total_equity", "revenue", "net_income", "cash_beginning",
                  "cash_ending", "net_cash_operating", "net_cash_investing", "net_cash_financing"}


def _doc_types(cond: dict | None) -> set[str]:
    """The `doc_type` values a row condition can select; a condition that does not pin it selects every type."""
    every = set(VALUES["doc_type"])
    if cond is None:
        return every
    op = cond["op"]
    if op == "and":
        out = every
        for a in cond["args"]:
            out = out & _doc_types(a)
        return out
    if op == "or":
        return set().union(*(_doc_types(a) for a in cond["args"]))
    if op == "eq" and cond["field"] == "doc_type":
        return {cond["value"]}
    if op == "in" and cond["field"] == "doc_type":
        return set(cond["values"])
    if op == "ne" and cond["field"] == "doc_type":
        return every - {cond["value"]}
    return every   # another field, or `not`: no narrowing of the type


def _reads(ast: dict, rows: dict | None = None) -> set[str]:
    """The record types a formula's own row selections can read (within a table's `rows`, when given)."""
    base = _doc_types(rows) if rows is not None else set(VALUES["doc_type"])
    printed = {"fs"} if any(n["op"] == "func" and n["fn"] == "printed_total" for n in walk(ast)) else set()   # v36
    return printed.union(*(base & _doc_types(n.get("where")) for n in walk(ast) if n["op"] == "agg"))


def _apart_problem(where: str, reads: set[str]) -> str | None:
    if APART[0] in reads and APART[1] & reads:
        return (f"{where}: reads audited-statement rows ({APART[0]}) together with "
                f"{sorted(APART[1] & reads)} rows; never allowed without the owner's approval (owner, 2026-11-14)")
    return None


# kinds whose records run through a period (key numbers; owner, 2026-11-24)
WHOLE_PERIOD_KINDS = {"bank_statement", "sales_register", "profit_and_loss"}


class RegistryError(ValueError):
    def __init__(self, problems: list[str]) -> None:
        super().__init__("metrics.yaml has problems:\n  " + "\n  ".join(problems))
        self.problems = problems


@dataclass
class MetricDef:
    id: str
    type: str
    scale: int
    formula: str
    ast: dict[str, Any]
    sources_required: list[str]
    base: str | None
    tax_basis: str
    raw: dict[str, Any]


@dataclass
class ColumnDef:
    id: str
    type: str
    scale: int
    formula: str
    ast: dict[str, Any]


@dataclass
class TableDef:
    id: str
    group_by: str
    rows: str
    rows_ast: dict[str, Any]
    columns: list[ColumnDef]
    share_of: str | None
    sort: list[dict[str, str]]
    limit: int | None


@dataclass
class MetricRegistry:
    status: str
    metrics: dict[str, MetricDef]
    tables: dict[str, TableDef]
    order: list[str]
    needed: list[str] = field(default_factory=list)
    # another name -> the metric or table id it means (owner, 2026-10-24: one meaning, one id, 09 §4.3)
    aliases: dict[str, str] = field(default_factory=dict)
    # 04 tables built by shared code from agreed figures (id -> {built_by, built_from, definition}; audit fix 3)
    shared_tables: dict[str, dict] = field(default_factory=dict)
    # 04 tables computed by both engines as contract payload sections (id -> {section, contract, definition}; part 4.4)
    engine_tables: dict[str, dict] = field(default_factory=dict)


def _check_cond(node: dict, where: str, labels: LabelsRegistry, problems: list[str]) -> None:
    for n in walk(node):
        if n["op"] in ("eq", "ne", "in"):
            f = n["field"]
            values = n["values"] if n["op"] == "in" else [n["value"]]
            if f in FLAGS:
                bad = [v for v in values if v not in ("yes", "no")]
            elif f == "category":
                bad = [v for v in values if v not in labels.categories]
            elif f == "account_class":   # contract v5: the class list of labels.yaml, or unclassified
                bad = [v for v in values if v not in labels.account_classes and v != "unclassified"]
            elif f in VALUES:
                bad = [v for v in values if v not in VALUES[f]]
            elif f in FIELDS:
                bad = []
            else:
                problems.append(f"{where}: unknown field {f!r}")
                continue
            if bad:
                problems.append(f"{where}: unknown value(s) {bad} for field {f!r}")


def _check_ast(ast: dict, where: str, known: set[str], labels: LabelsRegistry, problems: list[str]) -> None:
    for n in walk(ast):
        if n["op"] == "func" and n["fn"] == "printed_total":     # contract v36
            if n["control"] not in PRINTED_TOTALS:
                problems.append(f"{where}: printed_total() cannot read {n['control']!r}")
            if where.startswith("table "):
                problems.append(f"{where}: printed_total() is a whole-file figure, never a table cell")
        if n["op"] == "metric":
            if n["id"] not in known:
                problems.append(f"{where}: unknown metric {n['id']!r}")
            if n["period"] not in (None, "PREV"):
                problems.append(f"{where}: only @PREV is supported for now, got @{n['period']}")
        elif n["op"] == "func" and n["fn"] == "whole_period_days" and n["kind"] not in WHOLE_PERIOD_KINDS:
            problems.append(f"{where}: whole_period_days cannot use {n['kind']!r}")
        elif n["op"] == "agg":
            if n["fn"] in AGG_FIELDS and n["field"] not in AGG_FIELDS[n["fn"]]:
                problems.append(f"{where}: {n['fn']} cannot use field {n['field']!r}")
            _check_cond(n["where"], where, labels, problems)


def _definition_lint(m: dict, ast: dict, problems: list[str]) -> None:
    """Names must match what is summed (R-038, N13, E2E C3). A few hard checks, not a full proof."""
    mid, name = m["id"], m["display_name"].lower()
    # 04 §10.2: each metric definition has these (owner 2026-10-27: the loader refuses one that lacks any); the pack's
    # `unit` is this registry's `type` (deviation recorded in PROGRESS)
    for field in ("display_name", "definition", "includes", "excludes", "if_missing", "polarity"):
        if not str(m.get(field) or "").strip():
            problems.append(f"{mid}: 04 §10.2 needs a non-empty {field!r}")
    if "sources_required" not in m:
        problems.append(f"{mid}: 04 §10.2 needs 'sources_required' (an empty list when none)")
    refs = metric_refs(ast)
    if ("debt" in mid or "debt" in name) and {"financing_in", "financing_out"} & refs:
        problems.append(f"{mid}: a 'debt' metric may not be worked out from drawn minus repaid (R-038)")
    if mid == "debt_outstanding" and "lender_statement" not in m.get("sources_required", []):
        problems.append("debt_outstanding: must require a lender statement")
    if mid == "customer_collections":
        clauses = [n for n in walk(ast) if n["op"] == "eq" and n["field"] == "matched"]
        if not any(c["value"] == "invoice" for c in clauses):
            problems.append("customer_collections: must count only receipts matched to invoices (R-039)")
    if m["type"] in ("ratio", "pct", "per_unit"):
        base = m.get("base")
        if not base:
            problems.append(f"{mid}: a ratio must name its base metric (E2E C3)")
        elif not (ast["op"] == "func" and ast["fn"] in ("ratio", "cover_ratio")
                  and ast["args"][1] == {"op": "metric", "id": base, "key": None, "period": None}):
            problems.append(f"{mid}: formula must be ratio(<numerator>, metric({base})) or cover_ratio(...) (v11)")


def load_metrics(directory: Path | None = None, labels: LabelsRegistry | None = None) -> MetricRegistry:
    raw = load_yaml("metrics.yaml", directory)
    labels = labels or load_labels(directory)
    problems: list[str] = []
    metrics: dict[str, MetricDef] = {}
    ids = [m["id"] for m in raw["metrics"]]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        problems.append(f"duplicate metric ids {sorted(dupes)}")
    known = set(ids)
    for m in raw["metrics"]:
        mid = m["id"]
        for key in ("display_name", "definition", "includes", "excludes", "sources_required", "if_missing",
                    "polarity", "type", "formula", "display"):
            if key not in m:
                problems.append(f"{mid}: missing field {key!r}")
        if m.get("type") not in TYPES_SCALE:
            problems.append(f"{mid}: unknown type {m.get('type')!r}")
            continue
        bad_kinds = [k for k in m.get("sources_required", []) if k not in DOC_KINDS]
        if bad_kinds:
            problems.append(f"{mid}: unknown source kinds {bad_kinds}")
        try:
            ast = parse(m["formula"])
        except FormulaError as e:
            problems.append(f"{mid}: {e}")
            continue
        _check_ast(ast, mid, known, labels, problems)
        _definition_lint(m, ast, problems)
        metrics[mid] = MetricDef(mid, m["type"], TYPES_SCALE[m["type"]], m["formula"], ast,
                                 list(m.get("sources_required", [])), m.get("base"),
                                 m.get("tax_basis", "not_applicable"), m)

    # one tax basis per ratio (E2E C3)
    for md in metrics.values():
        if md.base and md.base in metrics:
            num_refs = metric_refs(md.ast["args"][0])
            bases = {metrics[r].tax_basis for r in num_refs | {md.base} if r in metrics} - {"not_applicable"}
            if len(bases) > 1:
                problems.append(f"{md.id}: numerator and base are on different tax bases {sorted(bases)}")

    # dependency order, refusing cycles
    order: list[str] = []
    state: dict[str, int] = {}

    def visit(mid: str, chain: list[str]) -> None:
        if state.get(mid) == 2:
            return
        if state.get(mid) == 1:
            problems.append(f"cycle: {' -> '.join(chain + [mid])}")
            return
        state[mid] = 1
        for ref in sorted(metric_refs(metrics[mid].ast)):
            if ref in metrics:
                visit(ref, chain + [mid])
        state[mid] = 2
        order.append(mid)

    for mid in sorted(metrics):
        visit(mid, [])

    # owner 2026-11-14: audited statements never read together with a P&L or balance sheet (through references too)
    reads: dict[str, set[str]] = {}
    for mid in order:
        md = metrics[mid]
        reads[mid] = _reads(md.ast).union(*(reads.get(r, set()) for r in metric_refs(md.ast)))
        problem = _apart_problem(mid, reads[mid])
        if problem:
            problems.append(problem)
        kinds = set(md.sources_required)
        if APART_KINDS[0] in kinds and APART_KINDS[1] & kinds:
            problems.append(f"{mid}: sources_required names financial_statements together with "
                            f"{sorted(APART_KINDS[1] & kinds)}; never allowed without the owner's approval")

    tables: dict[str, TableDef] = {}
    for t in raw.get("tables", []):
        tid = t["id"]
        if t["group_by"] not in GROUP_BY:
            problems.append(f"table {tid}: cannot group by {t['group_by']!r}")
        try:
            rows_ast = parse_rows(t["rows"])
            _check_cond(rows_ast, f"table {tid}", labels, problems)
        except FormulaError as e:
            problems.append(f"table {tid}: {e}")
            continue
        cols = []
        for c in t["columns"]:
            try:
                cast = parse(c["formula"])
            except FormulaError as e:
                problems.append(f"table {tid}.{c['id']}: {e}")
                continue
            _check_ast(cast, f"table {tid}.{c['id']}", known, labels, problems)
            if c["type"] not in TYPES_SCALE:
                problems.append(f"table {tid}.{c['id']}: unknown type {c['type']!r}")
                continue
            problem = _apart_problem(f"table {tid}.{c['id']}", _reads(cast, rows_ast).union(
                *(reads.get(r, set()) for r in metric_refs(cast))))
            if problem:
                problems.append(problem)
            cols.append(ColumnDef(c["id"], c["type"], TYPES_SCALE[c["type"]], c["formula"], cast))
        share_of = None if t.get("share_of") in (None, "null") else t["share_of"]
        if share_of and share_of not in {c.id for c in cols}:
            problems.append(f"table {tid}: share_of {share_of!r} is not a column")
        limit = None if t.get("limit") in (None, "null") else int(t["limit"])
        tables[tid] = TableDef(tid, t["group_by"], t["rows"], rows_ast, cols, share_of, list(t["sort"]), limit)

    shared = {t["id"]: t for t in (raw.get("shared_tables") or [])}
    engine_tables = {t["id"]: t for t in (raw.get("engine_tables") or [])}
    for eid in engine_tables:
        if eid in metrics or eid in tables or eid in shared:
            problems.append(f"engine table {eid!r} is also a metric, table or shared table id")
    for sid, t in shared.items():
        if sid in metrics or sid in tables:
            problems.append(f"shared table {sid!r} is also a metric or table id")
        for src in t.get("built_from", []):
            if src not in metrics and src not in tables and src not in engine_tables:
                problems.append(f"shared table {sid!r} is built from {src!r}, which is not a metric or table")
    aliases = {str(k): str(v) for k, v in (raw.get("aliases") or {}).items()}
    for name, target in aliases.items():
        if name in metrics or name in tables:
            problems.append(f"alias {name!r} is also a metric or table id")
        if name in shared:
            problems.append(f"alias {name!r} is also a shared table id")
        if target not in metrics and target not in tables and target not in shared:
            problems.append(f"alias {name!r} names {target!r}, which is not a metric or table")
    if problems:
        raise RegistryError(problems)
    needed = [n["id"] for n in raw.get("metrics_needed", [])]
    return MetricRegistry(raw["status"], metrics, tables, order, needed, aliases, shared, engine_tables)
