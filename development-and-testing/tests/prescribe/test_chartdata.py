"""Chart data of the dashboard's sections from the locked model's tables (09 §3.3, §6.2; CLAUDE.md N1, N3, N6, N11).
Made-up data only (CLAUDE.md S6)."""

from __future__ import annotations

import copy
from decimal import Decimal
from types import SimpleNamespace

import pytest

from pg.prescribe import chartdata as CD
from pg.prescribe import dashboard_spec as DS
from pg.prescribe import dashdata, dashspec
from tests.mcp.test_output_tools import SPEC, _ctx
from tests.prescribe.test_dashspec import _failed, _inputs

Y = "FY2025"
NAMES = {"pk1": "Synthetic Buyer One", "pk2": "Synthetic Buyer Two"}


def _doc(months: int = 10) -> dict:
    m = [f"M2025-{n:02d}" for n in range(1, months + 1)]
    metrics = [{"id": "revenue_invoiced", "period": Y, "value": "1000.000000", "status": "verified", "tag": "V",
                "type": "money", "provenance": {"record_count": 2, "locators_ref": "x"}},
               {"id": "operating_spend", "period": Y, "value": "400.000000", "status": "single_source", "tag": "V",
                "type": "money"},
               {"id": "money_out", "period": Y, "value": "500.000000", "status": "verified", "tag": "V", "type": "money"}]
    return {"periods": [Y, f"{Y}Q1", f"{Y}Q4"], "metrics": metrics, "tables": {
        "month_wise": {Y: [{"key": k, "revenue_invoiced": "100.000000", "operating_spend": "40.000000",
                            "operating_net": "60.000000"} for k in m]},
        "top_customers": {Y: [{"key": "pk1", "revenue_invoiced": "600.000000"},
                              {"key": "pk2", "revenue_invoiced": "300.000000"}]},
        "biggest_payments": {Y: [{"record_id": f"r{n}", "date": "2025-02-03", "payee_display": "{{p:pk1}}" if n else
                                  "Payments to people", "category": "rent", "amount": "9.500000", "voucher": ""}
                                 for n in range(11)]}}}


def _figs(doc: dict | None = None) -> DS.Figures:
    return DS.Figures.from_doc(doc or _doc(), 1)


def _view(module_id: str, figs: DS.Figures, period: str = Y, names=None) -> dict:
    return CD.view_of(module_id, figs, period, "USD", NAMES if names is None else names, CD.cells_of(figs, "USD"))


def _walk(node) -> list[dict]:
    return dashspec._figures(node)


def test_the_main_period_is_the_latest_fiscal_year_not_the_last_quarter() -> None:
    assert _figs().main_period == Y
    f = DS.Figures.from_doc({"periods": ["FY23-24", "FY23-24Q1", "FY24-25", "FY24-25Q4"]}, 1)
    assert f.main_period == "FY24-25"
    assert DS.Figures.from_doc({"periods": ["FY2025Q4"]}, 1).main_period == "FY2025Q4"


def test_monthly_bars_print_the_locked_months() -> None:
    v = _view("base.monthly_revenue_spend", _figs())
    d = v["data"]
    assert v["state"] == "ok" and d["kind"] == "bars" and d["labels"][0] == "Jan 2025"
    assert [s["style"] for s in d["series"]] == ["solid", "outline"]
    assert all(len(s["points"]) == len(d["labels"]) == 10 for s in d["series"])
    p = d["series"][0]["points"][0]
    assert (p["id"], p["period"], p["amount"], p["display"], p["tag"], p["prov"]) == (
        "revenue_invoiced", "M2025-01", "100.000000", "$100", "V", "revenue_invoiced@M2025-01")
    assert d["series"][1]["points"][0]["status"] == "single_source"              # as its own year's figure
    at = [Decimal(t["at"]) for t in d["axis"]["ticks"]]
    assert at[0] == 0 and at[-1] >= 100 and at == sorted(at)


def test_the_month_table_shows_eight_and_counts_the_rest() -> None:
    d = _view("base.month_wise_table", _figs())["data"]
    assert len(d["rows"]) == 8 and d["more_rows"] == "2" and d["rows"][-1][0] == {"t": "Oct 2025"}
    left = d["rows"][0][3]["fig"]
    assert (left["id"], left["tag"], left["status"]) == ("operating_net", "D", "derived")       # code subtracted it


@pytest.mark.parametrize("module", ["base.monthly_revenue_spend", "base.month_wise_table"])
def test_too_few_months_or_a_quarter_is_not_available(module) -> None:
    assert _view(module, _figs(_doc(months=2)))["state"] == "not_available"
    q = _view(module, _figs(), f"{Y}Q1")
    assert q["state"] == "not_available" and "data" not in q


def test_a_month_of_an_unmeasurable_year_has_no_figure() -> None:
    doc = _doc()
    doc["metrics"][1].update(value=None, status="not_measurable", tag=None)
    assert _view("base.monthly_revenue_spend", _figs(doc))["state"] == "not_available"
    doc = _doc()
    doc["metrics"][1].update(status="assumption", tag="A")
    assert CD.cells_of(_figs(doc), "USD")["operating_net@M2025-01"].figure["tag"] == "A"
    doc = _doc()
    doc["metrics"][0]["status"] = "unproven"                                     # never shown as a checked number
    assert "revenue_invoiced@M2025-01" not in CD.cells_of(_figs(doc), "USD")


def test_top_customers_rows_and_the_rest_are_the_total() -> None:
    d = _view("base.top_customers", _figs())["data"]
    assert [r["label"] for r in d["rows"]] == ["Synthetic Buyer One", "Synthetic Buyer Two"]
    parts = [r["figure"] for r in d["rows"]] + [d["rest"]["figure"]]
    assert sum(Decimal(f["amount"]) for f in parts) == Decimal(d["total"]["figure"]["amount"])
    assert d["rest"]["figure"]["tag"] == "D" and d["diverging"] is False
    nameless = _view("base.top_customers", _figs(), names={"pk1": "Synthetic Buyer One"})
    assert nameless["state"] == "not_available" and "name" in nameless["note"]


def test_biggest_payments_print_names_only_where_step_8_allows_one() -> None:
    d = _view("base.biggest_payments", _figs())["data"]
    assert len(d["rows"]) == 8 and d["more_rows"] == "3"
    assert d["rows"][0][1] == {"t": "Payments to people"} and d["rows"][1][1] == {"t": "Synthetic Buyer One"}
    assert "{{p:" not in str(d)
    assert _view("base.biggest_payments", _figs(), names={})["state"] == "not_available"


def test_a_section_without_a_rule_is_never_drawn_as_something_else() -> None:
    v = _view("lib.profit_bridge", _figs())
    assert v == {"period": Y, "state": "not_available", "note": CD.NOT_BUILT}


# --- on the page and in its files -------------------------------------------------------------------------------------

def _page(doc: dict | None = None):
    ctx = _ctx()
    figs = _figs(doc)
    ctx.figs = DS.Figures({**ctx.figs.by_ref, **figs.by_ref}, figs.periods, figs.tables, 1, figs.rows)
    spec = copy.deepcopy(SPEC)
    return dashspec.build(spec, ctx, _inputs(names=NAMES), version=1), ctx


def test_the_page_carries_the_views_main_period_first() -> None:
    built, ctx = _page()
    by = {m["module_id"]: m for m in built["evidence"]["modules"]}
    m = by["base.monthly_revenue_spend"]
    assert [v["period"] for v in m["views"]] == [Y, f"{Y}Q1", f"{Y}Q4"] and m["views"][0]["state"] == "ok"
    assert m["data"]["state"] == "ok" and by["base.margin_ladder"]["data"]["state"] == "not_built"
    assert any("base.margin_ladder" in n for n in built["not_built"])


def test_data_json_works_the_cells_out_again_so_a_changed_page_figure_is_caught() -> None:
    built, ctx = _page()
    data = dashdata.data_json(ctx, built)
    refs = {f"{f['id']}@{f['period']}": f for f in data["metrics"]}
    shown = [f for f in _walk(built["evidence"]) if f["period"].startswith("M")]
    assert shown and all(refs[f["prov"]] == f for f in shown)
    shown[0]["amount"] = "999.000000"                                            # a page figure someone changed
    again = {f"{f['id']}@{f['period']}": f for f in dashdata.data_json(ctx, built)["metrics"]}
    assert again[shown[0]["prov"]]["amount"] == "100.000000"


def test_a_cell_names_its_records_and_a_cell_with_none_is_a_problem() -> None:
    built, ctx = _page()
    cells = CD.cells_of(ctx.figs, "USD")
    fig = cells["operating_net@M2025-01"].figure
    asked = []

    def places(row, where=None):
        asked.append((row["id"], where))
        return [{"file": "synthetic.csv", "row": "2"}]

    prov, problems = dashdata.provenance_json(ctx, [fig], {}, True, places, cells)
    assert problems == [] and asked == [("revenue_invoiced", {"month": "M2025-01"}),
                                        ("operating_spend", {"month": "M2025-01"})]
    assert len(prov["entries"]["operating_net@M2025-01"]["records"]) == 2
    _, problems = dashdata.provenance_json(ctx, [fig], {}, True, lambda row, where=None: [], cells)
    assert problems == ["operating_net@M2025-01: no place found for its records"]


def test_a_cell_is_the_part_of_its_years_records_the_table_names() -> None:
    p = object.__new__(dashdata._Places)
    p._about = {"r1": {"month": "M2025-01", "party": "pk1"}, "r2": {"month": None, "party": "pk2"}}
    assert p._part("r1", {"month": "M2025-01"}) and not p._part("r1", {"month": "M2025-02"})
    assert p._part("r1", {"party": "pk1"}) and not p._part("r2", {"party": "pk1"})
    assert p._part("r2", {"not_parties": ("pk1",)}) and not p._part("r1", {"not_parties": ("pk1",)})
    assert p._part("r2", {"record": "r2"}) and not p._part("r1", {"record": "r2"})
    with pytest.raises(ValueError):
        p._part("r2", {"month": "M2025-01"})                                     # no date: never guessed into a month


def test_a_records_month_and_party_come_from_the_frozen_store(tmp_path, monkeypatch) -> None:
    import pyarrow.parquet as pq

    from pg.compute.inputs import latest_fact_store
    from pg.core import canonical
    from pg.freeze.store import read_records
    from tests.steps78.helpers import job_through_step7

    jd = job_through_step7(tmp_path)[0]
    monkeypatch.setattr("pg.efm.verify.job_dir_of", lambda conn, job_id: jd)
    p = object.__new__(dashdata._Places)
    p.conn, p.job, p._about = None, {"id": "j"}, None
    store = latest_fact_store(jd)
    parties = {r["record_id"]: r["party_key"] for r in pq.read_table(jd / "step7" / "labels.parquet").to_pylist()}
    n = 0
    for f in canonical.read(store / "manifest.json")["files"]:
        for r in read_records(store / "records" / f"{f['file_id']}.parquet"):
            if r.get("date"):
                n += 1
                a = p.about(r["record_id"])
                assert a["month"] == f"M{r['date'].isoformat()[:7]}" and a["party"] == parties.get(r["record_id"])
    assert n > 0


# --- block 7 and the trust label --------------------------------------------------------------------------------------

def test_block_7_carries_the_client_view_and_a_missing_one_fails_the_page() -> None:
    vis = [{"solution_id": "sol-a", "problem_id": "P1"}]
    hand = {"block7_solutions": {"solutions": [{"solution_id": "sol-a", "story": [{"key": "x"}]}]},
            "block1_quiet_link": "How to make these fixes stick ↓"}
    spec = dict(copy.deepcopy(SPEC), solution_order=["sol-a"])
    ctx = _ctx()
    built = dashspec.build(spec, ctx, _inputs(visible_solutions=vis, handoff=hand), version=1)
    assert built["fixes"]["tabs"][0]["view"]["story"] == [{"key": "x"}] and "SELF-07" not in _failed(built, ctx)
    hand["block7_solutions"]["solutions"] = []
    built = dashspec.build(spec, ctx, _inputs(visible_solutions=vis, handoff=hand), version=1)
    assert "SELF-07" in _failed(built, ctx)


class _Conn:
    """The two reads of job_trust: the in-scope files (label, marked couldn't verify), then a marked area."""

    def __init__(self, files, marked_area=False):
        self.files, self.marked = files, marked_area

    def execute(self, sql, params):
        rows = self.files if "FROM files" in sql else ([(1,)] if self.marked else [])
        return SimpleNamespace(fetchall=lambda: rows, fetchone=lambda: rows[0] if rows else None)


@pytest.mark.parametrize("files,marked,want", [
    ([("full", False)], False, "full"), ([("full", False), ("single", False)], False, "single"),
    ([("single", False), ("look", False)], False, "look"), ([("full", False)], True, "unverified"),
    ([("full", False), ("not_started", True)], False, "unverified"),
    ([("full", False), ("not_started", False)], False, None), ([], False, None)])
def test_the_jobs_label_is_its_weakest(files, marked, want) -> None:
    assert dashspec.job_trust(_Conn(files, marked), "j") == want


def test_the_header_prints_the_label_in_words() -> None:
    built = dashspec.build(SPEC, _ctx(), _inputs(trust="single"), version=1)
    assert built["header"]["trust_label"].startswith("✓ Checked: one source") and built["trust"]["level"] == "single"
    assert "Send a second version to make it fully checked" in built["header"]["trust_label"]          # item 106
    assert built["header"]["fingerprint_short"] == built["efm_sha256"][:12]
    assert dashspec.build(SPEC, _ctx(), _inputs(), version=1)["trust"] is None
