"""Plan A3 (2026-11-30): the Indian sample's export-register add-on (development-and-testing/testdata/sample_in/customers,
file F6: four more customers, two of them billed in US dollars at a printed rate, and credit notes) through steps 6-8,
checked against independent truth: the add-on's answer key (its generator, in integer paise) plus the sample's own
sales register summed here from its CSV (never an engine). Both engines must agree byte for byte.
"""

from __future__ import annotations

import csv
import importlib.util
import json
from datetime import date
from decimal import Decimal

import ledger_fixture as LF
from pg.core.registry import ROOT
from pg.efm.step8 import run_step8
from test_purchase_rows import _both

ADDON = ROOT / "development-and-testing" / "testdata" / "sample_in" / "customers"
KEY = json.loads((ADDON / "key.json").read_text(encoding="utf-8"))
FILES = ("key.json", "proved/F6.extraction.json", "source/export_sales_register_FY23-24_to_FY26-27Q1.csv")


def _addon() -> dict:
    env = json.loads((ADDON / "proved" / "F6.extraction.json").read_text(encoding="utf-8"))
    return {"envelope": env, "bytes": (ADDON / "source" / env["doc"]).read_bytes()}


def _job(tmp_path):
    job_dir, job, r6 = LF.job_with_files(tmp_path, [_addon()])
    assert r6["status"] == "passed", r6["problems"]
    r7 = LF.step7(job_dir, job, tmp_path, timeout=True)
    assert r7["status"] == "passed", r7["problems"]
    return job_dir


def _paise(printed: str) -> int:
    whole, _, frac = printed.replace(",", "").partition(".")
    return int(whole) * 100 + int((frac + "00")[:2])


def _sample_sales() -> list[tuple[date, str, int]]:
    """(date, customer, paise) of each invoice of the sample's own sales register, from its CSV."""
    (path,) = (LF.SAMPLE / "source").glob("sales_register_*.csv")
    out = []
    with path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if row["Date"] and row["Invoice Total"]:
                d, m, y = (int(x) for x in row["Date"].split("-"))
                out.append((date(y, m, d), row["Customer"], _paise(row["Invoice Total"])))
    return out


def _range(period: str) -> tuple[date, date]:
    if period.startswith("M"):
        y, m = int(period[1:5]), int(period[6:8])
        nxt = date(y + (m == 12), m % 12 + 1, 1)
        return date(y, m, 1), date.fromordinal(nxt.toordinal() - 1)
    start = 2000 + int(period[2:4])
    if "Q" not in period:
        return date(start, 4, 1), date(start + 1, 3, 31)
    q = int(period[-1])
    first = date(start + (q == 4), 3 * q + 1 if q < 4 else 1, 1)
    last_m = first.month + 2
    nxt = date(first.year + (last_m == 12), last_m % 12 + 1, 1)
    return first, date.fromordinal(nxt.toordinal() - 1)


def test_the_generator_writes_the_same_bytes_twice(tmp_path) -> None:
    spec = importlib.util.spec_from_file_location("customers_gen", ADDON / "generate.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    gen.main(tmp_path)
    for rel in FILES:
        assert (tmp_path / rel).read_bytes() == (ADDON / rel).read_bytes(), rel


def test_steps_6_to_8_pass_with_the_export_register(tmp_path) -> None:
    r8 = run_step8(_job(tmp_path), replay_dir=LF.SAMPLE / "replay")       # both engines byte-equal, gate G8
    assert r8["status"] == "passed", r8.get("problems")


def test_sales_and_the_largest_customers_share_are_what_both_keys_say(tmp_path) -> None:
    p = _both(_job(tmp_path))
    got = {(m["id"], m["period"]): m["value"] for m in p["metrics"]}
    sample = _sample_sales()
    checked = 0
    for period, want in KEY["periods"].items():
        if period == "ALL":
            continue
        a, b = _range(period)
        base = [(c, v) for d, c, v in sample if a <= d <= b]
        revenue = Decimal(sum(v for _, v in base)) / 100 + Decimal(want["sales_net"])
        assert Decimal(got[("revenue_invoiced", period)]) == revenue, period
        checked += 1
        if period.startswith("M"):
            continue                                   # top_customer_share is read by quarter and year only
        nets: dict[str, Decimal] = {k: Decimal(v) for k, v in want["net_by_customer"].items()}
        for c, v in base:
            nets[c] = nets.get(c, Decimal(0)) + Decimal(v) / 100
        top = max(nets.values()) / revenue
        assert abs(Decimal(got[("top_customer_share", period)]) - top) < Decimal("1e-9"), period
    assert checked >= 50                                # 13 quarters, 4 years and 39 months


def test_dollar_invoices_are_converted_only_at_the_printed_rate(tmp_path) -> None:
    p = _both(_job(tmp_path))
    (conv,) = [c for c in p["currency_conversions"] if c["file_id"] == "F6"]
    assert conv["currency"] == "USD" and conv["rate"] == KEY["rate"]["USD"]
    # v32 §7: the totals of the dollar records ignoring sign (credit notes count by size), before and after the rate
    usd = [abs(Decimal(r["amount"])) for r in _addon()["envelope"]["records"] if r["currency"] == "USD"]
    assert Decimal(conv["original_total"]) == sum(usd)
    assert Decimal(conv["converted_total"]) == sum(usd) * Decimal(KEY["rate"]["USD"])
    assert conv["records"] == len(usd)
