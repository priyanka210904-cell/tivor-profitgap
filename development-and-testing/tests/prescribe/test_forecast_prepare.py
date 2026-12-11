"""forecast.compute.prepare on the locked model's own layout (found in the 0-10 job run, 2026-11-30): the model
declares the quarters after the files end with no figure. Those are not missing records; a gap inside a series is."""

from __future__ import annotations

from types import SimpleNamespace

from pg.prescribe.forecast import backtest as bt
from pg.prescribe.forecast.compute import prepare


def _model(values: dict[str, str | None]):
    figs = [SimpleNamespace(metric_id="top_customer_share", period=p, value=v, tag="D" if v is not None else None,
                            type="ratio") for p, v in values.items()]
    return SimpleNamespace(figures=figs)


QUARTERS = [f"FY{y}Q{q}" for y in (2022, 2023, 2024) for q in (1, 2, 3, 4)]


def _run(values):
    _, cants, skipped = prepare(_model(values), bt.load_config(), industry="wholesale", clock_period=None)
    return ([c for c in cants if c["series_id"] == "fc_top_customer_share_q"],
            [s for s in skipped if s["series_id"] == "fc_top_customer_share_q"])


def test_empty_quarters_after_the_last_figure_are_not_missing_records() -> None:
    values = {p: "0.3000000000" for p in QUARTERS[:10]} | {p: None for p in QUARTERS[10:]}
    cants, _ = _run(values)
    assert not any(c["cant_reason"] == "missing_months" for c in cants), cants


def test_a_gap_inside_the_series_still_fails_clean_inputs() -> None:
    values = {p: "0.3000000000" for p in QUARTERS[:10]}
    values[QUARTERS[4]] = None
    cants, _ = _run(values)
    assert [c["cant_reason"] for c in cants] == ["missing_months"]


def test_a_series_with_no_figure_at_all_still_fails_clean_inputs() -> None:
    cants, _ = _run({p: None for p in QUARTERS})
    assert [c["cant_reason"] for c in cants] == ["missing_months"]
