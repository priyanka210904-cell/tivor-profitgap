"""Decision 17 stage 2, part 6.3: the Indian sample's purchase-register add-on (development-and-testing/testdata/sample_in/purchases) through
steps 6-8, checked against its answer key (worked out by its generator in integer paise, never by an engine).

The add-on joins the sample's bank-statement version (development-and-testing/tests/steps78/ledger_fixture.py) as file F5. No registered
metric reads purchase rows yet (their metrics wait for the owner, part 6.4), so the key is checked through the
test-only purchase metrics of development-and-testing/tests/steps78/test_purchase_rows.py on a copy of the registry.
"""

from __future__ import annotations

import importlib.util
import json
from decimal import Decimal

import ledger_fixture as LF
from pg.core.registry import ROOT
from pg.efm.step8 import run_step8
from test_purchase_rows import _both, _registry

ADDON = ROOT / "development-and-testing" / "testdata" / "sample_in" / "purchases"
KEY = json.loads((ADDON / "key.json").read_text(encoding="utf-8"))["periods"]


def _addon() -> dict:
    env = json.loads((ADDON / "proved" / "F5.extraction.json").read_text(encoding="utf-8"))
    return {"envelope": env, "bytes": (ADDON / "source" / env["doc"]).read_bytes()}


def _job(tmp_path):
    job_dir, job, r6 = LF.job_with_files(tmp_path, [_addon()])
    assert r6["status"] == "passed", r6["problems"]
    r7 = LF.step7(job_dir, job, tmp_path, timeout=True)
    assert r7["status"] == "passed", r7["problems"]
    return job_dir


def test_the_generator_writes_the_same_bytes_twice(tmp_path) -> None:
    spec = importlib.util.spec_from_file_location("purchases_gen", ADDON / "generate.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    gen.main(tmp_path)
    for rel in ("key.json", "proved/F5.extraction.json", "source/purchase_register_FY23-24_to_FY26-27Q1.csv"):
        assert (tmp_path / rel).read_bytes() == (ADDON / rel).read_bytes(), rel


def test_steps_6_to_8_pass_with_the_purchase_register(tmp_path) -> None:
    job_dir = _job(tmp_path)
    r8 = run_step8(job_dir, replay_dir=LF.SAMPLE / "replay")       # both engines byte-equal, gate G8
    assert r8["status"] == "passed", r8.get("problems")


def test_both_engines_give_the_answer_key_for_every_year_and_quarter(tmp_path) -> None:
    p = _both(_job(tmp_path), _registry(tmp_path))
    got = {(m["id"], m["period"]): m["value"] for m in p["metrics"] if m["id"].startswith("t_")}
    checked = 0
    for period, want in KEY.items():
        if ("t_purchases_billed", period) not in got or got[("t_purchases_billed", period)] is None:
            continue
        assert Decimal(got[("t_purchases_billed", period)]) == Decimal(want["billed"]), period
        assert Decimal(got[("t_purchase_notes", period)]) == Decimal(want["debit_notes"]), period
        assert got[("t_purchase_bills", period)] == want["bills"], period
        assert Decimal(got[("t_purchase_units", period)]) == Decimal(want["units_in"]), period
        assert Decimal(got[("t_top_supplier_net", period)]) == Decimal(want["top_supplier_net"]), period
        checked += 1
    assert checked >= 16                      # three fiscal years, their quarters, Q1 of the fourth, and ALL


def test_the_suppliers_the_bank_pays_share_their_payees_keys(tmp_path) -> None:
    job_dir = _job(tmp_path)
    names = {n["name_as_printed"]: n["party_key"] for n in LF.read(job_dir / "step7" / "names.json")}
    labels = LF.read(job_dir / "step7" / "labels.json")
    env = _addon()["envelope"]
    key_of = {r["vendor"]: labels[r["record_id"]]["party_key"] for r in env["records"]}
    assert key_of["Shakti Chemicals Pvt Ltd"] == names["SHAKTI CHEMICALS PVT LTD"]
    assert key_of["Prime Packaging"] == names["PRIME PACKAGING"]
    bank_keys = {lab["party_key"] for rid, lab in labels.items() if rid.startswith("F1-")}
    assert key_of["Malabar Spices Co"] not in bank_keys                  # a supplier the bank never pays


# ---------------------------------------------------------------- part 6.4: the owner-approved purchase metrics

def test_the_purchase_metrics_give_the_answer_key(tmp_path) -> None:
    """P1 purchases_billed, P2 purchase_bill_count, P3 supplier_share (owner approval 2026-10-23), both engines."""
    from decimal import ROUND_HALF_EVEN
    p = _both(_job(tmp_path))
    got = {(m["id"], m["period"]): m for m in p["metrics"]}
    checked = 0
    for period, want in KEY.items():
        billed = got.get(("purchases_billed", period))
        if billed is None or billed["value"] is None:
            continue
        assert Decimal(billed["value"]) == Decimal(want["net"]), period
        assert got[("purchase_bill_count", period)]["value"] == want["bills_only"], period
        share = (Decimal(want["top_supplier_net"]) / Decimal(want["net"])).quantize(Decimal("1e-10"), ROUND_HALF_EVEN)
        assert Decimal(got[("supplier_share", period)]["value"]) == share, period
        checked += 1
    assert checked >= 16


def test_the_top_suppliers_table_lists_each_suppliers_net_largest_first(tmp_path) -> None:
    job_dir = _job(tmp_path)
    p = _both(job_dir)
    names = {n["party_key"]: n["name_as_printed"] for n in LF.read(job_dir / "step7" / "names.json")}
    env = _addon()["envelope"]
    printed_of = {LF.read(job_dir / "step7" / "labels.json")[r["record_id"]]["party_key"]: r["vendor"]
                  for r in env["records"]}
    for period in ("FY23-24", "FY24-25", "FY25-26"):
        rows = p["tables"]["top_suppliers"][period]
        want = KEY[period]["net_by_supplier"]
        assert [Decimal(r["purchases_billed"]) for r in rows] == sorted((Decimal(v) for v in want.values()), reverse=True)
        assert {printed_of[r["key"]]: Decimal(r["purchases_billed"]) for r in rows} == \
            {k: Decimal(v) for k, v in want.items()}, (period, names)


def test_without_a_purchase_register_the_purchase_metrics_are_not_measurable(tmp_path) -> None:
    job_dir, job, r6 = LF.job_with_files(tmp_path, [])
    assert LF.step7(job_dir, job, tmp_path, timeout=True)["status"] == "passed"
    p = _both(job_dir)
    for mid in ("purchases_billed", "purchase_bill_count", "supplier_share"):
        m = next(m for m in p["metrics"] if m["id"] == mid and m["period"] == "FY24-25")
        assert (m["value"], m["reason"]) == (None, "source_missing"), mid
