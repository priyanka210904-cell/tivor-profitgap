"""Item 7.6: the sources-and-uses table (04 §10.2 `sources_uses`, rows `{side, group, amount}` 04 §19.2a) and X-16
(04 §10.5, lesson 14), with the owner's answers of 2026-10-23: groups are label categories, every bank row included;
the finding states the tie only (no causal split); X-16 blocks only when the table cannot be built; fiscal years and
all years.

Synthetic jobs (development-and-testing/tests/steps78/test_match_check.py `_job`: 1 Mar 2022 onward, a US calendar year, the bank starting
from 0.00). Expected values are worked out here from the planted amounts, never read from an engine.
"""

from __future__ import annotations

import copy
import json
import re

import pyarrow.parquet as pq

from pg.compute import sources_uses
from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.core.decimal_ctx import D
from pg.core.registry import settings
from pg.efm.build import build_efm
from pg.labels.registry import load_labels
from pg.xtests import run_xtests
from test_match_check import _job
from test_purchase_rows import _both

INV = [(0, "P1", 10_000)]
REPAY = [(1, "P1", 10_000, "customer_receipts"), (2, "P3", 20_000, "financing_in"),
         (5, "P3", -50_000, "loan_principal_repaid"), (6, "P2", -1_000, "own_transfer_out"),
         (7, "P2", 1_000, "own_transfer_in")]
ROWS = [{"side": "source", "group": "opening_cash", "amount": "0.000000"},
        {"side": "source", "group": "customer_receipts", "amount": "100.000000"},
        {"side": "source", "group": "financing_in", "amount": "200.000000"},
        {"side": "source", "group": "own_transfer_in", "amount": "10.000000"},
        {"side": "use", "group": "loan_principal_repaid", "amount": "500.000000"},
        {"side": "use", "group": "own_transfer_out", "amount": "10.000000"},
        {"side": "use", "group": "closing_cash", "amount": "-200.000000"}]


def _x16(job_dir, payload):
    """X-16's rows from run_xtests, called exactly as step 8 calls it."""
    st, band = settings(), settings()["xtests"]["interest_band_us"]
    inputs = load_inputs(job_dir)
    return {x["period"]: x for x in run_xtests(
        payload, fiscal_years=["FY2022"], facts=[], tolerance=D(st["cross_metric_tolerance"]),
        interest_band=(D(band[0]), D(band[1])), x07_drop=D(st["xtests"]["x07_interest_drop"]),
        matched_share_floor=D(st["matching"]["question_below_matched_share"]),
        operating={k for k, c in load_labels().categories.items() if c.operating}, step7_x17=[],
        doc_types={f["doc_type"] for f in inputs.manifest["files"]}, period_range=inputs.period_range)
        if x["id"] == "X-16"}


def test_the_table_lists_every_bank_category_and_ties_with_no_plug(tmp_path) -> None:
    p = _both(_job(tmp_path, INV, REPAY))
    su = sources_uses.build(p)
    assert su["FY2022"] == ROWS and su["ALL"] == ROWS                  # own transfers included on both sides
    assert sources_uses.difference(su["FY2022"]) == 0


def test_a_net_repayment_year_passes_with_the_fixed_finding(tmp_path) -> None:
    jd = _job(tmp_path, INV, REPAY)
    x = _x16(jd, _both(jd))
    for period in ("FY2022", "ALL"):
        assert x[period]["result"] == "pass" and x[period]["type"] == "block"
        finding = x[period]["detail"]["finding"]
        assert finding == (
            f"Loan repayments of {{{{m:financing_out@{period}}}}} were more than new borrowing of "
            f"{{{{m:financing_in@{period}}}}}. In the same period customers paid {{{{m:customer_collections@{period}}}}}, "
            f"the related party put in {{{{m:related_party_in@{period}}}}}, and the bank balance went from "
            f"{{{{m:opening_cash@{period}}}}} to {{{{m:closing_cash@{period}}}}}. Where all the cash came from and went: "
            f"{{{{t:sources_uses@{period}}}}}.")
        assert not re.search(r"\d", re.sub(r"\{\{[^}]*\}\}", "", finding))   # code types no number either


def test_no_net_repayment_passes_without_a_finding(tmp_path) -> None:
    jd = _job(tmp_path, INV, [(1, "P1", 10_000, "customer_receipts"), (2, "P3", 20_000, "financing_in")])
    x = _x16(jd, _both(jd))["FY2022"]
    assert x["result"] == "pass" and "finding" not in x["detail"]
    assert x["detail"]["reason"] == "no net repayment in this period"


def test_a_table_that_does_not_tie_or_misses_a_figure_blocks(tmp_path) -> None:
    jd = _job(tmp_path, INV, REPAY)
    p = _both(jd)
    off = copy.deepcopy(p)
    row = next(r for r in off["tables"]["bank_in_by_category"]["FY2022"] if r["key"] == "customer_receipts")
    row["amount"] = "100.010000"                                       # a planted cent the table cannot explain
    x = _x16(jd, off)["FY2022"]
    assert (x["result"], x["detail"]["difference"], x["detail"]["reason"]) == (
        "fail", "0.010000", "the sources-and-uses table does not tie")
    missing = copy.deepcopy(p)
    next(m for m in missing["metrics"] if m["id"] == "opening_cash" and m["period"] == "FY2022")["value"] = None
    x = _x16(jd, missing)["FY2022"]
    assert (x["result"], x["detail"]["reason"]) == ("fail", "the sources-and-uses table is missing a figure")


def test_the_model_carries_the_table(tmp_path) -> None:
    jd = _job(tmp_path, INV, REPAY)
    inputs = load_inputs(jd)
    payload, provenance = engine_py.run_with_provenance(inputs)
    labels = {r["record_id"]: r for r in pq.read_table(inputs.labels_path).to_pylist()}
    job = json.loads((jd / "job.json").read_text(encoding="utf-8"))
    efm = build_efm(version=1, job=job, payload=payload, provenance=provenance, registry=inputs.registry, labels=labels,
                    manifest=inputs.manifest, facts_sha="0" * 64, registry_sha="0" * 64, xtests=[],
                    engine_payload_sha="0" * 64, period_range=inputs.period_range)
    assert efm["tables"]["sources_uses"]["FY2022"] == ROWS
