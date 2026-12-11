"""`make rules`: "no typed numbers in AI outputs" checks the AI outputs that were really stored (CLAUDE.md N2; G7 of
build/notes/owner-decisions-after-closeout-2026-12-02.md, approved 2026-12-02).

Before this change the check looked only for `data/jobs/*.md`, which no step writes, so it always said "nothing to
check" and passed. It now reads every ACCEPTED AI submission of the steps the submit path scans (steps 0 and 9-15,
plus the matching kinds; services.mcp.submit.NUMERAL_SCAN_STEPS / NUMERAL_SCAN_KINDS) from the database and runs the
same numeral scan on its prose (services.mcp.submit.scan_prose, with a writer task's quote corpus). A rejected
submission is not an output that went on, so it is not counted. With no database it says so, never "passed" silently.
"""

from __future__ import annotations

import copy
from collections.abc import Iterator

import pytest

from scripts import rules


def _breadth(text: str) -> dict:
    from tests.analysis import step10_world as sw

    p = copy.deepcopy(sw.good_breadth())
    p["tree"][0]["text"] = text
    return p


# ------------------------------------------------------------------ the scan itself (no database)

def test_a_planted_typed_number_in_a_stored_output_is_a_violation():
    outputs = [{"where": "job J task T1 (analyse_blind, step 10)", "step_no": 10, "kind": "analyse_blind",
                "job_id": "J", "payload": _breadth("Sales fell by 12 last quarter")},
               {"where": "job J task T2 (analyse_blind, step 10)", "step_no": 10, "kind": "analyse_blind",
                "job_id": "J", "payload": _breadth("Why the profit is thin")}]
    bad = rules.scan_ai_outputs(outputs, corpus_of=lambda o: ())
    assert len(bad) == 1 and bad[0].startswith("job J task T1 (analyse_blind, step 10)"), bad
    assert "12" not in bad[0].split("  ", 1)[1]          # the report says how many, never the client's figure


def test_a_step_the_submit_path_does_not_scan_is_not_scanned_here_either():
    """Steps 1-8 outputs are recipes, readings, labels and checklists: the submit path does not run N2 on them."""
    out = {"where": "x", "step_no": 4, "kind": "read_b", "job_id": "J", "payload": _breadth("Row 12 of the sheet")}
    assert rules.scan_ai_outputs([out], corpus_of=lambda o: ()) == []


def test_with_no_database_the_check_says_so_and_never_claims_a_pass(monkeypatch):
    monkeypatch.setattr(rules, "_database_ready", lambda: False)
    found = rules.typed_numbers_in_ai_outputs()
    assert isinstance(found, str) and found.startswith("nothing to check here: no database")


def test_a_testers_findings_are_scanned_as_the_submit_path_scans_them_not_at_all():
    """pg_submit_test_findings has no prose fields (findings quote printed values and page refs on purpose); the rule
    reads each tool's own SubmitSpec, so a step-12 tester's quoted figure is not a violation."""
    out = {"where": "x", "step_no": 12, "kind": "write_test", "job_id": "J", "schema_id": "test_findings",
           "payload": {"findings": [{"text": "Section 9 prints 12 where the source prints 12"}]}}
    assert rules.prose_fields_by_schema()["test_findings"] == ()
    assert rules.scan_ai_outputs([out], corpus_of=lambda o: ()) == []
    assert len(rules.scan_ai_outputs([{**out, "schema_id": "correspondence"}], corpus_of=lambda o: ())) == 1


# ------------------------------------------------------------------ on the database (stored, sealed outputs)

@pytest.fixture()
def blind_task(database, tmp_path, monkeypatch) -> Iterator:
    from pg.db.connect import connect
    from services.orchestrator import engine
    from services.orchestrator.analyse_step import AnalyseStep
    from tests.analysis import step10_world as sw
    from tests.analysis.conftest import remove_world
    from tests.registry_copy import use_real_registry

    monkeypatch.setenv("FILES_DIR", str(tmp_path / "files"))
    use_real_registry(tmp_path, monkeypatch)
    with connect() as conn:
        w = sw.make_world(conn)
        conn.execute("UPDATE jobs SET clock_started_at = now() WHERE id = %s", (w.job_id,))
        engine.start_job(conn, w.job_id)
    with connect() as conn:
        for _ in range(10):
            if not engine.tick(conn, w.job_id, {"10": AnalyseStep()}):
                break
        task_id = conn.execute("""SELECT id::text FROM tasks WHERE job_id = %s AND step_no = 10
                                  ORDER BY created_at, id LIMIT 1""", (w.job_id,)).fetchone()[0]
    yield w, task_id
    with connect() as conn:
        remove_world(conn, w)


def _store(w, task_id: str, payload: dict, verdict: str) -> None:
    from pg.db.connect import connect
    from tests.analysis import step10_world as sw

    with connect() as conn:
        sw.accept(conn, task_id, payload, w.owner_id, verdict)


def _next_attempt(task_id: str) -> None:
    from pg.db.connect import connect

    with connect() as conn:
        conn.execute("UPDATE tasks SET attempt = attempt + 1 WHERE id = %s", (task_id,))


def test_an_accepted_stored_output_with_a_typed_number_fails_the_rule(blind_task):
    w, task_id = blind_task
    _store(w, task_id, _breadth("Sales fell by 12 last quarter"), "accepted")
    found = rules.typed_numbers_in_ai_outputs(job_ids=[w.job_id])
    assert isinstance(found, list) and len(found) == 1, found
    assert f"task {task_id}" in found[0] and "1 typed number" in found[0]


def test_a_clean_accepted_output_passes_and_a_rejected_one_is_not_counted(blind_task):
    w, task_id = blind_task
    _store(w, task_id, _breadth("Sales fell by 12 last quarter"), "rejected")
    _next_attempt(task_id)                                # one submission per try (UNIQUE task_id, attempt)
    _store(w, task_id, _breadth("Why the profit is thin"), "accepted")
    assert rules.typed_numbers_in_ai_outputs(job_ids=[w.job_id]) == []
