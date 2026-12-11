"""Step 3 saves a passing library pair as the format's template and asks no AI (owner decision 2026-12-01, recipe
templates batch 2). Through the real engine and database; the intake fingerprint, the reader's sample and the
stored original come from test doubles (hooks), the file itself is the synthetic corpus trial balance (S6)."""

from __future__ import annotations

import hashlib
import uuid

import pytest

from pg.db.connect import connect
from services.orchestrator import hooks
from services.orchestrator.queue.slices import add_slice
from tests.orchestrator.test_engine import add_file
from tests.orchestrator.test_recipe import _file_row, _job, _open, _tick
from tests.readers.readers_support import LOCALE, SYNTHETIC

NAME = "trial_balance_2023.xlsx"


def _doubles(fp: str, data: bytes) -> None:
    hooks.OVERRIDES["fingerprint"] = lambda conn, file_id: fp
    hooks.OVERRIDES["sample_slices"] = lambda conn, job_id, file_id: [
        add_slice(conn, job_id=job_id, kind="file", route="cells", file_id=file_id, content="(synthetic sample)")]
    sha = hashlib.sha256(data).hexdigest()
    hooks.OVERRIDES["file_source"] = lambda conn, file_id: {
        "data": data, "format": "xlsx", "sha256": sha,
        "ctx": {"job_id": "t", "file_id": file_id, "file_sha256": sha, "doc": NAME, "format": "xlsx",
                "currency": "USD", "locale": LOCALE}}


@pytest.fixture()
def setting(monkeypatch):
    """LIBRARY_TEMPLATES for one test (environment; default auto)."""
    yield lambda value: monkeypatch.setenv("LIBRARY_TEMPLATES", value)
    hooks.OVERRIDES.clear()


def test_a_passing_library_pair_becomes_the_template_and_no_ai_writes_a_plan(setting) -> None:
    setting("auto")
    fp = f"fp-{uuid.uuid4().hex}"
    _doubles(fp, (SYNTHETIC / "corpus" / NAME).read_bytes())
    job = _job()
    f = add_file(job, NAME, "xlsx")
    _tick(job)
    status, _, _, reason = _file_row(job, f)
    assert status == "skipped" and reason.startswith("saved template"), (status, reason)
    assert "Tivor library" in reason, reason                            # the sign-off can say which one was used
    assert _open(job, "recipe") is None                                 # no AI asked to write a plan
    with connect() as conn:
        row = conn.execute("""SELECT t.proof, t.proven_on_file_id::text, a.status, b.status FROM recipe_templates t
                              JOIN recipes a ON a.id = t.recipe_a_id JOIN recipes b ON b.id = t.recipe_b_id
                              WHERE t.format_fingerprint = %s AND t.status = 'active'""", (fp,)).fetchone()
    assert row == ("single_source", f, "template", "template")


def test_with_the_setting_off_the_ai_writes_the_plan_as_before(setting) -> None:
    setting("draft_only")
    fp = f"fp-{uuid.uuid4().hex}"
    _doubles(fp, (SYNTHETIC / "corpus" / NAME).read_bytes())
    job = _job()
    f = add_file(job, NAME, "xlsx")
    _tick(job)
    assert _file_row(job, f)[0] == "waiting_ai"
    assert _open(job, "recipe") is not None
    with connect() as conn:
        assert conn.execute("SELECT 1 FROM recipe_templates WHERE format_fingerprint = %s", (fp,)).fetchone() is None


def test_a_file_no_library_pair_reads_goes_to_the_ai_writer(setting) -> None:
    setting("auto")
    fp = f"fp-{uuid.uuid4().hex}"
    _doubles(fp, b"Notes about the year\nWe moved office in May\n")
    hooks.OVERRIDES["file_source"] = (lambda f=hooks.OVERRIDES["file_source"]:
                                      lambda conn, file_id: {**f(conn, file_id), "format": "csv"})()
    job = _job()
    f = add_file(job, "notes.csv", "csv")
    _tick(job)
    assert _file_row(job, f)[0] == "waiting_ai"
    assert _open(job, "recipe") is not None
