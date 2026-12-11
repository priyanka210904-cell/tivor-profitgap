"""Tivor Live "Since last time" from two closed snapshots (change request A-14, slice 5): the same comparison as the
Technology edition, no database; a snapshot that does not match its fingerprint is refused. Synthetic figures."""

from __future__ import annotations

import pytest

from pg.rediagnosis import live as L
from tests.analysis import model_builder as mb
from tests.rediagnosis.test_run_db import BEFORE, after


def sealed(doc):
    return mb.seal(doc)[0]


def test_two_closed_snapshots_give_the_same_comparison():
    since = L.since_last(sealed(BEFORE), sealed(after()), country="IN", fy_start_month=4, currency="INR")
    quarter = next(v for v in since["views"] if v["view"] == "quarter")
    sales = next(r for r in quarter["rows"] if r["metric_id"] == "revenue_invoiced")
    assert sales["direction"] == "improved" and sales["sentence"].endswith(": improved.")
    assert not since["held"] and since["fingerprints"]["before"] != since["fingerprints"]["after"]


def test_a_restated_snapshot_is_held_for_a_person():
    since = L.since_last(sealed(BEFORE), sealed(after(q1_revenue="1199999")), country="IN", fy_start_month=4,
                         currency="INR")
    assert since["held"] and since["restatements"][0]["period"] == "FY26-27Q1"


def test_an_edited_snapshot_is_refused():
    doc = sealed(after())
    doc["metrics"][0]["value"] = "1"
    with pytest.raises(L.SnapshotRefused):
        L.since_last(sealed(BEFORE), doc, country="IN", fy_start_month=4, currency="INR")
