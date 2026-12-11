"""Step 9 Questions for the person, as the job engine runs it (02 §9.3; 04 §3 step 9, §11; CLAUDE.md W1-W4, W13,
N2; §9.2 items 42, 57, 92, 107). Register as STEP_DEFS["9"] = QuestionsStep().

Step 9 sits beside step 10, not before it (engine PREREQS, owner 2026-10-29): it opens once step 8 has locked the
numbers. Step 10's analysis input gate (check V06) waits until every question is answered or skipped and this row
is finished, and services/orchestrator/answers.py applies the answers before step 10 opens.

Each try, on the job's current locked model version:

    1. code raises step 8's question-type X-test results as candidates (pg.questions.candidates.raise_from_step8);
       every `draft` question of the job is a candidate (earlier steps' too, e.g. sub-step 8a's);
    2. worker `questions_write` (questions_write@v2, fork_writer.v2, standard): the candidates with code's effect
       figures as placeholders, the figures that depend on each answer, the proof it may cite, the metric catalogue
       (ids, never values) and the fact file. Its code checks are pg.questions.submit.handle_questions; the wording
       and the recommendation (only when code confirmed every cited figure) are stored, the questions stay `draft`;
    3. tester `questions_test` (questions_test@v1, test_findings.v1, standard), posted once the wording is accepted:
       a fresh session other than the writer's, served the rendered wording, code's effects and the code-confirmed
       proof only (route rendered_text; records_of forbidden: 03 §6.5 row 9);
    4. gate: the tester's eight checklist items (neutral, both effects, real choices, plain words and the four
       recommendation checks of 04 §6.8 rule 5) are all ok and it raised no blocking finding; otherwise the try
       fails (the wording is rewritten: 3 tries, then the person, 04 §2.4). On a pass the questions are shown
       (`open`) and the step waits for the person (`waiting_person`). It never passes on its own while a question is
       open, until `questions_timeout_minutes` (setting, snapshot; default 30) have passed since they were shown;
       then each unanswered question takes its conservative option as an assumption (tag A: answer 'assumption',
       by no one, via 'timeout'), with an audit row and the recommendation marked not followed (sign-off list),
       never silently. The step passes when every question it showed is answered or assumed.

No candidate at all: nothing to ask; the step passes with that stated. No locked model: the step waits, blocked.
"""

from __future__ import annotations

from datetime import datetime, timezone

import psycopg

from pg.core.errors import TivorError
from pg.core.log import get_logger
from services.orchestrator.engine import GateResult, StepCtx
from services.orchestrator.routes import tester_routes

log = get_logger(__name__)

NO_MODEL = "No locked model yet: step 8 has not locked the numbers, so the questions cannot be written."
DEFAULT_TIMEOUT_MINUTES = 30            # CLAUDE.md §9.2 item 42 (default — owner can change; setting below wins)
WRITE = dict(kind="questions_write", role_class="worker", prompt_id="questions_write", prompt_version="v2",
             schema_id="fork_writer", schema_version="v2", model_tier="standard", priority=200)
TEST = dict(kind="questions_test", role_class="tester", prompt_id="questions_test", prompt_version="v1",
            schema_id="test_findings", schema_version="v1", model_tier="standard", priority=200)
TESTER_KEYS = ("neutral", "both_effects", "real_choices", "plain_words", "rec_follows_evidence", "rec_strongest",
               "rec_counter_evidence", "rec_options_neutral")
ACCEPTED = ("submitted", "accepted")
CLIENT_DATA = ('<client_document kind="{kind}">', "</client_document>")     # W11: client text is data
TIMEOUT_REASON = b"timed out: the conservative option was applied as an assumption"


def now() -> datetime:
    """The clock the timeout reads (a function so the tests can move it)."""
    return datetime.now(timezone.utc)


def timeout_minutes(ctx: StepCtx) -> int:
    """`questions_timeout_minutes` from the job's settings snapshot (item 70: snapshot), else the registry default."""
    value = (ctx.settings or {}).get("questions_timeout_minutes")
    if value is None:
        from pg.core.registry import settings
        value = settings().get("questions_timeout_minutes")
    return int(value) if value is not None else DEFAULT_TIMEOUT_MINUTES


def retry_feedback(conn, step: dict) -> str | None:
    """For a retry's writer: what the previous try's check failed on, in plain lines (the tester's notes and
    blocking findings, as the gate recorded them). Before 2026-12-09 a retry rewrote the wording blind."""
    if (step.get("attempt") or 1) <= 1:
        return None
    row = conn.execute("""SELECT checks FROM gate_results WHERE job_step_id = %s AND run = %s AND attempt = %s
                            AND NOT passed ORDER BY decided_at DESC LIMIT 1""",
                       (step["id"], step.get("run", 0), step["attempt"] - 1)).fetchone()
    failed = [c for c in (row[0] if row else []) if not c.get("pass")]
    if not failed:
        return None
    return "\n".join(["The last wording of these questions did not pass its check. What the check found:",
                      *[f"- {c.get('check_id')}: {c.get('note') or ''}" for c in failed[:20]],
                      "Write every question again with these fixed. The check is the same."])


# --- the inputs (03 §6.4: question_candidates -> records_of; rendered_text for the tester) -------------------------

def candidates_text(cands: list[dict], efm_version: int) -> str:
    lines = [f"Question candidates for locked version {efm_version}. Word every one; keep each question's option keys "
             "and their order. Effects: use only the placeholders listed for that option, in that order; an option "
             "with no figure yet takes none.",
             CLIENT_DATA[0].format(kind="question_candidates")]
    for c in cands:
        code = c["code"]
        lines.append(f"question_id {c['question_id']} | kind {c['kind']} | raised at step {c['origin_step']} | "
                     f"subject {code.get('subject_kind') or 'ordinary'} | neutral option "
                     f"{code.get('neutral_option') or '-'} | safe option if skipped {c['conservative_option']}")
        lines.append(f"  current wording: {c['text']}")
        for o in c["options"]:
            figures = (code.get("effects") or {}).get(o["option_key"], []) if o["effect_ref"] else []
            effect = ", ".join(f"{{{{m:{f}|alt={o['option_key']}}}}}" for f in figures) or "no figure yet"
            lines.append(f"  option {o['option_key']}: {o['label']} | effect placeholders: {effect}")
        lines.append("  figures that depend on the answer (never cite these as proof): "
                     + (", ".join(code.get("blocking_metric_ids") or []) or "none"))
        lines.append("  proof code holds for it (cite by kind and ref): "
                     + (", ".join(f"{e['kind']} {e['ref']}" for e in code.get("evidence") or []) or "none listed"))
    return "\n".join(lines + [CLIENT_DATA[1]])


def _render(conn, job_id: str, efm_version: int, handle, text: str) -> str:
    """Placeholders replaced by code's figures (the locked model's display string with its tag); an option's own
    outcome (alt=) is named, never typed by anyone."""
    from pg.prescribe.recommend import confirm_evidence
    from pg.questions.submit import PLACEHOLDER

    def one(m) -> str:
        kind, body, opts = m.group(1), m.group(2).strip(), m.group(3)
        if kind != "m":
            return m.group(0)
        if "alt=" in opts:
            return f"[the figure code works out for {body} under this answer]"
        try:
            item = confirm_evidence(conn, job_id, efm_version, [{"kind": "metric", "ref": body}], admitted=handle)[0]
        except TivorError:
            return f"[{body}: not available]"
        return item["printed_value"] if item["confirmed"] else f"[{body}: {item['reason']}]"

    return PLACEHOLDER.sub(one, text or "")


def rendered_text(conn, job_id: str, efm_version: int, handle, cands: list[dict]) -> str:
    from pg.db.questions import recommendation

    lines = [f"The questions as the person will see them (locked version {efm_version}), each with code's effects and "
             "our recommendation with the proof values code confirmed at their sources.",
             CLIENT_DATA[0].format(kind="rendered_questions")]
    for c in cands:
        wording = c["code"].get("wording") or {}
        rec = recommendation(conn, "question", c["question_id"])
        lines.append(f"question_id {c['question_id']} ({c['kind']}): {_render(conn, job_id, efm_version, handle, c['text'])}")
        if wording.get("why_we_ask_tpl"):
            lines.append(f"  why we ask: {_render(conn, job_id, efm_version, handle, wording['why_we_ask_tpl'])}")
        for o in c["options"]:
            effect = (wording.get("effects_tpl") or {}).get(o["option_key"], "")
            lines.append(f"  option {o['option_key']}: {o['label']} | what changes: "
                         f"{_render(conn, job_id, efm_version, handle, effect) or 'no figure yet'}")
        lines.append(f"  if skipped: option {c['conservative_option']} is used and marked as an assumption")
        if rec is None:
            lines.append("  our recommendation: none shown (code could not confirm it)")
            continue
        lines.append(f"  our recommendation: option {rec['option_key']} ({rec['strength']})")
        lines.append(f"  why: {_render(conn, job_id, efm_version, handle, rec['why'])}")
        for p in rec["proof"]:
            lines.append(f"  proof {p['ordinal']}: {p['kind']} {p['ref']} shows {p['printed_value']}")
        lines.append(f"  counter-evidence: {_render(conn, job_id, efm_version, handle, rec['counter_evidence'])}")
        lines.append(f"  what would change our mind: "
                     f"{_render(conn, job_id, efm_version, handle, rec['would_change_if'])}")
    return "\n".join(lines + [CLIENT_DATA[1]])


# --- the step ------------------------------------------------------------------------------------------------------

class QuestionsStep:
    key = "9"

    @staticmethod
    def _model(ctx: StepCtx):
        from pg.questions.candidates import locked_model
        try:
            with ctx.conn.transaction():
                return locked_model(ctx.conn, ctx.job["id"])
        except (psycopg.Error, OSError, TivorError) as exc:
            log.error("step 9 could not read the locked model", extra={"job_id": ctx.job["id"],
                                                                         "error": type(exc).__name__})
            return None, None

    def make_tasks(self, ctx: StepCtx) -> list[dict]:
        from pg.questions import candidates as C
        from services.orchestrator.analyse_step import _slices, fact_file_text, metric_catalogue_text

        handle, doc = self._model(ctx)
        if handle is None:
            return []
        conn, job_id = ctx.conn, ctx.job["id"]
        try:
            with conn.transaction():             # a savepoint: half-built inputs never stay behind
                C.raise_from_step8(conn, job_id)
                cands = C.draft_questions(conn, job_id)
                if not cands:
                    return []
                inputs = (_slices(conn, job_id, "question_candidates", "records_of",
                                  candidates_text(cands, handle.efm_version))
                          + _slices(conn, job_id, "verify_api", "verify_api",
                                    metric_catalogue_text(doc, handle.efm_version, with_not_measurable=True))
                          + _slices(conn, job_id, "fact_sheet", "fact_sheet", fact_file_text(conn, ctx.job["client_id"])))
                feedback = retry_feedback(conn, ctx.step)
                if feedback:                     # a retry is told what the last try's check found (2026-12-09)
                    inputs += _slices(conn, job_id, "fact_sheet", "fact_sheet", feedback)
        except (psycopg.Error, OSError, TivorError) as exc:
            log.error("step 9 could not prepare the question writing", extra={"job_id": job_id,
                                                                               "error": type(exc).__name__})
            return []
        return [dict(WRITE, input_slice_ids=inputs, efm_version=handle.efm_version,
                     independence_group=f"{job_id}/questions/v{handle.efm_version}")]

    def followups(self, ctx: StepCtx) -> list[dict]:
        """The tester, once this try's wording is accepted (never before, never twice)."""
        from pg.questions import candidates as C
        from services.orchestrator.analyse_step import _slices

        writers = [t for t in ctx.tasks if t["kind"] == "questions_write"]
        if not writers or writers[-1]["status"] not in ACCEPTED or any(t["kind"] == "questions_test" for t in ctx.tasks):
            return []
        handle, _ = self._model(ctx)
        if handle is None:
            return []
        conn, job_id = ctx.conn, ctx.job["id"]
        try:
            with conn.transaction():
                cands = C.draft_questions(conn, job_id)
                inputs = _slices(conn, job_id, "rendered_text", "rendered_text",
                                 rendered_text(conn, job_id, handle.efm_version, handle, cands))
        except (psycopg.Error, OSError, TivorError) as exc:
            log.error("step 9 could not prepare the question check", extra={"job_id": job_id,
                                                                             "error": type(exc).__name__})
            return []
        return [dict(TEST, input_slice_ids=inputs, efm_version=handle.efm_version,
                     differ_session_from=[writers[-1]["id"]],
                     independence_group=f"{job_id}/questions/v{handle.efm_version}", **tester_routes("9"))]

    # --- the gate ----------------------------------------------------------------------------------------------

    @staticmethod
    def tester_problems(payload: dict | None) -> list[dict]:
        if payload is None:
            return [{"check_id": "tester_result", "pass": False, "note": "the tester's result could not be read"}]
        out = []
        checklist = payload.get("checklist") or {}
        for key in TESTER_KEYS:
            item = checklist.get(key)
            if item is None or item.get("verdict") not in ("ok", "not_applicable"):
                out.append({"check_id": f"tester:{key}", "pass": False,
                            "note": (item or {}).get("note") or f"{key} was not confirmed by the tester"})
        for f in payload.get("findings") or []:
            if f.get("severity") == "blocking":
                out.append({"check_id": f"finding:{f.get('kind')}", "pass": False, "note": f.get("text") or ""})
        return out

    def gate(self, ctx: StepCtx) -> GateResult:
        from pg.questions import candidates as C
        from services.orchestrator.queue.results import accepted_payload

        handle, _ = self._model(ctx)
        if handle is None:
            return GateResult.blocked(NO_MODEL)
        conn, job_id = ctx.conn, ctx.job["id"]
        testers = [t for t in ctx.tasks if t["kind"] == "questions_test" and t["status"] in ACCEPTED]
        checks: list[dict] = []
        drafts = C.draft_questions(conn, job_id)
        if drafts:
            if not testers:
                return GateResult.blocked("Waiting for the questions to be written and checked.")
            tester = testers[-1]
            problems = self.tester_problems(accepted_payload(conn, tester["id"]))
            if problems:
                return GateResult.failed(problems)
            unworded = self._show(ctx, drafts, tester["id"])
            if unworded:                         # raised after this try's writer was served: worded on the next try
                return GateResult.failed([{"check_id": "question_not_worded", "pass": False,
                                           "note": f"question {q} has no tested wording yet"} for q in unworded])
        checks.append({"check_id": "questions_tested", "pass": True,
                       **({"evidence_key": f"tasks/{testers[-1]['id']}",
                           "note": "the tester's checklist passed with no blocking finding"} if testers else
                          {"note": "no question for the person in this version"})})
        return self._settle(ctx, checks)

    def _show(self, ctx: StepCtx, drafts: list[dict], tester_id: str) -> list[str]:
        """Show every draft question whose wording this try's tester passed; returns the ids of those left unworded."""
        from pg.audit import append
        from pg.prescribe.recommend import record_tester_verdict

        conn, job_id = ctx.conn, ctx.job["id"]
        shown, unworded = 0, []
        for c in drafts:
            rec = conn.execute("""SELECT id::text FROM recommendations WHERE subject_type = 'question'
                                  AND subject_id = %s AND status = 'shown'""", (c["question_id"],)).fetchone()
            if rec is None:                      # never shown without a code-confirmed recommendation (W13)
                unworded.append(c["question_id"])
                continue
            record_tester_verdict(conn, rec[0], tester_task=tester_id, finding_kinds=[])
            conn.execute("UPDATE questions SET status = 'open' WHERE id = %s AND status = 'draft'", (c["question_id"],))
            shown += 1
        append(conn, actor_kind="code", channel="code", action="questions.shown", outcome="ok", job_id=job_id,
               client_id=ctx.job["client_id"], task_id=tester_id,
               reason=f"{shown} question(s) shown to the person; after {timeout_minutes(ctx)} minutes the safe option "
                      "is used and marked as an assumption")
        return unworded

    @staticmethod
    def _asked(conn, job_id: str, status: str) -> list[tuple[str, str]]:
        """Questions this step showed (their recommendation came from a questions_write task), in a status."""
        return [(r[0], r[1].strip()) for r in conn.execute(
            """SELECT q.id::text, q.conservative_option FROM questions q
               JOIN recommendations r ON r.subject_type = 'question' AND r.subject_id = q.id AND r.status = 'shown'
               JOIN tasks t ON t.id = r.created_by_task AND t.kind = 'questions_write'
               WHERE q.job_id = %s AND q.status = %s ORDER BY q.ordinal""", (job_id, status)).fetchall()]

    def _settle(self, ctx: StepCtx, checks: list[dict]) -> GateResult:
        conn, job_id = ctx.conn, ctx.job["id"]
        limit = timeout_minutes(ctx)
        waiting = self._asked(conn, job_id, "open")
        timed_out = 0
        if waiting:
            shown_at = conn.execute("""SELECT max(at) FROM audit_events WHERE job_id = %s
                                       AND action = 'questions.shown'""", (job_id,)).fetchone()[0]
            if shown_at is None or (now() - shown_at).total_seconds() < limit * 60:
                return GateResult.waiting_person(
                    f"{len(waiting)} question(s) wait for the person; after {limit} minutes the safe option is used "
                    "and marked as an assumption")
            for qid, conservative in waiting:
                timed_out += self._time_out(ctx, qid, conservative, limit)
        answered = len(self._asked(conn, job_id, "answered"))
        assumed = len(self._asked(conn, job_id, "assumed"))
        checks.append({"check_id": "questions_settled", "pass": True,
                       "note": f"{answered} answered, {assumed} taken as an assumption "
                               f"({timed_out} of them after the {limit}-minute wait)"})
        return GateResult.passed(checks)

    @staticmethod
    def _time_out(ctx: StepCtx, qid: str, conservative: str, limit: int) -> int:
        """04 §11.3, item 42: the conservative option as an assumption (tag A), by no one, listed for sign-off."""
        from pg.audit import append

        conn = ctx.conn
        row = conn.execute("""UPDATE questions SET answer = 'assumption', status = 'assumed', answered_at = now()
                              WHERE id = %s AND status = 'open' RETURNING client_id""", (qid,)).fetchone()
        if row is None:
            return 0
        conn.execute("""INSERT INTO question_answers (question_id, client_id, answer, answered_by, via)
                        VALUES (%s, %s, 'assumption', NULL, 'timeout')""", (qid, row[0]))
        conn.execute("""UPDATE recommendations SET decided_option_id = 'assumption', followed = false,
                               override_reason_enc = %s, decided_at = now()
                        WHERE subject_type = 'question' AND subject_id = %s AND status = 'shown'
                          AND decided_option_id IS NULL""", (TIMEOUT_REASON, qid))
        append(conn, actor_kind="code", channel="code", action="question.timeout", outcome="ok",
               job_id=ctx.job["id"], client_id=ctx.job["client_id"],
               reason=f"question {qid}: no answer after {limit} minutes; conservative option {conservative} applied "
                      "as an assumption, dependent figures tag A, listed for sign-off")
        return 1
