"""Contract v39: month figures (`M<yyyy>-<mm>`) for the metrics the registries read by month (owner 2026-11-30: "Build
it now"; found in the whole-job run: the locked model held no month figures, so 9 of the 12 forecast series of
`registry/forecast_rules.yaml` and the month radar rule `rr_revenue_drop` could never run).

Which metrics: those named by a month-grain series of `registry/forecast_rules.yaml` or a month-grain rule of
`registry/radar_rules.yaml` (shared code `pg.compute.month_metrics`), not every metric: the other periods keep the
model's size. Checked against independent truth: each month's sales summed here from the sales register CSV in
integer paise, each quarter's months adding up to the generator's key, and the closing cash of a quarter's last month
equal to the key's quarter closing cash. Both engines must agree byte for byte.
"""

import csv
import json
from datetime import date
from decimal import Decimal

import pytest

from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.compute_sql import engine as engine_sql
from pg.core import canonical
from pg.core.registry import ROOT
from pg.efm.step8 import run_step8
from scripts import sample_steps as S

SAMPLE_IN = ROOT / "development-and-testing" / "testdata" / "sample_in"
KEY = json.loads((SAMPLE_IN / "key.json").read_text(encoding="utf-8"))
QUARTER_MONTHS = {1: (4, 5, 6), 2: (7, 8, 9), 3: (10, 11, 12), 4: (1, 2, 3)}   # April-March fiscal year


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    base = tmp_path_factory.mktemp("india_months")
    job_dir, job = S.prepare(regenerate=False, data_dir=base, sample=SAMPLE_IN)
    S.step6(job_dir, job, sample=SAMPLE_IN)
    r7 = S.step7(job_dir, job, data_dir=base, sample=SAMPLE_IN, answers=True, timeout_elapsed=False)
    assert r7["status"] == "passed", r7["problems"]
    r8 = run_step8(job_dir, replay_dir=SAMPLE_IN / "replay")
    assert r8["status"] == "passed", r8["problems"]
    efm = json.loads((job_dir / "step8" / "efm" / "v1" / "efm.json").read_text(encoding="utf-8"))
    return {"job_dir": job_dir, "efm": efm}


def _paise(printed: str) -> int:
    whole, _, frac = printed.replace(",", "").partition(".")
    return int(whole) * 100 + int((frac + "00")[:2])


def _csv_sales_by_month() -> dict[str, int]:
    """Each invoice's printed total, by the month of its date (DD-MM-YYYY), in paise. The invoice total is printed
    on the invoice's first line only."""
    (path,) = (SAMPLE_IN / "source").glob("sales_register_*.csv")
    out: dict[str, int] = {}
    with path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if not row["Date"] or not row["Invoice Total"]:
                continue
            d, m, y = row["Date"].split("-")
            key = f"M{y}-{m}"
            out[key] = out.get(key, 0) + _paise(row["Invoice Total"])
    return out


def _figures(efm: dict, metric: str) -> dict[str, str | None]:
    return {m["period"]: m["value"] for m in efm["metrics"] if m["id"] == metric}


def _months_of(q: str) -> list[str]:
    fy, n = q.split("Q")
    start = 2000 + int(fy[2:4])
    return [f"M{start + (mo < 4):04d}-{mo:02d}" for mo in QUARTER_MONTHS[int(n)]]


def test_the_month_metrics_are_those_the_registries_read_by_month() -> None:
    from pg.compute.month_metrics import month_metrics
    from pg.compute.registry import load_metrics

    got = month_metrics(load_metrics())
    for mid in ("revenue_invoiced", "closing_cash", "customer_collections", "operating_spend", "days_receivable",
                "contribution_pct"):
        assert mid in got, mid
    assert "invoice_count" not in got and "money_in" not in got          # read by quarter or year only
    assert got == sorted(got)


def test_every_calendar_month_of_the_job_is_a_month_period(run) -> None:
    months = sorted({m["period"] for m in run["efm"]["metrics"] if m["period"].startswith("M")})
    first, last = date(2023, 4, 1), date(2026, 6, 1)
    want, d = [], first
    while d <= last:
        want.append(f"M{d.year:04d}-{d.month:02d}")
        d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    assert months == want


def test_each_months_sales_are_the_invoice_totals_of_that_month(run) -> None:
    got = _figures(run["efm"], "revenue_invoiced")
    truth = _csv_sales_by_month()
    months = [p for p in got if p.startswith("M")]
    assert months and all(got[p] is not None for p in months)
    assert {p: _paise(got[p]) for p in months} == {p: truth.get(p, 0) for p in months}


def test_each_quarters_months_add_up_to_the_keys_quarter_sales(run) -> None:
    got = _figures(run["efm"], "revenue_invoiced")
    for q, want in KEY["metrics"].items():
        if "Q" not in q or want.get("revenue_invoiced") is None:
            continue
        total = sum(Decimal(got[m]) for m in _months_of(q))
        assert total == Decimal(want["revenue_invoiced"]), q


def test_a_quarters_last_month_closes_with_the_keys_quarter_closing_cash(run) -> None:
    got = _figures(run["efm"], "closing_cash")
    for q, want in KEY["metrics"].items():
        if "Q" not in q or want.get("closing_cash") is None:
            continue
        assert Decimal(got[_months_of(q)[-1]]) == Decimal(want["closing_cash"]), q


def test_a_metric_read_only_by_quarter_or_year_gets_no_month_figures(run) -> None:
    assert not [p for p in _figures(run["efm"], "invoice_count") if p.startswith("M")]


def test_both_engines_agree_on_the_month_figures(run) -> None:
    inputs = load_inputs(run["job_dir"])
    a, b = engine_py.run(inputs), engine_sql.run(inputs)
    assert a["contract_version"] == b["contract_version"] == "40"
    assert canonical.dumps(a) == canonical.dumps(b)


def test_the_previous_period_of_a_month_is_the_month_before(run) -> None:
    inputs = load_inputs(run["job_dir"])
    eng = engine_py.Engine(inputs)
    assert eng.previous("M2024-01") == "M2023-12"
    assert eng.previous("M2023-05") == "M2023-04"
    assert eng.previous("M2023-04") is None                               # before the job's first day
