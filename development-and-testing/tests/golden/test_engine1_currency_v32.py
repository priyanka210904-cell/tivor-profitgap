"""Contract v32 (PROGRESS D115), engine 1 only: a sales register printing invoices in several currencies is converted to
the job's currency at the rates the register itself prints, and only those.

Independent truth (CLAUDE.md §4.4): the synthetic register's answer key (generator g7), never the reading or the engine:
sales = INR total + EUR total x printed EUR rate + USD total x printed USD rate, exact. Engine 2 is not read or run
here (04 §10.4 rule 2).
"""

from __future__ import annotations

import copy
import hashlib
import json
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from pg.compute.inputs import load_inputs
from pg.compute_py import engine as e1
from pg.core import canonical
from pg.freeze.handoff import for_freeze
from pg.freeze.store import freeze, read_records
from pg.labels.step7 import LABELS_SCHEMA

ROOT = Path(__file__).resolve().parents[3]
SYN = ROOT / "development-and-testing" / "testdata" / "synthetic"
DOC = "export_sales_register_fy2023-24.xlsx"
FY = "FY23-24"
JOB = {"client_code": "C-CURRENCY", "client_id": "00000000-0000-4000-8000-0000000000d1",
       "client_name": "Demo Agro Foods Pvt Ltd (synthetic)", "country": "IN", "currency": "INR",
       "fy_start_month": 4, "is_synthetic": True, "job_code": "J-CURRENCY-SYN",
       "job_id": "00000000-0000-4000-8000-0000000000d2"}


def key() -> dict:
    return json.loads((SYN / "truth" / f"{DOC}.json").read_text(encoding="utf-8"))


def envelope() -> dict:
    """Reader A's reading of the register (step 4), as step 6 takes it."""
    from pg.parsers import inventory_a, read_a
    from pg.pipeline.runs import IN_LOCALE
    from pg.recipes import templates
    data = (SYN / "corpus" / DOC).read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    ctx = {"job_id": JOB["job_id"], "file_id": "REG", "file_sha256": sha, "doc": DOC, "format": "xlsx",
           "currency": "INR", "locale": dict(IN_LOCALE)}
    inv = inventory_a(data, "xlsx", sha)
    return for_freeze(read_a(inv, templates()["synthetic_export_sales_register"][0], ctx), inv)


def payload(tmp: Path, env: dict, hold=()) -> dict:
    job_dir = tmp / "J"
    store = job_dir / "step6" / "fact_store" / "v1"
    freeze(store, [env], job_id=JOB["job_id"], trust={env["file_id"]: "single"})
    canonical.write(job_dir / "job.json", JOB)
    canonical.write(job_dir / "facts.json", [])
    rows = [{"record_id": r["record_id"], "file_id": env["file_id"], "party_key": "", "category": "n/a",
             "label_source": "test", "tag": "A", "hold": "yes" if r["record_id"] in hold else "no",
             "account_class": "n/a", "as_at": "", "feeds": "yes", "bank_account": "", "payee_kind": "n/a"}
            for r in read_records(store / "records" / f"{env['file_id']}.parquet")]
    (job_dir / "step7").mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist(rows, schema=LABELS_SCHEMA), job_dir / "step7" / "labels.parquet")
    return e1.Engine(load_inputs(job_dir)).payload()[0]


def metric(p: dict, mid: str, period: str = FY) -> dict:
    return next(m for m in p["metrics"] if (m["id"], m["period"]) == (mid, period))


@pytest.fixture(scope="module")
def env() -> dict:
    return envelope()


def test_sales_are_the_inr_invoices_plus_each_currency_at_its_printed_rate(tmp_path, env):
    k = key()["controls"]
    want = Decimal(k["total_inr"]) + Decimal(k["total_eur"]) * Decimal(k["rate_eur"]) \
        + Decimal(k["total_usd"]) * Decimal(k["rate_usd"])
    p = payload(tmp_path, env)
    m = metric(p, "revenue_invoiced")
    assert m["status"] == "ok" and Decimal(m["value"]) == want
    assert p["contract_version"] == "40"


def test_the_payload_lists_each_conversion_with_its_printed_rate(tmp_path, env):
    k = key()
    conv = payload(tmp_path, env)["currency_conversions"]
    count = {c: sum(1 for r in k["records"] if r["currency"] == c) for c in ("EUR", "USD")}
    assert [(c["file_id"], c["currency"], c["rate"], c["records"]) for c in conv] == \
        [("REG", "EUR", k["controls"]["rate_eur"], count["EUR"]), ("REG", "USD", k["controls"]["rate_usd"], count["USD"])]
    for c, cur in zip(conv, ("eur", "usd")):
        assert Decimal(c["original_total"]) == Decimal(k["controls"][f"total_{cur}"])
        assert Decimal(c["converted_total"]) == Decimal(k["controls"][f"total_{cur}"]) * Decimal(k["controls"][f"rate_{cur}"])


def test_a_currency_with_no_printed_rate_is_never_converted_and_its_period_is_not_measurable(tmp_path, env):
    no_usd = copy.deepcopy(env)
    del no_usd["controls"]["conversion"]["rates"]["USD"]
    p = payload(tmp_path, no_usd)
    m = metric(p, "revenue_invoiced")
    assert (m["status"], m["reason"], m["value"]) == ("not_measurable", "no_printed_rate", None)
    usd = next(c for c in p["currency_conversions"] if c["currency"] == "USD")
    assert usd["rate"] is None and usd["converted_total"] is None


def test_a_held_foreign_invoice_is_left_out_before_it_is_converted(tmp_path, env):
    k = key()
    first_eur = next(i for i, r in enumerate(k["records"]) if r["currency"] == "EUR")
    held = env["records"][first_eur]["record_id"]
    p = payload(tmp_path, env, hold={held})
    want = Decimal(k["controls"]["total_inr"]) \
        + (Decimal(k["controls"]["total_eur"]) - Decimal(k["records"][first_eur]["amount"])) * Decimal(k["controls"]["rate_eur"]) \
        + Decimal(k["controls"]["total_usd"]) * Decimal(k["controls"]["rate_usd"])
    assert Decimal(metric(p, "revenue_invoiced")["value"]) == want


# ---- contract v33: price per unit by customer, in the job's currency ----

def test_price_per_unit_converts_each_lines_value_at_its_invoices_printed_rate(tmp_path, env):
    """v33: one customer's EUR invoice and INR invoice, 100 kg each: value = INR amount + EUR amount x printed rate,
    quantity 200 kg; the row says which printed currencies it came from. Truth: the answer key's amounts."""
    k = key()
    eur = next(i for i, r in enumerate(k["records"]) if r["currency"] == "EUR")
    inr = next(i for i, r in enumerate(k["records"]) if r["currency"] == "INR")
    priced = copy.deepcopy(env)
    for i in (eur, inr):
        priced["records"][i]["lines"] = [{"qty": "100", "unit": "kg", "rate": None, "value": k["records"][i]["amount"],
                                          "description": "synthetic line"}]
    p = payload(tmp_path, priced)
    assert p["contract_version"] == "40"
    (row,) = [r for r in p["price_per_unit_by_customer"][FY]["rows"] if r["unit"] == "kg"]
    value = Decimal(k["records"][inr]["amount"]) + Decimal(k["records"][eur]["amount"]) * Decimal(k["controls"]["rate_eur"])
    assert (Decimal(row["quantity"]), Decimal(row["value"]), row["currencies"]) == (Decimal(200), value, ["EUR", "INR"])
    assert Decimal(row["price"]) == (value / 200).quantize(Decimal("1e-10"))
