"""Step 8's gate re-runs every query the compute tester cites with the same lookups the tester's tool offers.

Found on job J-2026-AFD31D: the tester cited supporting queries (records filtered to a period, the printed
controls) that pg_verify answered, the submit tool accepted them, and then gate G8 refused the same submission:
"period filters are not available for this model". The gate built its re-run tool without the period filter, the
printed controls or the original at a locator. Now both use the same lookups (pg.efm.verify.model_*).

The US synthetic sample through steps 6 and 7; the tester is scripted, the figures come from the sample's engines.
"""

import json

import pytest

from pg.efm.step8 import run_step8
from scripts import sample_steps as S


def _tester_with_supporting_queries(verify, task):
    """Recompute each headline figure, and also cite a period-filtered records query and the printed controls."""
    served, items = [], []
    period = task["metrics_to_recompute"][0]["period_id"]
    records = verify.query("records", {"limit": 5, "filter": {"direction": "in", "period_id": period}})["query_id"]
    file_id = verify.query("records", {"limit": 1})["rows"][0]["file_id"]
    controls = verify.query("controls", {"file_id": file_id, "period_id": period})["query_id"]
    served += [records, controls]
    for m in task["metrics_to_recompute"]:
        qid = verify.query("recompute", {"metric_id": m["metric_id"], "period_id": m["period_id"]})["query_id"]
        served.append(qid)
        items.append({"metric_id": m["metric_id"], "period_id": m["period_id"], "query_ids": [qid, records, controls],
                      "matches_definition": "yes", "note": "Definition fits what is summed."})
    return {"served": served, "failed": [],
            "submission": {"model_self_report": "scripted", "canaries_seen": [], "recomputations": items,
                           "basis": "Recomputed each headline figure; cited the period's receipts and the controls."}}


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    base = tmp_path_factory.mktemp("s8lookups")
    job_dir, job = S.prepare(regenerate=False, data_dir=base)
    S.step6(job_dir, job)
    assert S.step7(job_dir, job, data_dir=base)["status"] == "passed"
    return job_dir, run_step8(job_dir, tester_source=_tester_with_supporting_queries)


def test_the_gate_reruns_period_records_and_controls_and_accepts_the_check(result):
    job_dir, r8 = result
    tester = json.loads((job_dir / "step8" / "evidence.json").read_text(encoding="utf-8"))["tester"]
    assert tester["problems"] == [] and tester["accepted"] is True and tester["mismatches"] == []
    assert r8["status"] == "passed"
