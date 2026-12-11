"""Sub-step 8a in the job engine (8a.7 parts 1-4; spec C7 #29 §3, §6; MATCH-T01, T15, T20).

A database job whose files hold a synthetic job with real CSV originals and step 8's locked output (as in
development-and-testing/tests/mcp/test_match_tools.py), with steps 0-8 passed. The engine posts 8a's work; a scripted AI does it through the
real MCP server, each task in a fresh session. Expected values come from the amounts the tests write.
"""

from __future__ import annotations

import json

import pytest

from pg.compute.inputs import latest_fact_store, load_inputs
from pg.freeze import db as fact_db
from pg.compute_py import engine as engine_py
from pg.core import canonical
from pg.db.connect import connect
from services.orchestrator import engine
from tests.mcp.test_match_tools import _items
from tests.mcp.test_partner_submit import person  # noqa: F401  (fixture: an analyst and a job of theirs)
from tests.mcp.test_questions_tools import _call
from tests.mcp.test_queue import _reason, _session
from tests.mcp.test_steps78_engine import _work
from test_match_check import BANK, INV, _job

CHECKLIST = ("records_say_so", "deductions_real", "not_customer_money", "no_simpler_reading", "rec_follows_evidence",
             "rec_strongest", "rec_counter_evidence", "rec_options_neutral")


@pytest.fixture()
def job(person, tmp_path, monkeypatch):                      # noqa: F811
    email, job_id = person
    monkeypatch.setenv("TIVOR_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FILES_DIR", str(tmp_path / "files"))
    with connect() as conn:
        code = conn.execute("SELECT code FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
    jd = _locked(_job(tmp_path / "data" / "jobs" / code, INV, BANK), code)
    canonical.write(jd / "step8" / "efm" / "v1" / "engine_payload.json", engine_py.run(load_inputs(jd)))
    canonical.write(jd / "step8" / "efm" / "v1" / "efm.json", {"efm_sha256": "0" * 64})
    with connect() as conn:
        conn.execute("UPDATE jobs SET clock_started_at = now() WHERE id = %s", (job_id,))
        engine.start_job(conn, job_id)
        conn.execute("""UPDATE job_steps SET status = 'passed' WHERE job_id = %s AND file_id IS NULL
                        AND sub_step IS NULL AND step_no <= 8""", (job_id,))
        fact_db.record(conn, job_id, latest_fact_store(jd), trace_passed=True)    # what step 6's gate records
        vouch(conn, job_id, jd)                                                     # and step 7's gate
    return email, job_id, jd


def _locked(jd, code):
    """Steps 6 and 7's gate records for the synthetic job, taken from what it holds (the rebuild re-checks them as
    step 8 does): the frozen data's root and the labels' fingerprint; no warning-word hits. The labels get step 7's
    full columns with the values step 7 gives a line with no account class (pg.labels.step7)."""
    import pyarrow as pa
    import pyarrow.parquet as pq
    from pg.labels.step7 import LABELS_SCHEMA
    path = jd / "step7" / "labels.parquet"
    rows = [{"account_class": "n/a", "as_at": "", "feeds": "yes", "bank_account": "main" if r["file_id"] == "F1" else "",
             **r} for r in pq.read_table(path).to_pylist()]
    pq.write_table(pa.Table.from_pylist(rows, schema=LABELS_SCHEMA), path)
    job = json.loads((jd / "job.json").read_text(encoding="utf-8"))
    (jd / "job.json").write_text(json.dumps(dict(job, job_id=code, job_code=code)), encoding="utf-8")   # the DB job
    inputs = load_inputs(jd)
    root = inputs.manifest["merkle_root"]
    canonical.write(jd / "step6" / "gate.json", {"status": "passed", "merkle_root": root})
    canonical.write(jd / "step7" / "gate.json", {"status": "passed", "fact_store": root,
                                                  "labels_sha256": inputs.labels_sha256})
    canonical.write(jd / "step7" / "evidence.json", {"x17_hits": [], "bank_sources": []})
    return jd


def vouch(conn, job_id, jd):
    """What the engine's step-7 gate records on a pass (decision 19 (a), pg.efm.trust): the locked data and the
    labels it vouched for, as evidence in gate_results. Steps 0-8 are passed by hand here, as stand-ins."""
    from pg.efm.trust import step7_checks
    g7 = json.loads((jd / "step7" / "gate.json").read_text(encoding="utf-8"))
    step = conn.execute("""SELECT id FROM job_steps WHERE job_id = %s AND step_no = 7 AND sub_step IS NULL
                           AND file_id IS NULL AND area_key IS NULL""", (job_id,)).fetchone()[0]
    conn.execute("""INSERT INTO gate_results (job_step_id, attempt, passed, checks, code_version)
                    VALUES (%s, 1, true, %s::jsonb, 'test')""",
                 (step, json.dumps(step7_checks(g7["fact_store"], g7["labels_sha256"]))))


def _ticks(job_id):
    for _ in range(20):
        with connect() as conn:
            if not engine.tick(conn, job_id):
                return


def _row(job_id):
    with connect() as conn:
        return conn.execute("""SELECT status::text, attempt FROM job_steps WHERE job_id = %s AND step_no = 8
                               AND sub_step = 'a'""", (job_id,)).fetchone()


def _queued(job_id, kind):
    with connect() as conn:
        return [r[0] for r in conn.execute("""SELECT id::text FROM tasks WHERE job_id = %s AND kind = %s
                                              AND status = 'queued' ORDER BY created_at""", (job_id, kind))]


def _claim_and_read(url, email, tid):
    ws = _session(url, email)
    assert not _call(url, email, "pg_task_claim", {"session_id": ws, "task_id": tid}).is_error
    with connect() as conn:
        sids = conn.execute("SELECT input_slice_ids::text[] FROM tasks WHERE id = %s", (tid,)).fetchone()[0]
    for sid in sids:
        r = _call(url, email, "pg_task_inputs", {"task_id": tid, "session_id": ws, "slice": sid})
        assert not r.is_error, r
    return ws, sids


def _propose(url, email, tid, items):
    ws, _ = _claim_and_read(url, email, tid)
    return _call(url, email, "pg_submit_match_proposals",
                 {"task_id": tid, "session_id": ws, "items": items, "basis": "The served candidates.",
                  "model_self_report": "scripted-test", "canaries_seen": []})


def _test(url, email, tid, blocking=False):
    ws, _ = _claim_and_read(url, email, tid)
    findings = [{"finding_id": "F1", "severity": "blocking", "kind": "unsupported_claim",
                 "text": "The narration does not name these invoices.", "locator": None,
                 "printed_value": None, "extracted_value": None, "record_ids": ["F1-R0001"], "rule": None}]         if blocking else []
    return _call(url, email, "pg_submit_test_findings",
                 {"task_id": tid, "session_id": ws, "findings": findings, "verifications": [],
                  "verdict": "fail" if blocking else "pass",
                  "checklist": {k: {"verdict": "ok", "note": "seen"} for k in CHECKLIST},
                  "basis": "The pictures and code's words.", "model_self_report": "scripted-test",
                  "canaries_seen": []})


def test_matchT01_the_engine_runs_8a_end_to_end_and_writes_the_accepted_list(mcp_url, job) -> None:
    email, job_id, jd = job
    _ticks(job_id)
    [worker] = _queued(job_id, "match_propose")
    assert not _propose(mcp_url, email, worker, _items()).is_error
    _ticks(job_id)
    [tester] = _queued(job_id, "match_test")
    with connect() as conn:
        req, forb, differ = conn.execute("""SELECT route_required::text[], route_forbidden::text[],
                                                   differ_session_from::text[] FROM tasks WHERE id = %s""",
                                         (tester,)).fetchone()
    assert sorted(req) == ["page_image", "rendered_text"] and sorted(forb) == ["fact_sheet", "records_of"]
    assert differ == [worker]
    r = _test(mcp_url, email, tester)
    assert not r.is_error, r
    _ticks(job_id)
    assert _row(job_id)[0] != "passed"                       # one match accepted: the model is built again first
    [check] = _queued(job_id, "compute_test")                 # by step 8's own compute check, on the new version
    assert not _work(mcp_url, email, check, "compute_test", job_id).is_error
    _ticks(job_id)
    assert _row(job_id)[0] == "passed"
    v2 = json.loads((jd / "step8" / "efm" / "v2" / "efm.json").read_text(encoding="utf-8"))
    assert v2["tables"]["matching"]["proposed_links"] == ["F1-R0001"]
    assert v2["built_from"]["accepted_matches"].startswith("am:")
    assert {(m["id"], m["tag"]) for m in v2["metrics"] if m.get("proposed_link_records")}         and all(m["tag"] == "D" for m in v2["metrics"] if m.get("proposed_link_records"))
    with connect() as conn:
        efm_version, current = conn.execute(
            """SELECT s.efm_version, e.version FROM job_steps s JOIN jobs j ON j.id = s.job_id
               JOIN efm_versions e ON e.id = j.current_efm_id WHERE s.job_id = %s AND s.step_no = 8
               AND s.sub_step = 'a'""", (job_id,)).fetchone()
    assert (efm_version, current) == (2, 2)
    acc = json.loads((jd / "step8a" / "accepted_matches.json").read_text(encoding="utf-8"))
    assert [(m["receipt_id"], m["invoice_ids"], m["deduction_ids"]) for m in acc["matches"]] == \
        [("F1-R0001", ["F2-R0001", "F2-R0002"], ["F2-R0003"])]
    with connect() as conn:
        statuses = dict(conn.execute("""SELECT receipt_record_id, status FROM match_proposals WHERE job_id = %s""",
                                     (job_id,)).fetchall())
        qs = conn.execute("""SELECT fork_key, kind, origin_step, status FROM questions WHERE job_id = %s
                             AND fork_key LIKE '8a:%%'""", (job_id,)).fetchall()
    assert statuses == {"F1-R0001": "accepted", "F1-R0002": "tested", "F1-R0004": "tested"}
    assert qs == [("8a:record:F1-R0002", "fork", 8, "draft")]                    # the unclear payment, for step 9
    assert json.loads((jd / "step8a" / "resort_requests.json").read_text(encoding="utf-8"))[0]["record_id"] == "F1-R0004"


def test_matchT15_a_tester_that_was_served_the_workers_view_is_refused(mcp_url, job) -> None:
    email, job_id, _ = job
    _ticks(job_id)
    [worker] = _queued(job_id, "match_propose")
    assert not _propose(mcp_url, email, worker, _items()).is_error
    _ticks(job_id)
    [tester] = _queued(job_id, "match_test")
    with connect() as conn:                                      # plant the worker's candidate view into the tester
        worker_slice = conn.execute("SELECT input_slice_ids[1]::text FROM tasks WHERE id = %s", (worker,)).fetchone()[0]
        conn.execute("UPDATE tasks SET input_slice_ids = input_slice_ids || %s::uuid WHERE id = %s",
                     (worker_slice, tester))
    assert _reason(_test(mcp_url, email, tester)) == "REFUSED_SAME_ROUTE"


def test_a_blocking_finding_fails_the_try_and_three_tries_escalate_with_the_two_choices(mcp_url, job) -> None:
    """MATCH-T20: after the third failed try the escalation card offers send_back and leave_unmatched; choosing
    leave_unmatched passes 8a with every payment left unmatched."""
    email, job_id, jd = job
    seen = []
    for _ in (1, 2, 3):
        _ticks(job_id)
        workers = _queued(job_id, "match_propose")
        seen.append((_row(job_id), len(workers)))
        if _row(job_id)[0] == "escalated":
            break
        assert len(workers) == 1, seen
        assert not _propose(mcp_url, email, workers[0], _items()).is_error
        _ticks(job_id)
        [tester] = _queued(job_id, "match_test")
        assert not _test(mcp_url, email, tester, blocking=True).is_error
        _ticks(job_id)
    status, attempt = _row(job_id)
    assert (status, attempt) in {("escalated", 3), ("escalated", 2)}          # stagnation may stop it earlier
    with connect() as conn:
        esc_id, choices = conn.execute("""SELECT e.id::text, e.choices FROM escalations e JOIN job_steps s
                                          ON s.id = e.job_step_id WHERE s.job_id = %s AND s.step_no = 8
                                          AND s.sub_step = 'a'""", (job_id,)).fetchone()
        owner = conn.execute("SELECT owner_id::text FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
    assert list(choices) == ["send_back", "leave_unmatched"]
    with connect() as conn:
        engine.decide_escalation(conn, esc_id, decided_by=owner, kind="leave_unmatched", via="web")
    assert _row(job_id)[0] == "passed"
    assert not (jd / "step8a" / "accepted_matches.json").exists()             # nothing accepted: all left unmatched


def test_a_job_with_nothing_unmatched_passes_8a_without_ai_work(person, tmp_path, monkeypatch) -> None:   # noqa: F811
    email, job_id = person
    monkeypatch.setenv("TIVOR_DATA_DIR", str(tmp_path / "data"))
    with connect() as conn:
        code = conn.execute("SELECT code FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
    jd = _job(tmp_path / "data" / "jobs" / code, [(0, "P1", 10_000)], [(10, "P1", 10_000, "customer_receipts")])
    canonical.write(jd / "step8" / "efm" / "v1" / "engine_payload.json", engine_py.run(load_inputs(jd)))
    with connect() as conn:
        conn.execute("UPDATE jobs SET clock_started_at = now() WHERE id = %s", (job_id,))
        engine.start_job(conn, job_id)
        conn.execute("""UPDATE job_steps SET status = 'passed' WHERE job_id = %s AND file_id IS NULL
                        AND sub_step IS NULL AND step_no <= 8""", (job_id,))
    _ticks(job_id)
    assert _row(job_id)[0] == "passed" and _queued(job_id, "match_propose") == []
