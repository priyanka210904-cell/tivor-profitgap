"""Part 4.4b (2026-10-24), the owner's answers after part 4.4: a line with no quantity printed adds nothing to `units`
and `units_sold` carries 04's note "n of N invoices carry a quantity" (contract v18 `quantity_coverage`, both engines);
`revenue_per_unit` is tagged A when units are partial (04 §10.2); the D-1 table enters the model; "nos" keeps its "s".

Synthetic jobs (development-and-testing/tests/steps78/test_match_check.py `_job`); the sales lines are rewritten in the frozen Parquet as in
test_part44_units.py. Expected values are worked out here from the planted lines, never read from an engine.
"""

from __future__ import annotations

import json
from decimal import Decimal

import pyarrow.parquet as pq

from pg.compute.inputs import load_inputs
from pg.compute.units import unit_id
from pg.compute_py import engine as engine_py
from pg.efm.build import build_efm
from test_match_check import _job
from test_part44_units import _job_with_lines, _line
from test_purchase_rows import _both


def _efm(jd):
    inputs = load_inputs(jd)
    payload, provenance = engine_py.run_with_provenance(inputs)
    labels = {r["record_id"]: r for r in pq.read_table(inputs.labels_path).to_pylist()}
    job = json.loads((jd / "job.json").read_text(encoding="utf-8"))
    return payload, build_efm(version=1, job=job, payload=payload, provenance=provenance, registry=inputs.registry,
                              labels=labels, manifest=inputs.manifest, facts_sha="0" * 64, registry_sha="0" * 64,
                              xtests=[], engine_payload_sha="0" * 64, period_range=inputs.period_range)


def _fig(efm, mid, period="FY2022"):
    return next(m for m in efm["metrics"] if m["id"] == mid and m["period"] == period)


INVOICES = [
    (0, "P1", 30_000, [_line("10", "drum", "200.00"), _line(None, "drum", "100.00")], None),   # one blank quantity
    (5, "P2", 20_000, [_line(None, "drum", "200.00")], None),                                   # no quantity at all
    (9, "P1", 10_000, [_line("4", "drum", "100.00")], None),
    (15, "P1", -5_000, [_line(None, "drum", "-50.00")], None),                                   # credit note
]


def test_a_blank_quantity_adds_nothing_and_both_engines_count_the_invoices(tmp_path) -> None:
    p = _both(_job_with_lines(tmp_path, INVOICES))
    units = next(m for m in p["metrics"] if m["id"] == "units_sold" and m["period"] == "FY2022")
    assert Decimal(units["value"]) == Decimal(14)                                 # 10 + 4; blanks add nothing
    assert p["quantity_coverage"]["FY2022"] == {"invoices": 3, "with_quantity": 2}  # credit note left out


def test_units_sold_carries_the_note_and_revenue_per_unit_is_an_assumption_when_partial(tmp_path) -> None:
    _, efm = _efm(_job_with_lines(tmp_path, INVOICES))
    assert _fig(efm, "units_sold")["quantity_note"] == "2 of 3 invoices carry a quantity"
    rpu = _fig(efm, "revenue_per_unit")
    assert (rpu["status"], rpu["tag"]) == ("assumption", "A")


def test_with_every_quantity_printed_revenue_per_unit_keeps_its_tag(tmp_path) -> None:
    _, efm = _efm(_job_with_lines(tmp_path, [(0, "P1", 30_000, [_line("10", "drum", "300.00")], None)]))
    assert _fig(efm, "units_sold")["quantity_note"] == "1 of 1 invoices carry a quantity"
    assert _fig(efm, "revenue_per_unit")["tag"] == "D"


def test_the_duplicate_payments_table_is_in_the_model(tmp_path) -> None:
    jd = _job(tmp_path, [(0, "P1", 10_000)], [(1, "P1", 10_000, "customer_receipts"),
                                               (10, "P2", -50_000, "raw_material"), (13, "P2", -50_000, "raw_material")])
    payload, efm = _efm(jd)
    assert efm["tables"]["possible_duplicate_payments"] == payload["possible_duplicate_payments"]
    assert [r["later_id"] for r in efm["tables"]["possible_duplicate_payments"]] == ["F1-R0003"]


def test_nos_keeps_its_s() -> None:
    assert [unit_id(u) for u in ("Nos", "nos.", "NOS", "drums")] == ["nos", "nos", "nos", "drum"]
