"""A job records its own metric registry fingerprint when it starts (owner, 2026-11-12).

The analysis input gate compares the job's registry with the one each model records (REGISTRY_UNKNOWN /
REGISTRY_MISMATCH). Nothing set the job's value, so step 10 was always blocked. The job now works it out from the
registry files when it starts, once; it is never copied from a model and never overwritten.
"""

from __future__ import annotations

from pg.core.registry import METRIC_REGISTRY_FILES, metric_registry_sha, registry_sha
from pg.db.connect import connect
from services.orchestrator import engine
from tests.orchestrator.test_engine import _cancel_test_jobs, _new_job  # noqa: F401


def _job_sha(job: str) -> str | None:
    with connect() as conn:
        return conn.execute("SELECT registry_sha FROM jobs WHERE id = %s", (job,)).fetchone()[0]


def test_a_started_job_records_the_registry_worked_out_from_the_files() -> None:
    job = _new_job()
    assert _job_sha(job) is None
    with connect() as conn:
        engine.start_job(conn, job)
    assert _job_sha(job) == metric_registry_sha()     # the same form as efm_versions.registry_sha (bare SHA-256)


def test_starting_again_never_overwrites_the_jobs_record() -> None:
    job = _new_job()
    with connect() as conn:
        conn.execute("UPDATE jobs SET registry_sha = 'recorded-at-start' WHERE id = %s", (job,))
        engine.start_job(conn, job)                    # safe to repeat: the first record stands
    assert _job_sha(job) == "recorded-at-start"


def test_the_job_and_the_model_use_the_same_files_in_the_same_order(tmp_path) -> None:
    for i, name in enumerate(METRIC_REGISTRY_FILES):
        (tmp_path / name).write_text(f"file {i}\n", encoding="utf-8")
    assert metric_registry_sha(tmp_path) == registry_sha(["metrics.yaml", "labels.yaml", "settings.yaml"], tmp_path)
    (tmp_path / "metrics.yaml").write_text("changed\n", encoding="utf-8")
    assert metric_registry_sha(tmp_path) != registry_sha(["labels.yaml", "metrics.yaml", "settings.yaml"], tmp_path)
