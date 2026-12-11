"""Turn a locked financial model (step 8's efm.json) into dashboard figure objects (CLAUDE.md §9.2 item 89).

    python development-and-testing/scripts/make_dashboard_fixture.py <efm.json> <out_dir>

Writes into <out_dir>:
    efm.json        the locked model, copied byte for byte (its efm_sha256 is checked first)
    data.json       one figure object per metric and period:
                    {id, period, amount, currency, display, displayShort, tag, status, prov}
                    plus the metric definitions and the tables with display strings for their money columns
    manifest.json   fingerprints: efm_sha256, code, registry, fact store, engines agreed

Every printed string comes from pg.core.format with the format id named in registry/metrics.yaml (item 24);
nothing is typed by hand and no float is used. A not-measurable figure keeps amount null and prints
"Not measurable" with its reason (N5). This is a fixture for building and testing the dashboard
(09 §7, phases 1-4 of the dashboard plan); it is not the dashboard.data.v1 schema, which does not exist yet.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "py"))

from pg.compute.registry import load_metrics  # noqa: E402
from pg.core.format import fmt  # noqa: E402

NOT_MEASURABLE = "Not measurable"
# Table columns that hold money (amount strings in major units); other columns are shares, counts or keys.
MONEY_COLUMNS = {"amount", "money_in", "money_out", "revenue_invoiced", "operating_spend", "balance", "open",
                 "overdue", "value", "paid", "invoiced", "received"}


def _kw(md: dict) -> dict:
    if md.get("display") == "pct":
        return {"precision": int(md.get("display_precision", 1)), "sign": bool(md.get("display_sign", False))}
    return {}


def _displays(value: str, md: dict, currency: str) -> tuple[str, str]:
    f = md.get("display", "money_short")
    v = Decimal(value)
    if f == "money_short":
        return fmt(v, "money", currency=currency), fmt(v, "money_short", currency=currency)
    s = fmt(v, f, currency=currency, **_kw(md))
    return s, s


def _check_seal(efm_path: Path, efm: dict) -> None:
    """The model's own fingerprint must match before anything is built from it."""
    gate = efm_path.parent.parent.parent / "gate.json"
    if gate.exists():
        g = json.loads(gate.read_text(encoding="utf-8"))
        if not g.get("passed") or g.get("efm_sha256") != efm["efm_sha256"]:
            raise SystemExit(f"step 8 gate did not pass for this model, or its fingerprint differs: {gate}")
    else:
        raise SystemExit(f"no step 8 gate.json beside the model ({gate}); refusing to build from an unchecked model")


def build(efm_path: Path, out: Path) -> dict:
    efm = json.loads(efm_path.read_text(encoding="utf-8"))
    _check_seal(efm_path, efm)
    reg = load_metrics()
    cur = efm["currency"]

    figures, definitions, unknown = [], {}, []
    for m in efm["metrics"]:
        md = reg.metrics[m["id"]].raw if m["id"] in reg.metrics else None
        if md is None:
            unknown.append(m["id"])
            continue
        definitions.setdefault(m["id"], {k: md.get(k) for k in (
            "display_name", "definition", "includes", "excludes", "if_missing", "polarity", "type", "display")})
        if m["value"] is None:
            display = short = NOT_MEASURABLE
        else:
            display, short = _displays(m["value"], md, cur)
        figures.append({
            "id": m["id"], "period": m["period"], "amount": m["value"], "currency": cur if m["type"] == "money" else None,
            "display": display, "displayShort": short, "tag": m["tag"], "status": m["status"],
            "reason": m.get("reason"), "if_missing": m.get("if_missing") if m["value"] is None else None,
            "coverage_note": m.get("coverage_note"),
            "prov": m["provenance"]["locators_ref"],
        })
    if unknown:
        raise SystemExit(f"metrics in the model but not in registry/metrics.yaml: {sorted(set(unknown))}")

    tables = {}
    for name, by_period in efm["tables"].items():
        if not isinstance(by_period, dict):
            tables[name] = by_period
            continue
        tables[name] = {}
        for period, rows in by_period.items():
            if not isinstance(rows, list):
                tables[name][period] = rows
                continue
            out_rows = []
            for r in rows:
                r2 = dict(r)
                for col in MONEY_COLUMNS & set(r):
                    if isinstance(r[col], str):
                        r2[f"{col}_display"] = fmt(Decimal(r[col]), "money", currency=cur)
                if isinstance(r.get("share"), str):
                    r2["share_display"] = fmt(Decimal(r["share"]), "pct", precision=1)
                out_rows.append(r2)
            tables[name][period] = out_rows

    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(efm_path, out / "efm.json")
    bf = efm["built_from"]
    manifest = {
        "job_id": efm["job_id"], "efm_version": efm["efm_version"], "efm_sha256": efm["efm_sha256"],
        "efm_json_sha256": hashlib.sha256((out / "efm.json").read_bytes()).hexdigest(),
        "code_sha": bf["code_sha"], "registry": bf["registry"], "fact_store": bf["fact_store"],
        "engines_agreed_payload": bf["engines_agreed_payload"], "currency": cur, "periods": efm["periods"] + ["ALL"],
        "figures": len(figures), "metrics": len(definitions),
        "by_status": {s: sum(1 for f in figures if f["status"] == s) for s in sorted({f["status"] for f in figures})},
        "synthetic": True,
    }
    data = {"fixture": "dashboard-data-from-locked-model", "manifest": manifest, "definitions": definitions,
            "figures": figures, "tables": tables, "caveats": efm["caveats"], "xtests": efm["xtests"]}
    (out / "data.json").write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    return manifest


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(2)
    print(json.dumps(build(Path(sys.argv[1]), Path(sys.argv[2])), indent=1))
