"""The quarterly comparison across two jobs, as step 10 runs it on a re-check job (change request A3, A-6; add-on F-11).

    from pg.rediagnosis.run import compare_jobs, record_definitions
    outcome = compare_jobs(conn, job_id)        # None for a job that re-checks nothing

What it reads, and only this (H-6): the earlier job's APPROVED locked model (the version its sign-off approved) and
this job's current locked model, each opened from storage and refused unless it matches its fingerprint. Raw files
are never read (they are kept 12 months; the locked numbers 7 years).

What it does:
  1. builds each figure's basis (H-1): the metric's own definition fingerprint (efm_definitions; or the whole registry
     when both models were built on the same one), period grain, currency, entity set, FY start, category mapping;
  2. works out the pairs: last quarter of the earlier model → the next quarter in this one ("quarter"); the newest
     quarter against the same quarter a year before when either model holds it ("year_on_year", H-12); each month of
     the newest quarter against the month before it from the month-wise table ("month");
  3. H-2: a period with a month not covered by this job's proven records is not compared;
  4. compares on both engines (H-5, H-7, H-8), lists restatements (H-3) and balance carry-overs (H-4);
  5. writes rediag_diffs and rediag_restatements for this model version (earlier rows of an older version are removed).

The outcome says what step 10's gate does: pass, wait for a person (a restatement to confirm), or stop (a check broke).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from functools import lru_cache
from typing import Any

import yaml

from pg.core.periods import Calendar, fy_id, fy_start_year
from pg.rediagnosis import compare as C
from pg.rediagnosis.compare_sql import EnginesDiffer, both_engines, carry_overs_both_engines

GATE_CHECKS = ("XF-6", "H-2", "H-3", "H-4", "H-5")


@dataclass
class Outcome:
    status: str                                   # passed | waiting_person | failed
    checks: list[dict] = field(default_factory=list)
    note: str = ""
    rows: int = 0
    restatements: list[dict] = field(default_factory=list)
    broken_balances: list[dict] = field(default_factory=list)


# ---------------------------------------------------------------- registry -------------------------------------------

@lru_cache(maxsize=4)
def _registry(directory: str | None = None) -> tuple[str, dict[str, dict], str]:
    """(registry fingerprint, metric id -> its raw entry, labels.yaml fingerprint) of the registry on disk."""
    from pathlib import Path

    from pg.core.registry import REGISTRY_DIR, metric_registry_sha

    d = Path(directory) if directory else REGISTRY_DIR
    raw = yaml.safe_load((d / "metrics.yaml").read_text("utf-8"))
    metrics = {m["id"]: m for m in raw.get("metrics") or [] if isinstance(m, dict) and "id" in m}
    for t in raw.get("tables") or []:
        if isinstance(t, dict) and "id" in t:
            metrics.setdefault(t["id"], t)
    labels = hashlib.sha256((d / "labels.yaml").read_bytes()).hexdigest()
    return metric_registry_sha(d), metrics, labels


def _sha(entry: dict) -> str:
    return hashlib.sha256(json.dumps(entry, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def polarity_of(metric_id: str) -> str | None:
    entry = _registry()[1].get(metric_id) or {}
    return entry.get("polarity")


def _model_registry_sha(doc: dict) -> str:
    return str((doc.get("built_from") or {}).get("registry") or "").rpartition(":")[2]


def record_definitions(conn, efm_version_id: str, client_id: str, doc: dict) -> int:
    """Store each metric's definition fingerprint for a locked version, while the registry on disk is the one the
    model was built with. Returns the rows written (0 when the registry has moved on: nothing is guessed)."""
    reg_sha, metrics, labels = _registry()
    if _model_registry_sha(doc) != reg_sha:
        return 0
    ids = sorted({m["id"] for m in doc.get("metrics") or []} | set((doc.get("tables") or {}).keys()))
    n = 0
    for mid in ids:
        if mid in metrics:
            n += conn.execute(
                """INSERT INTO efm_definitions (efm_version_id, client_id, metric_id, definition_sha, mapping_sha)
                   VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING""",
                (efm_version_id, client_id, mid, _sha(metrics[mid]), labels)).rowcount
    return n


def _definitions(conn, efm_version_id: str) -> dict[str, tuple[str, str]]:
    return {r[0]: (r[1], r[2]) for r in conn.execute(
        "SELECT metric_id, definition_sha, mapping_sha FROM efm_definitions WHERE efm_version_id = %s",
        (efm_version_id,)).fetchall()}


# ---------------------------------------------------------------- the two locked models ------------------------------

@dataclass
class Model:
    efm_version_id: str
    sha256: bytes
    doc: dict
    defs: dict[str, tuple[str, str]]


def _open(conn, efm_id: str) -> Model:
    from pg.analysis.input_gate import contract
    from pg.analysis.input_gate.evidence import _read
    from pg.core.errors import TivorError

    row = conn.execute("SELECT r2_key, client_id::text, sha256 FROM efm_versions WHERE id = %s", (efm_id,)).fetchone()
    raw, error = _read(row[0], conn, row[1])
    if raw is None:
        raise TivorError("invalid", "INPUTS_NOT_READY", f"The locked numbers could not be read ({error}).",
                         "Tell an admin: the stored model file is missing.")
    doc = json.loads(raw)
    if contract.model_sha256(doc) != bytes(row[2]).hex():          # H-6: the fingerprint, checked at reading
        raise TivorError("changed", "MODEL_CHANGED", "The stored locked numbers do not match their fingerprint.",
                         "Tell an admin; nothing is compared with them.")
    return Model(efm_id, bytes(row[2]), doc, _definitions(conn, efm_id))


def approved_model_id(conn, job_id: str) -> str | None:
    """The locked version the job's sign-off approved (its newest approval), else its current version."""
    row = conn.execute(
        """SELECT e.id::text FROM approvals a JOIN efm_versions e ON e.job_id = a.job_id AND e.sha256 = a.efm_sha256
            WHERE a.job_id = %s AND a.decision = 'approved' ORDER BY a.created_at DESC LIMIT 1""", (job_id,)).fetchone()
    if row:
        return row[0]
    row = conn.execute("SELECT current_efm_id::text FROM jobs WHERE id = %s", (job_id,)).fetchone()
    return row[0] if row and row[0] else None


# ---------------------------------------------------------------- figures --------------------------------------------

@dataclass(frozen=True)
class Client:
    client_id: str
    country: str
    fy_start_month: int
    currency: str

    @property
    def cal(self) -> Calendar:
        return Calendar(self.country, self.fy_start_month)


def _parse(client: Client, pid: str):
    from pg.analysis.input_gate.contract import parse_period
    return parse_period(pid, country=client.country, fy_start_month=client.fy_start_month)


def _display(unit: str, value: str | None, currency: str) -> str | None:
    if value is None:
        return None
    from pg.analysis.three_year_comparison import _display_value
    return _display_value(unit, Decimal(value), currency)


def _basis(model: Model, other: Model, metric_id: str, grain: str, client: Client) -> C.Basis:
    same_registry = _model_registry_sha(model.doc) == _model_registry_sha(other.doc) and _model_registry_sha(model.doc)
    if same_registry:
        definition = mapping = f"registry:{_model_registry_sha(model.doc)}"
    elif metric_id in model.defs:
        definition, mapping = model.defs[metric_id]
    else:                                          # unknown: never equal to anything, so never compared (H-1)
        definition = mapping = f"unknown:{model.efm_version_id}"
    return C.Basis(definition, grain, model.doc.get("currency"), 0, (client.client_id,), client.fy_start_month,
                   mapping)


def figures(model: Model, other: Model, client: Client) -> list[C.Figure]:
    out = []
    for m in model.doc.get("metrics") or []:
        p = _parse(client, m["period"])
        if p is None or p.kind not in ("quarter", "year"):
            continue
        unit = m.get("type") or "table"
        value = m.get("value") if m.get("status") != "not_measurable" else None
        tag = m.get("tag") or "V"
        out.append(C.Figure(m["id"], m["period"], value, unit, _display(unit, value, client.currency), tag,
                            _basis(model, other, m["id"], p.kind, client)))
    return out


def _month_key(k: Any) -> str | None:
    s = str(k or "")
    s = s[1:] if s.startswith("M") else s
    return f"M{s[:7]}" if len(s) >= 7 and s[4] == "-" else None


def month_figures(model: Model, other: Model, client: Client) -> list[C.Figure]:
    """Monthly figures from the model's month-wise table (dated records only, so months exist only where they do)."""
    out: dict[tuple[str, str], C.Figure] = {}
    table = ((model.doc.get("tables") or {}).get("month_wise") or {})
    for _period, rows in sorted(table.items()):
        for r in rows or []:
            month = _month_key(r.get("key"))
            if month is None:
                continue
            for col, value in r.items():
                if col in ("key", "share") or col.startswith("_"):
                    continue
                v = None if value is None else f"{Decimal(str(value)):f}"
                out[(col, month)] = C.Figure(col, month, v, "money", _display("money", v, client.currency), "V",
                                             _basis(model, other, "month_wise", "month", client))
    return list(out.values())


def quarter_ids(client: Client, doc: dict) -> list[tuple[date, str]]:
    qs = []
    for pid in doc.get("periods") or []:
        p = _parse(client, pid)
        if p is not None and p.kind == "quarter":
            qs.append((p.start, pid))
    return sorted(qs)


def quarter_id(client: Client, start: date) -> str:
    cal = client.cal
    sy = fy_start_year(cal, start)
    n = ((start.year * 12 + start.month - 1) - (sy * 12 + cal.fy_start_month - 1)) // 3 + 1
    return f"{fy_id(cal, sy)}Q{n}"


def _plus_months(d: date, n: int) -> date:
    t = d.year * 12 + d.month - 1 + n
    return date(t // 12, t % 12 + 1, 1)


def pairs(client: Client, before: Model, after: Model) -> list[tuple[str, str, str]]:
    out = []
    qb, qa = quarter_ids(client, before.doc), quarter_ids(client, after.doc)
    if qb and qa:
        last_before = qb[-1][0]
        nxt = quarter_id(client, _plus_months(last_before, 3))
        if nxt in {p for _, p in qa}:
            out.append(("quarter", qb[-1][1], nxt))
        newest_start, newest = qa[-1]
        year_before = quarter_id(client, _plus_months(newest_start, -12))
        if year_before in {p for _, p in qb} | {p for _, p in qa}:
            out.append(("year_on_year", year_before, newest))
    return out


def month_pairs(client: Client, after: Model, months: list[C.Figure]) -> list[tuple[str, str, str]]:
    qa = quarter_ids(client, after.doc)
    if not qa:
        return []
    start = qa[-1][0]
    have = {f.period for f in months}
    out = []
    for i in range(3):
        cur = f"M{_plus_months(start, i):%Y-%m}"
        prev = f"M{_plus_months(start, i - 1):%Y-%m}"
        if cur in have and prev in have:
            out.append(("month", prev, cur))
    return out


# ---------------------------------------------------------------- coverage (H-2) ---------------------------------------

def _covered(conn, job_id: str) -> list[tuple[date, date]]:
    return [(r[0], r[1]) for r in conn.execute(
        """SELECT period_from, period_to FROM files WHERE job_id = %s AND status NOT IN ('excluded','cannot_read',
           'accepted_not_read','unknown') AND period_from IS NOT NULL AND period_to IS NOT NULL""", (job_id,))]


def _with_gaps(figs: list[C.Figure], client: Client, covered) -> list[C.Figure]:
    from dataclasses import replace
    out = []
    for f in figs:
        p = _parse(client, f.period)
        gaps = C.missing_months(p.start, p.end, covered) if p is not None and p.start and covered else ()
        if p is not None and p.start and not covered:
            gaps = ("every month",)
        out.append(replace(f, missing_months=gaps) if gaps else f)
    return out


# ---------------------------------------------------------------- balances (H-4) ---------------------------------------

def _account_table(doc: dict, quarter: str) -> dict | None:
    block = ((doc.get("tables") or {}).get("account_balances") or {}).get(quarter)
    return block if isinstance(block, dict) else None


def per_account(before: Model, after: Model, quarter_pair) -> bool:
    """True when both locked models hold step 8's per-account balances for the pair (models locked before
    2026-12-02 do not; for them H-4 can only check totals, and says so)."""
    if quarter_pair is None:
        return False
    _, q_before, q_after = quarter_pair
    return _account_table(before.doc, q_before) is not None and _account_table(after.doc, q_after) is not None


def carry_overs(client: Client, before: Model, after: Model, quarter_pair) -> list[C.CarryOver]:
    """H-4: every bank and loan account's closing balance last quarter against its opening balance this quarter.

    Per account when both models hold step 8's `account_balances` table: bank accounts chain by exact balance
    (C.chain_bank_accounts: they have no identifier that survives between jobs), loans by their printed facility
    reference; an account on one side only is broken unless its balance is zero. Otherwise (an earlier model locked
    before the table existed) the totals: closing_cash against opening_cash, and debt outstanding at last quarter's
    end in both models."""
    if quarter_pair is None:
        return []
    _, q_before, q_after = quarter_pair
    if per_account(before, after, quarter_pair):
        tb, ta = _account_table(before.doc, q_before), _account_table(after.doc, q_after)
        out = C.chain_bank_accounts(
            [(b["account"], b["closing"]) for b in tb.get("bank") or [] if b.get("closing") is not None],
            [(a["account"], a["opening"]) for a in ta.get("bank") or [] if a.get("opening") is not None])
        lb = {x["facility"]: x.get("closing") for x in tb.get("loan") or []}
        la = {x["facility"]: x.get("opening") for x in ta.get("loan") or []}
        for ref in sorted(set(lb) | set(la)):
            closing, opening = lb.get(ref), la.get(ref)
            if closing is None and opening is None:
                continue                          # no balance either side (no statement): debt is not measured
            if (closing is None and C._dec(opening).is_zero()) or (opening is None and C._dec(closing).is_zero()):
                continue                          # repaid last quarter, or a facility not drawn yet
            out.append(C.CarryOver(f"loan {ref}", closing, opening))
        return out
    get = lambda doc, mid, per: next((m.get("value") for m in doc.get("metrics") or []      # noqa: E731
                                      if m["id"] == mid and m["period"] == per and m.get("value") is not None), None)
    out = []
    closing, opening = get(before.doc, "closing_cash", q_before), get(after.doc, "opening_cash", q_after)
    if closing is not None and opening is not None:
        out.append(C.CarryOver("all bank accounts (cash)", closing, opening))
    debt_b, debt_a = get(before.doc, "debt_outstanding", q_before), get(after.doc, "debt_outstanding", q_before)
    if debt_b is not None and debt_a is not None:
        out.append(C.CarryOver("all loan accounts (debt outstanding)", debt_b, debt_a))
    return out


# ---------------------------------------------------------------- the run ---------------------------------------------

def _write(conn, job: dict, baseline_id: str, before: Model, after: Model, rows, restated, figs_b, figs_a) -> None:
    conn.execute("DELETE FROM rediag_diffs WHERE job_id = %s", (job["id"],))
    conn.execute("DELETE FROM rediag_restatements WHERE job_id = %s AND confirmed_by IS NULL", (job["id"],))
    for r in rows:
        conn.execute(
            """INSERT INTO rediag_diffs (client_id, job_id, baseline_job_id, efm_sha256_before, efm_sha256_after,
                   metric_id, view, period_before, period_after, value_before, value_after, display_before,
                   display_after, tag_before, tag_after, basis_before, basis_after, comparable, not_comparable_reason,
                   change_kind, change_dec, pct_change, pct_note, direction, wording, engines_equal, rule_version)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s,%s,%s,%s,%s,%s,%s,%s,true,%s)""",
            (job["client_id"], job["id"], baseline_id, before.sha256, after.sha256, r.metric_id, r.view,
             r.period_before, r.period_after, r.value_before if r.comparable else _num(r.value_before),
             r.value_after if r.comparable else _num(r.value_after), r.display_before, r.display_after,
             r.tag_before if r.tag_before in ("V", "D") else None, r.tag_after if r.tag_after in ("V", "D") else None,
             json.dumps(r.basis_before), json.dumps(r.basis_after), r.comparable, r.not_comparable_reason,
             r.change_kind, r.change_dec, r.pct_change, r.pct_note, r.direction, r.wording, r.rule_version))
    src_b = {(f.metric_id, f.period): f for f in figs_b}
    for s in restated:
        conn.execute(
            """INSERT INTO rediag_restatements (client_id, job_id, baseline_job_id, metric_id, period, value_before,
                                                value_after, source_before, source_after)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb) ON CONFLICT (job_id, metric_id, period) DO NOTHING""",
            (job["client_id"], job["id"], baseline_id, s.metric_id, s.period, s.value_before, s.value_after,
             json.dumps({"job_id": baseline_id, "efm_sha256": before.sha256.hex(),
                         "tag": src_b.get((s.metric_id, s.period)) and src_b[(s.metric_id, s.period)].tag}),
             json.dumps({"job_id": job["id"], "efm_sha256": after.sha256.hex()})))


def _broken_text(b: C.CarryOver) -> str:
    if b.closing_before is None:
        return f"{b.account}: opening {b.opening_after}, no closing balance last quarter"
    if b.opening_after is None:
        return f"{b.account}: closing {b.closing_before} last quarter, no opening balance this quarter"
    return f"{b.account}: closing {b.closing_before}, opening {b.opening_after}, difference {b.difference}"


def _h4_note(balances, broken, by_account: bool) -> str:
    if broken:
        return "; ".join(_broken_text(b) for b in broken)
    if by_account:
        return f"every account carries over exactly ({len(balances)} account(s))"
    return ("balances carry over exactly (totals only: last quarter's locked numbers hold no per-account balances)"
            if balances else "no balance to carry over")


def _num(v: str | None) -> str | None:
    try:
        Decimal(v)                                 # numeric(38,10) column: keep only exact decimals
        return v
    except Exception:
        return None


def compare_jobs(conn, job_id: str) -> Outcome | None:
    from pg.core.errors import TivorError

    job = conn.execute("""SELECT j.id::text, j.client_id::text, j.recheck_of_job_id::text, j.current_efm_id::text,
                                 c.country::text, c.fy_start_month, c.currency
                            FROM jobs j JOIN clients c ON c.id = j.client_id WHERE j.id = %s""", (job_id,)).fetchone()
    if job is None or job[2] is None:
        return None
    jd = {"id": job[0], "client_id": job[1]}
    baseline_id, client = job[2], Client(job[1], job[4], int(job[5]), job[6])
    before_id = approved_model_id(conn, baseline_id)
    if before_id is None or job[3] is None:
        return Outcome("failed", [{"check_id": "XF-6", "pass": False, "note": "a locked model is missing"}],
                       "The earlier job or this job has no locked numbers to compare.")
    try:
        before, after = _open(conn, before_id), _open(conn, job[3])
    except TivorError as e:
        return Outcome("failed", [{"check_id": "H-6", "pass": False, "note": e.message}], e.message)
    record_definitions(conn, after.efm_version_id, client.client_id, after.doc)
    covered = _covered(conn, job_id)
    figs_b = figures(before, after, client)
    figs_a = _with_gaps(figures(after, before, client), client, covered)
    months_b, months_a = month_figures(before, after, client), month_figures(after, before, client)
    q_pairs = pairs(client, before, after)
    m_pairs = month_pairs(client, after, months_a)
    pol = {f.metric_id: polarity_of(f.metric_id) for f in figs_b + months_a}
    fill = [f for f in figs_a if f.period in {p[1] for p in q_pairs}]   # a year-ago quarter only this job holds
    try:
        main = C.compare_sets(fill + figs_b, figs_a, q_pairs,     # last quarter's locked figures win (H-6)
                              pol, country=client.country, fy_start_month=client.fy_start_month)
        months = C.compare_sets(months_b + months_a, months_a, m_pairs, pol, country=client.country,
                                fy_start_month=client.fy_start_month)
        rows = both_engines(main.rows + months.rows)
        q_pair = next((p for p in q_pairs if p[0] == "quarter"), None)
        balances = carry_overs(client, before, after, q_pair)
        broken = carry_overs_both_engines(balances)
        by_account = per_account(before, after, q_pair)
    except (C.ShiftedPeriod, EnginesDiffer, ValueError) as e:
        check = "H-5" if isinstance(e, EnginesDiffer) else "XF-6"
        return Outcome("failed", [{"check_id": check, "pass": False, "note": str(e)}], str(e))
    restated = C.restatements(figs_b, figs_a)
    _write(conn, jd, baseline_id, before, after, rows, restated, figs_b, figs_a)
    try:                                           # industry lines (Part B): approved pairings only; never a headline
        from pg.ext.compare import compare_job
        compare_job(conn, job_id)
    except ValueError as e:                        # engines disagree on an outside change, or a broken registry
        return Outcome("failed", [{"check_id": "H-11", "pass": False, "note": str(e)}], str(e))
    xf6 = all(r.basis_before == r.basis_after for r in rows if r.direction in ("improved", "worse"))
    gaps = sum(1 for r in rows if not r.comparable and r.not_comparable_reason and "missing" in r.not_comparable_reason)
    open_restated = conn.execute("SELECT metric_id, period, value_before::text, value_after::text FROM "
                                 "rediag_restatements WHERE job_id = %s AND confirmed_by IS NULL ORDER BY 1, 2",
                                 (job_id,)).fetchall()
    checks = [
        {"check_id": "XF-6", "pass": xf6, "note": f"{len(rows)} rows; every improved or worse pair has the same basis"},
        {"check_id": "H-2", "pass": True, "note": f"{gaps} figure(s) not compared: a month is missing"},
        {"check_id": "H-3", "pass": not open_restated, "note": f"{len(open_restated)} restatement(s) to confirm"},
        {"check_id": "H-4", "pass": not broken, "note": _h4_note(balances, broken, by_account)},
        {"check_id": "H-5", "pass": True, "note": "both engines gave the same numbers"},
    ]
    out = Outcome("passed", checks, rows=len(rows),
                  restatements=[dict(zip(("metric_id", "period", "before", "after"), r)) for r in open_restated],
                  broken_balances=[{"account": b.account, "closing_before": b.closing_before,
                                    "opening_after": b.opening_after, "difference": b.difference} for b in broken])
    if not xf6 or broken:
        out.status, out.note = "failed", checks[3]["note"] if broken else "a compared pair changed basis"
    elif open_restated:
        out.status = "waiting_person"
        out.note = (f"{len(open_restated)} figure(s) of last quarter changed in this quarter's records. "
                    "A person confirms each restatement on the job page before the step goes on.")
    return out
