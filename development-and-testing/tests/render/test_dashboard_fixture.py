"""The dashboard fixture (development-and-testing/testdata/dashboard/J-DEMO-0001) stays true to its locked model.

Independent truth: the copied efm.json and pg.core.format, never data.json checked against itself.
"""

from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal
from pathlib import Path

import pytest

from pg.compute.registry import load_metrics
from pg.core.format import fmt

DIR = Path(__file__).resolve().parents[2] / "testdata" / "dashboard" / "J-DEMO-0001"


def _load(name: str) -> dict:
    return json.loads((DIR / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def files():
    return _load("efm.json"), _load("data.json"), _load("manifest.json")


def test_manifest_matches_the_copied_model(files):
    efm, data, manifest = files
    assert manifest["efm_json_sha256"] == hashlib.sha256((DIR / "efm.json").read_bytes()).hexdigest()
    assert manifest["efm_sha256"] == efm["efm_sha256"] == data["manifest"]["efm_sha256"]
    assert "+dirty" not in manifest["code_sha"]


def test_every_model_figure_is_present_with_the_same_amount_tag_and_status(files):
    efm, data, _ = files
    figs = {(f["id"], f["period"]): f for f in data["figures"]}
    assert len(figs) == len(efm["metrics"]) == len(data["figures"])
    for m in efm["metrics"]:
        f = figs[(m["id"], m["period"])]
        assert (f["amount"], f["tag"], f["status"]) == (m["value"], m["tag"], m["status"])


def test_display_strings_come_from_the_formatter(files):
    efm, data, _ = files
    reg, cur = load_metrics(), efm["currency"]
    for f in data["figures"]:
        md = reg.metrics[f["id"]].raw
        if f["amount"] is None:
            assert f["display"] == f["displayShort"] == "Not measurable" and f["status"] == "not_measurable"
            continue
        assert re.fullmatch(r"-?\d+(\.\d+)?", f["amount"]), f          # a decimal string, never a float
        v, kind = Decimal(f["amount"]), md.get("display", "money_short")
        kw = {"precision": int(md.get("display_precision", 1)), "sign": bool(md.get("display_sign", False))} \
            if kind == "pct" else {}
        if kind == "money_short":
            assert f["display"] == fmt(v, "money", currency=cur)
            assert f["displayShort"] == fmt(v, "money_short", currency=cur)
        else:
            assert f["display"] == f["displayShort"] == fmt(v, kind, currency=cur, **kw)


def test_money_basics_tie_in_every_year(files):
    efm, _, _ = files
    v = {(m["id"], m["period"]): m["value"] for m in efm["metrics"]}
    for p in (p for p in efm["periods"] if "Q" not in p):
        o, i, u, c = (Decimal(v[(k, p)]) for k in ("opening_cash", "bank_in_total", "bank_out_total", "closing_cash"))
        assert o + i - u == c, p


def test_no_blocking_cross_check_failed(files):
    efm, _, _ = files
    assert not [x for x in efm["xtests"] if x["type"] == "block" and x["result"] == "fail"]
