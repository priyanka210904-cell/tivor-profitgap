"""Every step-7 try is kept, unchanged, in its own folder (04 §2.4; 02 §5: `gate_results` and `submissions` are one
row per (step, attempt), never updated; CLAUDE.md §9.2 item 93: a re-run counts its tries again).

Layout: `step7/runs/R<nn>/A<n>/` holds everything one try wrote plus `try.json` (run, attempt, status, problems,
failing set, names sent back, SHA-256 of every file). `step7/` itself holds a copy of the latest try.
"""

import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from pg.compute.inputs import latest_fact_store
from pg.labels.step7 import Step7Error, run_step7, verify_try
from scripts import sample_steps as S
from test_step7_retries import Scripted, _attempt, _category_of, _fill_missing_votes, _finding, _records_of


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _snapshot(folder):
    return {f.relative_to(folder).as_posix(): f.read_bytes() for f in sorted(folder.rglob("*")) if f.is_file()}


@pytest.fixture(scope="module")
def pk1_category(tmp_path_factory):
    base = tmp_path_factory.mktemp("plain_tries")
    job_dir, job = S.prepare(regenerate=False, data_dir=base)
    S.step6(job_dir, job)
    S.step7(job_dir, job, data_dir=base)
    return _category_of(_read(job_dir / "step7" / "labels.json"), "PK-0001")


@pytest.fixture
def retried(tmp_path, pk1_category):
    """A run whose first try fails (the tester finds PK-0001 wrong) and whose second try passes. When the second
    try starts, the first try's files are copied byte for byte, so the test can prove they never change."""
    job_dir, job = S.prepare(regenerate=False, data_dir=tmp_path)
    S.step6(job_dir, job)
    a1 = job_dir / "step7" / "runs" / "R01" / "A1"
    seen = {}
    fill = _fill_missing_votes({"PK-0001": pk1_category})

    def vote(task, sub):
        if _attempt(task) == 2 and not seen:
            seen.update(_snapshot(a1))              # the first try as it was when the second one began
        return fill(task, sub)

    def test(task, sub):
        if _attempt(task) == 1:
            sub["findings"] = [_finding("F1", _records_of(task, "PK-0001")[:1])]
            sub["verdict"] = "fail"
        return sub
    r7 = S.step7(job_dir, job, data_dir=tmp_path, provider=Scripted(vote=vote, test=test))
    assert r7["status"] == "passed" and r7["attempt"] == 2
    return job_dir, job, tmp_path, seen


def test_a_retry_does_not_change_the_earlier_try(retried):
    job_dir, _, _, before = retried
    a1 = job_dir / "step7" / "runs" / "R01" / "A1"
    assert before and _snapshot(a1) == before            # byte for byte, every file
    assert verify_try(a1) == []


def test_each_try_keeps_its_summary_and_status(retried):
    job_dir = retried[0]
    run = job_dir / "step7" / "runs" / "R01"
    t1, t2 = _read(run / "A1" / "try.json"), _read(run / "A2" / "try.json")
    assert (t1["run"], t1["attempt"], t1["status"]) == ("R01", 1, "retrying")
    assert t1["failing_set"]["wrong_label_names"] == ["PK-0001"] and t1["sent_back"] == []
    assert (t2["attempt"], t2["status"], t2["problems"], t2["sent_back"]) == (2, "passed", [], ["PK-0001"])
    assert [a["try_dir"] for a in _read(run / "attempts.json")] == ["runs/R01/A1", "runs/R01/A2"]
    assert all(verify_try(run / f"A{n}") == [] for n in (1, 2))


def test_each_try_keeps_its_own_task_files(retried):
    run = retried[0] / "step7" / "runs" / "R01"
    for n in (1, 2):
        names = sorted(p.name for p in (run / f"A{n}" / "tasks").glob("*.json"))
        assert names and all(f"-A{n}" in name for name in names), names
    assert (run / "A1" / "tasks" / "T7-TEST-A1.inputs.txt").exists()
    assert (run / "A2" / "tasks" / "T7-TEST-A2.inputs.txt").exists()


def test_step7_holds_a_copy_of_the_last_try(retried):
    step = retried[0] / "step7"
    a2 = step / "runs" / "R01" / "A2"
    for name in ("gate.json", "labels.parquet", "labels.json", "evidence.json", "try.json"):
        assert (step / name).read_bytes() == (a2 / name).read_bytes(), name
    assert not list((step / "tasks").glob("*-A1*"))     # no leftovers from the first try in the current copy


def test_a_rerun_starts_a_new_run_and_keeps_the_old_one(retried):
    job_dir, job, base, _ = retried
    r01 = job_dir / "step7" / "runs" / "R01"
    before = _snapshot(r01)
    S.step7(job_dir, job, data_dir=base)
    assert sorted(d.name for d in (job_dir / "step7" / "runs").iterdir()) == ["R01", "R02"]
    assert _snapshot(r01) == before
    assert _read(job_dir / "step7" / "try.json")["run"] == "R02"


def test_a_try_folder_is_never_written_twice(retried):
    job_dir, job, base, _ = retried
    a1 = job_dir / "step7" / "runs" / "R01" / "A1"
    before = _snapshot(a1)
    with pytest.raises(Step7Error, match="already holds a try"):
        run_step7(job_dir, job=job, facts=_read(job_dir / "facts.json"), memory=S.memory_for(job, base),
                  provider=Scripted(), try_dir=a1)
    assert _snapshot(a1) == before


def test_a_changed_try_is_detected(retried):
    a1 = retried[0] / "step7" / "runs" / "R01" / "A1"
    (a1 / "gate.json").write_bytes((a1 / "gate.json").read_bytes() + b" ")
    (a1 / "extra.txt").write_text("x", encoding="utf-8")
    (a1 / "names.json").unlink()
    assert verify_try(a1) == ["gate.json: changed after the try closed", "names.json: removed after the try closed",
                              "extra.txt: added after the try closed"]


def test_a_try_that_stops_early_is_sealed_too(tmp_path):
    """The locked data changed after step 6: the try escalates at once and is still kept with its status."""
    job_dir, job = S.prepare(regenerate=False, data_dir=tmp_path)
    S.step6(job_dir, job)
    path = latest_fact_store(job_dir) / "records" / "F1.parquet"
    t = pq.read_table(path)
    amounts = t.column("amount").to_pylist()
    amounts[3] = -amounts[3]
    pq.write_table(t.set_column(t.schema.get_field_index("amount"), "amount",
                                pa.array(amounts, t.schema.field("amount").type)), path)
    r7 = S.step7(job_dir, job, data_dir=tmp_path)
    assert r7["status"] == "escalated"
    a1 = job_dir / "step7" / "runs" / "R01" / "A1"
    assert _read(a1 / "try.json")["status"] == "escalated" and verify_try(a1) == []
