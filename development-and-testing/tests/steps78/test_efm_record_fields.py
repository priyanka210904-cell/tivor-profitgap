"""EFM-T01 / EFM-T02 for every doc type of 04 §6.3 (04 §10.4 rule 7, §10.6).

EFM-T01: "for every doc type in §6.3, a synthetic record with every field filled goes through freeze and model build;
every field is present in the model's record table with the same printed value; any missing field fails with its name."
EFM-T02: "the served `record_schema` field list equals the model's record-table columns for each doc type."

The field lists below are copied from the 04 §6.3 table (the independent truth), not taken from the code.
"""

import json
from datetime import date
from decimal import Decimal

import pyarrow.parquet as pq
import pytest

from pg.efm.build import LABEL_COLUMNS, write_record_tables
from pg.efm.step8 import run_step8
from pg.freeze.store import FreezeError, freeze

# 04 §6.3, "records (beyond the common fields)", in the printed order. Kinds as the field's meaning:
# M money, D date, S text, B yes/no, L invoice lines, P money per period, J object.
SPEC_6_3 = {
    "bank_statement": "date:D description:S amount:M group:S check_number:S balance:M",
    "credit_card_statement": "date:D transaction_date:D description:S amount:M group:S reference:S card_last4:S",
    "account_ledger": "date:D voucher_type:S voucher_no:S ref:S party:S description:S debit:M credit:M "
                      "is_composite:B parent_record_id:S",
    "general_ledger": "account:S date:D type:S num:S name:S memo:S amount:M balance:M",
    "trial_balance": "account:S code:S debit:M credit:M",
    "balance_sheet": "section:S label:S amount:M",
    "profit_and_loss": "section:S label:S period:P total:M",
    "financial_statements": "statement:S label:S period_start:D period_end:D value:M",
    "sales_register": "invoice_no:S date:D customer:S amount:M lines:L units_from_text:S",
    "purchase_register": "invoice_no:S date:D vendor:S amount:M lines:L units_from_text:S",
    "payment_register": "payee:S date:D amount:M reference:S other:J",
    "government_tables": "table:S line_label:S line_number:S column:S value:M",
    "sefa": "aln:S program:S federal_agency:S pass_through:S amount:M",
    "ageing": "party:S bucket:S amount:M",
    "payroll_register": "employee_ref:S period:S pay_date:D gross:M overtime:M deductions:J net:M",   # Q2 2026-11-14
}
FIELDS = {dt: [tuple(x.split(":")) for x in spec.split()] for dt, spec in SPEC_6_3.items()}
COMMON = ["record_id", "seq", "locator", "inventory_ids", "printed", "flags"]   # 04 §6.2


def _value(name, kind, n):
    return {"M": f"{1200 + n}.45", "D": f"2024-0{1 + n % 9}-1{n % 9}", "S": f"{name} as printed {n}", "B": n % 2 == 0,
            "L": [{"qty": "2", "unit": "kg", "rate": "10.25", "value": "20.50", "description": "Item A"}],
            "P": ["100.00", "200.50"], "J": {"tax": "12.00", "note": "as printed"}}[kind]


def _printed(name, kind, v):
    if kind == "M":
        whole, cents = v.split(".")
        return f"{int(whole):,}.{cents}"
    if kind == "D":
        return f"{v[8:10]}/{v[5:7]}/{v[0:4]}"
    return v if kind == "S" else json.dumps(v)


def _envelope(doc_type, n_records=3):
    recs = []
    for n in range(1, n_records + 1):
        rec = {"record_id": f"R-{doc_type[:3].upper()}-{n:03d}", "seq": n,
               "locator": {"kind": "csv", "line": n + 1, "field": 3}, "inventory_ids": [f"C-{n:05d}"],
               "printed": {}, "flags": []}
        for name, kind in FIELDS[doc_type]:
            rec[name] = _value(name, kind, n)
            rec["printed"][name] = _printed(name, kind, rec[name])
        recs.append(rec)
    # an account ledger is locked only with its printed name and its printed Dr/Cr side (decision 17 stage 1, step 6)
    controls = ({"ledger_name": {"printed": "Ledger as printed", "locator": {"kind": "csv", "line": 1, "field": 2}},
                 "balance_side_positive": "Dr"} if doc_type == "account_ledger" else {})
    return {"file_id": "F1", "doc": f"{doc_type}.csv", "doc_type": doc_type, "file_sha256": "0" * 64,
            "status": "extracted", "currency": "USD", "controls": controls, "records": recs}


def _as_frozen(kind, v):
    """What the model must hold for an input value: exact Decimal, a date, or the JSON text of an object."""
    if kind == "M":
        return Decimal(v)
    if kind == "D":
        return date.fromisoformat(v)
    if kind == "L":
        return [{k: Decimal(x) if k in ("qty", "rate", "value") else x for k, x in ln.items()} for ln in v]
    if kind == "P":
        return [Decimal(x) for x in v]
    return v


def _column(model, name, kind):
    """A §6.3 field's column in the model (an object field is kept as JSON text, like `locator_json`)."""
    if kind == "J":
        return [json.loads(x) for x in model.column(f"{name}_json").to_pylist()]
    return model.column(name).to_pylist()


def _build(tmp_path, env):
    store = tmp_path / "store" / "v1"
    manifest = freeze(store, [env], job_id="J", trust={"F1": "single"})
    labels = {r["record_id"]: {"party_key": None, "category": "n/a", "label_source": "not_labelled", "tag": "V",
                               "hold": "no", "account_class": "n/a", "as_at": "", "feeds": "yes"} for r in env["records"]}
    schema = write_record_tables(tmp_path / "efm", store, manifest, labels, set())
    return manifest, pq.read_table(tmp_path / "efm" / "records" / "F1.parquet"), schema


@pytest.mark.parametrize("doc_type", sorted(SPEC_6_3))
def test_every_6_3_field_reaches_the_model_with_its_printed_value(tmp_path, doc_type):
    """EFM-T01."""
    env = _envelope(doc_type)
    manifest, model, _ = _build(tmp_path, env)
    rows = {r["record_id"]: i for i, r in enumerate(model.to_pylist())}
    for name, kind in FIELDS[doc_type]:
        got = _column(model, name, kind)
        for rec in env["records"]:
            assert got[rows[rec["record_id"]]] == _as_frozen(kind, rec[name]), (doc_type, name)
    printed = [json.loads(x) for x in model.column("printed_json").to_pylist()]
    inventory = [json.loads(x) for x in model.column("inventory_ids_json").to_pylist()]
    for rec in env["records"]:
        assert printed[rows[rec["record_id"]]] == rec["printed"], doc_type
        assert inventory[rows[rec["record_id"]]] == rec["inventory_ids"], doc_type
    for col in LABEL_COLUMNS:
        assert col in model.schema.names
    assert manifest["files"][0]["doc_type"] == doc_type


@pytest.mark.parametrize("doc_type", sorted(SPEC_6_3))
def test_the_served_record_schema_equals_the_model_columns(tmp_path, doc_type):
    """EFM-T02."""
    _, model, schema = _build(tmp_path, _envelope(doc_type))
    served = json.loads((tmp_path / "efm" / "record_schema.json").read_text(encoding="utf-8"))
    assert served == schema and served[doc_type] == model.schema.names


@pytest.mark.parametrize("doc_type,missing", [(dt, name) for dt in sorted(SPEC_6_3) for name, _ in FIELDS[dt]]
                         + [("bank_statement", c) for c in ("record_id", "seq", "locator", "printed")])
def test_a_missing_field_fails_with_its_name(tmp_path, doc_type, missing):
    """EFM-T01: "any missing field fails with its name"; nothing is written."""
    env = _envelope(doc_type)
    rid = env["records"][1]["record_id"]
    del env["records"][1][missing]
    with pytest.raises(FreezeError, match=f"missing field '{missing}'") as e:
        freeze(tmp_path / "v1", [env], job_id="J", trust={"F1": "single"})
    assert (rid if missing != "record_id" else "?") in str(e.value)
    assert not (tmp_path / "v1").exists()


def test_a_blank_field_is_kept_as_blank_not_refused(tmp_path):
    """04 §6.3: "Dates are ISO or null (with a flag)": null is a value, a missing key is not."""
    env = _envelope("credit_card_statement")
    env["records"][0]["transaction_date"] = None
    env["records"][0]["flags"] = [{"code": "DATE_UNCLEAR", "field": "transaction_date"}]
    _, model, _ = _build(tmp_path, env)
    assert model.column("transaction_date").to_pylist()[0] is None


def test_a_money_value_without_its_printed_characters_is_refused(tmp_path):
    """04 §6.2: "Every money field x has a sibling in printed with the exact characters" (N4)."""
    env = _envelope("trial_balance")
    del env["records"][0]["printed"]["credit"]
    with pytest.raises(FreezeError, match="'credit' has no printed characters"):
        freeze(tmp_path / "v1", [env], job_id="J", trust={"F1": "single"})


def test_a_bank_amount_read_from_money_in_or_out_columns_keeps_that_columns_printed_characters(tmp_path):
    """A statement with separate money-in and money-out columns (sign `in_out_columns`) keeps the printed amount
    under the column it came from, as layers B and D already read it; the lock accepts that, and still refuses an
    amount with no printed characters anywhere."""
    env = _envelope("bank_statement")
    first, second = env["records"][0], env["records"][1]
    first["printed"]["amount_in"] = first["printed"].pop("amount")
    second["printed"]["amount_out"] = second["printed"].pop("amount")
    freeze(tmp_path / "ok", [env], job_id="J", trust={"F1": "single"})
    del second["printed"]["amount_out"]
    with pytest.raises(FreezeError, match="'amount' has no printed characters"):
        freeze(tmp_path / "bad", [env], job_id="J", trust={"F1": "single"})


def test_a_file_without_dates_is_frozen_without_a_period(tmp_path):
    manifest, _, _ = _build(tmp_path, _envelope("trial_balance"))
    assert manifest["files"][0]["period_start"] is None and manifest["files"][0]["period_end"] is None


def test_a_statement_is_dated_by_its_period(tmp_path):
    env = _envelope("financial_statements")
    manifest, _, _ = _build(tmp_path, env)
    dates = sorted(r[k] for r in env["records"] for k in ("period_start", "period_end"))
    assert (manifest["files"][0]["period_start"], manifest["files"][0]["period_end"]) == (dates[0], dates[-1])


def test_an_undated_trial_balance_goes_through_steps_6_to_8_and_is_not_used(tmp_path):
    """The sample job plus a trial balance that prints no date: frozen (G6 passes, its totals re-checked), carried
    through step 7 (A1: no fact, no answer -> unclassified, tag A; A2: no date, no answer -> not used), and step 8
    passes: both engines leave its lines out (contract v5) and X-11 says it was not used, never a pass."""
    import csv
    from pg.freeze.step6 import run_step6
    from scripts import sample_steps as S

    job_dir, job = S.prepare(regenerate=False, data_dir=tmp_path)
    envs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((S.SAMPLE / "proved").glob("*.extraction.json"))]
    tb = _envelope("trial_balance", n_records=4)
    tb.update(file_id="F9", doc="F9-trial-balance.csv", controls={
        f"total_{side}": str(sum(Decimal(r[side]) for r in tb["records"])) for side in ("debit", "credit")})
    with (job_dir / "files" / tb["doc"]).open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["account", "code", "debit", "credit"])
        for r in tb["records"]:
            w.writerow([r["printed"][k] for k in ("account", "code", "debit", "credit")])
    envs.append(tb)
    originals = {e["file_id"]: job_dir / "files" / e["doc"] for e in envs}
    r6 = run_step6(job_dir, job=job, extractions=envs, trust={e["file_id"]: "single" for e in envs}, originals=originals)
    assert r6["status"] == "passed", r6["problems"]
    assert "controls_not_rechecked" not in r6

    r7 = S.step7(job_dir, job, data_dir=tmp_path)
    assert r7["status"] == "passed", r7["problems"]
    labels = json.loads((job_dir / "step7" / "labels.json").read_text(encoding="utf-8"))
    for r in tb["records"]:   # owner decision A1 (a): no classification fact and no answer -> unclassified, tag A
        assert labels[r["record_id"]] == {"party_key": None, "category": "n/a", "label_source": "question:timed_out",
                                          "tag": "A", "hold": "no", "account_class": "unclassified", "as_at": "",
                                          "feeds": "yes", "bank_account": "",
                                          "payee_kind": "n/a"}   # contract v19 (part 4.6c): n/a off bank lines

    r8 = run_step8(job_dir, replay_dir=S.SAMPLE / "replay")
    assert r8["status"] == "passed", r8["problems"]
    xtests = json.loads((job_dir / "step8" / "evidence.json").read_text(encoding="utf-8"))["xtests"]
    assert {(x["type"], x["result"]) for x in xtests if x["id"] == "X-11"} == {("block", "not_measurable")}
    payload = json.loads((job_dir / "step8" / "engine_py.json").read_text(encoding="utf-8"))
    assert {m["status"] for m in payload["metrics"] if m["id"] == "tb_revenue"} == {"not_measurable"}


def test_the_trace_check_catches_a_wrong_trial_balance_total(tmp_path):
    """G6 re-checks the printed totals of the types whose rule 04 §6.3 states plainly (trial balance: debit, credit)."""
    from pg.freeze import trace
    env = _envelope("trial_balance")
    env["controls"] = {"total_debit": "1.00", "total_credit": str(sum(Decimal(r["credit"]) for r in env["records"]))}
    store = tmp_path / "v1"
    freeze(store, [env], job_id="J", trust={"F1": "single"})
    g = trace.gate(store, {"traced": []}, {}, [])
    assert "F1: the debit lines do not add up to the printed total_debit" in g["problems"]


def test_the_trace_check_lists_totals_it_does_not_recheck_yet(tmp_path):
    from pg.freeze import trace
    store = tmp_path / "v1"
    freeze(store, [_envelope("general_ledger")], job_id="J", trust={"F1": "single"})
    assert trace.gate(store, {"traced": []}, {}, [])["controls_not_rechecked"] == ["F1"]


def test_bank_and_sales_are_served_to_the_tracer_as_before(tmp_path):
    """The served fields for the two existing types are unchanged: date, amount, and description / invoice number."""
    from pg.freeze import trace
    from scripts import sample_steps as S
    envs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((S.SAMPLE / "proved").glob("*.extraction.json"))]
    store = tmp_path / "v1"
    freeze(store, envs, job_id="J", trust={e["file_id"]: "single" for e in envs})
    by_id = {r["record_id"]: r for e in envs for r in e["records"]}
    served = trace.task_inputs(store, sorted(by_id))
    for item in served:
        p = by_id[item["record_id"]]["printed"]
        assert (item["date"], item["amount"], item["reference"]) == (p["date"], p["amount"],
                                                                       p.get("description") or p.get("invoice_no"))


def test_the_lock_traces_a_bank_record_by_its_money_in_or_out_printed_amount():
    """G6 traces a record by its printed date and amount; for `in_out_columns` the amount is printed under the
    column it came from."""
    import json
    from pg.freeze.trace import traced_values
    row = {"printed_json": json.dumps({"date": "22-Apr-23", "amount_in": "3,79,518.00"})}
    assert traced_values(row, "bank_statement")["amount"] == "3,79,518.00"
