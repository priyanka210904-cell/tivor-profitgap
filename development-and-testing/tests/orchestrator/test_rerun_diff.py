"""The "what changed" comparison for re-runs (services/orchestrator/rerun.changed_since / cited_ids; 04 §10.4 rule 4).
Unit tests: the two locked models and the accepted work are stand-ins."""

from __future__ import annotations

from services.orchestrator import rerun

OLD = {"metrics": [{"id": "revenue_invoiced", "period": "FY2025", "value": "100.00"},
                   {"id": "closing_cash", "period": "FY2025", "value": "50.00"}], "tables": {"t": [1]}}


def _with(**change) -> dict:
    new = {"metrics": [dict(m) for m in OLD["metrics"]], "tables": dict(OLD["tables"])}
    for m in new["metrics"]:
        if m["id"] in change:
            m["value"] = change[m["id"]]
    return new


def test_only_the_metric_that_moved_is_changed(monkeypatch):
    models = {1: OLD, 2: _with(closing_cash="55.00")}
    monkeypatch.setattr(rerun, "_model", lambda conn, job, v: models[v])
    assert rerun.changed_since(None, "j", 1, 2) == {"m:closing_cash@FY2025"}


def test_an_unreadable_version_or_a_changed_table_means_everything(monkeypatch):
    monkeypatch.setattr(rerun, "_model", lambda conn, job, v: None if v == 2 else OLD)
    assert rerun.changed_since(None, "j", 1, 2) == {rerun.EVERYTHING}
    moved = _with()
    moved["tables"] = {"t": [2]}
    monkeypatch.setattr(rerun, "_model", lambda conn, job, v: OLD if v == 1 else moved)
    assert rerun.changed_since(None, "j", 1, 2) == {rerun.EVERYTHING}


class _Conn:
    def execute(self, *_a):
        class R:
            def fetchall(self_inner):
                return [("t1",), ("t2",)]
        return R()


def test_cited_ids_reads_the_placeholders_of_steps_10_to_12(monkeypatch):
    from services.orchestrator.queue import results
    payloads = {"t1": {"text": "Sales were {{m:revenue_invoiced@FY2025}}."}, "t2": None}
    monkeypatch.setattr(results, "accepted_payload", lambda conn, tid: payloads[tid])
    assert rerun.cited_ids(_Conn(), "j", {"id": "r", "key": "12"}) == {"m:revenue_invoiced@FY2025"}
    assert rerun.cited_ids(_Conn(), "j", {"id": "r", "key": "10a"}) is None          # code reads the whole model
    payloads["t1"] = {"text": "As FND-03 shows, {{m:revenue_invoiced@FY2025}}."}
    assert rerun.cited_ids(_Conn(), "j", {"id": "r", "key": "11"}) is None           # a finding can move by itself
    payloads["t1"] = None
    assert rerun.cited_ids(_Conn(), "j", {"id": "r", "key": "10"}) is None           # nothing accepted to read
