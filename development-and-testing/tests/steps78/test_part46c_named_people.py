"""Part 4.6c (2026-10-24): payments to named people (04 §10.2 / §19.2a `payments_to_individuals`, `biggest_payments`;
D-63) with the owner's answers of 2026-10-24: per category, count = the number of people, "Payments to N individuals";
the top 20 money-out bank lines, own-account transfers left out, voucher = the cheque number else blank; a payee named
only when step 7 confirmed it is not a person. Contract v19 (`payee_kind`, `biggest_payments_rows`), both engines.

Synthetic jobs (development-and-testing/tests/steps78/test_match_check.py `_job`: day offsets from 1 Mar 2022, a US calendar year, amounts in
cents). Step 7's person answers are planted in the labels file; expected values are worked out here.
"""

from __future__ import annotations

import json

import pyarrow as pa
import pyarrow.parquet as pq

from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.efm.build import build_efm
from scripts import sample_steps as S
from test_match_check import _job
from test_purchase_rows import _both

INV = [(0, "P1", 100_000)]
BANK = [(1, "P1", 100_000, "customer_receipts"),
        (5, "P2", -30_000, "salaries"), (6, "P2", -30_000, "salaries"), (7, "P3", -20_000, "salaries"),
        (8, "P1", -90_000, "raw_material"), (9, "P3", -5_000, "unsorted_assumed"),
        (10, "P2", -95_000, "own_transfer_out")]                  # the largest line, but an own transfer
KIND = {"P1": "not_person", "P2": "person", "P3": "person"}


def _plant(jd, kinds=KIND, checks=None, drop_column=False):
    """Write step 7's person answers into the labels (and cheque numbers into the bank records)."""
    path = jd / "step7" / "labels.parquet"
    rows = pq.read_table(path).to_pylist()
    for r in rows:
        if drop_column:
            r.pop("payee_kind", None)
        else:
            r["payee_kind"] = kinds.get(r["party_key"], "unconfirmed") if r["file_id"] == "F1" else "n/a"
    pq.write_table(pa.Table.from_pylist(rows), path)
    if checks:
        bank = jd / "step6" / "fact_store" / "v1" / "records" / "F1.parquet"
        t = pq.read_table(bank)
        recs = t.to_pylist()
        for r in recs:
            r["check_number"] = checks.get(r["record_id"], r["check_number"])
        pq.write_table(pa.Table.from_pylist(recs, schema=t.schema), bank)
    return jd


def test_payments_to_people_are_counted_per_category_in_both_engines(tmp_path) -> None:
    p = _both(_plant(_job(tmp_path, INV, BANK)))
    rows = {r["key"]: r for r in p["tables"]["individuals_by_category"]["FY2022"]}
    assert rows == {"salaries": {"key": "salaries", "individuals": "2", "payments": "3", "amount": "800.000000"},
                    "unsorted_assumed": {"key": "unsorted_assumed", "individuals": "1", "payments": "1",
                                         "amount": "50.000000"}}       # P1 (a business) and own transfers left out


def test_the_biggest_payments_leave_own_transfers_out_and_carry_the_cheque_number(tmp_path) -> None:
    jd = _plant(_job(tmp_path, INV, BANK), checks={"F1-R0005": "000123"})
    rows = _both(jd)["biggest_payments_rows"]["FY2022"]
    assert [r["record_id"] for r in rows] == ["F1-R0005", "F1-R0002", "F1-R0003", "F1-R0004", "F1-R0006"]
    assert [r["amount"] for r in rows] == ["900.000000", "300.000000", "300.000000", "200.000000", "50.000000"]
    assert rows[0]["voucher"] == "000123" and all(r["voucher"] == "" for r in rows[1:])
    assert [r["payee_kind"] for r in rows] == ["not_person", "person", "person", "person", "person"]


def test_only_the_twenty_largest_are_kept(tmp_path) -> None:
    bank = [(1, "P1", 900_000, "customer_receipts")] + [(2 + d, "P1", -(1_000 + d), "raw_material") for d in range(22)]
    rows = _both(_plant(_job(tmp_path, INV, bank)))["biggest_payments_rows"]["FY2022"]
    assert len(rows) == 20 and rows[0]["amount"] == "10.210000" and rows[-1]["amount"] == "10.020000"


def test_a_labels_file_without_the_column_reads_as_unconfirmed(tmp_path) -> None:
    p = _both(_plant(_job(tmp_path, INV, BANK), drop_column=True))
    assert p["tables"]["individuals_by_category"]["FY2022"] == []
    assert {r["payee_kind"] for r in p["biggest_payments_rows"]["FY2022"]} == {"unconfirmed"}


def test_the_model_names_only_payees_confirmed_not_a_person(tmp_path) -> None:
    jd = _plant(_job(tmp_path, INV, BANK))
    inputs = load_inputs(jd)
    payload, provenance = engine_py.run_with_provenance(inputs)
    labels = {r["record_id"]: r for r in pq.read_table(inputs.labels_path).to_pylist()}
    job = json.loads((jd / "job.json").read_text(encoding="utf-8"))
    efm = build_efm(version=1, job=job, payload=payload, provenance=provenance, registry=inputs.registry, labels=labels,
                    manifest=inputs.manifest, facts_sha="0" * 64, registry_sha="0" * 64, xtests=[],
                    engine_payload_sha="0" * 64, period_range=inputs.period_range,
                    label_questions={"P3": "Q7-0003", "P2": "Q7-0002"})
    people = {r["category"]: r for r in efm["tables"]["payments_to_individuals"]["FY2022"]}
    assert (people["salaries"]["group_label"], people["salaries"]["count"], people["salaries"]["payments"],
            people["salaries"]["question_ids"]) == ("Payments to 2 individuals", "2", "3", [])
    assert (people["unsorted_assumed"]["group_label"], people["unsorted_assumed"]["question_ids"]) == \
        ("Payments to 1 individual", ["Q7-0003"])                    # unknown purpose links to its question
    shown = [r["payee_display"] for r in efm["tables"]["biggest_payments"]["FY2022"]]
    assert shown[0] == "{{p:P1}}"                                     # a business: named
    assert "{{p:P2}}" not in shown and "{{p:P3}}" not in shown        # people: never named
    assert shown[1] == "Salaries"


def test_step7_writes_each_bank_lines_payee_kind(tmp_path) -> None:
    job_dir, job = S.prepare(regenerate=False, data_dir=tmp_path)
    S.step6(job_dir, job)
    S.step7(job_dir, job, data_dir=tmp_path)
    names = {n["party_key"]: n for n in json.loads((job_dir / "step7" / "names.json").read_text(encoding="utf-8"))}
    labels = json.loads((job_dir / "step7" / "labels.json").read_text(encoding="utf-8"))
    jordan = next(pk for pk, n in names.items() if n["name_as_printed"] == "JORDAN RIVERS")
    kinds = {v["payee_kind"] for v in labels.values() if v["party_key"] == jordan}
    assert kinds == {"person"}
    assert {v["payee_kind"] for v in labels.values() if not v["bank_account"]} == {"n/a"}   # non-bank rows


def test_a_bad_payee_kind_on_a_bank_line_is_refused_by_both_engines(tmp_path) -> None:
    import pytest
    from pg.compute_sql import engine as engine_sql
    jd = _plant(_job(tmp_path, INV, BANK), kinds={"P1": "", "P2": "person", "P3": "person"})
    inputs = load_inputs(jd)
    for run in (engine_py.run, engine_sql.run):
        with pytest.raises(Exception, match="payee_kind"):
            run(inputs)
