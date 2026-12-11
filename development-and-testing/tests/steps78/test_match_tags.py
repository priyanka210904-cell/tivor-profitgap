"""Sub-step 8a in the locked model (8a.7 part 5; spec C7 #29 §7.3; owner decision D10 (b), 2026-10-16).

A figure that counts matched receipts (`matched`) in a period holding a receipt matched from an AI proposal no person
confirmed (match `source = "proposal"`) is D ("worked out"); the amounts stay V; the links are listed in the model's
matching table for sign-off group 17.

No synthetic sample leaves an unambiguous payment unmatched (an accepted entry may never name an ambiguous one,
contract v8 §4.1 item 3), so the test marks one of code's matches as coming from a proposal in both engines' output,
the same in both (they must stay byte-equal), and runs step 8 on the US sample.
"""

from __future__ import annotations

import json

from pg.compute_py import engine as engine_py
from pg.compute_sql import engine as engine_sql
from pg.efm import step8
from pg.efm.step8 import run_step8
from scripts import sample_steps as S
from test_owner_decisions_3_6 import _efm, _job, _read, _step7


def _as_proposal(payload: dict, rid: str) -> dict:
    for m in payload["matching"]["matches"]:
        if m["receipt_id"] == rid:
            m["source"] = "proposal"
    return payload


def _receipt(job_dir) -> tuple[str, str]:
    """One receipt code matched in pass 1, and its date (from the locked records)."""
    p = _read(sorted((job_dir / "step8" / "efm").glob("v*"))[-1] / "engine_payload.json")
    rid = next(m["receipt_id"] for m in p["matching"]["matches"] if m["pass"] == "exact" and m["source"] == "code")
    bank = {r["record_id"]: r for r in json.loads((S.SAMPLE / "proved" / "F1.extraction.json")
                                                   .read_text(encoding="utf-8"))["records"]}
    return rid, bank[rid]["date"]


def test_a_figure_resting_on_an_unconfirmed_proposed_link_is_worked_out(tmp_path, monkeypatch) -> None:
    job_dir, job = _job(tmp_path)
    assert _step7(job_dir, job, tmp_path)["status"] == "passed"
    assert run_step8(job_dir, replay_dir=S.SAMPLE / "replay")["status"] == "passed"
    before = _efm(job_dir)
    rid, day = _receipt(job_dir)

    run_py = engine_py.run_with_provenance
    monkeypatch.setattr(step8.engine_py, "run_with_provenance",
                        lambda inputs: (lambda out: (_as_proposal(out[0], rid), out[1]))(run_py(inputs)))
    run_step8(job_dir, replay_dir=S.SAMPLE / "replay",
              engine_sql_run=lambda inputs: _as_proposal(engine_sql.run(inputs), rid))
    vdir = sorted((job_dir / "step8" / "efm").glob("v*"), key=lambda d: int(d.name[1:]))[-1]
    assert vdir.name == "v2"                                          # a new version, never the old one changed
    figs = _efm(job_dir)
    year = f"FY{day[:4]}"
    fig = figs[("customer_collections", year)]
    assert (fig["tag"], fig["status"]) == ("D", "derived") and fig["proposed_link_records"] == [rid]
    assert before[("customer_collections", year)]["tag"] == "V"
    other = next(p for (m, p) in figs if m == "customer_collections" and p.startswith("FY") and "Q" not in p
                 and p != year)
    assert figs[("customer_collections", other)]["tag"] == before[("customer_collections", other)]["tag"]
    for mid in ("customer_receipts_total", "revenue_invoiced"):       # the amounts themselves stay as they were
        assert figs[(mid, year)]["tag"] == before[(mid, year)]["tag"], mid
    efm = _read(vdir / "efm.json")
    assert efm["tables"]["matching"]["proposed_links"] == [rid]       # for sign-off group 17
    assert efm["built_from"]["accepted_matches"].startswith("am:")


def test_with_no_proposed_link_nothing_changes(tmp_path) -> None:
    job_dir, job = _job(tmp_path)
    assert _step7(job_dir, job, tmp_path)["status"] == "passed"
    assert run_step8(job_dir, replay_dir=S.SAMPLE / "replay")["status"] == "passed"
    efm = _read(sorted((job_dir / "step8" / "efm").glob("v*"))[-1] / "efm.json")
    assert "accepted_matches" not in efm["built_from"] and "proposed_links" not in efm["tables"]["matching"]
    assert not any(m.get("proposed_link_records") for m in efm["metrics"])
