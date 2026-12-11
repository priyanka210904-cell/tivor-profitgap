"""Contract v30 (P&L) and v31 (balance sheet), engine 1 only (CONTRACT.md §2.1; decision 17 stage 3, proposal
`build/reports/stage3-cards-proposal.md` approved as written 2026-10-28).

Independent truth (CLAUDE.md §4.4): the synthetic corpus answer key `testdata/synthetic/truth/*.json` (whole cents),
never the extraction or the engine itself. The labels are written here as step 7 would write them (step 7's dating
of a balance sheet is a later item of the proposal's build order): every balance-sheet line dated by its printed
"as at" date, 2023-12-31. Engine 2 is not read or run here (04 §10.4 rule 2).
"""

from __future__ import annotations

import copy
import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from pg.compute import pl_months
from pg.compute.inputs import load_inputs
from pg.compute_py import engine as e1
from pg.core import canonical
from pg.core.decimal_ctx import D
from pg.core.registry import settings
from pg.freeze.store import freeze, read_records
from pg.labels.step7 import LABELS_SCHEMA
from pg.xtests import run_xtests
from test_golden_synthetic_steps68 import JOB, TRUTH, envelopes

PL, BS, BANK = "profit_and_loss_by_month_2023", "balance_sheet_2023", "summit_checking_statement_dec2023"
AS_AT = "2023-12-31"


def _envs(*ids: str) -> list[dict]:
    return [e for e in envelopes() if e["file_id"] in ids]


def make_job(tmp: Path, envs: list[dict], label=None) -> Path:
    """Freeze `envs`, write job.json, facts.json and a labels file; `label(row, record)` may change a label row."""
    job_dir = tmp / "J"
    store = job_dir / "step6" / "fact_store" / "v1"
    freeze(store, envs, job_id=JOB["job_id"], trust={x["file_id"]: "single" for x in envs})
    canonical.write(job_dir / "job.json", JOB)
    canonical.write(job_dir / "facts.json", [])
    rows = []
    for env in envs:
        for rec in read_records(store / "records" / f"{env['file_id']}.parquet"):
            bank = env["doc_type"] == "bank_statement"
            row = {"record_id": rec["record_id"], "file_id": env["file_id"], "party_key": "",
                   "category": "unsorted_assumed" if bank else "n/a", "label_source": "test", "tag": "A",
                   "hold": "no", "account_class": "n/a", "as_at": AS_AT if env["doc_type"] == "balance_sheet" else "",
                   "feeds": "yes", "bank_account": "main" if bank else "", "payee_kind": "unconfirmed" if bank else "n/a"}
            if label:
                label(row, rec)
            rows.append(row)
    (job_dir / "step7").mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist(rows, schema=LABELS_SCHEMA), job_dir / "step7" / "labels.parquet")
    return job_dir


def metrics_of(payload: dict) -> dict[tuple[str, str], dict]:
    return {(m["id"], m["period"]): m for m in payload["metrics"]}


def key(doc: str) -> dict:
    return json.loads((TRUTH / f"{doc}.json").read_text(encoding="utf-8"))


def cents(c: int) -> Decimal:
    return Decimal(c) / 100


@pytest.fixture(scope="module")
def golden(tmp_path_factory):
    job_dir = make_job(tmp_path_factory.mktemp("plbs"), _envs(PL, BS, BANK))
    inputs = load_inputs(job_dir)
    eng = e1.Engine(inputs)
    return inputs, eng, eng.payload()[0]


# ---------------------------------------------------------------- shared reading of the period labels (v30, §2)

@pytest.mark.parametrize("label,want", [
    ("Jan 2023", date(2023, 1, 31)), ("February 2024", date(2024, 2, 29)), ("  Sep. 2023 ", date(2023, 9, 30)),
    ("DEC-2023", date(2023, 12, 31)), ("dec 2023", date(2023, 12, 31)),
    ("Q1 2023", None), ("2023", None), ("Total", None), ("Jan-23", None), ("01/2023", None), ("2023-01", None),
    ("Sept 2023", None), ("Jan 2023 - Mar 2023", None), ("", None),
])
def test_a_period_label_names_one_month_only_in_the_month_name_and_year_form(label, want):
    assert pl_months.month_end(label) == want


def test_a_file_is_by_month_only_when_every_label_is_one_month_and_no_month_repeats():
    assert pl_months.months({"periods": ["Jan 2023", "Feb 2023"]}) == ["2023-01-31", "2023-02-28"]
    assert pl_months.months({"periods": ["Jan 2023", "Total"]}) is None          # never split or guessed
    assert pl_months.months({"periods": ["Jan 2023", "January 2023"]}) is None   # the same month twice
    assert pl_months.months({"periods": []}) is None and pl_months.months({}) is None


def test_inputs_carry_each_pl_files_months_and_nothing_for_other_files(golden):
    inputs, _, _ = golden
    assert set(inputs.pl_months) == {PL}
    assert inputs.pl_months[PL] == ["2023-01-31", "2023-02-28", "2023-03-31", "2023-04-30", "2023-05-31",
                                    "2023-06-30", "2023-07-31", "2023-08-31", "2023-09-30", "2023-10-31",
                                    "2023-11-30", "2023-12-31"]


# ---------------------------------------------------------------- v30: P&L rows equal the answer key to the cent

def test_pl_rows_are_one_per_leaf_line_per_month_signed_by_section_exactly_as_the_key(golden):
    inputs, eng, _ = golden
    k = key("profit_and_loss_by_month_2023.xlsx")
    rows = [t for t in eng.rows if t.doc_type == "pl"]
    assert len(rows) == len(k["records"]) * 12
    by = {(t.record_id, t.date): t for t in rows}
    months = [date.fromisoformat(d) for d in inputs.pl_months[PL]]
    for i, want in enumerate(k["records"]):
        rid = f"{PL}.R-{i + 1:04d}"
        sign = 1 if want["section"] in ("income", "other_income") else -1
        for j, c in enumerate(want["period_cents"]):
            t = by[(rid, months[j])]
            assert t.signed_amount == sign * cents(c), (rid, j)
            assert t.amount == abs(t.signed_amount) and t.direction == ("in" if t.signed_amount >= 0 else "out")
            assert (t.section, t.month, t.balance, t.party_key, t.category, t.hold) == (
                want["section"], f"M{months[j]:%Y-%m}", None, "", "n/a", "no")
            assert (t.account_class, t.bank_account, t.payee_kind, t.facility_id, t.segment, t.matched) == (
                "n/a", "", "n/a", "", "", "none")


def test_pl_income_and_net_result_equal_the_printed_totals_of_the_key(golden):
    _, _, payload = golden
    k, m = key("profit_and_loss_by_month_2023.xlsx")["controls"], metrics_of(golden[2])
    assert Decimal(m[("pl_income", "FY2023")]["value"]) == cents(k["section_totals"]["income"])
    assert Decimal(m[("pl_net_result", "FY2023")]["value"]) == cents(k["net_income_total_cents"])
    for q in range(4):   # each quarter = its three printed monthly net incomes
        want = sum(cents(c) for c in k["net_income_period_cents"][3 * q:3 * q + 3])
        assert Decimal(m[("pl_net_result", f"FY2023Q{q + 1}")]["value"]) == want
    assert m[("pl_income", "FY2023")]["record_count"] == 1   # distinct record ids (§3.1): one leaf line, 12 rows


# ---------------------------------------------------------------- v31: balance-sheet rows equal the key

def test_bs_rows_are_one_per_leaf_line_dated_as_at_and_signed_by_section(golden):
    _, eng, _ = golden
    k = key("balance_sheet_2023.pdf")
    rows = sorted((t for t in eng.rows if t.doc_type == "bs"), key=lambda t: t.seq)
    assert len(rows) == len(k["records"])
    for t, want in zip(rows, k["records"]):
        sign = 1 if want["section"] == "assets" else -1
        assert t.signed_amount == sign * cents(want["amount_cents"])
        assert (t.date, t.section, t.balance, t.category, t.account_class) == (date(2023, 12, 31), want["section"],
                                                                              None, "n/a", "n/a")


def test_the_three_balance_sheet_totals_equal_the_printed_totals_of_the_key(golden):
    k, m = key("balance_sheet_2023.pdf")["controls"], metrics_of(golden[2])
    for mid, c in (("bs_total_assets", "total_assets_cents"), ("bs_total_liabilities", "total_liabilities_cents"),
                   ("bs_total_equity", "total_equity_cents")):
        for p in ("FY2023", "FY2023Q4", "ALL"):
            assert Decimal(m[(mid, p)]["value"]) == cents(k[c]), (mid, p)
        for p in ("FY2023Q1", "FY2023Q2", "FY2023Q3"):   # dated 2023-12-31: covers only periods holding that date
            assert (m[(mid, p)]["status"], m[(mid, p)]["reason"]) == ("not_measurable", "source_missing")
    assert (Decimal(m[("bs_total_liabilities", "FY2023")]["value"]) + Decimal(m[("bs_total_equity", "FY2023")]["value"])
            == cents(k["total_liabilities_and_equity_cents"]))


def test_payload_names_contract_34(golden):
    assert golden[2]["contract_version"] == "40"


# ---------------------------------------------------------------- record-table rules (refusals and left-out rows)

def test_a_balance_sheet_no_one_dated_builds_no_rows_and_its_totals_are_not_measurable(tmp_path):
    job_dir = make_job(tmp_path, _envs(BS, BANK), label=lambda row, rec: row.update(as_at=""))
    eng = e1.Engine(load_inputs(job_dir))
    assert not [t for t in eng.rows if t.doc_type == "bs"]
    m = metrics_of(eng.payload()[0])
    assert (m[("bs_total_assets", "FY2023")]["status"], m[("bs_total_assets", "FY2023")]["reason"]) == (
        "not_measurable", "source_missing")


def test_rows_whose_label_says_feeds_no_are_left_out(tmp_path):
    job_dir = make_job(tmp_path, _envs(PL, BS, BANK),
                       label=lambda row, rec: row.update(feeds="no") if row["file_id"] != BANK else None)
    eng = e1.Engine(load_inputs(job_dir))
    assert not [t for t in eng.rows if t.doc_type in ("pl", "bs")]
    m = metrics_of(eng.payload()[0])
    assert m[("pl_income", "FY2023")]["reason"] == "source_missing"
    assert m[("bs_total_equity", "FY2023")]["reason"] == "source_missing"


def test_a_pl_not_by_month_builds_no_rows_and_its_figures_say_so(tmp_path):
    envs = _envs(PL, BANK)
    pl = next(x for x in envs if x["file_id"] == PL)
    pl["controls"]["periods"] = [f"Q{(i // 3) + 1} 2023 m{i}" for i in range(12)]
    eng = e1.Engine(load_inputs(make_job(tmp_path, envs)))
    assert not [t for t in eng.rows if t.doc_type == "pl"]
    m = metrics_of(eng.payload()[0])
    assert (m[("pl_income", "FY2023")]["status"], m[("pl_income", "FY2023")]["reason"]) == (
        "not_measurable", "pl_not_by_month")


def test_a_blank_month_cell_builds_no_row_for_that_month(tmp_path):
    envs = _envs(PL, BANK)
    rec = next(x for x in envs if x["file_id"] == PL)["records"][0]
    rec["period"][1] = None
    rec["printed"]["period.1"] = None
    eng = e1.Engine(load_inputs(make_job(tmp_path, envs)))
    assert len([t for t in eng.rows if t.record_id == rec["record_id"]]) == 11


def test_two_balance_sheets_dated_in_one_period_are_never_added_together(tmp_path):
    a = _envs(BS, BANK)
    b = copy.deepcopy(next(x for x in a if x["file_id"] == BS))
    b["file_id"], b["doc"] = "balance_sheet_2023_copy", "balance_sheet_2023_copy.pdf"
    for r in b["records"]:
        r["record_id"] = r["record_id"].replace(BS, b["file_id"])
    job_dir = make_job(tmp_path, a + [b], label=lambda row, rec: row.update(as_at="2023-09-30")
                       if row["file_id"] == b["file_id"] else None)
    m = metrics_of(e1.Engine(load_inputs(job_dir)).payload()[0])
    assert (m[("bs_total_assets", "FY2023")]["status"], m[("bs_total_assets", "FY2023")]["reason"]) == (
        "not_measurable", "more_than_one_balance_sheet")
    assert Decimal(m[("bs_total_assets", "FY2023Q4")]["value"]) == cents(
        key("balance_sheet_2023.pdf")["controls"]["total_assets_cents"])   # one balance sheet in Q4: measurable


def test_two_pls_with_the_same_month_are_never_added_together(tmp_path):
    a = _envs(PL, BANK)
    b = copy.deepcopy(next(x for x in a if x["file_id"] == PL))
    b["file_id"], b["doc"] = "pl_copy", "pl_copy.xlsx"
    b["controls"]["periods"] = ["Dec 2023"] + [f"{m} 2024" for m in ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul",
                                                                     "Aug", "Sep", "Oct", "Nov")]
    for r in b["records"]:
        r["record_id"] = r["record_id"].replace(PL, "pl_copy")
    m = metrics_of(e1.Engine(load_inputs(make_job(tmp_path, a + [b]))).payload()[0])
    assert (m[("pl_income", "FY2023")]["status"], m[("pl_income", "FY2023")]["reason"]) == (
        "not_measurable", "more_than_one_pl")
    assert m[("pl_income", "FY2023Q1")]["status"] == "ok"   # no month shared inside Q1


@pytest.mark.parametrize("doc,section", [(PL, "revenue"), (BS, "other")])
def test_the_engine_refuses_a_section_04_does_not_list(tmp_path, doc, section):
    inputs = load_inputs(make_job(tmp_path, _envs(doc, BANK)))
    path = inputs.fact_store_dir / "records" / f"{doc}.parquet"   # step 6 keeps any section string as printed
    t = pq.read_table(path)
    rows = t.to_pylist()
    rows[0]["section"] = section
    pq.write_table(pa.Table.from_pylist(rows, schema=t.schema), path)
    with pytest.raises(ValueError, match="section"):
        e1.Engine(inputs)


def test_the_engine_refuses_a_pl_whose_month_list_does_not_match_its_columns(tmp_path):
    inputs = load_inputs(make_job(tmp_path, _envs(PL, BANK)))
    inputs = replace(inputs, pl_months={PL: inputs.pl_months[PL][:11]})
    with pytest.raises(ValueError, match="period"):
        e1.Engine(inputs)


# ---------------------------------------------------------------- X-11 with the P&L (engine-independent)

def _x11(payload: dict, pl_files: dict, doc_types: set, period_range) -> dict:
    """run_xtests as step 8 calls it (settings from registry/settings.yaml), with the P&L files' months."""
    st = settings()
    band = st["xtests"]["interest_band_us"]
    out = run_xtests(payload, fiscal_years=["FY2023"], facts=[], tolerance=D(st["cross_metric_tolerance"]),
                     interest_band=(D(band[0]), D(band[1])), x07_drop=D(st["xtests"]["x07_interest_drop"]),
                     matched_share_floor=D(st["matching"]["question_below_matched_share"]), operating=set(),
                     step7_x17=[], doc_types=doc_types, x11_tolerance=D(st["xtests"]["x11_tolerance"]),
                     period_range=period_range, pl_files=pl_files)
    return next(r for r in out if r["id"] == "X-11" and r["period"] == "FY2023")


def _with(payload: dict, **values) -> dict:
    p = copy.deepcopy(payload)
    p["metrics"] = [m for m in p["metrics"] if m["id"] not in values] + [
        {"id": k, "period": "FY2023", "value": v, "status": "ok" if v else "not_measurable", "reason": None,
         "record_count": 1} for k, v in values.items()]
    return p


def test_x11_compares_the_register_with_pl_income_for_a_whole_year(golden):
    inputs, _, payload = golden
    income = metrics_of(payload)[("pl_income", "FY2023")]["value"]
    types = {"bank_statement", "sales_register", "profit_and_loss"}
    row = _x11(_with(payload, revenue_invoiced=income), inputs.pl_months, types, inputs.period_range)
    assert (row["type"], row["result"]) == ("question", "pass")
    assert row["detail"]["pl_income"] == income and Decimal(row["detail"]["difference"]) == 0
    off = str(Decimal(income) * Decimal("1.01"))
    row = _x11(_with(payload, revenue_invoiced=off), inputs.pl_months, types, inputs.period_range)
    assert (row["type"], row["result"]) == ("question", "question")


def test_x11_with_a_part_year_or_no_monthly_pl_is_not_measurable_and_says_why(golden):
    inputs, _, payload = golden
    types = {"bank_statement", "sales_register", "profit_and_loss"}
    p = _with(payload, revenue_invoiced="1.00")
    row = _x11(p, {PL: inputs.pl_months[PL][:11]}, types, inputs.period_range)
    assert (row["result"], row["detail"]["reason"]) == (
        "not_measurable", "the P&L does not cover the whole year; a part-year comparison is not built")
    row = _x11(p, {PL: None}, types, inputs.period_range)
    assert (row["result"], row["detail"]["reason"]) == ("not_measurable", "the P&L is not by month")
    row = _x11(p, {PL: inputs.pl_months[PL], "b": inputs.pl_months[PL]}, types, inputs.period_range)
    assert row["result"] == "question" and "more than one P&L" in row["detail"]["reason"]
