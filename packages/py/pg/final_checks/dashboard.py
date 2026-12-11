"""The dashboard side of the final checks (04 §15 O1, O3, O7, O10, G6-1…G6-3; §19.3, §19.4). Pure.

The dashboard's data (`data.json`) is read as the §19.3 figure objects wherever they sit in the file: any object with
an `id`, a `period` and a `tag` or `amount` is a figure. `self_test()` is the server-side copy of the §19.4
invariants that can be checked from the files alone; the browser self-test (`PG.selfTest()`, run at page load) and
the sums of the rendered sections need the dashboard renderer and a headless browser, which are not here.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any, Iterator, Mapping

TAGS = ("V", "D", "A")
BASE_FRAME = ("solutions_panel", "header")      # §19.2b: the solutions panel is block 1 (directly under the header)
EDIT_CONTROLS = ("contenteditable", 'data-edit', 'class="editor', "dashboard-editor", "drag-handle")
LAYOUT_WORDS = ("Block 1", "Block 7", "LAYOUT", "Module slot", "lorem ipsum")


def figures(data: Any) -> Iterator[dict]:
    """Every figure object in data.json (04 §19.3), wherever it sits."""
    if isinstance(data, Mapping):
        if "id" in data and "period" in data and ("tag" in data or "amount" in data):
            yield dict(data)
        for v in data.values():
            yield from figures(v)
    elif isinstance(data, list):
        for v in data:
            yield from figures(v)


def _dec(v: Any) -> Decimal | None:
    try:
        return None if v is None else Decimal(str(v))
    except (InvalidOperation, ValueError):
        return None


def prov_ids(provenance: Any) -> set[str]:
    """The provenance ids provenance.json defines (keys of a mapping, or `id` / `prov` fields of its entries)."""
    out: set[str] = set()
    if isinstance(provenance, Mapping):
        for k, v in provenance.items():
            out.add(str(k))
            out |= prov_ids(v) if isinstance(v, (list, Mapping)) and k in ("entries", "items", "figures") else set()
            if isinstance(v, Mapping) and v.get("id"):
                out.add(str(v["id"]))
    elif isinstance(provenance, list):
        for v in provenance:
            if isinstance(v, Mapping):
                out |= {str(v[k]) for k in ("id", "prov") if v.get(k)}
    return out


def model_rows(model: Mapping[str, Any]) -> dict[tuple[str, str], dict]:
    return {(str(m.get("id")), str(m.get("period"))): m for m in model.get("metrics") or []}


def efm_mismatch(data: Mapping[str, Any], model: Mapping[str, Any]) -> list[str]:
    """O1 for the dashboard: every figure object is a row of the locked model with the same exact amount."""
    rows = model_rows(model)
    out = []
    for f in figures(data):
        row = rows.get((str(f.get("id")), str(f.get("period"))))
        if row is None:
            out.append(f"{f.get('id')}@{f.get('period')} is not in the locked model")
            continue
        if f.get("amount") is None and row.get("value") is None:
            continue
        a, b = _dec(f.get("amount")), _dec(row.get("value"))
        if a is None or b is None or a != b:
            out.append(f"{f.get('id')}@{f.get('period')}: shows {f.get('amount')!r}, the model holds {row.get('value')!r}")
    return out


def tag_prov_problems(data: Mapping[str, Any], provenance: Any) -> list[str]:
    """O3 for the dashboard: every figure has a known tag and a provenance id that provenance.json defines."""
    known = prov_ids(provenance)
    out = []
    for f in figures(data):
        if f.get("status") == "not_measurable":
            continue
        if f.get("tag") not in TAGS:
            out.append(f"{f.get('id')}@{f.get('period')} has no V/D/A tag")
        if not f.get("prov") or str(f["prov"]) not in known:
            out.append(f"{f.get('id')}@{f.get('period')} has no provenance link that provenance.json defines")
    return out


def self_test(dash, efm_sha256: str, model: Mapping[str, Any], visible_solutions: set[str]) -> list[str]:
    """§19.4 invariants that can be checked from the files: tags and provenance ids; the model hash in data.json; no
    zero where the model counts records; the spec's block order (solutions panel first), block 7 only for
    client-visible solutions, no projection figure outside block 7."""
    data = dash.data or {}
    out = tag_prov_problems(data, dash.provenance)
    if str(data.get("efm_sha256") or "") != efm_sha256:
        out.append("the model hash in data.json is not the locked model's")
    rows = model_rows(model)
    for f in figures(data):
        row = rows.get((str(f.get("id")), str(f.get("period")))) or {}
        count = int(((row.get("provenance") or {}).get("record_count")) or 0)
        if _dec(f.get("amount")) == 0 and count > 0:
            out.append(f"{f.get('id')}@{f.get('period')} shows zero while the model counts {count} record(s)")
    spec = dash.spec or {}
    blocks = [str(b.get("key") if isinstance(b, Mapping) else b) for b in spec.get("blocks") or []]
    if blocks and blocks[0] not in BASE_FRAME:
        out.append(f"the first block is {blocks[0]!r}, not the solutions panel")
    for sol in spec.get("solutions") or []:
        sid = str(sol.get("solution_id") if isinstance(sol, Mapping) else sol).replace("-", "").lower()
        if sid not in visible_solutions:
            out.append(f"block 7 holds solution {sid}, which engineering has not confirmed")
    for f in figures({k: v for k, v in data.items() if k not in ("block7", "solutions", "projections")}):
        if f.get("status") == "projection":
            out.append(f"a projected figure ({f.get('id')}) is outside block 7")
    return out


def html_hits(html: str, preview: tuple[str, ...]) -> list[str]:
    """O10 on the client-mode dashboard HTML: preview strings, edit controls, layout words."""
    low = html.lower()
    hits = [s for s in preview if s.lower() in low]
    hits += [c for c in EDIT_CONTROLS if c.lower() in low]
    hits += [w for w in LAYOUT_WORDS if re.search(r"(?<![a-z])" + re.escape(w.lower()) + r"(?![a-z])", low)]
    return hits
