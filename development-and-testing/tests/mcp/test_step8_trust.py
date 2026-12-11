"""Where step 8 reads the fingerprints it trusts when the job engine runs it (owner decision 19 (a): "the database
tables only the job runner writes"; audit fix 2; pg.efm.trust).

A synthetic database job (tests.mcp.test_match_review_engine `job`: step 6's fact store recorded, step 7's passed gate
recorded with what it vouched for). Each test changes something after the gates and shows step 8 refuses, also when
the job's own gate files were rewritten to agree: the files are not the anchor.
"""

from __future__ import annotations

import json

import pyarrow as pa
import pyarrow.parquet as pq

from pg.compute.inputs import load_inputs
from pg.core import canonical
from pg.db.connect import connect
from pg.efm.step8 import run_step8
from pg.efm.trust import trusted_inputs
from tests.mcp.test_match_review_engine import job  # noqa: F401  (fixture)
from tests.mcp.test_partner_submit import person  # noqa: F401  (fixture used by `job`)

PENDING = {"tester_source": lambda verify, task: {"pending": True}}


def _trusted(job_id):
    with connect() as conn:
        return trusted_inputs(conn, job_id)


def test_the_anchors_come_from_the_database_and_step_8_runs_on_them(job) -> None:   # noqa: F811
    _, job_id, jd = job
    t = _trusted(job_id)
    inputs = load_inputs(jd)
    assert t["step6_merkle_root"] == t["step7_fact_store"] == inputs.manifest["merkle_root"]
    assert t["step7_labels_sha256"] == inputs.labels_sha256 and t["lists_sha256"] is None
    assert run_step8(jd, trusted=t, **PENDING)["status"] == "waiting_ai"           # no problem with its inputs


def test_labels_changed_after_step_7_are_refused_even_when_the_gate_file_agrees(job) -> None:   # noqa: F811
    _, job_id, jd = job
    path = jd / "step7" / "labels.parquet"
    rows = pq.read_table(path).to_pylist()
    rows[0]["category"] = "loan_in"                                                  # a label changed afterwards
    pq.write_table(pa.Table.from_pylist(rows, schema=pq.read_schema(path)), path)
    g7 = json.loads((jd / "step7" / "gate.json").read_text(encoding="utf-8"))
    canonical.write(jd / "step7" / "gate.json", dict(g7, labels_sha256=load_inputs(jd).labels_sha256))   # forged
    assert run_step8(jd, **PENDING)["status"] != "escalated"                        # the file alone is fooled …
    out = run_step8(jd, trusted=_trusted(job_id), **PENDING)                         # … the database is not
    assert out["status"] == "escalated" and "the labels are not the ones step 7's gate passed" in out["problems"]


def test_locked_data_changed_after_step_6_is_refused(job) -> None:   # noqa: F811
    _, job_id, jd = job
    t = dict(_trusted(job_id), step6_merkle_root="0" * 64)        # as if step 6 had locked other data
    out = run_step8(jd, trusted=t, **PENDING)
    assert out["status"] == "escalated" and "the frozen data is not the version step 6 locked" in out["problems"]


def test_with_no_passed_step_7_gate_in_the_database_step_8_does_not_run(job) -> None:   # noqa: F811
    _, job_id, jd = job
    with connect() as conn:
        conn.execute("""DELETE FROM gate_results WHERE job_step_id IN (SELECT id FROM job_steps WHERE job_id = %s
                        AND step_no = 7)""", (job_id,))
    out = run_step8(jd, trusted=_trusted(job_id), **PENDING)
    assert out["status"] == "locked" and "no passed gate in the database" in out["problems"][0]


def test_match_lists_code_never_recorded_are_refused(job) -> None:   # noqa: F811
    _, job_id, jd = job
    (jd / "step8a").mkdir(exist_ok=True)
    canonical.write(jd / "step8a" / "pinned_matches.json",
                    {"pins": [{"receipt_id": "F1-R0001", "invoice_ids": ["F2-R0001"], "pass": "exact"}]})
    out = run_step8(jd, trusted=_trusted(job_id), **PENDING)
    assert out["status"] == "escalated" and "changed after code recorded it" in out["problems"][0]
