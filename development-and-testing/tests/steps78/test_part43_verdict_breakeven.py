"""Part 4.3 (2026-10-24): `related_party_verdict` and `breakeven_margin_pct` (04 §10.2) with the owner's answers of
2026-10-24: the verdict is one of three fixed phrases chosen by the sign of `related_party_net` (no size limit), written
by code with the party as a `{{p:}}` placeholder; fixed operating costs = operating spend minus the variable categories.

Synthetic jobs (development-and-testing/tests/steps78/test_match_check.py `_job`: day offsets from 1 Mar 2022, a US calendar year, amounts in
cents). Expected values are worked out here from the planted amounts, never read from an engine.
"""

from __future__ import annotations

import json
from decimal import Decimal

import pyarrow.parquet as pq

from pg.compute import related_party_verdict
from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.efm.build import build_efm
from test_match_check import _job
from test_purchase_rows import _both

INV = [(0, "P1", 100_000)]                                    # 1,000.00 of sales


def _verdict(tmp_path, bank):
    return related_party_verdict.build(_both(_job(tmp_path, INV, [(1, "P1", 100_000, "customer_receipts")] + bank)))


def test_money_from_the_related_party_reads_funded_by(tmp_path) -> None:
    v = _verdict(tmp_path, [(5, "P2", 30_000, "related_party_in"), (9, "P2", -10_000, "related_party_out")])
    assert v["FY2022"] == {"verdict": "Funded by {{p:P2}}", "related_party_net": "200.000000", "parties": ["P2"],
                           "reason": None}
    assert v["ALL"]["verdict"] == "Funded by {{p:P2}}"


def test_money_to_the_related_party_reads_money_went_to(tmp_path) -> None:
    v = _verdict(tmp_path, [(5, "P2", 10_000, "related_party_in"), (9, "P2", -30_000, "related_party_out")])
    assert v["FY2022"]["verdict"] == "Money went to {{p:P2}}"


def test_equal_money_both_ways_reads_balanced(tmp_path) -> None:
    v = _verdict(tmp_path, [(5, "P2", 10_000, "related_party_in"), (9, "P2", -10_000, "related_party_out")])
    assert v["FY2022"]["verdict"] == "Money in and out balanced"


def test_no_related_party_money_gives_no_verdict_and_says_why(tmp_path) -> None:
    v = _verdict(tmp_path, [(9, "P3", -10_000, "rent")])
    assert v["FY2022"] == {"verdict": None, "related_party_net": "0.000000", "parties": [],
                           "reason": "no related-party money in this period"}


def test_the_verdict_has_no_typed_number_and_reaches_the_model(tmp_path) -> None:
    jd = _job(tmp_path, INV, [(1, "P1", 100_000, "customer_receipts"), (5, "P2", 30_000, "related_party_in")])
    inputs = load_inputs(jd)
    payload, provenance = engine_py.run_with_provenance(inputs)
    labels = {r["record_id"]: r for r in pq.read_table(inputs.labels_path).to_pylist()}
    job = json.loads((jd / "job.json").read_text(encoding="utf-8"))
    efm = build_efm(version=1, job=job, payload=payload, provenance=provenance, registry=inputs.registry, labels=labels,
                    manifest=inputs.manifest, facts_sha="0" * 64, registry_sha="0" * 64, xtests=[],
                    engine_payload_sha="0" * 64, period_range=inputs.period_range)
    assert efm["tables"]["related_party_verdict"]["FY2022"]["verdict"] == "Funded by {{p:P2}}"
    for row in efm["tables"]["related_party_verdict"].values():
        assert not any(c.isdigit() for c in (row["verdict"] or "").replace("{{p:P2}}", ""))


def test_breakeven_margin_is_fixed_costs_plus_interest_over_sales_in_both_engines(tmp_path) -> None:
    p = _both(_job(tmp_path, INV, [(1, "P1", 100_000, "customer_receipts"),
                                   (5, "P3", -30_000, "raw_material"),     # variable: left out
                                   (6, "P3", -20_000, "rent"),             # fixed operating
                                   (7, "P3", -5_000, "interest_paid")]))   # interest
    m = next(m for m in p["metrics"] if m["id"] == "breakeven_margin_pct" and m["period"] == "FY2022")
    assert Decimal(m["value"]) == (Decimal("200.00") + Decimal("50.00")) / Decimal("1000.00")   # 0.25
