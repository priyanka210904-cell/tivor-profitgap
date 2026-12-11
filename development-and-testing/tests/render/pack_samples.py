"""Each industry pack's sample page, drawn by the product dashboard (09 §10.3; DTP-35; owner choice 2026-12-02).

09 §11 DTP-35 compares "the packs' sample dashboards": each pack drawn from its own made-up sample client and the
first sample question of its design spec (`development-and-testing/design/dashboards/specs/<id>.js`). This module
turns one served job's files (spec.json, data.json, provenance.json) into that pack's sample page:

- the header names the pack's sample client and the pack label; the pack's id, layout recipe, glyph and pattern;
- block 3 shows the first question's key numbers (4 to 6 tiles) as printed in the design spec;
- block 5 holds one section, the pack's hero, of the pack's hero type, with the design spec's sample data
  converted to the product's module data (09 §6.2): every number becomes a figure object with an exact decimal
  amount (parsed from the spec's text, never through float) and a display string, tag D, status derived, and an
  entry in data.json and provenance.json, so the page's own self-test checks it like any other figure.

The title is the design spec's section title when it is a valid section title (3 to 80 characters, no digit,
SELF-45); otherwise the registered `title_default` filled with the pack's vocabulary (as 12b fills it); otherwise,
when a slot is still open, "<pack label>: the main picture". Display strings for raw sample numbers come from
`pg.core.format` (money) or the spec's own unit. Everything here is made-up sample data (CLAUDE.md S6); nothing
is a client figure. The full 156-render matrix (3 questions per pack, DTP-30..43) is not built (PROGRESS §6).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from decimal import Decimal
from pathlib import Path

import yaml

from pg.core.format import fmt
from pg.prescribe import dashboard_spec as DS

ROOT = Path(__file__).resolve().parents[3]
SPECS_DIR = ROOT / "development-and-testing" / "design" / "dashboards" / "specs"
LOADER = Path(__file__).with_name("design_specs.js")
CURRENCY = {"$": "USD", "₹": "INR"}


def _specs_file() -> Path | None:
    """PG_DESIGN_SPECS_JSON: the loader's output, written with Node outside an image that has no Node (CI's server
    image: Node reads the specs on the runner, the page is drawn inside the image)."""
    import os

    f = os.environ.get("PG_DESIGN_SPECS_JSON")
    return Path(f) if f and Path(f).is_file() else None


def node_missing() -> str | None:
    if _specs_file() or shutil.which("node"):
        return None
    return "Node is not on this machine: the design specs cannot be read"


def design_specs() -> dict[str, dict]:
    """The 13 design specs as data (numbers kept as exact decimals)."""
    pre = _specs_file()
    if pre is not None:
        raw = pre.read_bytes()
    else:
        raw = subprocess.run([shutil.which("node") or "node", str(LOADER), str(SPECS_DIR)], capture_output=True,
                             timeout=60, check=True).stdout
    return json.loads(raw.decode("utf-8"), parse_float=Decimal, parse_int=Decimal)


class _Figs:
    """Made-up figures of one pack's page, each with its data.json twin and provenance entry."""

    def __init__(self, pack_id: str, period: str, currency: str | None, label: str):
        self.pack_id, self.period, self.currency, self.label = pack_id, period, currency, label
        self.made: list[dict] = []

    def fig(self, display: str, amount: Decimal | None = None, tag: str = "D") -> dict:
        fid = f"sample_{self.pack_id}_{len(self.made) + 1}"
        f = {"id": fid, "period": self.period, "amount": None if amount is None else str(amount),
             "currency": self.currency, "display": str(display), "displayShort": str(display),
             "tag": tag if tag in ("V", "D", "A") else "D", "status": "derived", "prov": fid}
        self.made.append(f)
        return f

    def num(self, v, unit: str | None, display: str | None = None) -> dict | None:
        if v is None:
            return None
        d = Decimal(v)
        if display is None:
            cur = CURRENCY.get((unit or "").strip())
            display = fmt(d, "money", currency=cur) if cur else (f"{d}%" if unit == "%" else str(d))
        return self.fig(display, d)


def _pair(p) -> dict:
    return {"x": str(p[0]), "y": str(p[1])}


def hero_data(kind: str, d: dict, F: _Figs) -> dict:
    """The design spec's sample data (SPEC.md §3) as the product module's data (09 §6.2) for the 13 hero types."""
    unit = d.get("unit")
    if kind == "timeline":
        return {"kind": kind, "axis_labels": [str(a) for a in d.get("axis") or []], "axis_caption": d.get("axis_label"),
                "items": [{"label": it["label"], "note": it.get("note"),
                           "segments": [{"from": str(s["from"]), "to": str(s["to"]), "label": s["label"],
                                         "style": s.get("style") or "solid"} for s in it.get("segments") or []]}
                          for it in d.get("items") or []]}
    if kind == "cards":
        def prog(p):
            return {"label": p["label"], "share": F.num(p["pct"], "%")}
        return {"kind": kind, "items": [{
            "title": it["title"],
            "lines": [{"label": ln["label"], "figure": F.fig(ln["display"])} for ln in it.get("lines") or []],
            "progress": {"a": prog(it["progress"]["a"]), "b": prog(it["progress"]["b"])} if it.get("progress") else None,
            "flag": {"icon": "warn" if (it.get("flag") or {}).get("icon") == "!" else "ok",
                     "text": it["flag"]["text"]} if it.get("flag") else None} for it in d.get("items") or []]}
    if kind == "ladder":
        return {"kind": kind, "rows": [{"label": r["label"], "figure": F.fig(r["display"]),
                                        "share": F.num(r.get("pct"), "%"),
                                        **({"per_unit": F.fig(r["per_unit"])} if r.get("per_unit") else {}),
                                        "negative": bool(r.get("negative"))} for r in d.get("rows") or []]}
    if kind == "stacked_bar":
        cells = [[F.num(v, unit) for v in row] for row in d.get("values") or []]
        sums = [sum((Decimal(c["amount"]) for c in row if c), Decimal(0)) for row in cells]
        totals = [F.num(s_, unit) for s_ in sums]
        return {"kind": kind, "categories": d.get("categories") or [], "buckets": d.get("buckets") or [],
                "cells": cells, "totals": totals, "total": F.num(sum(sums, Decimal(0)), unit)}
    if kind == "flow":
        def row(r, sink=False):
            out = {"label": r["label"], "figure": F.num(r["value"], unit, r.get("display"))}
            if sink and r.get("kind") == "lose":
                out["sink"] = "lose"
            return out
        mid = d.get("middle")
        return {"kind": kind, "sources": [row(r) for r in d.get("sources") or []],
                "sinks": [row(r, True) for r in d.get("sinks") or []],
                **({"middle": {"label": mid["label"], "figure": F.fig(mid["display"])}} if mid else {})}
    if kind in ("scatter", "quadrant"):
        out = {"kind": kind, "x_label": d.get("x_label"), "y_label": d.get("y_label"),
               "points": [{"label": p["label"], "x": F.num(p["x"], None), "y": F.num(p["y"], None),
                           **({"size": F.num(p["size"], None)} if p.get("size") is not None else {})}
                          for p in d.get("points") or []]}
        if d.get("line"):
            out["line"] = {"label": d["line"]["label"], "from": _pair(d["line"]["from"]), "to": _pair(d["line"]["to"])}
        if kind == "quadrant":
            out.update({"x_split": F.num(d["x_split"], None), "y_split": F.num(d["y_split"], None),
                        "quadrants": d.get("quadrants") or []})
        return out
    if kind == "bullet":
        return {"kind": kind, "rows": [{"label": r["label"], "actual": F.num(r["actual"], None, r.get("display")),
                                        "target": F.num(r["target"], None, r.get("target_display")),
                                        "max": str(r["max"]) if r.get("max") is not None else None}
                                       for r in d.get("rows") or []]}
    if kind == "heatmap":
        return {"kind": kind, "rows": d.get("rows") or [], "cols": d.get("cols") or [],
                "cells": [[F.num(v, unit) for v in row] for row in d.get("values") or []],
                **({"scale_note": d["scale_note"]} if d.get("scale_note") else {})}
    if kind == "small_multiples":
        items = []
        for it in d.get("items") or []:
            vals = list(it.get("values") or [])
            delta = str(it.get("delta") or "")
            items.append({"label": it["label"], "points": [F.num(v, unit) for v in vals],
                          "latest": F.fig(it["display"], Decimal(vals[-1]) if vals and vals[-1] is not None else None),
                          **({"delta": F.fig(delta), "flag": "down" if delta.startswith(("−", "-")) else "up"}
                             if delta else {})})
        return {"kind": kind, "items": items}
    if kind == "cohort":
        return {"kind": kind, "cohorts": d.get("cohorts") or [], "periods": d.get("periods") or [],
                "cells": [[F.num(v, unit) for v in row] for row in d.get("values") or []]}
    if kind == "hbars":
        out = {"kind": kind, "rows": [{"label": r["label"], "figure": F.num(r["value"], unit, r.get("display")),
                                       **({"note": r["note"]} if r.get("note") else {})} for r in d.get("rows") or []]}
        if d.get("total"):
            out["total"] = {"label": d["total"]["label"], "figure": F.fig(d["total"]["display"])}
        return out
    if kind == "waterfall":
        return {"kind": kind, "steps": [{"label": st["label"], "step": st["kind"],
                                         "figure": F.num(st["value"], None, st.get("display"))}
                                        for st in d.get("steps") or []]}
    raise ValueError(f"no sample converter for the hero type {kind!r}")


def _title(design_title: str, pack: dict, module: dict) -> str:
    if 3 <= len(design_title) <= 80 and not re.search(r"[0-9]", design_title):
        return design_title
    filled = DS._fill(module.get("title_default") or "", pack.get("vocabulary") or {})
    if filled and "{" not in filled and 3 <= len(filled) <= 80 and not re.search(r"[0-9]", filled):
        return filled
    return f"{pack.get('label')}: the main picture"


def sample_files(files: dict, pack_id: str, design: dict) -> dict:
    """One served job's files, turned into `pack_id`'s sample page (see the module docstring)."""
    pack = DS.load_pack(pack_id)[0]
    modules = {m["id"]: m for m in yaml.safe_load((ROOT / "registry" / "modules.yaml").read_text(encoding="utf-8"))
               ["modules"]}
    spec = json.loads(files["spec.json"])
    data = json.loads(files["data.json"])
    prov = json.loads(files["provenance.json"])
    period = (spec.get("period") or {}).get("main")
    q0 = design["questions"][0]
    section = design["sections"][q0["hero"]]
    look = pack.get("look") or {}
    hero_type = look["hero"]["type"]
    assert section["type"] == hero_type, (pack_id, section["type"], hero_type)
    client = design.get("client") or {}
    F = _Figs(pack_id, period, client.get("currency"), pack.get("label"))

    motif = {"pattern": look["motif"]["pattern_drawn_as"], "glyph": look["motif"]["glyph_drawn_as"]}
    spec["pack"] = dict(spec.get("pack") or {}, id=pack_id, label=pack.get("label"), layout=look.get("layout"),
                        glyph=motif["glyph"], motif=motif, hero_type=hero_type)
    spec["header"] = dict(spec.get("header") or {}, pack_label=pack.get("label"), client_name=client.get("name"))
    spec["client"] = dict(spec.get("client") or {}, name=client.get("name"), currency=client.get("currency"))

    kpis = {k["id"]: k for k in design.get("kpis") or []}
    spec["key_numbers"] = {"tiles": [{"metric_id": k, "label": kpis[k]["label"],
                                      "definition": kpis[k].get("definition"),
                                      "figure": F.fig(kpis[k]["value"], None, kpis[k].get("tag") or "D")}
                                     for k in q0.get("kpis") or []]}

    module_id = look["hero"]["modules"][0]
    hero = {"position": 1, "module_id": module_id, "type": hero_type, "role": "hero", "width": "full",
            "title": _title(section.get("title") or "", pack, modules[module_id]),
            "subtitle": section.get("subtitle"), "data": hero_data(hero_type, section.get("data") or {}, F)}
    spec["evidence"] = {"modules": [hero], "gaps": []}

    data.setdefault("metrics", []).extend(dict(f) for f in F.made)
    entries = prov.setdefault("entries", {})
    for f in F.made:
        entries[f["prov"]] = {"definition": f"Made-up sample figure of the {F.label} design (09 §10.3).",
                              "records": []}
    dump = lambda o: json.dumps(o, sort_keys=True, ensure_ascii=False).encode("utf-8")  # noqa: E731
    return dict(files, **{"spec.json": dump(spec), "data.json": dump(data), "provenance.json": dump(prov)})
