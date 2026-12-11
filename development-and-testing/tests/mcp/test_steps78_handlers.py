"""Steps 7-8 owner handlers behind the MCP tools (harshan, step 2 of the MCP work, 2026-10-21).

    pg_submit_labels          -> pg.labels.submit.handle_labels          (label_vote, classify.v1)
    pg_submit_test_findings   -> pg.labels.submit.handle_label_test      (label_test, test_findings.v1)
    pg_verify                 -> pg.efm.verify.run_query                  (hook "verify_query")
    pg_submit_recompute       -> pg.compute_sql.submit.handle_recompute  (compute_test, recompute.v1)

Through the real MCP server and the local database (development-and-testing/tests/conftest.py). The locked model the step-8 tools read is the
Indian synthetic sample (06 §3.5 G-IN) run through steps 6-8 once into a temporary data folder. Expected values come
from the sample's answer key (generator, integer paise) and from the inputs each test serves, never from an engine.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
from decimal import Decimal
from pathlib import Path

import pytest

from pg.core.registry import ROOT, settings
from pg.db.connect import connect
from pg.efm.step8 import run_step8
from pg.labels import tasks as T
from scripts import sample_steps as S
from services.orchestrator.queue import post_task
from services.orchestrator.queue.slices import add_slice
from tests.mcp.test_partner_submit import person  # noqa: F401  (fixture: an analyst and a job of theirs)
from tests.mcp.test_queue import _call, _reason, _session

SAMPLE_IN = ROOT / "development-and-testing" / "testdata" / "sample_in"
KEY = json.loads((SAMPLE_IN / "key.json").read_text(encoding="utf-8"))
HEADLINE = settings()["compute_test"]["headline_metrics"]
LATEST = KEY["headline_period"]                              # FY26-27, the sample's latest fiscal year


# ---------------------------------------------------------------- the locked model (once per module)

@pytest.fixture(scope="module")
def locked_job(tmp_path_factory) -> Path:
    """Steps 6-8 on the Indian sample, into a temporary data folder that the hook reads (TIVOR_DATA_DIR)."""
    data = tmp_path_factory.mktemp("data")
    job_dir, job = S.prepare(regenerate=False, data_dir=data, sample=SAMPLE_IN)
    assert S.step6(job_dir, job, sample=SAMPLE_IN)["status"] == "passed"
    # the person's recorded answer on the lender's unclear "PC repayment" lines (owner answer 5c, 2026-11-27)
    assert S.step7(job_dir, job, data_dir=data, sample=SAMPLE_IN, answers=True, timeout_elapsed=False)["status"] == "passed"
    assert run_step8(job_dir, replay_dir=SAMPLE_IN / "replay")["status"] == "passed"
    old = os.environ.get("TIVOR_DATA_DIR")
    os.environ["TIVOR_DATA_DIR"] = str(data)
    yield job_dir
    if old is None:
        os.environ.pop("TIVOR_DATA_DIR", None)
    else:
        os.environ["TIVOR_DATA_DIR"] = old


@pytest.fixture()
def job(person, locked_job):                                 # noqa: F811
    """The person's database job, with the locked sample's step 6-8 files under its own job code."""
    email, job_id = person
    with connect() as conn:
        code = conn.execute("SELECT code FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
    target = Path(os.environ["TIVOR_DATA_DIR"]) / "jobs" / code
    if not target.exists():
        shutil.copytree(locked_job, target)
    return email, job_id


def _post(job_id, kind, schema, slices=(), role="voter", step=7):
    with connect() as conn:
        ids = [add_slice(conn, job_id=job_id, kind=k, route=r, content=c) for k, r, c in slices]
        return post_task(conn, job_id=job_id, step_no=step, kind=kind, role_class=role, input_slice_ids=ids,
                         prompt_id=kind, prompt_version="v1", schema_id=schema, schema_version="v1",
                         model_tier="standard", priority=100)


def _claim(url, email, task):
    ws = _session(url, email)
    assert not _call(url, email, "pg_task_claim", {"session_id": ws, "task_id": task}).is_error
    return ws


# ---------------------------------------------------------------- pg_submit_labels (label votes)

NAMES = [{"party_key": "PK-0001", "name": "Kaveri Foods Pvt Ltd", "direction": "in_only"},
         {"party_key": "PK-0002", "name": "Sunrise Estates", "direction": "out_only"}]


def _vote_task(job_id, names=NAMES):
    text = T.client_document("T7-VOTE/party_list", names)
    return _post(job_id, "label_vote", "classify", [("party_list", "party_list", text)])


def _votes(**change):
    votes = [{"party_key": "PK-0001", "category": "customer_receipts", "reason_quote": "Kaveri Foods Pvt Ltd"},
             {"party_key": "PK-0002", "category": "rent", "reason_quote": "Sunrise Estates"}]
    for i, v in change.items():
        votes[int(i[1:])] = dict(votes[int(i[1:])], **v)
    return {"votes": votes, "basis": "Read each name.", "model_self_report": "test-model", "canaries_seen": []}


def _submit(url, email, task, tool, payload):
    ws = _claim(url, email, task)
    return _call(url, email, tool, {"task_id": task, "session_id": ws, **copy.deepcopy(payload)})


def test_a_vote_on_every_served_name_with_exact_quotes_is_accepted(mcp_url: str, job) -> None:
    email, job_id = job
    r = _submit(mcp_url, email, _vote_task(job_id), "pg_submit_labels", _votes())
    assert not r.is_error, r
    assert "owner_checks_not_built" not in r.structured_content.get("flags", [])     # the owner's handler ran


def test_a_served_name_without_a_vote_is_refused(mcp_url: str, job) -> None:
    email, job_id = job
    payload = _votes()
    payload["votes"] = payload["votes"][:1]
    r = _submit(mcp_url, email, _vote_task(job_id), "pg_submit_labels", payload)
    assert _reason(r) == "COVERAGE_INCOMPLETE"


def _error(r) -> dict:
    return json.loads(r.content[0].text)["error"]


def _status(task) -> str:
    with connect() as conn:
        return conn.execute("SELECT status::text FROM tasks WHERE id = %s", (task,)).fetchone()[0]


def test_a_quote_that_is_not_in_the_inputs_is_refused(mcp_url: str, job) -> None:
    email, job_id = job
    r = _submit(mcp_url, email, _vote_task(job_id), "pg_submit_labels", _votes(v0={"reason_quote": "Kaveri Spices"}))
    assert _reason(r) == "EVIDENCE_UNCONFIRMED"


def test_an_inexact_quote_gets_one_free_re_ask_and_a_corrected_vote_is_accepted(mcp_url: str, job) -> None:
    """04 §2.4, §2.6: an inexact quote is a bad shape: one re-ask, not a try (as pg.labels.step7._submit_checked)."""
    email, job_id = job
    task = _vote_task(job_id)
    ws = _claim(mcp_url, email, task)
    bad = _call(mcp_url, email, "pg_submit_labels",
                {"task_id": task, "session_id": ws, **_votes(v0={"reason_quote": "Kaveri  Foods"})})
    assert _reason(bad) == "EVIDENCE_UNCONFIRMED" and _error(bad)["retryable"] is True
    assert "reaskable" not in _error(bad)["details"]
    assert _status(task) != "rejected"                                   # nothing recorded
    good = _call(mcp_url, email, "pg_submit_labels", {"task_id": task, "session_id": ws, **_votes()})
    assert not good.is_error, good
    assert _status(task) == "submitted"


def test_a_second_inexact_quote_under_the_same_hold_is_a_rejected_try(mcp_url: str, job) -> None:
    email, job_id = job
    task = _vote_task(job_id)
    ws = _claim(mcp_url, email, task)
    args = {"task_id": task, "session_id": ws, **_votes(v0={"reason_quote": "Kaveri Spices"})}
    assert _error(_call(mcp_url, email, "pg_submit_labels", args))["retryable"] is True
    second = _call(mcp_url, email, "pg_submit_labels", args)
    assert _reason(second) == "EVIDENCE_UNCONFIRMED" and _error(second)["retryable"] is False
    assert _status(task) == "rejected"


def test_a_category_not_in_labels_yaml_gets_one_free_re_ask(mcp_url: str, job) -> None:
    email, job_id = job
    task = _vote_task(job_id)
    ws = _claim(mcp_url, email, task)
    r = _call(mcp_url, email, "pg_submit_labels",
              {"task_id": task, "session_id": ws, **_votes(v0={"category": "not_a_category"})})
    assert _reason(r) == "SCHEMA" and _error(r)["retryable"] is True
    assert _status(task) != "rejected"


def test_a_category_against_the_direction_of_the_money_is_rejected_at_once(mcp_url: str, job) -> None:
    """WRONG_DIRECTION is wrong work, not a shape problem: no free re-ask (04 §2.4)."""
    email, job_id = job
    task = _vote_task(job_id)
    r = _submit(mcp_url, email, task, "pg_submit_labels", _votes(v0={"category": "rent"}))  # out-only, money came in
    assert _reason(r) == "SCHEMA" and _error(r)["retryable"] is False
    assert _status(task) == "rejected"


# ---------------------------------------------------------------- pg_submit_test_findings (label tester)

SAMPLE_LINES = [{"party_key": "PK-0001", "name": "Kaveri Foods Pvt Ltd",
                 "lines": [{"record_id": "F1-R0005", "date": "02-05-2023", "description": "Kaveri Foods Pvt Ltd",
                            "amount": "1,00,000.00", "label": "customer_receipts", "label_means": "Customer receipts"}]}]


def _test_task(job_id):
    text = T.client_document("T7-TEST/records_of", SAMPLE_LINES)
    return _post(job_id, "label_test", "test_findings", [("records_of", "records_of", text)], role="tester")


def _findings(findings=()):
    return {"checklist": {"sample_correct": {"verdict": "ok", "note": "fits"},
                          "sensitive_classes": {"verdict": "ok", "note": "none"}},
            "findings": list(findings), "verifications": [], "verdict": "pass" if not findings else "fail",
            "basis": "Re-judged each sampled line.", "model_self_report": "test-model", "canaries_seen": []}


def _finding(record_ids=(), rule=None):
    return {"finding_id": "TF-1", "severity": "blocking", "kind": "label", "locator": None, "printed_value": None,
            "extracted_value": None, "record_ids": list(record_ids), "rule": rule, "text": "wrong label"}


def test_a_clean_label_check_is_accepted(mcp_url: str, job) -> None:
    email, job_id = job
    r = _submit(mcp_url, email, _test_task(job_id), "pg_submit_test_findings", _findings())
    assert not r.is_error, r


def test_a_finding_on_a_record_that_was_not_served_is_refused(mcp_url: str, job) -> None:
    email, job_id = job
    r = _submit(mcp_url, email, _test_task(job_id), "pg_submit_test_findings", _findings([_finding(["F1-R9999"])]))
    assert _reason(r) == "EVIDENCE_UNCONFIRMED"


def test_a_rule_code_cannot_apply_is_refused(mcp_url: str, job) -> None:
    email, job_id = job
    rule = {"statement": "these are rent", "test": "anything with ach in it is rent"}
    r = _submit(mcp_url, email, _test_task(job_id), "pg_submit_test_findings", _findings([_finding(rule=rule)]))
    assert _reason(r) == "SCHEMA"


def test_a_rule_in_the_form_code_applies_is_accepted(mcp_url: str, job) -> None:
    email, job_id = job
    rule = {"statement": "these are rent", "test": "description contains 'sunrise' => rent"}
    r = _submit(mcp_url, email, _test_task(job_id), "pg_submit_test_findings", _findings([_finding(rule=rule)]))
    assert not r.is_error, r


# ---------------------------------------------------------------- pg_verify and pg_submit_recompute (step 8)

def _compute_task(job_id):
    return _post(job_id, "compute_test", "recompute", role="tester", step=8)


def _verify(url, email, job_id, ws, task, fn, args):
    return _call(url, email, "pg_verify", {"job_id": job_id, "query": {"fn": fn, "args": args},
                                           "session_id": ws, "task_id": task})


def _recompute_all(url, email, job_id, task):
    ws = _claim(url, email, task)
    qids = {}
    for m in HEADLINE:
        r = _verify(url, email, job_id, ws, task, "recompute", {"metric_id": m, "period_id": LATEST})
        assert not r.is_error, r
        qids[m] = r.structured_content
    return ws, qids


def _recompute_payload(qids, **override):
    recs = [{"metric_id": m, "period_id": LATEST, "query_ids": [q["query_id"]], "matches_definition": "yes",
             "note": "fits"} for m, q in qids.items()]
    return {"recomputations": recs, "basis": "Recomputed each headline metric.", "model_self_report": "test-model",
            "canaries_seen": [], **override}


def test_the_checker_gets_the_sql_value_only_and_it_equals_the_answer_key(mcp_url: str, job) -> None:
    email, job_id = job
    task = _compute_task(job_id)
    _, qids = _recompute_all(mcp_url, email, job_id, task)
    in_key = [m for m in qids if m in KEY["metrics"][LATEST]]
    assert len(in_key) == 7                                            # the key carries 7 of the 10 headline metrics
    for m, out in qids.items():
        [row] = out["rows"]
        assert set(row) == {"sql_value", "status"}                    # blind: never the locked model's value
        if m in in_key:                                                # the 3 derived ones have no key value
            assert Decimal(row["sql_value"]) == Decimal(KEY["metrics"][LATEST][m]), m
    with connect() as conn:
        stored = conn.execute("SELECT count(*), bool_and(mode = 'blind'), bool_and(efm_sha256 IS NULL) "
                              "FROM verify_queries WHERE task_id = %s", (task,)).fetchone()
    assert stored == (len(HEADLINE), True, True)                       # every query logged (02 §5.5)


def test_lookups_sent_at_the_same_time_each_get_their_own_query_id(mcp_url: str, job) -> None:
    """Several pg_verify calls for one task at once (a chat calling tools in parallel): every one answers and is
    logged under its own id. Before the fix they counted the same rows, picked the same id, and all but one failed."""
    from concurrent.futures import ThreadPoolExecutor
    email, job_id = job
    task = _compute_task(job_id)
    ws = _claim(mcp_url, email, task)
    with ThreadPoolExecutor(max_workers=len(HEADLINE)) as pool:
        results = list(pool.map(lambda m: _verify(mcp_url, email, job_id, ws, task, "recompute",
                                                  {"metric_id": m, "period_id": LATEST}), HEADLINE))
    assert all(not r.is_error for r in results), [r for r in results if r.is_error]
    qids = [r.structured_content["query_id"] for r in results]
    assert len(set(qids)) == len(HEADLINE)
    with connect() as conn:
        stored = sorted(i for (i,) in conn.execute("SELECT id FROM verify_queries WHERE task_id = %s", (task,)))
    assert stored == sorted(qids) == [f"VQ-{task.replace('-', '')}-{n:04d}"   # ids fit the contracts (cb632cb)
                                     for n in range(1, len(HEADLINE) + 1)]


def test_a_person_looking_up_a_figure_sees_the_locked_value(mcp_url: str, job) -> None:
    email, job_id = job
    r = _call(mcp_url, email, "pg_verify", {"job_id": job_id, "query": {"fn": "recompute", "args": {
        "metric_id": "money_in", "period_id": LATEST}}})
    assert not r.is_error, r
    [row] = r.structured_content["rows"]
    assert Decimal(row["efm_value"]) == Decimal(KEY["metrics"][LATEST]["money_in"]) and row["equal"] is True


def test_a_full_recomputation_is_accepted(mcp_url: str, job) -> None:
    email, job_id = job
    task = _compute_task(job_id)
    ws, qids = _recompute_all(mcp_url, email, job_id, task)
    r = _call(mcp_url, email, "pg_submit_recompute", {"task_id": task, "session_id": ws, **_recompute_payload(qids)})
    assert not r.is_error, r
    assert "owner_checks_not_built" not in r.structured_content.get("flags", [])


def test_a_missing_headline_metric_is_refused(mcp_url: str, job) -> None:
    email, job_id = job
    task = _compute_task(job_id)
    ws, qids = _recompute_all(mcp_url, email, job_id, task)
    qids.pop(HEADLINE[0])
    r = _call(mcp_url, email, "pg_submit_recompute", {"task_id": task, "session_id": ws, **_recompute_payload(qids)})
    assert _reason(r) == "COVERAGE_INCOMPLETE"


def test_a_query_of_another_task_or_another_metric_is_refused(mcp_url: str, job) -> None:
    email, job_id = job
    other = _compute_task(job_id)
    _, other_qids = _recompute_all(mcp_url, email, job_id, other)        # asked by another task
    task = _compute_task(job_id)
    ws, qids = _recompute_all(mcp_url, email, job_id, task)
    for swap in ({HEADLINE[0]: other_qids[HEADLINE[0]]},                 # not asked by this task
                 {HEADLINE[0]: qids[HEADLINE[1]]}):                      # this task's query, another metric
        r = _call(mcp_url, email, "pg_submit_recompute",
                  {"task_id": task, "session_id": ws, **_recompute_payload(dict(qids, **swap))})
        assert _reason(r) == "EVIDENCE_UNCONFIRMED", r
