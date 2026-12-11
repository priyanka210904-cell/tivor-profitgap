"""Item 7.4: `owner_formula_result` (04 §8: the owner's own P/L formula is a `kind: formula` fact, a `formula_ast` of
metric ids joined by + and −, "computed by code next to the standard margin ladder"; 04 §12; R-103) with the owner's
answers of 2026-10-23: two active formula facts → not measurable; the fact's scope.periods limits the periods; tag D.
Contract v14 `owner_formula()`, both engines.

Synthetic jobs (development-and-testing/tests/steps78/test_match_check.py `_job`: 1 Mar 2022 onward, a US calendar year). Expected values are
worked out here from the planted amounts, never read from an engine.
"""

from __future__ import annotations

import json
from decimal import Decimal

import pyarrow.parquet as pq

from pg.compute.formula import parse
from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.efm.build import build_efm
from test_match_check import _job
from test_purchase_rows import _both

PERSON = "00000000-0000-4000-8000-000000000002"
INV = [(0, "P1", 10_000)]
BANK = [(5, "P1", 10_000, "customer_receipts"), (10, "P2", -50_000, "raw_material"), (15, "P3", -2_000, "interest_paid")]
OWNER = "metric(revenue_invoiced) - metric(operating_spend) - metric(interest_cost)"
RESULT = Decimal("100.00") - Decimal("500.00") - Decimal("20.00")


def _fact(fid="F-0950", text=OWNER, status="active", recorded_by=PERSON, periods=(), value=None):
    return {"fact_id": fid, "kind": "formula", "subject": "owner_pl", "statement": "The owner's own P/L (synthetic).",
            "value": value or {"type": "formula_ast", "v": parse(text)}, "scope": {"periods": list(periods)},
            "status": status, "recorded_by": recorded_by}


def _m(payload, period="FY2022"):
    m = next(m for m in payload["metrics"] if m["id"] == "owner_formula_result" and m["period"] == period)
    return m["value"], m.get("reason")


def test_the_owners_formula_is_computed_from_the_models_own_figures(tmp_path) -> None:
    value, reason = _m(_both(_job(tmp_path, INV, BANK, facts=[_fact()])))
    assert reason is None and Decimal(value) == RESULT


def test_without_a_formula_fact_it_is_not_measurable(tmp_path) -> None:
    assert _m(_both(_job(tmp_path, INV, BANK))) == (None, "no_owner_formula")


def test_two_active_formulas_make_it_not_measurable(tmp_path) -> None:
    two = [_fact("F-0950"), _fact("F-0951", "metric(revenue_invoiced) - metric(operating_spend)")]
    assert _m(_both(_job(tmp_path / "a", INV, BANK, facts=two))) == (None, "two_owner_formulas")
    superseded = [_fact("F-0950", status="superseded"), _fact("F-0951")]   # only one is active: it counts
    assert Decimal(_m(_both(_job(tmp_path / "b", INV, BANK, facts=superseded)))[0]) == RESULT


def test_a_formula_no_person_recorded_does_not_count(tmp_path) -> None:
    assert _m(_both(_job(tmp_path, INV, BANK, facts=[_fact(recorded_by=None)]))) == (None, "no_owner_formula")


def test_a_formula_that_is_not_metric_ids_with_plus_and_minus_is_refused(tmp_path) -> None:
    ratio = _fact(value={"type": "formula_ast", "v": parse("ratio(metric(revenue_invoiced), metric(operating_spend))")})
    text = _fact(value={"type": "text", "v": "sales minus costs"})
    unknown = _fact(value={"type": "formula_ast", "v": {"op": "metric", "id": "no_such_metric", "key": None,
                                                        "period": None}})
    for n, f in enumerate((ratio, text, unknown)):
        assert _m(_both(_job(tmp_path / str(n), INV, BANK, facts=[f]))) == (None, "owner_formula_invalid")


def test_the_facts_scope_limits_the_periods(tmp_path) -> None:
    p = _both(_job(tmp_path, INV, BANK, facts=[_fact(periods=["FY2022Q1"])]))
    assert _m(p, "FY2022") == (None, "out_of_scope")
    assert Decimal(_m(p, "FY2022Q1")[0]) == RESULT                     # every planted line is in Q1


def test_the_model_tags_it_worked_out_and_names_the_fact_and_its_figures(tmp_path) -> None:
    jd = _job(tmp_path, INV, BANK, facts=[_fact()])
    inputs = load_inputs(jd)
    payload, provenance = engine_py.run_with_provenance(inputs)
    labels = {r["record_id"]: r for r in pq.read_table(inputs.labels_path).to_pylist()}
    job = json.loads((jd / "job.json").read_text(encoding="utf-8"))
    efm = build_efm(version=1, job=job, payload=payload, provenance=provenance, registry=inputs.registry, labels=labels,
                    manifest=inputs.manifest, facts_sha="0" * 64, registry_sha="0" * 64, xtests=[],
                    engine_payload_sha="0" * 64, period_range=inputs.period_range, owner_formula=inputs.owner_formula)
    fig = next(m for m in efm["metrics"] if m["id"] == "owner_formula_result" and m["period"] == "FY2022")
    assert (fig["tag"], fig["status"]) == ("D", "derived")
    assert {"fact:F-0950", "revenue_invoiced", "operating_spend", "interest_cost"} <= set(fig["depends_on"])


def _efm(jd):
    inputs = load_inputs(jd)
    payload, provenance = engine_py.run_with_provenance(inputs)
    labels = {r["record_id"]: r for r in pq.read_table(inputs.labels_path).to_pylist()}
    job = json.loads((jd / "job.json").read_text(encoding="utf-8"))
    return build_efm(version=1, job=job, payload=payload, provenance=provenance, registry=inputs.registry,
                     labels=labels, manifest=inputs.manifest, facts_sha="0" * 64, registry_sha="0" * 64, xtests=[],
                     engine_payload_sha="0" * 64, period_range=inputs.period_range,
                     owner_formula=inputs.owner_formula)


def test_r103_a_formula_that_differs_from_the_standard_margin_carries_a_note_with_both_figures(tmp_path) -> None:
    """Part B4 (owner 2026-10-26): the owner's P/L (here after interest) differs from the margin before interest."""
    efm = _efm(_job(tmp_path, INV, BANK, facts=[_fact()]))
    fig = next(m for m in efm["metrics"] if m["id"] == "owner_formula_result" and m["period"] == "FY2022")
    margin = Decimal("100.00") - Decimal("500.00")                     # revenue invoiced − operating spend
    assert Decimal(fig["value"]) == RESULT
    assert Decimal(fig["conflict_note"]["operating_margin"]) == margin
    cav = [c for c in efm["caveats"] if c["kind"] == "owner_formula_differs" and c["period"] == "FY2022"]
    assert len(cav) == 1 and Decimal(cav[0]["owner_formula_result"]) == RESULT
    assert Decimal(cav[0]["operating_margin"]) == margin
    assert (fig["tag"], fig["status"]) == ("D", "derived")               # a note, never a block or a change of value


def test_r103_no_note_when_the_formula_equals_the_standard_margin_or_is_missing(tmp_path) -> None:
    same = _fact(text="metric(revenue_invoiced) - metric(operating_spend)")
    efm = _efm(_job(tmp_path / "a", INV, BANK, facts=[same]))
    fig = next(m for m in efm["metrics"] if m["id"] == "owner_formula_result" and m["period"] == "FY2022")
    assert "conflict_note" not in fig
    assert not [c for c in efm["caveats"] if c["kind"] == "owner_formula_differs"]
    none = _efm(_job(tmp_path / "b", INV, BANK))
    assert not [c for c in none["caveats"] if c["kind"] == "owner_formula_differs"]
