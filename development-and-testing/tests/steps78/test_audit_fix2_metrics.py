"""Audit fix 2 (2026-10-24): 04 §10.2's fully defined metrics, with the owner's answers of 2026-10-24: `operating_net`
and `bank_debits` are other names for `operating_margin` and `category_out` (one meaning, one id); `margin_ladder` is
built by shared code from the agreed metrics; `party_days_to_pay[*]` and `daily_sales_party[*]` are registry tables
over contract v16 (`days_to_pay` per group, `days_in_period()`), both engines; `daily_sales_party` divides by every day
of the period and carries decision 7.2's coverage note.

Synthetic jobs (development-and-testing/tests/steps78/test_match_check.py `_job`: day offsets from 1 Mar 2022, a US calendar year, amounts in
cents). Expected values are worked out here from the planted amounts and dates, never read from an engine.
"""

from __future__ import annotations

import json
import shutil
from decimal import ROUND_HALF_EVEN, Decimal

import pyarrow.parquet as pq
import pytest
import yaml

from pg.compute import margin_ladder
from pg.compute.inputs import load_inputs
from pg.compute.registry import RegistryError, load_metrics
from pg.compute_py import engine as engine_py
from pg.core.registry import ROOT
from pg.efm.build import build_efm
from test_match_check import _job
from test_purchase_rows import _both

INV = [(0, "P1", 10_000), (5, "P1", 5_000), (10, "P2", 40_000), (20, "P3", 20_000)]
BANK = [(30, "P1", 15_000, "customer_receipts"),      # pays both P1 invoices in full
        (40, "P2", 10_000, "customer_receipts"),      # part of the P2 invoice
        (17, "P3", 20_000, "customer_receipts"),      # 3 days before its invoice
        (60, "P1", 7_700, "customer_receipts")]       # nothing left open: unmatched


def _q(x: Decimal) -> str:
    return str(x.quantize(Decimal("1e-10"), ROUND_HALF_EVEN))


def _rows(payload, table, period="FY2022"):
    return {r["key"]: r for r in payload["tables"][table][period]}


def test_the_contract_is_current() -> None:
    assert engine_py.CONTRACT_VERSION == "40"


def test_operating_net_and_bank_debits_are_other_names_not_copies() -> None:
    r = load_metrics()
    assert {k: r.aliases[k] for k in ("operating_net", "bank_debits")} == {"operating_net": "operating_margin",
                                                                          "bank_debits": "category_out"}
    # part A2 added the per-facility names, aliases of the `facilities` table
    assert {r.aliases[k] for k in ("facility_drawn", "facility_repaid", "interest_by_facility")} == {"facilities"}
    assert "operating_net" not in r.metrics and "bank_debits" not in r.tables


def test_an_alias_naming_nothing_or_shadowing_an_id_is_refused(tmp_path) -> None:
    for n, aliases in enumerate(({"x_name": "no_such_metric"}, {"operating_margin": "revenue_invoiced"})):
        reg = tmp_path / str(n) / "registry"
        shutil.copytree(ROOT / "registry", reg)
        doc = yaml.safe_load((reg / "metrics.yaml").read_text(encoding="utf-8"))
        doc["aliases"] = aliases
        (reg / "metrics.yaml").write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8")
        with pytest.raises(RegistryError):
            load_metrics(reg)


def test_days_each_customer_takes_to_pay_in_both_engines(tmp_path) -> None:
    p = _both(_job(tmp_path, INV, BANK))
    rows = _rows(p, "party_days_to_pay")
    # P1: 100.00 settled after 30 days and 50.00 after 25; P2: 100.00 of its invoice after 30; P3: 3 days early
    assert rows["P1"]["days"] == _q((Decimal(30) * 10_000 + Decimal(25) * 5_000) / 15_000)
    assert rows["P2"]["days"] == _q(Decimal(30)) and rows["P3"]["days"] == _q(Decimal(-3))
    assert set(rows) == {"P1", "P2", "P3"}                       # the unmatched payment adds no row of its own


def test_sales_per_day_divide_by_every_day_of_the_period_in_both_engines(tmp_path) -> None:
    jd = _job(tmp_path, INV, BANK)
    p = _both(jd)
    fy = _rows(p, "daily_sales_party")
    assert {k: r["per_day"] for k, r in fy.items()} == {
        "P1": _q(Decimal("150.00") / 365), "P2": _q(Decimal("400.00") / 365), "P3": _q(Decimal("200.00") / 365)}
    start, end = load_inputs(jd).period_range("ALL")
    days = (end - start).days + 1
    assert _rows(p, "daily_sales_party", "ALL")["P2"]["per_day"] == _q(Decimal("400.00") / days)


def test_the_margin_ladder_is_the_four_agreed_rows_in_order(tmp_path) -> None:
    p = _both(_job(tmp_path, [(0, "P1", 10_000)], [(5, "P1", 10_000, "customer_receipts"),
                                                   (10, "P2", -50_000, "raw_material"),
                                                   (15, "P3", -2_000, "interest_paid")]))
    ladder = margin_ladder.build(p)["FY2022"]
    assert [r["row"] for r in ladder] == ["revenue_invoiced", "contribution", "operating_margin", "pl_after_interest"]
    value = {r["row"]: r for r in ladder}
    assert Decimal(value["revenue_invoiced"]["amount"]) == Decimal("100.00") and value["revenue_invoiced"]["pct"] is None
    assert Decimal(value["operating_margin"]["amount"]) == Decimal("-400.00")             # 100 − 500
    assert Decimal(value["pl_after_interest"]["amount"]) == Decimal("-420.00")            # − 20 interest
    assert Decimal(value["operating_margin"]["pct"]) == Decimal("-4")                     # −400 ÷ 100
    agreed = {(m["id"], m["period"]): m["value"] for m in p["metrics"]}
    assert value["contribution"]["amount"] == agreed[("contribution", "FY2022")]
    assert value["contribution"]["pct"] == agreed[("contribution_pct", "FY2022")]


def test_the_model_carries_the_ladder_and_the_coverage_note_on_sales_per_day(tmp_path) -> None:
    jd = _job(tmp_path, INV, BANK)
    inputs = load_inputs(jd)
    payload, provenance = engine_py.run_with_provenance(inputs)
    labels = {r["record_id"]: r for r in pq.read_table(inputs.labels_path).to_pylist()}
    job = json.loads((jd / "job.json").read_text(encoding="utf-8"))
    note = "FY 2022: the period these files cover is not recorded yet; this is not proven to be a full-year total."
    efm = build_efm(version=1, job=job, payload=payload, provenance=provenance, registry=inputs.registry, labels=labels,
                    manifest=inputs.manifest, facts_sha="0" * 64, registry_sha="0" * 64, xtests=[],
                    engine_payload_sha="0" * 64, period_range=inputs.period_range,
                    coverage_notes={("revenue_invoiced", "FY2022"): note})
    assert efm["tables"]["margin_ladder"] == margin_ladder.build(payload)
    assert {r["coverage_note"] for r in efm["tables"]["daily_sales_party"]["FY2022"]} == {note}
    assert {"kind": "coverage", "text": note} in efm["caveats"]


def test_customer_share_is_another_name_for_the_top_three_share() -> None:
    """Owner 2026-10-27: 04 §10.2's `customer_share` ("the largest customers' share of sales") means top3_customer_share."""
    r = load_metrics()
    assert r.aliases["customer_share"] == "top3_customer_share" and "customer_share" not in r.metrics
