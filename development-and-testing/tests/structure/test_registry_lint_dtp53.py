"""DTP-53 and the tax-basis part of DTP-54 (09 §10.2; E2E C2, C3; 04 §10.2): every metric id a radar rule names
resolves, and a ratio whose parts are on different tax bases is refused when the registry loads. Packs and modules
are DTP-04 (structure/test_industry_packs.py). Pure file checks: no database.

DTP-54's other half: every pack names exactly one `primary_result_metric`, a computed metric (owner 2026-12-03:
after_interest_cash for every pack, build/registry-drafts/key-numbers-proposed-2026-12-03.yaml)."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
REG = ROOT / "registry"


def _yaml(name: str) -> dict:
    return yaml.safe_load((REG / name).read_text(encoding="utf-8"))


def _ids(entries) -> set[str]:
    return {e["id"] if isinstance(e, dict) else str(e) for e in entries or [] if e}


def _known(metrics: dict, rules: dict) -> set[str]:
    return ({m["id"] for m in metrics["metrics"]} | set((metrics.get("aliases") or {}).keys())
            | _ids(metrics.get("metrics_needed")) | _ids(rules.get("metrics_needed")) | _ids(rules.get("forecasts_needed")))


def unresolved(rules: dict, metrics: dict) -> list[str]:
    """The ids a radar rule names (its metric and inputs) that are neither a metric, an alias nor listed as needed.
    `$name` is bound per pack or per job (rr_industry_benchmark's `$kpi`)."""
    known = _known(metrics, rules)
    out = []
    for rule in rules["rules"]:
        for ref in [rule.get("metric"), *(rule.get("inputs") or [])]:
            if not ref or str(ref).startswith("$"):
                continue
            plain = re.sub(r"@.*$", "", str(ref))
            base = plain.split("[", 1)[0]
            if not {plain, base, f"{base}[*]"} & known:
                out.append(f"{rule['id']}: {ref}")
    return out


def test_dtp53_every_metric_a_radar_rule_names_resolves():
    assert unresolved(_yaml("radar_rules.yaml"), _yaml("metrics.yaml")) == []


def test_dtp53_a_planted_unknown_id_fails():
    rules = _yaml("radar_rules.yaml")
    rules["rules"][0] = {**rules["rules"][0], "inputs": [*(rules["rules"][0].get("inputs") or []), "no_such_metric"]}
    assert unresolved(rules, _yaml("metrics.yaml")) == [f"{rules['rules'][0]['id']}: no_such_metric"]


def test_dtp54_a_planted_mixed_basis_ratio_fails_at_load(tmp_path: Path):
    from pg.compute.registry import RegistryError, load_metrics

    for name in ("metrics.yaml", "labels.yaml"):
        shutil.copy(REG / name, tmp_path / name)
    for extra in REG.glob("*.yaml"):
        if not (tmp_path / extra.name).exists():
            shutil.copy(extra, tmp_path / extra.name)
    raw = yaml.safe_load((tmp_path / "metrics.yaml").read_text(encoding="utf-8"))
    by_id = {m["id"]: m for m in raw["metrics"]}
    # the same sales total, once marked tax included, divided by itself marked tax excluded
    raw["metrics"].append({**by_id["revenue_invoiced"], "id": "planted_sales_incl_tax", "tax_basis": "incl_tax"})
    ratio = next(m for m in raw["metrics"] if m.get("base") == "revenue_invoiced" and m.get("type") == "ratio")
    raw["metrics"].append({**ratio, "id": "planted_mixed_basis_pct",
                           "formula": "ratio(metric(planted_sales_incl_tax), metric(revenue_invoiced))"})
    (tmp_path / "metrics.yaml").write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    with pytest.raises(RegistryError, match="planted_mixed_basis_pct: numerator and base are on different tax bases"):
        load_metrics(tmp_path)


def test_dtp54_every_pack_names_one_computed_primary_result():
    metrics = {m["id"] for m in _yaml("metrics.yaml")["metrics"]}
    for path in sorted((REG / "industries").glob("*.yaml")):
        text = path.read_text(encoding="utf-8")
        assert text.count("\nprimary_result_metric:") == 1, path.name
        assert yaml.safe_load(text)["primary_result_metric"] in metrics, path.name
