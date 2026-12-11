"""A small synthetic job for the step-12 render tests: a locked model in the 04 §10.3 shape, metric definitions,
parties, sources, one solution with its three projection results. Made-up figures and names only (CLAUDE.md S6,
§9.2 items 56 and 81): no K-2 digit string, no real client.
"""

from __future__ import annotations

import copy
from typing import Any

from pg.core import periods
from pg.render.placeholders import JobData, RenderContext, SolutionData
from pg.render.content import PlaybookAction

US = periods.Calendar("US", 1)
IN = periods.Calendar("IN", 4)
EFM_SHA = "5" * 64


def _m(mid: str, period: str, value: str | None, mtype: str, status: str, tag: str | None, **extra) -> dict:
    row = {"id": mid, "period": period, "value": value, "type": mtype, "status": status, "tag": tag,
           "provenance": None, "depends_on": []}
    row.update(extra)
    return row


def us_model() -> dict[str, Any]:
    return {
        "efm_version": 4, "efm_sha256": EFM_SHA, "job_id": "J-TEST-0012", "currency": "USD",
        "built_from": {}, "periods": ["FY2024", "FY2025", "FY2025Q3", "FY2025Q4"],
        "metrics": [
            _m("revenue_invoiced", "FY2024", "1520400.000000", "money", "verified", "V"),
            _m("revenue_invoiced", "FY2025", "1843250.000000", "money", "verified", "V",
               alts={"dup": {"value": "1799250.000000", "status": "assumption", "tag": "A"}}),
            _m("revenue_invoiced", "FY2025Q3", "455000.000000", "money", "verified", "V"),
            _m("revenue_invoiced", "FY2025Q4", "512300.000000", "money", "single_source", "V"),
            _m("contribution_pct", "FY2025", "0.3125000000", "pct", "derived", "D"),
            _m("raw_material_spend", "FY2025", "96500.000000", "money", "assumption", "A"),
            _m("invoice_count", "FY2025", "1204", "count", "verified", "V"),
            _m("purchase_bill_count", "FY2025", "12.5", "count", "verified", "V"),
            _m("pl_net_result", "FY2025", "-98700.000000", "money", "verified", "V"),
            _m("days_receivable", "FY2025", "47.4000000000", "days", "derived", "D"),
            _m("rm_pct_of_sales", "FY2025", None, "pct", "not_measurable", None),
        ],
        "tables": {"top_customers": {"FY2025": {
            "columns": ["Customer", "Revenue invoiced"],
            "rows": [[{"party": "PK-0031"}, {"value": "420000.000000", "type": "money", "tag": "V"}],
                     [{"party": "PK-0007"}, {"metric": "raw_material_spend", "period": "FY2025"}]]}}},
        "xtests": [{"id": "X-06", "period": "FY2025", "result": "pass"},
                   {"id": "X-08", "period": "FY2025", "result": "outside_band"}],
        "findings": [], "levers": [], "scenarios": [],
        "targets": [{"id": "T-07", "action_id": "A1", "metric": "days_receivable", "from": "47.4000000000",
                     "to": "35.0000000000", "by": "2027-03-31", "owner_role": "Owner", "status": "projection",
                     "tag": "A"}],
        "caveats": [],
        "facts_cited": [{"id": "F-0042", "value": "12", "type": "count", "tag": "A"}],
        "gate_deltas": [{"id": "F3-p33", "value": "125.000000"}],
    }


def in_model() -> dict[str, Any]:
    return {
        "efm_version": 2, "efm_sha256": "6" * 64, "job_id": "J-TEST-0013", "currency": "INR", "built_from": {},
        "periods": ["FY24-25", "FY25-26"],
        "metrics": [
            _m("revenue_invoiced", "FY24-25", "28173645.000000", "money", "verified", "V"),
            _m("revenue_invoiced", "FY25-26", "23450000.000000", "money", "verified", "V"),
        ],
        "tables": {}, "xtests": [], "targets": [], "facts_cited": [], "gate_deltas": [],
    }


# The metric definitions are the real registry's (registry/metrics.yaml, read by pg.render.placeholders as step 12
# reads them; Task G4). Every id the world's model uses is a real registry id of the registry's type:
# purchase_bill_count's 12.5 is a planted count that is not whole; rm_pct_of_sales is the not-measurable figure.
WORLD_IDS = ("revenue_invoiced", "contribution_pct", "raw_material_spend", "invoice_count", "purchase_bill_count",
             "pl_net_result", "days_receivable", "rm_pct_of_sales")


def _registry_defs() -> dict[str, dict]:
    from pg.render.placeholders import registry_metric_defs

    real = registry_metric_defs()
    missing = [m for m in WORLD_IDS if m not in real]
    assert not missing, f"the render world names ids registry/metrics.yaml lacks: {missing}"
    return {m: real[m] for m in WORLD_IDS}


METRIC_DEFS = _registry_defs()

PARTIES = {"PK-0031": {"pseudonym": "Customer BC", "real_name": "Northwind Mills"},
           "PK-0007": {"pseudonym": "Supplier AF", "real_name": "Harbor Freight Lines"}}
SOURCES = {"Sales!G50": "#src-sales-g50"}


def _out(oid: str, display: str | None, tag: str = "A", *, state: str = "ok", internal: bool = False,
         before: str | None = None, copy_key: str | None = None) -> dict:
    return {"id": oid, "state": state, "tag": tag, "internal": internal, "display": display, "value": None,
            "before_display": before, "copy_key": copy_key}


def projection_results() -> dict[str, dict]:
    def one(after: str, gain: str, rev: str, hours: str, people: str) -> dict:
        return {"currency": "USD", "outputs": [
            _out("problem", after, before="47 days"), _out("gain", gain), _out("revenue", rev),
            _out("hours", hours), _out("people", people), _out("payback", "14.7 months", internal=True),
            _out("cost_of_waiting", "$96,500", tag="D")]}
    return {"cautious": one("41 days", "$18,200", "$0", "40 hours", "0.3 full-time people"),
            "expected": one("38 days", "$27,900", "$0", "52 hours", "0.3 full-time people"),
            "ambitious": one("35 days", "$36,100", "$0", "65 hours", "0.4 full-time people")}


def solution(sid: str = "sol_cash", visible: bool = True) -> SolutionData:
    return SolutionData(
        solution_id=sid, client_visible=visible, test_verdict="pass",
        recommendation_md="**Our recommendation:** moderate. Why: late payers cost money every month.",
        confirmed_on="2026-10-20", weeks_low=6, weeks_high=10,
        includes=["Payment reminders", "A weekly list of late payers"],
        projection=projection_results(), period_label="FY 2025", projection_url="#block7-sol_cash")


def job(model: dict | None = None, calendar: periods.Calendar = US, **over) -> JobData:
    kw = dict(model=model or us_model(), calendar=calendar, metric_defs=copy.deepcopy(METRIC_DEFS),
              parties=copy.deepcopy(PARTIES), source_links=dict(SOURCES), solutions={"sol_cash": solution()},
              action_owner_roles={"A1": "Owner", "A2": "Accounts lead"}, turnaround=None,
              playbook_actions={a: PlaybookAction(a, "shown", "moderate", n) for n, a in enumerate(("A1", "A2"), 1)},
              forecast_values={"fc_cash.middle@M2026-05": "$210,400"})
    kw.update(over)
    return JobData(**kw)


def ctx(section_id: str = "s1", mode: str = "client", **over) -> RenderContext:
    return RenderContext(job=job(**over), section_id=section_id, mode=mode)
