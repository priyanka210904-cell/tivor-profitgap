"""The packs' sample pages (09 §10.3; DTP-35), without a browser: each of the 13 industry packs is turned into its own
sample page by tests/render/pack_samples.py, and the converted sections obey the rules the page's self-test checks
(figures with tag, status and source, each with its data.json twin and provenance entry; stacked parts adding up;
the flow's two sides equal; the bridge's steps reaching its end; titles without a digit). Made-up data only."""

from __future__ import annotations

import json
import re
from decimal import Decimal

import pytest

from pg.prescribe import dashboard_spec as DS
from tests.render import pack_samples as PS


@pytest.fixture(scope="module")
def designs():
    why = PS.node_missing()
    if why:
        pytest.skip(why)
    return PS.design_specs()


def _files() -> dict:
    spec = {"period": {"main": "FY2025"}, "pack": {"id": "generic"}, "header": {"pack_label": "Any other business"},
            "evidence": {"modules": [{"module_id": "base.margin_ladder", "type": "ladder", "role": "hero"}]}}
    return {"spec.json": json.dumps(spec).encode(), "data.json": json.dumps({"metrics": []}).encode(),
            "provenance.json": json.dumps({"entries": {}}).encode()}


def _figures(node):
    if isinstance(node, list):
        for v in node:
            yield from _figures(v)
    elif isinstance(node, dict):
        if "display" in node and ("amount" in node or "tag" in node):
            yield node
        for v in node.values():
            yield from _figures(v)


def _dec(f):
    return None if f is None or f.get("amount") is None else Decimal(f["amount"])


def test_every_pack_has_a_design_spec_with_its_hero_first(designs):
    assert sorted(designs) == DS.pack_ids()


@pytest.mark.parametrize("pack_id", DS.pack_ids())
def test_each_pack_becomes_its_own_sample_page(designs, pack_id):
    out = PS.sample_files(_files(), pack_id, designs[pack_id])
    spec, data, prov = (json.loads(out[k]) for k in ("spec.json", "data.json", "provenance.json"))
    pack = DS.load_pack(pack_id)[0]
    assert spec["header"]["pack_label"] == pack["label"] == spec["pack"]["label"]
    assert spec["pack"]["id"] == pack_id and spec["pack"]["layout"] == pack["look"]["layout"]
    mods = spec["evidence"]["modules"]
    assert len(mods) == 1 and mods[0]["role"] == "hero" and mods[0]["type"] == pack["look"]["hero"]["type"]
    assert mods[0]["data"]["kind"] == mods[0]["type"]
    title = mods[0]["title"]
    assert 3 <= len(title) <= 80 and not re.search(r"[0-9]", title) and "{" not in title       # SELF-45
    assert 4 <= len(spec["key_numbers"]["tiles"]) <= 6                                          # SELF-10
    twins = {f"{m['id']}@{m['period']}": m for m in data["metrics"]}
    figs = list(_figures(spec))
    assert figs
    for f in figs:                                                                              # SELF-07
        assert f["tag"] in ("V", "D", "A") and f["status"] and f["prov"] in prov["entries"]
        assert twins[f"{f['id']}@{f['period']}"] == f
        if f["amount"] is not None:
            Decimal(f["amount"])                                                                 # exact decimal


def test_the_sums_the_self_test_checks_hold_on_the_sample_data(designs):
    seen = set()
    for pack_id in DS.pack_ids():
        spec = json.loads(PS.sample_files(_files(), pack_id, designs[pack_id])["spec.json"])
        d = spec["evidence"]["modules"][0]["data"]
        seen.add(d["kind"])
        if d["kind"] == "stacked_bar":                                                          # SELF-22
            assert all(sum(_dec(c) for c in row if c) == _dec(t) for row, t in zip(d["cells"], d["totals"]))
            assert sum(_dec(t) for t in d["totals"]) == _dec(d["total"])
        if d["kind"] == "flow":                                                                 # SELF-31
            assert sum(_dec(r["figure"]) for r in d["sources"]) == sum(_dec(r["figure"]) for r in d["sinks"])
        if d["kind"] == "waterfall":                                                            # SELF-24
            run = None
            for st in d["steps"]:
                v = abs(_dec(st["figure"]))
                if st["step"] == "start":
                    run = _dec(st["figure"])
                elif st["step"] == "up":
                    run += v
                elif st["step"] == "down":
                    run -= v
                elif st["step"] == "end":
                    assert run == _dec(st["figure"])
    assert seen == {"timeline", "cards", "ladder", "stacked_bar", "flow", "scatter", "bullet", "heatmap",
                    "small_multiples", "cohort", "hbars", "waterfall", "quadrant"}


def test_an_unknown_hero_type_is_refused():
    with pytest.raises(ValueError):
        PS.hero_data("sankey", {}, PS._Figs("x", "FY2025", None, "X"))
