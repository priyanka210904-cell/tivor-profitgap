"""Step 6: freeze, fingerprint, the 20-record trace and gate G6 (04 step 6, P6-1, P6-2; 06 U-FRZ-01)."""

import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from pg.compute.inputs import latest_fact_store
from pg.freeze import trace
from pg.freeze.step6 import run_step6
from pg.freeze.store import FreezeError, content_hash, freeze, verify
from scripts import sample_steps as S


def _envs():
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted((S.SAMPLE / "proved").glob("*.extraction.json"))]


def test_step6_passes_on_the_sample(tmp_path):
    job_dir, job = S.prepare(regenerate=False, data_dir=tmp_path)
    r = S.step6(job_dir, job)
    assert r["status"] == "passed", r["problems"]
    assert len(r["sampled"]) == 20
    assert verify(latest_fact_store(job_dir)) == []


def test_one_cent_changed_after_locking_is_caught(tmp_path):
    """P6-1: a one-cent change in the frozen Parquet is detected before step 7 runs."""
    store = tmp_path / "v1"
    freeze(store, _envs(), job_id="J", trust={"F1": "single", "F2": "single"})
    path = store / "records" / "F1.parquet"
    t = pq.read_table(path)
    amounts = t.column("amount").to_pylist()
    from decimal import Decimal
    amounts[10] = amounts[10] + Decimal("0.01")
    t = t.set_column(t.schema.get_field_index("amount"), "amount", pa.array(amounts, t.schema.field("amount").type))
    pq.write_table(t, path)
    problems = verify(store)
    assert problems and "changed after it was locked" in problems[0]


def test_content_hash_is_reproducible(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    ma = freeze(a, _envs(), job_id="J", trust={"F1": "single", "F2": "single"})
    mb = freeze(b, _envs(), job_id="J", trust={"F1": "single", "F2": "single"})
    assert ma["merkle_root"] == mb["merkle_root"]
    assert content_hash(a / "records" / "F2.parquet") == content_hash(b / "records" / "F2.parquet")


def test_trace_sample_is_the_same_on_a_rerun(tmp_path):
    """P6-2."""
    store = tmp_path / "v1"
    freeze(store, _envs(), job_id="J-1", trust={"F1": "single", "F2": "single"})
    assert trace.sample_ids(store, "J-1", 20) == trace.sample_ids(store, "J-1", 20)
    assert trace.sample_ids(store, "J-1", 20) != trace.sample_ids(store, "J-2", 20)


def test_gate_refuses_a_record_found_on_the_wrong_line(tmp_path):
    job_dir, job = S.prepare(regenerate=False, data_dir=tmp_path)
    store = tmp_path / "store"
    envs = _envs()
    freeze(store, envs, job_id=job["job_id"], trust={"F1": "single", "F2": "single"})
    originals = {e["file_id"]: job_dir / "files" / e["doc"] for e in envs}
    ids = trace.sample_ids(store, job["job_id"], 20)
    sub = trace.standin_tester(trace.task_inputs(store, ids), originals)
    sub["traced"][0]["locator"]["line"] += 1
    g = trace.gate(store, sub, originals, ids)
    assert not g["passed"] and "found on line" in g["problems"][0]


# ---- audit fix A4: a file the freeze cannot take is refused clearly, before anything is written ----

TRUST = {"F1": "single", "F2": "single"}


@pytest.mark.parametrize("change,message", [
    ({"doc_type": "not_a_doc_type"}, "document type 'not_a_doc_type' has no frozen-record schema yet"),
    ({"doc_type": "not_a_doc_type", "records": []}, "document type 'not_a_doc_type' has no frozen-record schema yet"),
    ({"status": "excluded_unproven"}, "only proved files are frozen"),
])
def test_freeze_refuses_a_file_it_cannot_take_and_writes_nothing(tmp_path, change, message):
    envs = _envs()
    envs[1].update(change)                      # F2: the second file, so F1 would have been written first before
    store = tmp_path / "v1"
    with pytest.raises(FreezeError, match=message):
        freeze(store, envs, job_id="J", trust=TRUST)
    assert not store.exists()                   # no half-written version for step 7 to pick up


def test_freeze_refuses_a_file_with_no_trust_level(tmp_path):
    with pytest.raises(FreezeError, match="F2: no step-5 trust level was given"):
        freeze(tmp_path / "v1", _envs(), job_id="J", trust={"F1": "single"})


def test_freeze_lists_every_problem_at_once(tmp_path):
    envs = _envs()
    del envs[0]["records"][3]["balance"]        # F1: a §6.3 field is missing (every §6.3 type now freezes, #4)
    rid = envs[0]["records"][3]["record_id"]
    envs[1]["doc_type"] = "not_a_doc_type"    # F2: not a §6.3 doc type (lender_statement freezes since decision C2 (b))
    with pytest.raises(FreezeError) as e:
        freeze(tmp_path / "v1", envs, job_id="J", trust=TRUST)
    assert f"F1 {rid}: missing field 'balance'" in str(e.value) and "F2: document type 'not_a_doc_type'" in str(e.value)


def test_step6_escalates_a_refused_freeze_as_a_bug(tmp_path):
    job_dir, job = S.prepare(regenerate=False, data_dir=tmp_path)
    envs = _envs()
    envs[1]["doc_type"] = "not_a_doc_type"
    originals = {e["file_id"]: job_dir / "files" / e["doc"] for e in envs}
    r = run_step6(job_dir, job=job, extractions=envs, trust=TRUST, originals=originals)
    assert r["status"] == "escalated" and r["passed"] is False
    assert r["escalation"]["choices"] == ["report_bug", "refreeze"] and r["escalation"]["recommendation"] is None
    assert "no frozen-record schema yet" in r["problems"][0]
    assert json.loads((job_dir / "step6" / "gate.json").read_text(encoding="utf-8")) == r
    assert not list((job_dir / "step6").glob("fact_store/v*"))
