"""STUB, TESTS ONLY (Task G, moved here by Task G2; PROGRESS.md "Stubs"): the dashboard side of the step-13
cross-artefact checks, for tests.

Step 12b (the composed dashboard) and the dashboard renderer (`render.dashboard`, 02 §12.2: data.json, manifest.json,
the drawn page) are not built. This stand-in gives the step-13 tests what step 13 would read from them, built the way
02 §12.2 says data.json is built: only from the locked model, every figure an 04 §19.3 figure object whose `display`
and `displayShort` come from pg.core.format. It covers the figures the playbook prints and the manifest's
`efm_sha256`; no drawn page, no block 5b, no block 7, no screenshots.

It lives in the tests package so runtime code cannot reach it: at runtime step 13 gets no dashboard and lists every
dashboard part as pending (pg.render.crosscheck.run). tests/stubs/test_stub_isolation.py fails if any runtime module
(packages/py, services) imports anything from tests/ or a module named here.

Remove when step 12b and render.dashboard write data.json and manifest.json.
"""

from __future__ import annotations

from typing import Any, Mapping

from pg.render.crosscheck import values as V

STUB_LABEL = "STUB: dashboard data built by step 13 from the locked model (12b and render.dashboard not built)"
STATUS_TAG = {"verified": "V", "single_source": "V", "repaired": "V", "derived": "D", "unproven": "A",
              "assumption": "A", "projection": "A"}


def build(render_map: Mapping[str, Any], model: Mapping[str, Any], defs: Mapping[str, Mapping[str, Any]],
          currency: str) -> dict:
    figures: dict[str, dict] = {}
    for e in render_map.get("entries") or []:
        parsed = V.parse(e.get("raw") or "")
        if parsed is None or parsed[0] != "m" or parsed[1]["options"].get("alt"):
            continue
        mid, pid = parsed[1]["id"], parsed[1].get("period")
        row = next((m for m in model.get("metrics") or [] if m.get("id") == mid and m.get("period") == pid), None)
        if row is None or row.get("status") == "not_measurable" or row.get("value") is None:
            continue
        d = V._defn(defs, mid)
        mtype = row.get("type") or d.get("type") or ""
        disp = V.display(row.get("value"), mtype, "money" if mtype == "money" else None, d, currency)
        short = V.display(row.get("value"), mtype, "money_short", d, currency) if mtype == "money" else disp
        figures[f"{mid}@{pid}"] = {"id": mid, "period": pid, "amount": str(row.get("value")), "currency": currency,
                                   "display": disp, "displayShort": short,
                                   "tag": row.get("tag") or STATUS_TAG.get(row.get("status") or ""),
                                   "status": row.get("status"), "prov": None}
    return {"_stub": STUB_LABEL, "figures": figures, "manifest": {"efm_sha256": model.get("efm_sha256")}}
