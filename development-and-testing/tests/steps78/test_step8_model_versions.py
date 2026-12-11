"""Step 8 keeps every locked model version unchanged (04 §10.4 rule 4) and gate G8 re-checks its input fingerprints
from the stored evidence (04 §3 step 8; audit fix 2).

04 §10.4 rule 4: "every EFM version is hashed and never changed. A question answer, a re-label, a repair, or a late
file … makes version N+1." CLAUDE.md §3.3: every code service "can be re-run safely", so a re-run on identical inputs
reuses the version it already built (C-T06: identical hash).
"""

import json

import pytest

from helpers import SAMPLE, job_through_step7
from pg.compute.inputs import labels_digest
from pg.efm.step8 import gate8, run_step8, verify_version
from scripts import sample_steps as S

REPLAY = SAMPLE / "replay"
ADVANCE = "F1-R0426"


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _snapshot(folder):
    return {f.relative_to(folder).as_posix(): f.read_bytes() for f in sorted(folder.rglob("*")) if f.is_file()}


def _versions(job_dir):
    return sorted(d.name for d in (job_dir / "step8" / "efm").glob("v*"))


@pytest.fixture
def job(tmp_path):
    job_dir, job, _, r7 = job_through_step7(tmp_path)
    assert r7["status"] == "passed"
    r8 = run_step8(job_dir, replay_dir=REPLAY)
    assert r8["status"] == "passed" and r8["efm_version"] == 1
    return job_dir, job, tmp_path


# ---- #1: model versions ----

def test_a_rerun_on_identical_inputs_reuses_the_version(job):
    job_dir, _, _ = job
    v1 = _snapshot(job_dir / "step8" / "efm" / "v1")
    r8 = run_step8(job_dir, replay_dir=REPLAY)
    assert r8["status"] == "passed" and r8["efm_version"] == 1 and r8["new_version"] is False
    assert _versions(job_dir) == ["v1"] and _snapshot(job_dir / "step8" / "efm" / "v1") == v1
    assert [v["version"] for v in _read(job_dir / "step8" / "efm_versions.json")] == [1]


def test_a_changed_input_makes_version_two_and_leaves_version_one_untouched(job):
    job_dir, j, base = job
    v1 = _snapshot(job_dir / "step8" / "efm" / "v1")
    replay = _read(SAMPLE / "replay" / "label_answers.json")
    rows = [dict(a, by=replay["decided_by"]) for a in replay["answers"]] + [
        {"record_id": ADVANCE, "option": "B", "by": "u-1"}]      # a person's answer releases the advance
    assert S.step7(job_dir, j, data_dir=base, answer_rows=rows, timeout_elapsed=True)["status"] == "passed"
    r8 = run_step8(job_dir, replay_dir=REPLAY)
    assert r8["status"] == "passed" and r8["efm_version"] == 2 and r8["new_version"] is True
    assert _versions(job_dir) == ["v1", "v2"]
    assert _snapshot(job_dir / "step8" / "efm" / "v1") == v1                       # never changed
    rows = _read(job_dir / "step8" / "efm_versions.json")
    assert [(v["version"], v["supersedes"]) for v in rows] == [(1, None), (2, 1)]
    v2 = _read(job_dir / "step8" / "efm" / "v2" / "efm.json")
    assert v2["efm_version"] == 2 and v2["efm_sha256"] == r8["efm_sha256"] != _read(job_dir / "step8" / "efm" / "v1" / "efm.json")["efm_sha256"]
    assert verify_version(job_dir / "step8" / "efm" / "v1") == [] and verify_version(job_dir / "step8" / "efm" / "v2") == []


def test_a_run_where_the_engines_differ_builds_no_version(job):
    job_dir, _, _ = job
    v1 = _snapshot(job_dir / "step8" / "efm" / "v1")

    def broken(inputs):
        from pg.compute_sql import engine as engine_sql
        p = engine_sql.run(inputs)
        p["metrics"][0]["value"] = "1.000000"
        return p
    r8 = run_step8(job_dir, replay_dir=REPLAY, engine_sql_run=broken)
    assert r8["status"] == "escalated" and "efm_version" not in r8
    assert _versions(job_dir) == ["v1"] and _snapshot(job_dir / "step8" / "efm" / "v1") == v1
    assert [v["version"] for v in _read(job_dir / "step8" / "efm_versions.json")] == [1]


def test_an_existing_version_folder_is_never_written_over(job):
    """A leftover folder (e.g. from a crash) takes its number; the next new model goes after it."""
    job_dir, j, base = job
    stray = job_dir / "step8" / "efm" / "v2"
    stray.mkdir()
    (stray / "left_over.txt").write_text("x", encoding="utf-8")
    replay = _read(SAMPLE / "replay" / "label_answers.json")
    rows = [dict(a, by=replay["decided_by"]) for a in replay["answers"]] + [
        {"record_id": ADVANCE, "option": "B", "by": "u-1"}]
    S.step7(job_dir, j, data_dir=base, answer_rows=rows, timeout_elapsed=True)
    r8 = run_step8(job_dir, replay_dir=REPLAY)
    assert r8["efm_version"] == 3 and _snapshot(stray) == {"left_over.txt": b"x"}


def test_a_changed_sealed_version_is_detected_and_fails_the_gate_when_reused(job):
    job_dir, _, _ = job
    v1 = job_dir / "step8" / "efm" / "v1"
    (v1 / "provenance.json").write_text("{}", encoding="utf-8")
    assert verify_version(v1) == ["provenance.json: changed after the version was sealed"]
    r8 = run_step8(job_dir, replay_dir=REPLAY)
    assert r8["status"] == "escalated" and r8["checks"]["efm_hash_written"] is False


# ---- #2: gate G8 re-checks the input fingerprints from the stored evidence ----

def test_the_evidence_records_the_fingerprints_step8_checked(job):
    job_dir, _, _ = job
    ev = _read(job_dir / "step8" / "evidence.json")["inputs"]
    g6, g7 = _read(job_dir / "step6" / "gate.json"), _read(job_dir / "step7" / "gate.json")
    assert ev["step6_merkle_root"] == g6["merkle_root"] == ev["merkle_root_now"]
    assert ev["step7_fact_store"] == g7["fact_store"] == ev["merkle_root_now"]
    assert ev["step7_labels_sha256"] == g7["labels_sha256"] == ev["labels_sha256_now"]
    assert ev["labels_sha256_now"] == labels_digest(job_dir / "step7" / "labels.parquet")   # recomputed here
    assert ev["files_changed"] == []
    assert gate8(_read(job_dir / "step8" / "evidence.json"))["checks"]["inputs_unchanged"] is True


@pytest.mark.parametrize("change", [
    {"labels_sha256_now": "0" * 64}, {"merkle_root_now": "0" * 64}, {"step6_merkle_root": "0" * 64},
    {"files_changed": ["F1: content changed after it was locked"]}, None])
def test_the_gate_fails_inputs_unchanged_when_the_evidence_does_not_hold(job, change):
    job_dir, _, _ = job
    ev = _read(job_dir / "step8" / "evidence.json")
    if change is None:
        del ev["inputs"]                                     # no evidence: the gate cannot vouch for the inputs
    else:
        ev["inputs"].update(change)
    g = gate8(ev)
    assert g["checks"]["inputs_unchanged"] is False and "inputs_unchanged" in g["problems"]
