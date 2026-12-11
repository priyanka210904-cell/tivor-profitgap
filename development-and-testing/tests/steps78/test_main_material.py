"""Part A6 (2026-10-26): the main raw material (04 §10.2 `material_rate_per_unit`, `material_in_per_unit_out`; fact kind
`main_material`, owner-approved) with the owner's answers: the material's purchase lines are found through the fact
(suppliers, unit, optional line text), in that unit only; the yield divides by units shipped only when every sales line
in the period prints one unit; nothing converted (R-040). Contract v25, both engines.

The Indian sample's bank-statement version plus a made-up purchase register (development-and-testing/tests/steps78/ledger_fixture.py); and, for
mixed sales units, test_part44_units' planted lines. Expected values are worked out here from the planted lines and
the sample's own sales lines.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal

import ledger_fixture as LF
from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.compute_sql import engine as engine_sql
from pg.core import canonical
from test_part44_units import _job_with_lines, _line
from test_purchase_rows import _both

PERSON = "00000000-0000-4000-8000-000000000002"
BILLS = [("12-05-2023", "SC/1", "Shakti Chemicals Pvt Ltd", "100", "Kgs", "180.00"),
         ("20-08-2023", "SC/2", "Shakti Chemicals Pvt Ltd", "50", "kg", "182.50"),
         ("02-09-2023", "PP/1", "Prime Packaging", "400", "bag", "12.75"),          # another supplier: left out
         ("15-10-2023", "SC/3", "Shakti Chemicals Pvt Ltd", "-10", "kg", "180.00")]  # a debit note: left out


def _material(line_text=""):
    return {"fact_id": "F-9100", "kind": "main_material", "subject": "main_material", "statement": "synthetic",
            "value": {"type": "main_material", "v": {"unit": "KG", "suppliers": ["Shakti Chemicals Pvt Ltd"],
                                                    "line_text": line_text}},
            "scope": {"periods": []}, "status": "active", "recorded_by": PERSON}


def _payload(tmp_path, facts):
    job_dir, job, r6 = LF.job_with_files(tmp_path, [LF.purchase_register("F9", BILLS)], extra_facts=facts)
    assert r6["status"] == "passed", r6["problems"]
    r7 = LF.step7(job_dir, job, tmp_path, timeout=True)
    assert r7["status"] == "passed", r7["problems"]
    inputs = load_inputs(job_dir)
    p1, p2 = engine_py.run(inputs), engine_sql.run(inputs)
    assert canonical.dumps(p1) == canonical.dumps(p2), "the two engines differ"
    return p1


def _m(p, mid, period="FY23-24"):
    m = next(m for m in p["metrics"] if m["id"] == mid and m["period"] == period)
    return m["value"], m["reason"]


def _q10(x: Decimal) -> str:
    return str(x.quantize(Decimal("1e-10"), ROUND_HALF_EVEN))


def _shipped_fy23_24() -> Decimal:
    """Σ qty of the sample's own sales lines dated in FY 2023-24 (all print 'bag'), read from the proved extraction."""
    e = json.loads((LF.SAMPLE / "proved" / "F2.extraction.json").read_text(encoding="utf-8"))
    return sum((Decimal(ln["qty"]) for r in e["records"] if date(2023, 4, 1) <= date.fromisoformat(r["date"])
                <= date(2024, 3, 31) and Decimal(r["amount"]) >= 0 for ln in r["lines"] if ln["qty"] is not None),
               Decimal(0))


def test_the_rate_is_value_over_quantity_of_the_named_suppliers_lines_in_its_unit(tmp_path) -> None:
    p = _payload(tmp_path, [_material()])
    assert Decimal(_m(p, "material_quantity")[0]) == Decimal(150)              # Kgs and kg are one unit id
    assert Decimal(_m(p, "material_value")[0]) == Decimal("27125.00")          # 18,000 + 9,125
    assert _m(p, "material_rate_per_unit")[0] == _q10(Decimal("27125.00") / 150)
    assert _m(p, "material_in_per_unit_out")[0] == _q10(Decimal(150) / _shipped_fy23_24())


def test_line_text_narrows_the_lines_and_no_fact_means_not_measurable(tmp_path) -> None:
    p = _payload(tmp_path / "a", [_material(line_text="packing")])
    assert _m(p, "material_quantity") == (None, "no_records")                  # the lines say "Raw material"
    p = _payload(tmp_path / "b", [])
    assert _m(p, "material_value") == (None, "no_main_material")
    assert _m(p, "material_rate_per_unit")[0] is None


def test_mixed_sales_units_make_the_yield_not_measurable(tmp_path) -> None:
    jd = _job_with_lines(tmp_path, [(0, "P1", 30_000, [_line("10", "Drums", "200.00"), _line("2", "containers", "100.00")],
                                     None)])
    p = _both(jd)
    shipped = next(m for m in p["metrics"] if m["id"] == "units_shipped_one_unit" and m["period"] == "FY2022")
    assert (shipped["value"], shipped["reason"]) == (None, "sales_units_mixed")
