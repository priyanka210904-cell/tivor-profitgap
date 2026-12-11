"""Step 9 (Questions for the person) through the job engine with the database (04 §3 step 9, §11; CLAUDE.md W1-W4,
W13, N1/N2; §9.2 items 42, 57, 92, 93, 107).

The step posts `questions_write` (worker, fork_writer.v2, served the question candidates on route records_of), then,
once the writer's wording is accepted, `questions_test` (tester, a fresh session other than the writer's, served the
rendered wording, code's effects and the code-confirmed proof on route rendered_text; records_of forbidden). The
writer's submission is refused for a typed number (Q-T01), for a recommendation citing a figure code cannot confirm
(Q-T04, REC-T01/T02), for circular evidence (Q-T09) and for an effect that is not one of code's figures. After the
tester passes, the questions are shown and the step waits for the person; it never passes on its own before
`questions_timeout_minutes`, after which every unanswered question takes its conservative option as an assumption
(tag A), recorded by no one, via 'timeout', and listed (Q-T02). An answer the person gives is recorded where
services/orchestrator/answers.py and the analysis input gate read it.

The step definitions are passed to the engine here (the lead registers QuestionsStep in steps_registry.py).
Needs DATABASE_URL. Synthetic data only (CLAUDE.md S6).
"""

from __future__ import annotations

import copy
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from pg.core.errors import TivorError
from pg.db.connect import connect
from services.orchestrator import engine
from tests.analysis import step10_world as sw
from tests.analysis.conftest import remove_world, storage_dir  # noqa: F401  (fixture)

from pg.questions import candidates, submit
from services.orchestrator import questions_step

DEFS = {"9": questions_step.QuestionsStep()}
TESTER_KEYS = ("neutral", "both_effects", "real_choices", "plain_words", "rec_follows_evidence", "rec_strongest",
               "rec_counter_evidence", "rec_options_neutral")


# --- the world -----------------------------------------------------------------------------------------------------

@pytest.fixture()
def step10_registry(tmp_path, monkeypatch):
    """The real registry (Task G3): an approved copy of registry/metrics.yaml with a drift check."""
    from tests.registry_copy import use_real_registry

    return use_real_registry(tmp_path, monkeypatch)


def _raise_candidates(conn, job_id: str) -> dict[str, str]:
    """Two synthetic candidates as code raises them: a fork whose options have code-computed effects, and a gap
    question whose options have no figure yet."""
    fork = candidates.save_candidate(
        conn, job_id, fork_key="9:test:fork", kind="fork", origin_step=9,
        text="Is the rent payment a lease or a one-off purchase?",
        options=[{"option_key": "A", "label": "Lease", "effect_ref": "efm:alt/fork/A"},
                 {"option_key": "B", "label": "Purchase", "effect_ref": "efm:alt/fork/B"}],
        conservative_option="A",
        code={"effects": {"A": ["category_out[rent]@FY2023"], "B": ["category_out[raw_material]@FY2023"]},
              "blocking_metric_ids": ["category_out[rent]@FY2023", "category_out[raw_material]@FY2023"],
              "subject_kind": "ordinary", "neutral_option": None,
              "evidence": [{"kind": "metric", "ref": "revenue_invoiced@FY2023"}]})
    gap = candidates.save_candidate(
        conn, job_id, fork_key="9:test:gap", kind="gap", origin_step=8,
        text="The sales list and the books disagree. What should happen?",
        options=[{"option_key": "A", "label": "Hold the job", "effect_none_reason": "no_figure_yet"},
                 {"option_key": "B", "label": "Send it back", "effect_none_reason": "no_figure_yet"}],
        conservative_option="A", code={"evidence": [{"kind": "metric", "ref": "revenue_invoiced@FY2022"}]})
    return {"fork": fork, "gap": gap}


@pytest.fixture()
def job(database, storage_dir, step10_registry) -> Iterator:  # noqa: F811
    with connect() as conn:
        w = sw.make_world(conn)
        conn.execute("UPDATE jobs SET clock_started_at = now() WHERE id = %s", (w.job_id,))
        engine.start_job(conn, w.job_id)
        conn.execute("""UPDATE job_steps SET status = 'locked', attempt = 0, started_at = NULL
                        WHERE job_id = %s AND step_no = 9 AND sub_step IS NULL""", (w.job_id,))
        w.q = _raise_candidates(conn, w.job_id)
    yield w
    with connect() as conn:
        for t in ("recommendation_evidence",):
            conn.execute(f"""DELETE FROM {t} WHERE rec_id IN (SELECT id FROM recommendations WHERE job_id = %s)""",
                         (w.job_id,))
        conn.execute("DELETE FROM recommendations WHERE job_id = %s", (w.job_id,))
        conn.execute("""DELETE FROM question_answers WHERE question_id IN (SELECT id FROM questions
                        WHERE job_id = %s)""", (w.job_id,))
        conn.execute("""DELETE FROM question_options WHERE question_id IN (SELECT id FROM questions
                        WHERE job_id = %s)""", (w.job_id,))
        conn.execute("DELETE FROM client_keys WHERE client_id = %s", (w.client_id,))   # made by encrypting (S3)
        remove_world(conn, w)


# --- helpers -------------------------------------------------------------------------------------------------------

def _sql(statement: str, params=()):
    with connect() as conn:
        cur = conn.execute(statement, params)
        return cur.fetchall() if cur.description else None


def _settle(w) -> None:
    for _ in range(12):
        with connect() as conn:
            if not engine.tick(conn, w.job_id, DEFS):
                return
    raise AssertionError("the engine kept changing the job")


def _step9(w) -> tuple:
    return _sql("""SELECT status::text, coalesce(escalation_note, ''), attempt FROM job_steps WHERE job_id = %s
                     AND step_no = 9 AND sub_step IS NULL AND file_id IS NULL AND area_key IS NULL""", (w.job_id,))[0]


def _tasks(w) -> list[dict]:
    rows = _sql("""SELECT id::text, kind, status::text, role_class, route_required::text[], route_forbidden::text[],
                          differ_session_from::text[], input_slice_ids::text[], schema_id || '.' || schema_version,
                          efm_version
                   FROM tasks WHERE job_id = %s ORDER BY created_at, id""", (w.job_id,))
    keys = ("id", "kind", "status", "role", "required", "forbidden", "differ", "slices", "schema", "v")
    return [dict(zip(keys, r)) for r in rows]


def _slices(ids: list[str]) -> list[tuple[str, str, str]]:
    from services.orchestrator.queue.slices import read_slice

    out = []
    with connect() as conn:
        for sid in ids:
            meta, content = read_slice(conn, sid)
            out.append((meta["kind"], meta["route"], content))
    return out


def _question(qid: str, *, kind: str) -> dict:
    if kind == "fork":
        options = [{"option_key": "A", "label": "Lease", "implies_wrongdoing": "no",
                    "effect_tpl": "Rent becomes {{m:category_out[rent]@FY2023|alt=A}}"},
                   {"option_key": "B", "label": "Purchase", "implies_wrongdoing": "no",
                    "effect_tpl": "Food spending becomes {{m:category_out[raw_material]@FY2023|alt=B}}"}]
        text = "Is the rent payment a lease or a purchase?"
    else:
        options = [{"option_key": "A", "label": "Hold the job while the records are checked", "implies_wrongdoing": "no",
                    "effect_tpl": "We will work out the effect after the numbers are locked."},
                   {"option_key": "B", "label": "Send it back for a fixed file", "implies_wrongdoing": "no",
                    "effect_tpl": "We will work out the effect after the numbers are locked."}]
        text = "The sales list and the books disagree. What should happen next?"
    return {"question_id": qid, "text_tpl": text, "why_we_ask_tpl": "Only you know how this payment works.",
            "options": options,
            "recommendation": {"recommended_option_key": "A", "strength": "moderate",
                               "reasoning_tpl": "Sales of {{m:revenue_invoiced@FY2023}} were steady across the year.",
                               "evidence": [{"kind": "metric", "ref": "revenue_invoiced@FY2023"}],
                               "counter_evidence_tpl": "A purchase would also explain a steady pattern.",
                               "would_change_if_tpl": "A signed purchase contract would change our view."}}


def _payload(w) -> dict:
    return {"questions": [_question(w.q["fork"], kind="fork"), _question(w.q["gap"], kind="gap")],
            "basis": "The candidates and the figures served.", "model_self_report": "synthetic-model",
            "canaries_seen": []}


def _tester_payload(problem: str | None = None) -> dict:
    checklist = {k: {"verdict": "ok", "note": ""} for k in TESTER_KEYS}
    findings = []
    if problem:
        checklist[problem] = {"verdict": "problem", "note": "leading wording"}
        findings = [{"finding_id": "F1", "severity": "blocking", "kind": "leading_wording", "locator": None,
                     "printed_value": None, "extracted_value": None, "record_ids": ["Q"],
                     "rule": None, "text": "The question leads the person toward one answer."}]
    return {"checklist": checklist, "findings": findings, "verifications": [], "verdict": "fail" if problem else "pass",
            "basis": "The rendered questions.", "model_self_report": "synthetic-model", "canaries_seen": []}


def _writer_submits(w, payload: dict | None = None) -> str:
    """What the submit pipeline does for pg_submit_questions: the owner handler, then the stored verdict."""
    task = next(t for t in reversed(_tasks(w)) if t["kind"] == "questions_write")
    payload = payload or _payload(w)
    with connect() as conn:
        try:
            submit.handle_questions(conn, {"id": task["id"]}, copy.deepcopy(payload))
            verdict = "accepted"
        except TivorError:
            verdict = "rejected"
        sw.accept(conn, task["id"], payload, w.owner_id, verdict)
    return verdict


def _tester_submits(w, payload: dict) -> str:
    task = next(t for t in reversed(_tasks(w)) if t["kind"] == "questions_test")
    with connect() as conn:
        sw.accept(conn, task["id"], payload, w.reviewer_id)
    return task["id"]


def _refused(w, payload: dict) -> TivorError:
    task = next(t for t in reversed(_tasks(w)) if t["kind"] == "questions_write")
    with connect() as conn:
        with pytest.raises(TivorError) as err:
            submit.handle_questions(conn, {"id": task["id"]}, payload)
    return err.value


def _to_open(w) -> None:
    _settle(w)
    assert _writer_submits(w) == "accepted"
    _settle(w)
    _tester_submits(w, _tester_payload())
    _settle(w)


def _later(monkeypatch, minutes: int) -> None:
    moment = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    monkeypatch.setattr(questions_step, "now", lambda: moment)


def _questions(w) -> dict[str, tuple]:
    rows = _sql("""SELECT id::text, status, answer, answered_by::text FROM questions WHERE job_id = %s""", (w.job_id,))
    return {r[0]: r[1:] for r in rows}


# --- 1. the work is posted in order: writer, then a tester on a different route and session ---------------------

def test_the_writer_is_posted_first_with_the_candidates_on_route_records_of(job):
    _settle(job)
    tasks = _tasks(job)
    assert [(t["kind"], t["status"], t["role"], t["schema"]) for t in tasks] == [
        ("questions_write", "queued", "worker", "fork_writer.v2")]
    assert tasks[0]["v"] == 1                                       # bound to the locked model version
    served = _slices(tasks[0]["slices"])
    assert ("question_candidates", "records_of") in {(k, r) for k, r, _ in served}
    text = "\n".join(c for _, _, c in served)
    assert job.q["fork"] in text and job.q["gap"] in text
    assert "m:category_out[rent]@FY2023" in text                           # code's effect for option A, as a placeholder
    assert "1200.000000" not in text                               # ids, never the model's values
    assert _step9(job)[0] == "waiting_ai"


def test_the_tester_follows_the_accepted_wording_in_another_session_on_another_route(job):
    _settle(job)
    writer = _tasks(job)[0]
    assert _writer_submits(job) == "accepted"
    _settle(job)
    _settle(job)
    tasks = _tasks(job)
    assert [(t["kind"], t["status"]) for t in tasks] == [("questions_write", "submitted"), ("questions_test", "queued")]
    tester = tasks[1]
    assert tester["role"] == "tester" and tester["schema"] == "test_findings.v1"
    assert tester["required"] == ["rendered_text"] and tester["forbidden"] == ["records_of"]
    assert tester["differ"] == [writer["id"]]                       # a fresh session, never the writer's
    served = _slices(tester["slices"])
    assert {r for _, r, _ in served} == {"rendered_text"}           # never the writer's records_of route
    text = "\n".join(c for _, _, c in served)
    assert "Is the rent payment a lease or a purchase?" in text
    assert "(V)" in text                                            # the proof value code confirmed, with its tag
    assert "The candidates and the figures served." not in text     # the writer's basis is not served


# --- 2. code checks on the writer's submission --------------------------------------------------------------------

def test_a_typed_number_is_refused_and_nothing_is_stored(job):
    _settle(job)
    bad = _payload(job)
    bad["questions"][0]["text_tpl"] = "Were the 12 rent payments a lease?"
    assert _refused(job, bad).reason == "NUMERAL_SCAN"
    label = _payload(job)
    label["questions"][1]["options"][0]["label"] = "Hold for 30 minutes"
    assert _refused(job, label).reason == "NUMERAL_SCAN"
    assert _sql("SELECT count(*) FROM recommendations WHERE job_id = %s", (job.job_id,))[0][0] == 0
    assert {s for s, *_ in _questions(job).values()} == {"draft"}


def test_a_recommendation_citing_a_figure_code_cannot_confirm_is_refused(job):
    _settle(job)
    for ref in ("days_receivable@FY2023", "made_up_figure@FY2023"):     # not measurable; not in the locked model
        bad = _payload(job)
        bad["questions"][1]["recommendation"]["evidence"] = [{"kind": "metric", "ref": ref}]
        assert _refused(job, bad).reason == "EVIDENCE_UNCONFIRMED"
    assert _sql("SELECT count(*) FROM recommendations WHERE job_id = %s", (job.job_id,))[0][0] == 0
    assert {s for s, *_ in _questions(job).values()} == {"draft"}          # never shown


def test_circular_evidence_and_effects_that_are_not_codes_figures_are_refused(job):
    _settle(job)
    circular = _payload(job)
    circular["questions"][0]["recommendation"]["evidence"] = [{"kind": "metric", "ref": "category_out[rent]@FY2023"}]
    assert _refused(job, circular).reason == "SCHEMA"                       # Q-T09: depends on the answer itself
    effect = _payload(job)
    effect["questions"][0]["options"][0]["effect_tpl"] = "Sales become {{m:revenue_invoiced@FY2023|alt=A}}"
    assert _refused(job, effect).reason == "SCHEMA"                         # not the effect code worked out
    none = _payload(job)
    none["questions"][1]["options"][0]["effect_tpl"] = "Rent becomes {{m:category_out[rent]@FY2023}}"
    assert _refused(job, none).reason == "SCHEMA"                           # this option has no figure yet
    options = _payload(job)
    options["questions"][1]["options"] = options["questions"][1]["options"][:1] + [
        dict(options["questions"][1]["options"][1], option_key="C")]
    assert _refused(job, options).reason == "SCHEMA"                        # only code's readings are options


def test_an_accepted_wording_is_stored_but_not_shown_before_the_tester(job):
    _settle(job)
    assert _writer_submits(job) == "accepted"
    assert {s for s, *_ in _questions(job).values()} == {"draft"}
    recs = _sql("""SELECT subject_id::text, option_id, status, created_by_task IS NOT NULL FROM recommendations
                   WHERE job_id = %s AND status <> 'superseded'""", (job.job_id,))
    assert {(r[1], r[2], r[3]) for r in recs} == {("A", "shown", True)} and len(recs) == 2
    printed = _sql("""SELECT e.confirmed, e.printed_value_enc FROM recommendation_evidence e
                      JOIN recommendations r ON r.id = e.rec_id WHERE r.job_id = %s AND r.status = 'shown'""",
                   (job.job_id,))
    assert all(ok for ok, _ in printed) and all(bytes(v).decode().endswith("(V)") for _, v in printed)


# --- 3. the tester's gate ------------------------------------------------------------------------------------------

def test_a_blocking_tester_finding_fails_the_try_and_the_wording_is_rewritten(job):
    _settle(job)
    _writer_submits(job)
    _settle(job)
    _tester_submits(job, _tester_payload(problem="neutral"))
    _settle(job)
    status, _, attempt = _step9(job)
    assert attempt == 2 and status == "waiting_ai"
    assert [t["kind"] for t in _tasks(job)][-1] == "questions_write"
    assert {s for s, *_ in _questions(job).values()} == {"draft"}          # nothing shown on a failed check


# --- 4. waiting for the person, the timeout, and answers ----------------------------------------------------------

def test_the_step_waits_for_the_person_and_never_passes_before_the_timeout(job, monkeypatch):
    _to_open(job)
    assert {s for s, *_ in _questions(job).values()} == {"open"}
    assert _step9(job)[0] == "waiting_person"
    assert _sql("SELECT status::text FROM jobs WHERE id = %s", (job.job_id,))[0][0] == "waiting_human"
    _later(monkeypatch, 29)
    _settle(job)
    assert _step9(job)[0] == "waiting_person"
    assert {s for s, *_ in _questions(job).values()} == {"open"}


def test_the_timeout_applies_the_conservative_option_tagged_a(job, monkeypatch):
    _to_open(job)
    _later(monkeypatch, 31)                                              # questions_timeout_minutes default 30
    _settle(job)
    assert _step9(job)[0] == "passed"
    assert set(_questions(job).values()) == {("assumed", "assumption", None)}      # by no one: the timeout
    history = _sql("""SELECT a.answer, a.via, a.answered_by FROM question_answers a JOIN questions q
                      ON q.id = a.question_id WHERE q.job_id = %s""", (job.job_id,))
    assert sorted(history) == [("assumption", "timeout", None)] * 2
    decided = _sql("""SELECT decided_option_id, followed FROM recommendations WHERE job_id = %s AND status = 'shown'""",
                   (job.job_id,))
    assert sorted(decided) == [("assumption", False)] * 2                    # listed for sign-off, never silent
    audit = [r[0] for r in _sql("""SELECT reason FROM audit_events WHERE job_id = %s AND action = 'question.timeout'
                                   ORDER BY seq""", (job.job_id,))]
    assert len(audit) == 2 and all("option A" in r and "tag A" in r for r in audit)


def test_an_answer_is_applied_and_the_step_passes_once_every_question_is_settled(job):
    from pg.db import questions as Q
    from pg.db.queries.analysis_input_gate import question_state

    _to_open(job)
    person = SimpleNamespace(user_id=job.owner_id, roles=("analyst",))
    with connect() as conn:
        Q.answer_apply(conn, person, job.job_id, [{"q_id": job.q["fork"], "choice": "A"}], False, "web")
    _settle(job)
    assert _step9(job)[0] == "waiting_person"                                # one is still open
    with connect() as conn:
        Q.answer_apply(conn, person, job.job_id,
                       [{"q_id": job.q["gap"], "choice": "B", "reason": "The file needs fixing first."}], True, "web")
    _settle(job)
    assert _step9(job)[0] == "passed"
    got = _questions(job)
    assert got[job.q["fork"]] == ("answered", "A", job.owner_id) and got[job.q["gap"]] == ("answered", "B", job.owner_id)
    with connect() as conn:
        assert question_state(conn, job.job_id)["open_questions"] == 0      # what step 10's input gate reads
    checks = _sql("""SELECT g.checks FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                     WHERE s.job_id = %s AND s.step_no = 9 AND g.passed ORDER BY g.decided_at DESC LIMIT 1""",
                  (job.job_id,))[0][0]
    assert {c["check_id"] for c in checks} >= {"questions_tested", "questions_settled"}


def test_no_candidate_means_nothing_to_ask_and_no_locked_model_waits(job):
    _sql("""DELETE FROM question_options WHERE question_id IN (SELECT id FROM questions WHERE job_id = %s)""",
         (job.job_id,))
    _sql("DELETE FROM questions WHERE job_id = %s", (job.job_id,))
    _sql("UPDATE jobs SET current_efm_id = NULL WHERE id = %s", (job.job_id,))
    _settle(job)
    status, note, _ = _step9(job)
    assert status == "working" and "locked" in note and _tasks(job) == []
    _sql("UPDATE jobs SET current_efm_id = %s WHERE id = %s", (job.model_id, job.job_id))
    _settle(job)
    assert _step9(job)[0] == "passed" and _tasks(job) == []
