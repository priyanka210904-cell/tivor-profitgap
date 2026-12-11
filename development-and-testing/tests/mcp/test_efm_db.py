"""Step 4c: step 8's locked model in the database and object storage (02 §5.1, §5.4 efm_versions; CLAUDE.md N12, S3)
and read by the analysis input gate (Priyanka's step-10 entry) in the form 04 §10.3 sets.

Two jobs are used. The engine job (tests.mcp.test_steps78_engine: the Indian sample, steps 6-8 with scripted AI work
through the real MCP server) proves what the engine records when step 8 passes. A file job (the demo sample, step 8
with its recorded check) proves what the recorder refuses. Expected values come from the files step 8 sealed and the
fact store step 6 recorded, never from the code under test.
"""

from __future__ import annotations

import json
import shutil

import pytest

from pg import storage
from pg.analysis.input_gate import contract, evaluate
from pg.analysis.input_gate.evidence import GateRequest, load_evidence
from pg.core import canonical
from pg.core.registry import ROOT
from pg.crypto.envelope import is_encrypted_object
from pg.db.connect import connect
from pg.efm import db as efm_db
from pg.efm.step8 import run_step8
from pg.freeze import db as fact_db
from pg.compute.inputs import latest_fact_store
from scripts import sample_steps as S
from tests.mcp.test_partner_submit import person  # noqa: F401  (fixture: an analyst and a job of theirs)
from tests.mcp.test_steps78_engine import _answer_label_questions, _folder, _run_job, _step, job  # noqa: F401


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- the engine job

@pytest.fixture()
def passed(mcp_url, job):                                     # noqa: F811
    email, job_id = job
    _run_job(mcp_url, email, job_id, until=7)
    assert _answer_label_questions(mcp_url, email, job_id) > 0
    _run_job(mcp_url, email, job_id)
    assert [_step(job_id, n)[0] for n in (6, 7, 8)] == ["passed", "passed", "passed"]
    return job_id


def test_the_passed_model_is_recorded_stored_encrypted_and_is_the_jobs_current_one(passed) -> None:
    job_id = passed
    step8 = _folder() / "step8"
    gate, ev = _read(step8 / "gate.json"), _read(step8 / "evidence.json")
    efm_dir = step8 / "efm" / f"v{gate['efm_version']}"
    raw = (efm_dir / "efm.json").read_bytes()
    doc = json.loads(raw)
    with connect() as conn:
        row = efm_db.latest(conn, job_id)
        code, current = conn.execute("SELECT code, current_efm_id::text FROM jobs WHERE id = %s", (job_id,)).fetchone()
        step_version = conn.execute("""SELECT efm_version FROM job_steps WHERE job_id = %s AND step_no = 8
                                       AND sub_step IS NULL AND file_id IS NULL""", (job_id,)).fetchone()[0]
        engines = conn.execute("SELECT engine_py_sha, engine_sql_sha FROM efm_versions WHERE id = %s",
                               (row["id"],)).fetchone()
        fs = fact_db.latest(conn, job_id)
        assert efm_db.read_model(conn, row) == raw
    assert (row["version"], bytes(row["sha256"]).hex(), row["fact_store_id"]) == \
        (gate["efm_version"], doc["efm_sha256"], fs["id"])
    assert (bytes(engines[0]).hex(), bytes(engines[1]).hex()) == (ev["engine_py_sha256"], ev["engine_sql_sha256"])
    assert row["engines_equal"] is True and row["xtests_passed"] is gate["checks"]["all_blocking_xtests_pass"]
    assert row["r2_key"] == f"c/{row['client_id']}/j/{job_id}/efm/efm-v{row['version']}.json"      # 02 §5.1
    assert doc["built_from"]["registry"].endswith(":" + row["registry_sha"])
    assert doc["job_id"] == code and current == row["id"] and step_version == row["version"]
    names = [n["name_as_printed"] for n in _read(_folder() / "step7" / "names.json")]
    folder = row["r2_key"].rsplit("/", 1)[0]
    for key in [row["r2_key"]] + [f"{folder}/{m['provenance']['locators_ref']}" for m in doc["metrics"][:25]]:
        blob = storage.get_bytes(key)
        assert is_encrypted_object(blob) and b"efm_sha256" not in blob, key
        assert not any(n.encode() in blob for n in names), key


def test_the_analysis_gate_reads_the_recorded_model_in_its_contracts_form(passed, tmp_path, monkeypatch) -> None:
    """Every check on the model itself passes. What it cannot pass yet is outside step 8 and listed: the job's
    files (step 5) are not in the database, nobody released the model, the job records no registry."""
    from tests.registry_copy import use_real_registry

    use_real_registry(tmp_path, monkeypatch)      # the repo's registry as the owner approves it (S-11; Task G3)
    job_id = passed
    with connect() as conn:
        version = efm_db.latest(conn, job_id)["version"]
        decision = evaluate(load_evidence(conn, GateRequest(job_id=job_id, efm_version=version)))
    by_id = {r.check_id: r for r in decision.checks}
    model_checks = ("E01", "E02", "E03", "E04", "E05", "L01", "L02", "L03", "L04", "S01", "S02", "S03", "S04",
                    "S05", "S06", "S07", "S08", "V01", "V02", "V03", "V04", "V05", "P01", "P02", "P03",
                    "R01", "R02", "R04")
    assert {c: by_id[c].status for c in model_checks} == {c: "pass" for c in model_checks}, \
        {c: (by_id[c].status, by_id[c].reason_code) for c in model_checks if by_id[c].status != "pass"}


# ---------------------------------------------------------------- the recorder's refusals (a file job)

@pytest.fixture()
def built(person, tmp_path, monkeypatch):                    # noqa: F811
    """The person's job holding the demo sample: step 6 recorded, steps 7 and 8 run on their recorded work."""
    _, job_id = person
    monkeypatch.setenv("FILES_DIR", str(tmp_path / "files"))
    jd, job = S.prepare(regenerate=False, data_dir=tmp_path / "data", sample=S.SAMPLE)
    assert S.step6(jd, job)["status"] == "passed"
    with connect() as conn:
        code = conn.execute("SELECT code FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
        fact_db.record(conn, job_id, latest_fact_store(jd), trace_passed=True)
    canonical.write(jd / "job.json", dict(job, job_code=code))
    assert S.step7(jd, dict(job, job_code=code), data_dir=tmp_path / "data")["status"] == "passed"
    result = run_step8(jd, replay_dir=S.SAMPLE / "replay")
    assert result["status"] == "passed"
    ev = _read(jd / "step8" / "evidence.json")
    shas = {"engine_py_sha": ev["engine_py_sha256"], "engine_sql_sha": ev["engine_sql_sha256"],
            "engines_equal": True, "xtests_passed": True}
    return job_id, jd / "step8" / "efm" / f"v{result['efm_version']}", shas, tmp_path


def _record(job_id, efm_dir, shas):
    with connect() as conn:
        return efm_db.record(conn, job_id, efm_dir, **shas)


def test_recording_again_is_the_same_row(built) -> None:
    job_id, efm_dir, shas, _ = built
    assert _record(job_id, efm_dir, shas) == _record(job_id, efm_dir, shas)


def _rewrite(efm_dir, tmp_path, change) -> object:
    """A copy of the model folder with `change` applied to the model and its fingerprint recomputed."""
    other = tmp_path / "other"
    shutil.copytree(efm_dir, other)
    doc = _read(other / "efm.json")
    change(doc)
    body = {k: v for k, v in doc.items() if k != "efm_sha256"}
    doc["efm_sha256"] = contract.model_sha256(body)
    canonical.write(other / "efm.json", doc)
    return other


def test_a_model_naming_another_job_is_refused(built) -> None:
    job_id, efm_dir, shas, tmp_path = built
    other = _rewrite(efm_dir, tmp_path, lambda d: d.update(job_id="J-OTHER-0001"))
    with pytest.raises(efm_db.ModelRecordError, match="names job"):
        _record(job_id, other, shas)


def test_a_model_from_other_locked_data_is_refused(built) -> None:
    job_id, efm_dir, shas, tmp_path = built
    other = _rewrite(efm_dir, tmp_path, lambda d: d["built_from"].update(fact_store="fs-1:" + "0" * 64))
    with pytest.raises(efm_db.ModelRecordError, match="fact store"):
        _record(job_id, other, shas)


def test_a_different_model_under_a_recorded_version_is_refused(built) -> None:
    job_id, efm_dir, shas, tmp_path = built
    _record(job_id, efm_dir, shas)
    other = _rewrite(efm_dir, tmp_path, lambda d: d["caveats"].append("changed"))
    with pytest.raises(efm_db.ModelRecordError, match="already recorded"):
        _record(job_id, other, shas)


def test_a_model_whose_fingerprint_does_not_match_is_refused(built) -> None:
    job_id, efm_dir, shas, tmp_path = built
    other = tmp_path / "tampered"
    shutil.copytree(efm_dir, other)
    doc = _read(other / "efm.json")
    doc["caveats"].append("changed after sealing")
    canonical.write(other / "efm.json", doc)
    with pytest.raises(efm_db.ModelRecordError, match="fingerprint"):
        _record(job_id, other, shas)


def test_engines_marked_equal_with_different_outputs_are_refused(built) -> None:
    job_id, efm_dir, shas, _ = built
    with pytest.raises(efm_db.ModelRecordError, match="engines"):
        _record(job_id, efm_dir, dict(shas, engine_sql_sha="0" * 64))


def test_a_stored_model_that_was_changed_is_refused_on_read(built) -> None:
    job_id, efm_dir, shas, _ = built
    _record(job_id, efm_dir, shas)
    with connect() as conn:
        row = efm_db.latest(conn, job_id)
        blob = bytearray(storage.get_bytes(row["r2_key"]))
        blob[-20] ^= 0xFF
        storage.put_bytes(row["r2_key"], bytes(blob))
        with pytest.raises(Exception):
            efm_db.read_model(conn, row)


def test_a_model_in_another_currency_than_the_clients_is_refused(built) -> None:
    job_id, efm_dir, shas, tmp_path = built
    with connect() as conn:
        theirs = conn.execute("""SELECT c.currency FROM jobs j JOIN clients c ON c.id = j.client_id
                                 WHERE j.id = %s""", (job_id,)).fetchone()[0]
    other = _rewrite(efm_dir, tmp_path, lambda d: d.update(currency="EUR" if theirs != "EUR" else "USD"))
    with pytest.raises(efm_db.ModelRecordError, match="currency|works in"):
        _record(job_id, other, shas)
