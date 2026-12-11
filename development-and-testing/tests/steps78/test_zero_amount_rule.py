"""The zero-amount rule (owner decision 2026-10-12: Option A; CONTRACT.md v2 §2.1, §4, §9 item 7).

A $0.00 bank line is money IN and is never a receipt for invoice matching. Step 7 (labels), engine 1 and
engine 2 must all apply the same direction, and the contract must state the rule one way only.
"""

import json
import re
from decimal import Decimal
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from helpers import KEY
from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.freeze.store import freeze, read_records
from pg.labels.registry import load_labels
from scripts import sample_steps as S

engine_sql = pytest.importorskip("pg.compute_sql.engine")
CONTRACT = Path(__file__).resolve().parents[3] / "packages" / "py" / "pg" / "compute" / "CONTRACT.md"


@pytest.fixture(scope="module")
def zero_job(tmp_path_factory):
    """The sample with one planted customer receipt set to $0.00, run through freeze and the real step 7."""
    base = tmp_path_factory.mktemp("zero")
    job_dir, job = S.prepare(regenerate=False, data_dir=base)
    envs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((S.SAMPLE / "proved").glob("*.extraction.json"))]
    rid = next(iter(KEY["matches"]))                      # a customer receipt the key says pays an invoice
    rec = next(r for r in envs[0]["records"] if r["record_id"] == rid)
    rec["amount"], rec["printed"]["amount"] = "0.00", "0.00"
    freeze(job_dir / "step6" / "fact_store" / "v1", envs, job_id=job["job_id"], trust={"F1": "single", "F2": "single"})
    r7 = S.step7(job_dir, job, data_dir=base)
    return job_dir, rid, r7


def test_step7_and_both_engines_treat_a_zero_line_as_money_in(zero_job):
    """Test 3: steps 7 and 8 agree on the direction of a $0.00 bank line."""
    job_dir, rid, r7 = zero_job
    assert r7["status"] == "passed", r7["problems"]

    # Step 7: the line's name is a customer (label memory). Step 7 only applies a category whose direction fits
    # the line, so an in-only category on this line proves step 7 treated it as money in.
    labels = {r["record_id"]: r for r in pq.read_table(job_dir / "step7" / "labels.parquet").to_pylist()}
    cat = load_labels().categories[labels[rid]["category"]]
    assert labels[rid]["category"] == "customer_receipts" and cat.direction == "in"

    # Both engines: the line is in the base set of "all bank receipts" (money in) and not of "all bank payments".
    inputs = load_inputs(job_dir)
    store = sorted((job_dir / "step6" / "fact_store").glob("v*"))[-1]
    bank = read_records(store / "records" / "F1.parquet")
    n_in = sum(1 for r in bank if r["amount"] >= 0)
    n_out = sum(1 for r in bank if r["amount"] < 0)
    assert any(r["record_id"] == rid and r["amount"] == Decimal(0) for r in bank)
    for run in (engine_py.run, engine_sql.run):
        counts = {(m["id"], m["period"]): m["record_count"] for m in run(inputs)["metrics"]}
        assert counts[("bank_in_total", "ALL")] == n_in, run.__module__
        assert counts[("bank_out_total", "ALL")] == n_out, run.__module__


def test_a_zero_line_is_never_a_receipt_in_either_engine(zero_job):
    job_dir, rid, _ = zero_job
    inputs = load_inputs(job_dir)
    for run in (engine_py.run, engine_sql.run):
        m = run(inputs)["matching"]
        assert rid not in {x["receipt_id"] for x in m["matches"]}, run.__module__
        assert rid not in m["unmatched_receipts"], run.__module__


def test_contract_states_the_zero_rule_one_way_only():
    """Test 4: CONTRACT.md must not again say both "> 0 is in" and "0 is in" for bank lines (the v1 contradiction)."""
    text = CONTRACT.read_text(encoding="utf-8")
    bank_rows = [ln for ln in text.splitlines() if ln.startswith("| `direction` |")]
    assert len(bank_rows) == 1, bank_rows
    bank_rule = bank_rows[0].split("|")[2]
    assert "`amount` ≥ 0, else `out`" in bank_rule, bank_rule
    assert not re.search(r"`amount` > 0, else `out`", text), "the v1 '> 0 is in' bank rule is back"
    assert "A bank line with amount exactly 0 is `in`" in text
    assert re.search(r"Receipts R: .*`amount > 0`", text), "§4 must keep zero lines out of matching"
    assert re.search(r"^7\. A bank line of exactly 0 is `in`; a zero receipt is never matched", text, re.M)
