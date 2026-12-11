"""Audit fix 3 (2026-10-24): the registry names the 04 tables built by shared code (`shared_tables`), each with the
module that builds it and the figures it is built from; the loader refuses a clash or an unknown source."""

from __future__ import annotations

import importlib
import shutil

import pytest
import yaml

from pg.compute.registry import RegistryError, load_metrics
from pg.core.registry import ROOT


def test_every_shared_table_names_a_real_builder_and_known_figures() -> None:
    r = load_metrics()
    assert set(r.shared_tables) == {"sources_uses", "margin_ladder", "related_party_verdict",
                                    "payments_to_individuals", "biggest_payments"}
    for sid, t in r.shared_tables.items():
        assert callable(getattr(importlib.import_module(t["built_by"]), t.get("function", "build"))), sid
        assert all(s in r.metrics or s in r.tables or s in r.engine_tables for s in t["built_from"]), sid


def _with(tmp_path, change) -> None:
    reg = tmp_path / "registry"
    shutil.copytree(ROOT / "registry", reg)
    doc = yaml.safe_load((reg / "metrics.yaml").read_text(encoding="utf-8"))
    change(doc)
    (reg / "metrics.yaml").write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8")
    with pytest.raises(RegistryError):
        load_metrics(reg)


def test_a_shared_table_clashing_with_a_table_or_built_from_nothing_is_refused(tmp_path) -> None:
    _with(tmp_path / "a", lambda d: d["shared_tables"].append({"id": "category_out", "built_by": "x", "built_from": []}))
    _with(tmp_path / "b", lambda d: d["shared_tables"][0]["built_from"].append("no_such_metric"))
