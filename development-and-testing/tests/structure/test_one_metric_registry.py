"""One metric registry (owner, 2026-12-02): registry/metrics.yaml. The Diagnose stream's own copy
(registry/diagnose/metrics.yaml, whose formulas had drifted; owner decision 4 of 2026-12-01 kept real jobs off it) was
retired, and pg.diagnose.registry reads the one registry. No database needed."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_there_is_no_second_metric_registry():
    assert not list((ROOT / "registry" / "diagnose").glob("*.yaml"))   # moved to registry/ or retired, 2026-12-02
    assert [p.relative_to(ROOT).as_posix() for p in (ROOT / "registry").rglob("metrics.yaml")] == ["registry/metrics.yaml"]


def test_the_diagnose_registry_reads_the_one_metric_registry():
    from pg.diagnose import registry

    assert Path(registry.METRICS) == ROOT / "registry" / "metrics.yaml"
    assert registry.metric_def("revenue_invoiced")["formula"].startswith("sum(records where doc_type = sales")
