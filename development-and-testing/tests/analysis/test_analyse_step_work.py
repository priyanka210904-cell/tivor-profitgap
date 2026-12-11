"""Step 10 (Analyse) in the job engine with its real work: on a PASS of the analysis input gate it posts the blind
analysis first, then the analysis once the blind one is accepted (both bound to the admitted version), never
posts twice, passes when an analysis of that version is accepted, and ignores work of an older version. The
hand-over: step10_findings is None, then the accepted payload, and pg.prescribe.inputs.read_inputs reports step 10
present. The last test runs the whole path through the real MCP submit pipeline (pg_submit_analysis).
Needs DATABASE_URL. Synthetic data only.
"""

from __future__ import annotations

import copy
from collections.abc import Iterator

import pytest

from pg.analysis.findings import step10_findings
from pg.db.connect import connect
from pg.prescribe.inputs import read_inputs
from services.orchestrator import engine
from services.orchestrator.analyse_step import AnalyseStep
from tests.analysis import step10_world as sw
from tests.analysis.conftest import remove_world

DEFS = {"10": AnalyseStep()}


@pytest.fixture()
def step10_registry(tmp_path, monkeypatch):
    """The real registry (Task G3): an approved copy of registry/metrics.yaml with a drift check."""
    from tests.registry_copy import use_real_registry

    return use_real_registry(tmp_path, monkeypatch)


@pytest.fixture()
def job(database, storage_dir, step10_registry) -> Iterator:
    with connect() as conn:
        w = sw.make_world(conn)
        conn.execute("UPDATE jobs SET clock_started_at = now() WHERE id = %s", (w.job_id,))
        engine.start_job(conn, w.job_id)
    yield w
    with connect() as conn:
        remove_world(conn, w)


def _sql(statement: str, params=()):
    with connect() as conn:
        cur = conn.execute(statement, params)
        return cur.fetchall() if cur.description else None


def _settle(w) -> None:
    for _ in range(10):
        with connect() as conn:
            if not engine.tick(conn, w.job_id, DEFS):
                return
    raise AssertionError("the engine kept changing the job")


def _tasks(w) -> list[dict]:
    rows = _sql("""SELECT id::text, kind, efm_version, status::text, role_class, route_required::text[],
                          route_forbidden::text[], differ_session_from::text[], prefer_other_person_from::text[],
                          input_slice_ids::text[], schema_id || '.' || schema_version
                   FROM tasks WHERE job_id = %s ORDER BY created_at, id""", (w.job_id,))
    keys = ("id", "kind", "v", "status", "role", "required", "forbidden", "differ", "prefer", "slices", "schema")
    return [dict(zip(keys, r)) for r in rows]


def _step10(w) -> tuple:
    return _sql("""SELECT status::text, coalesce(escalation_note, '') FROM job_steps WHERE job_id = %s
                     AND step_no = 10 AND sub_step IS NULL AND file_id IS NULL AND area_key IS NULL""", (w.job_id,))[0]


def _slices(ids: list[str]) -> list[tuple[str, str, str]]:
    from services.orchestrator.queue.slices import read_slice

    out = []
    with connect() as conn:
        for sid in ids:
            meta, content = read_slice(conn, sid)
            out.append((meta["kind"], meta["route"], content))
    return out


def _accept(w, task_id: str, payload: dict, verdict: str = "accepted") -> None:
    with connect() as conn:
        sw.accept(conn, task_id, payload, w.owner_id, verdict)


def test_the_blind_analysis_comes_first_on_the_blind_route_and_is_posted_once(job):
    _settle(job)
    _settle(job)
    tasks = _tasks(job)
    assert [(t["kind"], t["v"], t["status"]) for t in tasks] == [("analyse_blind", 1, "queued")]
    blind = tasks[0]
    assert blind["schema"] == "breadth.v1" and blind["role"] == "tester"
    assert blind["required"] == ["blind"] and blind["forbidden"] == ["records_of"]
    served = _slices(blind["slices"])
    assert {route for _, route, _ in served} == {"blind"}
    text = "\n".join(c for _, _, c in served)
    assert "m:revenue_invoiced" not in text and "revenue_invoiced | money | FY2021" in text   # ids, never values
    assert "1000.000000" not in text and "Not measurable" not in text
    assert "aq:aq_cash_from" in text and "M2 | Cash & working capital" in text
    assert _step10(job)[0] == "waiting_ai"


def test_the_analysis_follows_the_accepted_blind_one_with_its_full_inputs(job):
    _settle(job)
    blind = _tasks(job)[0]
    _accept(job, blind["id"], sw.good_breadth())
    _settle(job)
    _settle(job)
    tasks = _tasks(job)
    assert [(t["kind"], t["v"], t["status"]) for t in tasks] == [("analyse_blind", 1, "submitted"),
                                                                  ("analyse", 1, "queued")]
    analyse = tasks[1]
    assert analyse["schema"] == "analyst_tree.v2" and analyse["required"] == [] and analyse["forbidden"] == []
    assert analyse["differ"] == [blind["id"]] and analyse["prefer"] == [blind["id"]]
    served = _slices(analyse["slices"])
    text = "\n".join(c for _, _, c in served)
    for expected in ("Not received", "nr:payroll_register", "bank_statement: amount", "Not measurable from these files",
                     "days_receivable@FY2023", "aq:aq_cannot_show", "Must-answer items", "aq:aq_debt_funding",
                     "Client facts on file"):
        assert expected in text, expected
    assert "nr:bank_statement" not in text                      # received, so never on the Not received line
    assert {(k, r) for k, r, _ in served} >= {("verify_api", "verify_api"), ("fact_sheet", "fact_sheet"),
                                              ("file_list", "blind"), ("problem", "blind")}


def test_the_step_passes_only_when_the_analysis_of_that_version_is_accepted(job):
    _settle(job)
    _accept(job, _tasks(job)[0]["id"], sw.good_breadth())
    _settle(job)
    assert _step10(job)[0] == "waiting_ai"
    with connect() as conn:
        assert step10_findings(conn, job.job_id, 1) is None
    _accept(job, _tasks(job)[1]["id"], sw.good_analysis())
    _settle(job)
    assert _step10(job)[0] == "passed"
    checks = _sql("""SELECT g.checks FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                     WHERE s.job_id = %s AND s.step_no = 10 AND g.gate_key IS DISTINCT FROM 'G10-input'
                     ORDER BY g.decided_at DESC LIMIT 1""", (job.job_id,))[0][0]
    assert [c["check_id"] for c in checks] == ["analysis_input_gate", "blind_analysis_accepted", "analysis_accepted"]
    assert len(_tasks(job)) == 2                                # nothing posted after the pass


def test_a_refused_try_is_retried_and_reuses_the_accepted_blind_analysis(job):
    _settle(job)
    _accept(job, _tasks(job)[0]["id"], sw.good_breadth())
    _settle(job)
    _accept(job, _tasks(job)[1]["id"], sw.good_analysis(), verdict="rejected")
    _settle(job)
    tasks = _tasks(job)
    assert [(t["kind"], t["status"]) for t in tasks] == [("analyse_blind", "submitted"), ("analyse", "rejected"),
                                                         ("analyse", "queued")]
    assert _sql("SELECT attempt FROM job_steps WHERE job_id = %s AND step_no = 10 AND sub_step IS NULL",
                (job.job_id,))[0][0] == 2


def test_work_of_an_older_version_never_counts(job):
    _settle(job)
    _accept(job, _tasks(job)[0]["id"], sw.good_breadth())
    _settle(job)
    _accept(job, _tasks(job)[1]["id"], sw.good_analysis())        # accepted for version 1 ...
    with connect() as conn:
        sw.add_version(conn, job)                                   # ... but version 2 is now the locked model
    _settle(job)
    assert _step10(job)[0] != "passed"
    tasks = _tasks(job)
    assert [(t["kind"], t["v"], t["status"]) for t in tasks][-1] == ("analyse_blind", 2, "queued")
    assert not any(t["kind"] == "analyse" and t["v"] == 2 for t in tasks)
    with connect() as conn:
        assert step10_findings(conn, job.job_id, 1) is not None
        assert step10_findings(conn, job.job_id, 2) is None


def test_step10_findings_hands_the_accepted_analysis_to_prescribe(job):
    _settle(job)
    _accept(job, _tasks(job)[0]["id"], sw.good_breadth())
    _settle(job)
    with connect() as conn:
        before = read_inputs(conn, job.job_id, 1)
    assert before.step10 is None and any("step-10" in m for m in before.missing)
    analyse = _tasks(job)[1]
    _accept(job, analyse["id"], sw.good_analysis())
    with connect() as conn:
        got = step10_findings(conn, job.job_id, 1)
    assert got == [{"task_id": analyse["id"], "area_key": None, "payload": sw.good_analysis()}]
    with connect() as conn:
        inputs = read_inputs(conn, job.job_id, 1)
    assert inputs.step10 is not None and not any("step-10" in m or "step 10" in m for m in inputs.missing)
    assert [f.finding_id for f in inputs.step10.findings] == ["F1", "F2", "F3", "F4"]
    assert [f.tag for f in inputs.step10.findings] == ["VERIFIED", "VERIFIED", "VERIFIED", "DERIVED"]
    assert [a.action_id for a in inputs.step10.actions] == ["A1", "A2"]
    assert [lv.target_ref for lv in inputs.step10.levers] == ["category_out[rent]@FY2022"]
    assert inputs.step10.task_ids == (analyse["id"],)


def test_a_v1_payload_is_handed_over_in_the_v2_shape():
    from pg.analysis.findings import to_handover

    v1 = copy.deepcopy(sw.good_analysis())
    for k in ("actions", "levers"):
        v1.pop(k)
    for n in v1["tree"]:
        n.pop("metric_gap")
    out = to_handover(v1)
    assert out["actions"] == [] and out["levers"] == [] and {n["metric_gap"] for n in out["tree"]} == {"no"}
    assert "actions" not in v1                                   # the stored payload is never changed


# --- the whole path through the MCP submit pipeline ----------------------------------------------------------------

def test_end_to_end_through_pg_submit_analysis(mcp_url, job):
    from scripts.seed import seed_database
    from services.mcp.dev_seed import seed_mcp_dev
    from tests.mcp.test_queue import _call, _new_analyst, _reason, _session

    seed_database()                      # this folder's database fixture only migrates: seed as development-and-testing/tests/conftest.py
    seed_mcp_dev()                       # does (demo people, then the registered AI apps); both safe to repeat
    with connect() as conn:
        blind_person, analyst = _new_analyst(conn, member_of=None), _new_analyst(conn, member_of=None)
        for email in (blind_person, analyst):                     # members of this job's client, added by its owner
            conn.execute("""INSERT INTO client_members (client_id, user_id, added_by)
                            SELECT %s, id, %s FROM users WHERE email = %s""", (job.client_id, job.owner_id, email))

    def work(email: str, task: dict, payload: dict):
        ws = _session(mcp_url, email)
        assert not _call(mcp_url, email, "pg_task_claim", {"session_id": ws, "task_id": task["id"]}).is_error
        for sid in task["slices"]:
            r = _call(mcp_url, email, "pg_task_inputs", {"session_id": ws, "task_id": task["id"], "slice": sid})
            assert not r.is_error, r
        return _call(mcp_url, email, "pg_submit_analysis", {"task_id": task["id"], "session_id": ws,
                                                             **copy.deepcopy(payload)})

    _settle(job)
    r = work(blind_person, _tasks(job)[0], sw.good_breadth())
    assert not r.is_error, r
    assert r.structured_content["flags"] == []                  # the owner checks ran (no owner_checks_not_built)
    _settle(job)
    bad = sw.good_analysis()
    bad["findings"][2]["cites"] = ["nr:bank_statement"]          # AN-T07 through the pipeline
    assert _reason(work(analyst, _tasks(job)[1], bad)) == "ABSENCE_CLAIM_FALSE"
    _settle(job)                                                # a failed try; the next one is posted
    retry = _tasks(job)[-1]
    assert (retry["kind"], retry["status"]) == ("analyse", "queued")
    r = work(analyst, retry, sw.good_analysis())
    assert not r.is_error, r
    _settle(job)
    assert _step10(job)[0] == "passed"
    with connect() as conn:
        inputs = read_inputs(conn, job.job_id, 1)
    assert inputs.step10 is not None and inputs.step10.task_ids == (retry["id"],)
