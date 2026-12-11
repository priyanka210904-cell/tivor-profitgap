"""A person's answers to 8a's questions, applied before step 10 (02 §9.2; 04 step 9 gate; spec C7 #29 §6.2, §7.2
item 4; owner Q3b Decision 1; owner choice 2026-10-22: step 8 re-runs). MATCH-T07, MATCH-T08 and MATCH-T22's two
engine tests (the choice recorded, locked and audited; a second 8a round over payments left unmatched).

Each job is synthetic (S6), with CSV originals and step 8's locked output, steps 0-8 passed (other owners' steps and
step 6's fact store recorded as their gates would), run through the real engine and MCP server: a scripted session
does every AI task in a fresh session, and the person answers through pg_answer_prepare (the human commit). Step 9's
own tasks (wording and checking each question) are not built: the test opens each question and passes step 9 as
those tasks would. Expected values come from the amounts the tests write.
"""

from __future__ import annotations

import json

import pytest

from pg.compute.inputs import latest_fact_store, load_inputs
from pg.compute_py import engine as engine_py
from pg.core import canonical
from pg.db.connect import connect
from pg.freeze import db as fact_db
from services.orchestrator import engine
from tests.mcp.test_match_review_engine import _locked, _propose, _queued, _row, _test, _ticks, vouch
from tests.mcp.test_partner_submit import person  # noqa: F401  (fixture: an analyst and a job of theirs)
from tests.mcp.test_questions_tools import _accept, _call
from tests.mcp.test_queue import _reason
from tests.mcp.test_steps78_engine import _work
from test_match_check import _job

# A 100.00, B 50.00 and C 79.00 to P1; R1 144.00 from P1 matches nothing in passes 1-3. Two sets tie for it:
# A in full and part of C (rest 44.00 < 79.00), or A in full and part of B (rest 44.00 < 50.00).
INV = [(0, "P1", 10_000), (1, "P1", 5_000), (3, "P1", 7_900)]
BANK = [(10, "P1", 14_400, "customer_receipts")]
S1 = {"set_key": "S1", "invoice_ids": ["F2-R0001", "F2-R0003"], "allocation": "last_partial", "deductions": []}
S2 = {"set_key": "S2", "invoice_ids": ["F2-R0001", "F2-R0002"], "allocation": "last_partial", "deductions": []}
# Q3b: A 100.00 and B 100.00 and C 190.00 to P1. R1 100.00 is paid exactly by A or by B (ambiguous); code matches
# R2 200.00 to A + B. If a person chooses A for R1, R2 no longer ties with anything still open.
INV_Q3B = [(0, "P1", 10_000), (1, "P1", 10_000), (2, "P1", 19_000)]
BANK_Q3B = [(10, "P1", 10_000, "customer_receipts"), (20, "P1", 20_000, "customer_receipts")]


def _setup(person, tmp_path, monkeypatch, invoices, bank):                    # noqa: F811
    email, job_id = person
    monkeypatch.setenv("TIVOR_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FILES_DIR", str(tmp_path / "files"))
    with connect() as conn:
        code = conn.execute("SELECT code FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
    jd = _locked(_job(tmp_path / "data" / "jobs" / code, invoices, bank), code)
    canonical.write(jd / "step8" / "efm" / "v1" / "engine_payload.json", engine_py.run(load_inputs(jd)))
    canonical.write(jd / "step8" / "efm" / "v1" / "efm.json", {"efm_sha256": "0" * 64})
    with connect() as conn:
        conn.execute("UPDATE jobs SET clock_started_at = now() WHERE id = %s", (job_id,))
        engine.start_job(conn, job_id)
        conn.execute("""UPDATE job_steps SET status = 'passed' WHERE job_id = %s AND file_id IS NULL
                        AND sub_step IS NULL AND step_no <= 8""", (job_id,))
        fact_db.record(conn, job_id, latest_fact_store(jd), trace_passed=True)
        vouch(conn, job_id, jd)
    return email, job_id, jd


def _unclear(rid, sets=(), rec="B", proof=None):  # an unclear item always carries a recommendation (item 107)
    it = {"receipt_id": rid, "outcome": "unclear", "reasoning_tpl": "Several sets fit.",   # no number word (04 §14.3 step 4)
          "evidence": [{"kind": "record", "ref": rid}],
          "unclear": {"candidate_sets": list(sets), "missing_record_tpl": "A remittance advice."}}
    if rec:
        it["recommendation"] = {"recommended_option_key": rec, "strength": "weak",
                                "reasoning_tpl": "The narration names the first invoice.",
                                "evidence": proof or [{"kind": "file_locator",
                                                       "ref": {"kind": "csv", "line": 2, "field": 3}}],
                                "counter_evidence_tpl": "Both sets tie.", "would_change_if_tpl": "A remittance advice."}
    return it


def _run_8a(url, email, job_id, items):
    """Round one of 8a: the proposals, the tester, the gate (a scripted AI, fresh sessions)."""
    _ticks(job_id)
    [worker] = _queued(job_id, "match_propose")
    assert not _propose(url, email, worker, items).is_error
    _ticks(job_id)
    [tester] = _queued(job_id, "match_test")
    assert not _test(url, email, tester).is_error
    _ticks(job_id)
    assert _row(job_id)[0] == "passed"


def _open_questions_and_answer(url, email, job_id, choice, reason=None):
    """Step 9's own tasks word and check each question (not built: the question is opened as they would); the
    person answers through the human commit."""
    with connect() as conn:
        conn.execute("UPDATE questions SET status = 'open' WHERE job_id = %s AND fork_key LIKE '8a:%%'", (job_id,))
        [qid] = [r[0] for r in conn.execute("SELECT id::text FROM questions WHERE job_id = %s AND fork_key LIKE '8a:%%'",
                                              (job_id,))]
    answer = {"q_id": qid, "choice": choice, **({"reason": reason} if reason else {})}
    r = _call(url, email, "pg_answer_prepare", {"job_id": job_id, "answers": [answer]}, elicit=_accept())
    assert not r.is_error, r
    return qid


def _pass_step9(job_id):
    with connect() as conn:
        conn.execute("UPDATE job_steps SET status = 'passed' WHERE job_id = %s AND step_no = 9 AND sub_step IS NULL",
                     (job_id,))


def _step(job_id, no, sub=None):
    with connect() as conn:
        return conn.execute("""SELECT status::text, attempt, rerun_reason FROM job_steps WHERE job_id = %s
                               AND step_no = %s AND sub_step IS NOT DISTINCT FROM %s AND file_id IS NULL
                               AND area_key IS NULL""", (job_id, no, sub)).fetchone()


def _step10_tasks(job_id):
    with connect() as conn:
        return conn.execute("SELECT count(*) FROM tasks WHERE job_id = %s AND step_no = 10", (job_id,)).fetchone()[0]


def _finish_step8(url, email, job_id):
    """Step 8 runs again: its own compute check on the new version, then its gate."""
    [check] = _queued(job_id, "compute_test")
    assert not _work(url, email, check, "compute_test", job_id).is_error
    _ticks(job_id)


def _latest(jd):
    return sorted((jd / "step8" / "efm").glob("v*"), key=lambda p: int(p.name[1:]))[-1]


def _audits(job_id, action):
    with connect() as conn:
        return [r[0] for r in conn.execute("""SELECT reason FROM audit_events WHERE job_id = %s AND action = %s
                                              ORDER BY seq""", (job_id, action))]


def test_matchT07_an_answered_question_writes_a_persons_match_and_a_new_model_before_step_10(
        mcp_url, person, tmp_path, monkeypatch) -> None:                       # noqa: F811
    email, job_id, jd = _setup(person, tmp_path, monkeypatch, INV, BANK)
    _run_8a(mcp_url, email, job_id, [_unclear("F1-R0001", (S1, S2))])
    qid = _open_questions_and_answer(mcp_url, email, job_id, "B")
    _pass_step9(job_id)
    _ticks(job_id)
    assert (_step(job_id, 8)[0], _step(job_id, 8)[2]) == ("waiting_ai", "answers_applied")   # its check queued
    assert _step(job_id, 10)[0] == "locked" and _step10_tasks(job_id) == 0  # nothing of step 10 exists yet
    acc = canonical.read(jd / "step8a" / "accepted_matches.json")["matches"]
    assert [(e["receipt_id"], e["invoice_ids"], e["allocation"], e["source"], e["question_id"]) for e in acc] == \
        [("F1-R0001", ["F2-R0001", "F2-R0003"], "last_partial", "answer", qid)]
    record = canonical.read(jd / "step9" / "answers_applied.json")
    assert [(a["question_id"], a["status"], a["option_applied"]) for a in record["answers"]] == [(qid, "answered", "B")]
    assert len(_audits(job_id, "match.answer_apply")) == 1

    _finish_step8(mcp_url, email, job_id)
    assert _step(job_id, 8)[0] == "passed" and _step(job_id, 10)[0] in ("ready", "working", "waiting_ai")   # step 10 opens again
    payload = canonical.read(_latest(jd) / "engine_payload.json")
    [m] = payload["matching"]["matches"]
    assert (m["receipt_id"], m["pass"], m["source"]) == ("F1-R0001", "accepted", "answer")
    opens = {i["invoice_id"]: i["open_amount"] for i in payload["matching"]["open_invoices"]}
    assert opens == {"F2-R0002": "50.000000", "F2-R0003": "35.000000"}     # 79.00 - (144.00 - 100.00)
    efm = canonical.read(_latest(jd) / "efm.json")
    assert not any(x.get("proposed_link_records") for x in efm["metrics"])  # a person's match is not "worked out"
    with connect() as conn:
        current = conn.execute("""SELECT e.version FROM jobs j JOIN efm_versions e ON e.id = j.current_efm_id
                                  WHERE j.id = %s""", (job_id,)).fetchone()[0]
    assert current == int(_latest(jd).name[1:])


def test_matchT08_a_skipped_question_applies_the_careful_option_and_tags_its_figures(
        mcp_url, person, tmp_path, monkeypatch) -> None:                       # noqa: F811
    """Q-T02 / Q-T06: skipping applies option A (leave unmatched), never the recommended option (B here); the
    figures that count matched receipts in the payment's periods are assumptions; the skip is listed for sign-off."""
    from services.mcp.tools.signoff import look_list
    email, job_id, jd = _setup(person, tmp_path, monkeypatch, INV, BANK)
    # proof by a figure the answer does not change, which code can confirm (W13), so the recommendation is shown
    _run_8a(mcp_url, email, job_id, [_unclear("F1-R0001", (S1, S2), rec="B",
                                              proof=[{"kind": "metric", "ref": "revenue_invoiced@FY2022"}])])
    qid = _open_questions_and_answer(mcp_url, email, job_id, "assumption")
    _pass_step9(job_id)
    _ticks(job_id)
    assert _step(job_id, 8)[2] == "answers_applied"
    with connect() as conn:                                   # the recommendation was shown, and not applied
        assert conn.execute("""SELECT option_id, status FROM recommendations WHERE subject_id = %s""",
                            (qid,)).fetchone() == ("B", "shown")
    record = canonical.read(jd / "step9" / "answers_applied.json")
    assert [(a["status"], a["option_applied"], a["recommended_option"]) for a in record["answers"]] == \
        [("skipped", "A", "B")]
    assert canonical.read(jd / "step8a" / "accepted_matches.json")["matches"] == []
    _finish_step8(mcp_url, email, job_id)
    assert _step(job_id, 10)[0] in ("ready", "working", "waiting_ai")                    # step 10 opens again
    figs = {(m["id"], m["period"]): m for m in canonical.read(_latest(jd) / "efm.json")["metrics"]}
    fig = figs[("customer_collections", "FY2022")]
    assert (fig["tag"], fig["status"]) == ("A", "assumption") and fig["assumption_records"] == ["F1-R0001"]
    assert figs[("revenue_invoiced", "FY2022")]["tag"] != "A"                 # not counted from matched receipts
    with connect() as conn:
        groups = [i["group"] for i in look_list(conn, job_id, "00000000-0000-4000-8000-000000000000")]
    assert "assumptions" in groups


def test_a_recorded_choice_is_locked_and_audited(mcp_url, person, tmp_path, monkeypatch) -> None:   # noqa: F811
    """MATCH-T22 (Q3b Decision 1): the choice is recorded (who, when, the receipt, the set, the question), audited,
    and part of what step 8 checks: a list changed outside a new answer makes step 8 refuse; after sign-off no
    answer is applied or saved (decision 9)."""
    from pg.compute import match_answers
    from pg.core.errors import TivorError
    from pg.efm.step8 import run_step8
    email, job_id, jd = _setup(person, tmp_path, monkeypatch, INV_Q3B, BANK_Q3B)
    _run_8a(mcp_url, email, job_id, [_unclear("F1-R0001", rec="B")])                 # ambiguous: recommend only
    qid = _open_questions_and_answer(mcp_url, email, job_id, "B")
    _pass_step9(job_id)
    _ticks(job_id)
    assert canonical.read(jd / "step8a" / "pinned_matches.json")["pins"] == \
        [{"receipt_id": "F1-R0001", "invoice_ids": ["F2-R0001"], "pass": "exact"}]
    [a] = canonical.read(jd / "step9" / "answers_applied.json")["answers"]
    assert (a["question_id"], a["receipt_id"], a["option_applied"]) == (qid, "F1-R0001", "B")
    assert a["answered_by"] and a["answered_at"]
    assert _audits(job_id, "match.answer_apply") == [f"question {qid}: payment F1-R0001, option B applied"]

    pins = jd / "step8a" / "pinned_matches.json"                                       # changed outside an answer
    canonical.write(pins, {"pins": [{"receipt_id": "F1-R0001", "invoice_ids": ["F2-R0002"], "pass": "exact"}]})
    (jd / "step8a" / "lists_record.json").unlink()            # the file is not the anchor (decision 19 (a))
    from pg.efm.trust import trusted_inputs
    with connect() as conn:
        trusted = trusted_inputs(conn, job_id)
    assert trusted["lists_sha256"]                                                     # recorded in the audit log
    refused = run_step8(jd, replay_dir=None, tester_source=lambda verify, task: {"pending": True}, trusted=trusted)
    assert refused["status"] == "escalated" and "changed after code recorded it" in refused["problems"][0]

    with connect() as conn:
        reviewer = conn.execute("SELECT reviewer_id::text FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
        conn.execute("""INSERT INTO approvals (job_id, client_id, reviewer_id, efm_sha256, look_list_sha256, decision,
                                               via, step_up_at, signature, kms_sign_key_id)
                        SELECT id, client_id, %s, '\\x00', '\\x00', 'approved', 'web', now(), '\\x00', 'test-key'
                        FROM jobs WHERE id = %s""", (reviewer, job_id))
        with pytest.raises(TivorError) as err:
            match_answers.apply(conn, job_id, jd)
        assert err.value.reason == "REFUSED_STAGE_LOCKED"
        conn.execute("UPDATE questions SET status = 'open' WHERE id = %s", (qid,))
    assert _reason(_call(mcp_url, email, "pg_answer_prepare",
                         {"job_id": job_id, "answers": [{"q_id": qid, "choice": "C", "reason": "x"}]},
                         elicit=_accept())) == "REFUSED_STAGE_LOCKED"


def test_after_the_rerun_a_second_ai_round_covers_only_payments_left_unmatched(
        mcp_url, person, tmp_path, monkeypatch) -> None:                       # noqa: F811
    """MATCH-T22 (Q3b Decision 1, spec §7.2 item 4): the person's pin (R1 -> A) is applied in both engines by step 8's
    re-run; R2, which code had matched to A + B, no longer ties; only R2 goes to a second 8a round (R1 was served in
    the first); whatever stays unclear becomes a question; step 10 opens after it."""
    email, job_id, jd = _setup(person, tmp_path, monkeypatch, INV_Q3B, BANK_Q3B)
    _run_8a(mcp_url, email, job_id, [_unclear("F1-R0001", rec="B")])
    _open_questions_and_answer(mcp_url, email, job_id, "B")
    _pass_step9(job_id)
    _ticks(job_id)
    _finish_step8(mcp_url, email, job_id)
    payload = canonical.read(_latest(jd) / "engine_payload.json")
    assert [(m["receipt_id"], m["invoice_ids"], m["source"]) for m in payload["matching"]["matches"]] == \
        [("F1-R0001", ["F2-R0001"], "answer")]
    assert payload["matching"]["unmatched_receipts"] == ["F1-R0002"]
    assert canonical.read(jd / "step9" / "answers_applied.json")["second_round"] == ["F1-R0002"]
    assert _step(job_id, 8, "a")[2] == "answers_applied" and _step(job_id, 10)[0] == "locked"
    [worker] = _queued(job_id, "match_propose")
    with connect() as conn:
        [sid] = conn.execute("SELECT input_slice_ids::text[] FROM tasks WHERE id = %s", (worker,)).fetchone()[0]
    from services.orchestrator.queue.slices import read_slice
    with connect() as conn:
        _, content = read_slice(conn, sid)
    served = [p["record_id"] for p in json.loads(content)["payments"]]
    assert served == ["F1-R0002"]                                              # only the payment left unmatched
    assert not _propose(mcp_url, email, worker, [_unclear("F1-R0002")]).is_error
    _ticks(job_id)
    [tester] = _queued(job_id, "match_test")
    assert not _test(mcp_url, email, tester).is_error
    _ticks(job_id)
    assert _step(job_id, 8, "a")[0] == "passed" and _step(job_id, 10)[0] in ("ready", "working", "waiting_ai")   # opens again
    with connect() as conn:
        forks = sorted(r[0] for r in conn.execute("SELECT fork_key FROM questions WHERE job_id = %s AND fork_key "
                                                  "LIKE '8a:%%'", (job_id,)))
    assert forks == ["8a:record:F1-R0001", "8a:record:F1-R0002"]               # still unclear: a question
