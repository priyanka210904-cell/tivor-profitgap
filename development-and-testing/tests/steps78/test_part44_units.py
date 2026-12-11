"""Part 4.4 (2026-10-24): `units_sold_by_type[*]` and `price_per_unit_by_customer` (04 §10.2) with the owner's answers
of 2026-10-24: one id per printed unit (lower case, one final "s" dropped), never converted (R-040); `units_from_text`
only for an invoice with no line carrying a quantity and unit, and only as "(<number> <unit>)"; credit notes left out;
a quantity with no unit left out and counted. Contract v17 payload sections, both engines.

Synthetic jobs (development-and-testing/tests/steps78/test_match_check.py `_job`: day offsets from 1 Mar 2022, a US calendar year). The sales
file's lines are rewritten in the frozen Parquet after `_job` (the engines read records only; step 6's fingerprints
are not under test here). Expected values are worked out here from the planted lines, never read from an engine.
"""

from __future__ import annotations

import json
from decimal import ROUND_HALF_EVEN, Decimal

import pyarrow as pa
import pyarrow.parquet as pq

from pg.compute.inputs import load_inputs
from pg.compute.units import read_text, unit_id
from pg.compute_py import engine as engine_py
from pg.efm.build import build_efm
from test_match_check import _job
from test_purchase_rows import _both


def _line(qty, unit, value):
    return {"qty": None if qty is None else Decimal(qty), "unit": unit, "rate": None,
            "value": None if value is None else Decimal(value), "description": "item"}


def _job_with_lines(tmp_path, invoices):
    """invoices: [(day, party, cents, [lines], units_from_text)]; a negative amount is a credit note."""
    jd = _job(tmp_path, [(d, p, c) for d, p, c, _, _ in invoices], [])
    path = next((jd / "step6" / "fact_store" / "v1" / "records").glob("F2.parquet"))
    table = pq.read_table(path)
    rows = table.to_pylist()
    for row, (_, _, _, lines, text) in zip(sorted(rows, key=lambda r: r["seq"]), invoices):
        row["lines"] = lines
        row["units_from_text"] = text
    pq.write_table(pa.Table.from_pylist(rows, schema=table.schema), path)
    return jd


def _q10(x: Decimal) -> str:
    return str(x.quantize(Decimal("1e-10"), ROUND_HALF_EVEN))


def test_unit_ids_follow_the_owners_rule() -> None:
    assert [unit_id(u) for u in ("Drums", "drum", "KGS", "pcs", "Boxes", "box", "Glass", None, " ")] == \
        ["drum", "drum", "kg", "pc", "boxe", "box", "glass", None, None]
    assert read_text("(96 Drums)") == {"qty": "96", "unit": "drum"}
    assert read_text("(1,250.5 Kgs)") == {"qty": "1250.5", "unit": "kg"}
    assert read_text("(96 Drums, 2 Pallets)") is None and read_text("approx 96 drums") is None


def test_units_by_type_count_each_printed_unit_apart_in_both_engines(tmp_path) -> None:
    jd = _job_with_lines(tmp_path, [
        (0, "P1", 30_000, [_line("10", "Drums", "200.00"), _line("2", "containers", "100.00")], None),
        (5, "P2", 20_000, [_line("5", "drum", "200.00"), _line("3", None, "0.00")], "(99 Drums)"),  # text not used
        (9, "P1", 9_600, [], "(96 Drums)"),                                    # no counting line: text stands in
        (12, "P2", 1_000, [], "about ninety"),                                 # text not read
        (15, "P1", -5_000, [_line("4", "drum", "-50.00")], None),              # credit note: left out
    ])
    u = _both(jd)["units_by_type"]["FY2022"]
    assert u == {"rows": [{"unit": "container", "units": "2.000000", "invoices": 1},
                          {"unit": "drum", "units": "111.000000", "invoices": 3}],          # 10 + 5 + 96
                 "lines_without_unit": 1, "texts_not_read": 1}


def test_price_per_unit_is_value_over_quantity_per_customer_and_unit_in_both_engines(tmp_path) -> None:
    jd = _job_with_lines(tmp_path, [
        (0, "P1", 30_000, [_line("10", "Drums", "200.00"), _line("2", "containers", "100.00")], None),
        (5, "P1", 9_000, [_line("3", "drum", "90.00"), _line("1", "drum", None)], None),   # no value: left out
        (9, "P2", 9_600, [], "(96 Drums)"),                                 # text never used for price
        (15, "P1", -5_000, [_line("4", "drum", "-50.00")], None),           # credit note: left out
    ])
    p = _both(jd)["price_per_unit_by_customer"]["FY2022"]
    assert p == {"rows": [
        {"party_key": "P1", "unit": "container", "quantity": "2.000000", "value": "100.000000", "price": _q10(Decimal(50)),
         "currencies": ["USD"]},                                            # v33: the invoices' printed currencies
        {"party_key": "P1", "unit": "drum", "quantity": "13.000000", "value": "290.000000",
         "price": _q10(Decimal("290.00") / 13), "currencies": ["USD"]}],
        "lines_left_out": 1}


def test_the_model_carries_both_tables(tmp_path) -> None:
    jd = _job_with_lines(tmp_path, [(0, "P1", 30_000, [_line("10", "Drums", "300.00")], None)])
    inputs = load_inputs(jd)
    payload, provenance = engine_py.run_with_provenance(inputs)
    labels = {r["record_id"]: r for r in pq.read_table(inputs.labels_path).to_pylist()}
    job = json.loads((jd / "job.json").read_text(encoding="utf-8"))
    efm = build_efm(version=1, job=job, payload=payload, provenance=provenance, registry=inputs.registry, labels=labels,
                    manifest=inputs.manifest, facts_sha="0" * 64, registry_sha="0" * 64, xtests=[],
                    engine_payload_sha="0" * 64, period_range=inputs.period_range)
    assert efm["tables"]["units_sold_by_type"] == payload["units_by_type"]
    assert efm["tables"]["price_per_unit_by_customer"] == payload["price_per_unit_by_customer"]
