"""Compute engine 2 (pg.compute_sql, DuckDB SQL), contract v32: a sales register printing invoices in several currencies.

Built from the synthetic export register (reader A, step 6 hand-off and freeze) and checked against its answer key
only (`controls` totals and printed rates, `records` currencies), never against engine 1 (CONTRACT.md §1, §8).
Expected values are exact `Decimal` products of the key's printed totals and printed rates.
"""

from __future__ import annotations

import copy
import hashlib
import json
import sys
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT / "packages" / "py") not in sys.path:
    sys.path.insert(0, str(ROOT / "packages" / "py"))

from pg.compute.inputs import load_inputs  # noqa: E402
from pg.compute_sql import engine as sql_engine  # noqa: E402
from pg.core import canonical  # noqa: E402

DOC = "export_sales_register_fy2023-24.xlsx"
SYN = ROOT / "development-and-testing" / "testdata" / "synthetic"
TRUTH = json.loads((SYN / "truth" / f"{DOC}.json").read_text("utf-8"))
CTL = TRUTH["controls"]
FID = "REG"
FY = "FY23-24"
JOB = {"job_id": "00000000-0000-4000-8000-0000000003a2", "job_code": "J-CUR-0032", "client_code": "C-CUR",
       "client_id": "00000000-0000-4000-8000-0000000003c2", "client_name": "Kaveri Pickle Exports (synthetic)",
       "country": "IN", "currency": "INR", "fy_start_month": 4, "is_synthetic": True}


def _envelope() -> dict:
    from pg.freeze.handoff import for_freeze
    from pg.parsers import inventory_a, read_a
    from pg.pipeline.runs import IN_LOCALE
    from pg.recipes import templates
    data = (SYN / "corpus" / DOC).read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    ctx = {"job_id": JOB["job_id"], "file_id": FID, "file_sha256": sha, "doc": DOC, "format": "xlsx",
           "currency": "INR", "locale": dict(IN_LOCALE)}
    inv = inventory_a(data, "xlsx", sha)
    ext = read_a(inv, templates()["synthetic_export_sales_register"][0], ctx)
    return for_freeze(ext, inv)


ENV = _envelope()


def _build(out: Path, env: dict, held: set[str] = frozenset()) -> Path:
    from pg.freeze.store import freeze
    from pg.labels.step7 import LABELS_SCHEMA
    out.mkdir(parents=True)
    canonical.write(out / "job.json", JOB)
    (out / "facts.json").write_text("[]", encoding="utf-8")
    freeze(out / "step6" / "fact_store" / "v1", [env], job_id=JOB["job_id"], trust={FID: "single"})
    rows = [{"record_id": r["record_id"], "file_id": FID, "party_key": "", "category": "n/a",
             "hold": "yes" if r["record_id"] in held else "no", "feeds": "yes", "account_class": "n/a",
             "as_at": "", "bank_account": "", "payee_kind": "n/a", "label_source": "test", "tag": "A"}
            for r in env["records"]]
    (out / "step7").mkdir()
    pq.write_table(pa.Table.from_pylist(rows, schema=LABELS_SCHEMA), out / "step7" / "labels.parquet")
    return out


def _run(job_dir: Path) -> dict:
    return sql_engine.run(load_inputs(job_dir))


def _metric(payload: dict, mid: str, pid: str) -> dict:
    return next(m for m in payload["metrics"] if m["id"] == mid and m["period"] == pid)


def _key_count(cur: str) -> int:
    return sum(1 for r in TRUTH["records"] if r["currency"] == cur)


D = Decimal


def _six(x: Decimal) -> str:
    return str(x.quantize(D("0.000001")))   # exact here: every product has at most 4 decimal places


@pytest.fixture(scope="module")
def clean(tmp_path_factory) -> dict:
    return _run(_build(tmp_path_factory.mktemp("cur") / "job", copy.deepcopy(ENV)))


def test_revenue_converted_at_printed_rates(clean):
    expected = D(CTL["total_inr"]) + D(CTL["total_eur"]) * D(CTL["rate_eur"]) + D(CTL["total_usd"]) * D(CTL["rate_usd"])
    m = _metric(clean, "revenue_invoiced", FY)
    assert clean["contract_version"] == "40"
    assert m["status"] == "ok" and m["reason"] is None
    assert D(m["value"]) == expected
    assert m["record_count"] == len(TRUTH["records"])


def test_currency_conversions_listed(clean):
    items = clean["currency_conversions"]
    eur_conv = D(CTL["total_eur"]) * D(CTL["rate_eur"])
    usd_conv = D(CTL["total_usd"]) * D(CTL["rate_usd"])
    assert items == [
        {"file_id": FID, "currency": "EUR", "rate": CTL["rate_eur"], "records": _key_count("EUR"),
         "original_total": _six(D(CTL["total_eur"])), "converted_total": _six(eur_conv)},
        {"file_id": FID, "currency": "USD", "rate": CTL["rate_usd"], "records": _key_count("USD"),
         "original_total": _six(D(CTL["total_usd"])), "converted_total": _six(usd_conv)},
    ]


def test_missing_printed_rate_makes_sales_not_measurable(tmp_path):
    env = copy.deepcopy(ENV)
    del env["controls"]["conversion"]["rates"]["USD"]
    payload = _run(_build(tmp_path / "job", env))
    m = _metric(payload, "revenue_invoiced", FY)
    assert m == {"id": "revenue_invoiced", "period": FY, "value": None, "status": "not_measurable",
                 "reason": "no_printed_rate", "record_count": None}
    usd = next(i for i in payload["currency_conversions"] if i["currency"] == "USD")
    assert usd == {"file_id": FID, "currency": "USD", "rate": None, "records": _key_count("USD"),
                   "original_total": _six(D(CTL["total_usd"])), "converted_total": None}
    eur = next(i for i in payload["currency_conversions"] if i["currency"] == "EUR")
    assert eur["rate"] == CTL["rate_eur"] and eur["converted_total"] is not None


def test_held_invoice_left_out_before_conversion(tmp_path):
    first_eur = next(r for r in TRUTH["records"] if r["currency"] == "EUR")
    rec = next(r for r in ENV["records"] if r["invoice_no"] == first_eur["invoice_no"])
    payload = _run(_build(tmp_path / "job", copy.deepcopy(ENV), held={rec["record_id"]}))
    eur_left = D(CTL["total_eur"]) - D(first_eur["amount"])
    expected = (D(CTL["total_inr"]) + eur_left * D(CTL["rate_eur"])
                + D(CTL["total_usd"]) * D(CTL["rate_usd"]))
    m = _metric(payload, "revenue_invoiced", FY)
    assert m["status"] == "ok" and D(m["value"]) == expected
    assert m["record_count"] == len(TRUTH["records"]) - 1
    eur = next(i for i in payload["currency_conversions"] if i["currency"] == "EUR")
    assert eur["records"] == _key_count("EUR")          # held ones included in the count
    assert eur["original_total"] == _six(eur_left)
    assert eur["converted_total"] == _six(eur_left * D(CTL["rate_eur"]))


def test_price_per_unit_converts_line_values_v33(tmp_path):
    """v33 §7: a counting line of an invoice in another currency adds value x the file's printed rate; the row lists
    the sorted printed currencies of the invoices it sums. Quantities are never converted."""
    first = {cur: next(r for r in TRUTH["records"] if r["currency"] == cur) for cur in ("EUR", "INR")}
    env = copy.deepcopy(ENV)
    for cur, key_rec in first.items():
        rec = next(r for r in env["records"] if r["invoice_no"] == key_rec["invoice_no"])
        rec["lines"] = [{"qty": "100", "unit": "kg", "rate": None, "value": key_rec["amount"],
                         "description": "synthetic line"}]
    payload = _run(_build(tmp_path / "job", env))
    assert payload["contract_version"] == "40"
    rows = [r for r in payload["price_per_unit_by_customer"][FY]["rows"] if r["unit"] == "kg"]
    assert len(rows) == 1
    row = rows[0]
    value = D(first["INR"]["amount"]) + D(first["EUR"]["amount"]) * D(CTL["rate_eur"])
    assert D(row["quantity"]) == D("200")
    assert D(row["value"]) == value
    assert row["currencies"] == ["EUR", "INR"]
    assert D(row["price"]) == (value / D("200")).quantize(D("0.0000000001"), rounding="ROUND_HALF_EVEN")
