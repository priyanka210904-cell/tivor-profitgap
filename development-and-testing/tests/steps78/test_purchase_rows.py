"""Decision 17 stage 2, parts 6.1 and 6.2: purchase-register rows in both engines (contract v10; 04 §6.3 "as
sales_register with `vendor`"), and step 7 giving each bill its supplier's party key, the same key the supplier's bank
payments get (the same name rules and alias facts as customers on sales rows).

The Indian synthetic sample (its bank-statement version, development-and-testing/tests/steps78/ledger_fixture.py) plus a made-up purchase
register, through step 6 and step 7, then both engines. No registered metric reads purchase rows yet (their metrics
wait for the owner, part 6.4), so the tests add test-only metrics to a copy of the registry: plain sums and counts
over purchase rows, checked against totals worked out here in paise from the bills the test writes.
"""

from __future__ import annotations

import shutil
from decimal import Decimal

import yaml

import ledger_fixture as LF
from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.compute_sql import engine as engine_sql
from pg.core import canonical
from pg.core.registry import ROOT

BILLS = [("12-05-2023", "PB/101", "Malabar Spices Co", "100", "kg", "180.00"),
         ("20-08-2023", "PB/102", "Malabar Spices Co", "50", "kg", "182.50"),
         ("02-09-2023", "PB/103", "Deccan Packaging", "400", "bag", "12.75"),
         ("15-10-2023", "PB/104", "Malabar Spices Co", "-10", "kg", "180.00"),       # a debit note: goods returned
         ("11-06-2024", "PB/201", "Deccan Packaging", "1000", "bag", "13.10")]
TEST_METRICS = [
    ("t_purchases_billed", "sum(records where doc_type = purchase and direction = in)", "money"),
    ("t_purchase_notes", "sum(records where doc_type = purchase and direction = out)", "money"),
    ("t_purchase_bills", "count(records where doc_type = purchase)", "count"),
    ("t_purchase_units", "sum_of(units)(records where doc_type = purchase and direction = in)", "count"),
    ("t_top_supplier_net", "top_net_sum(1, party_key)(records where doc_type = purchase)", "money"),
]


def _registry(tmp_path):
    """A copy of the registry with the test-only purchase metrics added (status of the copy is irrelevant here)."""
    reg = tmp_path / "registry"
    shutil.copytree(ROOT / "registry", reg)
    doc = yaml.safe_load((reg / "metrics.yaml").read_text(encoding="utf-8"))
    for mid, formula, kind in TEST_METRICS:
        doc["metrics"].append({"id": mid, "display_name": mid, "definition": "test only", "includes": "test",
                               "excludes": "test", "sources_required": ["purchase_register"], "if_missing": "test",
                               "polarity": "up_bad", "type": kind, "display": "money_short" if kind == "money"
                               else "count", "formula": formula})
    (reg / "metrics.yaml").write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return reg


def _paise(bills, fy_start, fy_end, sign) -> int:
    return sum(int(Decimal(q) * Decimal(r) * 100) for d, _, _, q, _, r in bills
               if fy_start <= LF.iso(d) <= fy_end and (Decimal(q) > 0) == (sign > 0))


def _job(tmp_path, files):
    job_dir, job, r6 = LF.job_with_files(tmp_path, files)
    assert r6["status"] == "passed", r6["problems"]
    r7 = LF.step7(job_dir, job, tmp_path, timeout=True)
    assert r7["status"] == "passed", r7["problems"]
    return job_dir


def _both(job_dir, registry_dir=None) -> dict:
    inputs = load_inputs(job_dir, registry_dir)
    p1, p2 = engine_py.run(inputs), engine_sql.run(inputs)
    assert canonical.dumps(p1) == canonical.dumps(p2), "the two engines differ"
    return p1


def _m(payload, mid, period):
    m = next(m for m in payload["metrics"] if m["id"] == mid and m["period"] == period)
    return m["value"], m.get("reason")


def test_both_engines_read_purchase_rows_as_the_bills_say(tmp_path) -> None:
    pr = LF.purchase_register("F9", BILLS)
    p = _both(_job(tmp_path, [pr]), _registry(tmp_path))
    assert p["contract_version"] == "40"
    fy = ("FY23-24", "2023-04-01", "2024-03-31")
    billed, _ = _m(p, "t_purchases_billed", fy[0])
    notes, _ = _m(p, "t_purchase_notes", fy[0])
    assert int(Decimal(billed) * 100) == _paise(BILLS, fy[1], fy[2], +1)
    assert int(Decimal(notes) * 100) == -_paise(BILLS, fy[1], fy[2], -1)            # the debit note, unsigned
    assert _m(p, "t_purchase_bills", fy[0])[0] == "4"
    assert Decimal(_m(p, "t_purchase_units", fy[0])[0]) == Decimal("550")            # 100 + 50 + 400 bought
    # part 6.2: each bill has its supplier's key, so the largest supplier is Malabar Spices Co, net of its debit note
    malabar = [b for b in BILLS if b[2] == "Malabar Spices Co"]
    top, _ = _m(p, "t_top_supplier_net", fy[0])
    assert int(Decimal(top) * 100) == _paise(malabar, fy[1], fy[2], +1) + _paise(malabar, fy[1], fy[2], -1)


PURCHASE_METRICS = {"purchases_billed", "purchase_bill_count", "supplier_share",   # part 6.4, owner-approved
                    # part A6: the main raw material is read from purchase bills (contract v25)
                    "material_value", "material_quantity", "material_rate_per_unit", "material_in_per_unit_out",
                    # approved 2026-12-01 (test_metrics_approved_2026_12_01): they divide purchases_billed
                    "top3_supplier_share", "goods_purchased_pct_of_sales"}


def test_purchase_rows_change_no_other_figure(tmp_path) -> None:
    """They are never matched, and only the purchase metrics (part 6.4) read them (contract v10)."""
    pr = LF.purchase_register("F9", BILLS)
    with_pr, without = _both(_job(tmp_path / "a", [pr])), _both(_job(tmp_path / "b", []))
    def other(p):
        return [m for m in p["metrics"] if m["id"] not in PURCHASE_METRICS]
    assert other(with_pr) == other(without) and with_pr["matching"] == without["matching"]


def test_a_year_no_purchase_register_covers_is_not_measurable(tmp_path) -> None:
    pr = LF.purchase_register("F9", BILLS)
    p = _both(_job(tmp_path, [pr]), _registry(tmp_path))
    assert _m(p, "t_purchases_billed", "FY25-26") == (None, "source_missing")


def test_step_6_refuses_bills_that_do_not_add_up_to_the_printed_total(tmp_path) -> None:
    pr = LF.purchase_register("F9", BILLS, grand_total="1.00")
    _, _, r6 = LF.job_with_files(tmp_path, [pr])
    assert r6["status"] != "passed" and any("printed grand total" in p for p in r6["problems"]), r6["problems"]


# ---------------------------------------------------------------- part 6.2: suppliers' party keys

def _labels(job_dir) -> dict:
    return LF.read(job_dir / "step7" / "labels.json")


def _key_of_bank_payee(job_dir, printed: str) -> str:
    return next(n["party_key"] for n in LF.read(job_dir / "step7" / "names.json") if n["name_as_printed"] == printed)


def test_each_bill_has_its_suppliers_key_and_two_suppliers_have_two(tmp_path) -> None:
    jd = _job(tmp_path, [LF.purchase_register("F9", BILLS)])
    labels = _labels(jd)
    by_vendor = {}
    for n, (_, _, vendor, *_rest) in enumerate(BILLS, start=1):
        lab = labels[f"F9-R{n:04d}"]
        assert lab["party_key"] and (lab["category"], lab["label_source"], lab["hold"]) == ("n/a", "not_labelled", "no")
        by_vendor.setdefault(vendor, set()).add(lab["party_key"])
    assert all(len(keys) == 1 for keys in by_vendor.values()) and len(set().union(*by_vendor.values())) == 2


def test_a_supplier_paid_from_the_bank_gets_the_same_key_as_its_payments(tmp_path) -> None:
    """The sample's bank book pays SHAKTI CHEMICALS PVT LTD; its bills print the name differently. The same name rules
    as for bank payees and customers make them one party."""
    bills = [("10-06-2023", "SC/1", "Shakti Chemicals Pvt Ltd", "20", "drum", "4500.00")]
    jd = _job(tmp_path, [LF.purchase_register("F9", bills)])
    key = _key_of_bank_payee(jd, "SHAKTI CHEMICALS PVT LTD")
    labels = _labels(jd)
    assert labels["F9-R0001"]["party_key"] == key
    assert any(lab["party_key"] == key and rid.startswith("F1-") for rid, lab in labels.items())   # its bank lines


def test_a_supplier_named_differently_joins_its_payee_only_through_a_confirmed_alias(tmp_path) -> None:
    bills = [("10-06-2023", "SC/9", "Shakti Chem Unit Two", "5", "drum", "4500.00")]
    plain = _job(tmp_path / "a", [LF.purchase_register("F9", bills)])
    assert _labels(plain)["F9-R0001"]["party_key"] != _key_of_bank_payee(plain, "SHAKTI CHEMICALS PVT LTD")
    alias = LF.fact("F-0951", "alias", "Shakti Chem Unit Two", {"type": "text", "v": "SHAKTI CHEMICALS PVT LTD"})
    job_dir, job, r6 = LF.job_with_files(tmp_path / "b", [LF.purchase_register("F9", bills)], extra_facts=[alias])
    assert r6["status"] == "passed"
    assert LF.step7(job_dir, job, tmp_path / "b", timeout=True)["status"] == "passed"
    assert _labels(job_dir)["F9-R0001"]["party_key"] == _key_of_bank_payee(job_dir, "SHAKTI CHEMICALS PVT LTD")
