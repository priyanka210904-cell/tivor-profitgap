"""One figure, last quarter's locked value against this quarter's: like with like only, exact decimals.

    from pg.rediagnosis.compare import Basis, Figure, compare_figure, compare_sets
    row = compare_figure(before, after, polarity="up_good", view="quarter")

The rules (rule version rediagnosis@1; the same arithmetic as Task 3, pg/analysis/three_year_comparison.py):
  H-1  comparable only when the basis (definition version, period grain, currency, scale, entity set, FY start month,
       category mapping version) and the unit are identical; otherwise "not comparable (<reason>)", no direction.
  H-2  a period with a month not covered by proven records is not compared: "not comparable (Sep missing)".
  H-7  change = after − before, exact. Money, count, per-unit: percentage change only when before > 0 and after ≥ 0
       (before = 0: "new"; sign flipped: "changed sign"; before < 0: "negative base"); scale 10, half-even.
       Percentages (margins) move in percentage points, never %; ratios by their difference.
  H-8  the word follows the sign and the metric's polarity. Equal display strings with a non-zero change read
       "about the same", never improved or worse.
  N11  a projection (tag A) is never history: placing one on either side raises ProjectionInHistory (held).
Missing values are never zero. Nothing here reads the database; run.py (slice 2) feeds it locked models.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation, localcontext
from typing import Any, Iterable, Mapping

RULE_VERSION = "rediagnosis@1"
PCT_SCALE = 10
QUANT = Decimal(1).scaleb(-PCT_SCALE)
CHANGE_KIND = {"money": "change", "count": "change", "per_unit": "change", "days": "change", "quantity": "change",
               "pct": "points", "ratio": "difference"}
POLARITIES = {"up_good": 1, "down_good": -1, "up_bad": -1, "neutral": 0}
VIEWS = ("quarter", "month", "year_on_year")
BASIS_FIELDS = ("definition_version", "period_grain", "currency", "scale", "entity_set", "fy_start_month",
                "mapping_version")
REASONS = {   # build/registry-drafts/rediagnosis.yaml not_comparable_reasons (kept equal by a test)
    "definition_version": "definition changed", "period_grain": "period length changed",
    "currency": "currency changed", "scale": "scale changed", "entity_set": "set of companies changed",
    "fy_start_month": "financial year start changed", "mapping_version": "category mapping changed",
    "unit": "unit changed", "missing_months": "{months} missing", "no_value_before": "no value last time",
    "no_value_after": "no value this time", "not_in_before": "not in the last diagnosis",
    "table_metric": "tables are not compared",
    "assumption": "an assumption, not a recorded value",
}
# H-12: metrics whose headline is the same quarter last year, so a normal seasonal dip is not called a decline.
# build/registry-drafts/rediagnosis.yaml `seasonal` (kept equal by a test; default list, owner can change). Kept out of
# metrics.yaml on purpose: a key added to a metric's entry would change its definition fingerprint (H-1).
SEASONAL = ("customer_receipts_total", "money_in", "money_out", "operating_spend", "revenue_invoiced")


def headline_rows(rows: Iterable[Mapping[str, Any]], seasonal: Iterable[str] = SEASONAL) -> list[dict[str, Any]]:
    """H-12: one headline row per metric. A seasonal metric leads with its same-quarter-last-year row when that row
    is comparable; otherwise (and for every other metric) the quarter-on-quarter row leads. The row carries
    `headline_view` and, for a seasonal metric that had to fall back, `headline_note`. Month rows never lead.
    Rows are dicts with at least metric_id, view and comparable (rediag_diffs or view rows)."""
    seasonal = set(seasonal)
    by_metric: dict[str, dict[str, Mapping[str, Any]]] = {}
    for r in rows:
        if r["view"] in ("quarter", "year_on_year"):
            by_metric.setdefault(r["metric_id"], {})[r["view"]] = r
    out = []
    for mid in sorted(by_metric):
        views = by_metric[mid]
        q, y = views.get("quarter"), views.get("year_on_year")
        note = None
        if mid in seasonal and y is not None and y.get("comparable"):
            lead, note = y, HEADLINE_NOTES["seasonal_lead"]
        elif q is not None:
            lead = q
            if mid in seasonal:
                note = HEADLINE_NOTES["seasonal_no_year_on_year"]
        else:
            lead = y
        out.append(dict(lead, headline_view=lead["view"], headline_note=note))
    return out


HEADLINE_NOTES = {   # fixed text (H-9); rediagnosis.yaml `headline_notes`, kept equal by a test
    "seasonal_no_year_on_year": "This figure rises and falls with the seasons; the same quarter last year is not in "
                                "the proven records, so this compares it with the quarter before.",
    "seasonal_lead": "Compared with the same quarter last year, because this figure rises and falls with the seasons.",
}


class ProjectionInHistory(ValueError):
    """A tag-A figure was placed where a recorded value belongs (N11; acceptance test "projection in after")."""


@dataclass(frozen=True)
class Basis:
    """What must be identical for two figures to be compared (H-1)."""
    definition_version: str           # metric_results.formula_version, e.g. "gross_margin_pct@1"
    period_grain: str                 # quarter | month | year
    currency: str | None
    scale: int
    entity_set: tuple[str, ...]       # the companies in the model, sorted
    fy_start_month: int
    mapping_version: str              # category mapping (model built_from.labels)

    def to_dict(self) -> dict[str, Any]:
        return {f: (list(getattr(self, f)) if f == "entity_set" else getattr(self, f)) for f in BASIS_FIELDS}


@dataclass(frozen=True)
class Figure:
    """One locked figure: exact decimal string, its locked display string and tag, its basis and period coverage."""
    metric_id: str
    period: str
    value: str | None
    unit: str                         # money | count | per_unit | pct | ratio | table
    display: str | None
    tag: str                          # V | D | A
    basis: Basis
    missing_months: tuple[str, ...] = ()   # months of the period not covered by proven records (H-2), e.g. ("Sep",)


@dataclass(frozen=True)
class DiffRow:
    metric_id: str
    view: str
    period_before: str
    period_after: str
    value_before: str | None
    value_after: str | None
    display_before: str | None
    display_after: str | None
    tag_before: str | None
    tag_after: str | None
    basis_before: dict[str, Any]
    basis_after: dict[str, Any]
    comparable: bool
    not_comparable_reason: str | None = None
    change_kind: str | None = None
    change_dec: str | None = None
    pct_change: str | None = None
    pct_note: str | None = None
    direction: str | None = None      # improved | worse | same (None: not comparable, or a neutral metric)
    wording: str | None = None
    rule_version: str = RULE_VERSION

    def numbers(self) -> tuple[str | None, str | None]:
        """What the second engine must reproduce exactly (H-5)."""
        return self.change_dec, self.pct_change


@dataclass(frozen=True)
class Restatement:
    """A period both locked sets hold, with different values (H-3). Shown with both values; a person confirms."""
    metric_id: str
    period: str
    value_before: str
    value_after: str


@dataclass(frozen=True)
class SetComparison:
    rows: tuple[DiffRow, ...]
    restatements: tuple[Restatement, ...] = field(default=())

    @property
    def held(self) -> bool:
        """A restatement waits for a person before the step goes on (H-3)."""
        return bool(self.restatements)


def _dec(value: str) -> Decimal:
    try:
        d = Decimal(value)
    except InvalidOperation as e:
        raise ValueError(f"not an exact decimal: {value!r}") from e
    if not d.is_finite():
        raise ValueError(f"not a finite decimal: {value!r}")
    return d


def _plain(d: Decimal) -> str:
    if d.is_zero():
        d = d.copy_abs()
    return f"{d.normalize():f}" if d != d.to_integral_value() else f"{d.quantize(Decimal(1)):f}"


def basis_difference(before: Basis, after: Basis) -> str | None:
    """The first basis field that differs, in the fixed order of BASIS_FIELDS (H-1, XF-6)."""
    for f in BASIS_FIELDS:
        if getattr(before, f) != getattr(after, f):
            return f
    return None


def _word(direction: int, delta: Decimal, same_display: bool) -> tuple[str | None, str]:
    if delta.is_zero():
        return "same", "same"
    if same_display:
        return "same", "about the same"                       # H-8: equal-looking numbers never read better/worse
    if direction == 0:
        return None, "higher" if delta > 0 else "lower"
    better = (delta > 0) == (direction > 0)
    return ("improved", "improved") if better else ("worse", "worse")


def compare_figure(before: Figure, after: Figure, polarity: str | None, view: str) -> DiffRow:
    if view not in VIEWS:
        raise ValueError(f"unknown view {view!r}")
    if before.metric_id != after.metric_id:
        raise ValueError(f"different metrics: {before.metric_id} vs {after.metric_id}")
    for side, fig in (("before", before), ("after", after)):
        if fig.tag == "A":
            raise ProjectionInHistory(f"{fig.metric_id} {fig.period}: a projection (tag A) is in the {side} column")
        if fig.tag not in ("V", "D"):
            raise ValueError(f"{fig.metric_id} {fig.period}: unknown tag {fig.tag!r}")
    if polarity is not None and polarity not in POLARITIES:
        raise ValueError(f"{before.metric_id}: unknown polarity {polarity!r}")

    base = dict(metric_id=after.metric_id, view=view, period_before=before.period, period_after=after.period,
                value_before=before.value, value_after=after.value, display_before=before.display,
                display_after=after.display, tag_before=before.tag, tag_after=after.tag,
                basis_before=before.basis.to_dict(), basis_after=after.basis.to_dict())

    def refuse(key: str, **fmt: str) -> DiffRow:
        reason = REASONS[key].format(**fmt)
        return DiffRow(**base, comparable=False, not_comparable_reason=reason, wording=f"not comparable ({reason})")

    kind = CHANGE_KIND.get(after.unit)
    if kind is None or before.unit not in CHANGE_KIND:
        return refuse("table_metric")
    field_changed = basis_difference(before.basis, after.basis)
    if field_changed:
        return refuse(field_changed)
    if before.unit != after.unit:
        return refuse("unit")
    gaps = tuple(dict.fromkeys(before.missing_months + after.missing_months))
    if gaps:
        return refuse("missing_months", months=", ".join(gaps))
    if before.value is None:
        return refuse("no_value_before")
    if after.value is None:
        return refuse("no_value_after")

    b, a = _dec(before.value), _dec(after.value)
    with localcontext() as ctx:
        ctx.prec = 60
        delta = a - b                                          # exact
        pct = note = None
        if kind == "change":
            if b.is_zero():
                note = None if a.is_zero() else "new"
            elif b < 0:
                note = "negative_base"
            elif a < 0:
                note = "changed_sign"
            else:
                pct = (delta / b).quantize(QUANT, rounding=ROUND_HALF_EVEN)
    same_display = before.display is not None and before.display == after.display
    direction, wording = _word(POLARITIES.get(polarity, 0) if polarity else 0, delta, same_display)
    return DiffRow(**base, comparable=True, change_kind=kind, change_dec=_plain(delta),
                   pct_change=None if pct is None else _plain(pct), pct_note=note, direction=direction,
                   wording=wording)


def restatements(before: Iterable[Figure], after: Iterable[Figure]) -> tuple[Restatement, ...]:
    """H-3: every (metric, period) in both locked sets must be equal to the last unit. Different basis = not the same
    figure, so it is left to H-1 rather than called a restatement. A period this job's records do not wholly cover
    (H-2; for example the earlier financial year when a first-quarter re-check also asks for the quarter before it)
    holds only part of the figure, so it is not compared either."""
    old = {(f.metric_id, f.period): f for f in before}
    out = []
    for f in after:
        prev = old.get((f.metric_id, f.period))
        if prev is None or prev.value is None or f.value is None or basis_difference(prev.basis, f.basis) \
                or f.missing_months:
            continue
        if _dec(prev.value) != _dec(f.value):
            out.append(Restatement(f.metric_id, f.period, prev.value, f.value))
    return tuple(sorted(out, key=lambda r: (r.metric_id, r.period)))


class ShiftedPeriod(ValueError):
    """The two periods are not the pair the view promises (H-14 "shifted quarter"): blocked, never compared."""


def check_pair(view: str, period_before: str, period_after: str, *, country: str, fy_start_month: int) -> None:
    """quarter: two adjacent quarters; month: two adjacent months; year_on_year: the same quarter or month one year
    apart. Period ids as CLAUDE.md §9.3, in the client's form."""
    from pg.analysis.input_gate.contract import _add_months, parse_period   # one parser for every period id

    b = parse_period(period_before, country=country, fy_start_month=fy_start_month)
    a = parse_period(period_after, country=country, fy_start_month=fy_start_month)
    if b is None or a is None or b.start is None or a.start is None:
        raise ShiftedPeriod(f"{period_before} / {period_after}: not period ids of this client")
    want = {"quarter": ("quarter", 3), "month": ("month", 1)}.get(view)
    if want is not None:
        ok = b.kind == a.kind == want[0] and a.start == _add_months(b.start, want[1])
    elif view == "year_on_year":
        ok = b.kind == a.kind and a.kind in ("quarter", "month") and a.start == _add_months(b.start, 12)
    else:
        raise ValueError(f"unknown view {view!r}")
    if not ok:
        raise ShiftedPeriod(f"{period_before} → {period_after} is not a {view.replace('_', ' ')} pair")


def compare_sets(before: Iterable[Figure], after: Iterable[Figure], pairs: Iterable[tuple[str, str, str]],
                 polarity: Mapping[str, str | None], *, country: str, fy_start_month: int) -> SetComparison:
    """Compare every metric of the earlier dashboard for each (view, period_before, period_after) pair.

    Each pair is checked first (ShiftedPeriod). A metric of the earlier set with no figure for the asked period in the
    new set is "not comparable", never dropped. Restatements of overlapping periods are listed (H-3)."""
    pairs = list(pairs)
    for view, p_before, p_after in pairs:
        check_pair(view, p_before, p_after, country=country, fy_start_month=fy_start_month)
    before, after = list(before), list(after)
    old = {(f.metric_id, f.period): f for f in before}
    new = {(f.metric_id, f.period): f for f in after}
    metrics = sorted({f.metric_id for f in before})
    rows = []
    for view, p_before, p_after in pairs:
        for m in metrics:
            b, a = old.get((m, p_before)), new.get((m, p_after))
            if b is None:
                continue                                       # not on the earlier dashboard for that period
            if a is None:
                a = Figure(m, p_after, None, b.unit, None, "V", b.basis)
            if "A" in (b.tag, a.tag):           # an assumption in the model is shown, never compared as history (N11)
                rows.append(not_comparable(b, a, view, "assumption"))
                continue
            rows.append(compare_figure(b, a, polarity.get(m), view))
    return SetComparison(tuple(rows), restatements(before, after))


def not_comparable(before: Figure, after: Figure, view: str, key: str, **fmt: str) -> DiffRow:
    reason = REASONS[key].format(**fmt)
    return DiffRow(metric_id=after.metric_id, view=view, period_before=before.period, period_after=after.period,
                   value_before=before.value, value_after=after.value, display_before=before.display,
                   display_after=after.display, tag_before=before.tag if before.tag != "A" else None,
                   tag_after=after.tag if after.tag != "A" else None, basis_before=before.basis.to_dict(),
                   basis_after=after.basis.to_dict(), comparable=False, not_comparable_reason=reason,
                   wording=f"not comparable ({reason})")


# ---------------------------------------------------------------- H-2 and H-4 ----------------------------------------

MONTH_NAMES = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def missing_months(start, end, covered: Iterable[tuple[Any, Any]]) -> tuple[str, ...]:
    """H-2: the months of start..end (dates) that are not wholly covered by the proven records' date ranges."""
    from datetime import timedelta

    ranges = sorted((a, b) for a, b in covered if a is not None and b is not None)
    out = []
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        first = start.replace(year=y, month=m, day=1)
        nxt = first.replace(year=y + (m == 12), month=m % 12 + 1)
        last = nxt - timedelta(days=1)
        day, whole = first, False
        for a, b in ranges:                 # walk the merged cover from the month's first day
            if a <= day <= b:
                day = b + timedelta(days=1)
            if day > last:
                whole = True
                break
        if not whole:
            out.append(MONTH_NAMES[m - 1])
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return tuple(out)


@dataclass(frozen=True)
class CarryOver:
    """H-4: one balance that must carry over exactly from last quarter's close to this quarter's open. A side that is
    None is an account missing from that quarter's records (a missing statement, a wrong account): always broken."""
    account: str
    closing_before: str | None
    opening_after: str | None

    @property
    def difference(self) -> str | None:
        if self.closing_before is None or self.opening_after is None:
            return None
        return _plain(_dec(self.opening_after) - _dec(self.closing_before))


def broken_carry_overs(items: Iterable[CarryOver]) -> tuple[CarryOver, ...]:
    """Every balance whose opening is not exactly last quarter's closing (to the last unit; no tolerance), and every
    account present on one side only."""
    return tuple(c for c in items if c.closing_before is None or c.opening_after is None
                 or _dec(c.closing_before) != _dec(c.opening_after))


def chain_bank_accounts(closings: Iterable[tuple[str, str]], openings: Iterable[tuple[str, str]]
                        ) -> list[CarryOver]:
    """H-4 per bank account across two jobs. A bank account has no identifier that survives from one job to the next
    (step 7 names them by file), so accounts chain the way step 7 chains statements within a job: last quarter's
    closing joins this quarter's opening when the two are exactly equal. Each balance is used once; equal values are
    interchangeable, so the pairing is the same whichever equal one is taken.

    What is left over is broken, except a balance of exactly zero (an account closed last quarter, or opened this
    quarter). Left-over balances are paired with each other in name order, so a one-account job shows its exact
    difference; an extra one on either side shows as missing on the other."""
    before = sorted(((_dec(v), name) for name, v in closings), key=lambda x: (x[0], x[1]))
    after = sorted(((_dec(v), name) for name, v in openings), key=lambda x: (x[0], x[1]))
    out: list[CarryOver] = []
    pool: dict[Decimal, list[str]] = {}
    for v, name in after:
        pool.setdefault(v, []).append(name)
    left_before = []
    for v, name in before:
        if pool.get(v):
            pool[v].pop(0)
            out.append(CarryOver(f"bank account {name}", _plain(v), _plain(v)))
        else:
            left_before.append((name, v))
    left_after = sorted((name, v) for v, names in pool.items() for name in names)
    left_before = [(n, v) for n, v in sorted(left_before) if not v.is_zero()]
    left_after = [(n, v) for n, v in left_after if not v.is_zero()]
    for i in range(max(len(left_before), len(left_after))):
        b = left_before[i] if i < len(left_before) else None
        a = left_after[i] if i < len(left_after) else None
        name = b[0] if b else f"{a[0]} (not in last quarter's records)"
        if b and not a:
            name = f"{b[0]} (not in this quarter's records)"
        out.append(CarryOver(f"bank account {name}", _plain(b[1]) if b else None, _plain(a[1]) if a else None))
    return out
