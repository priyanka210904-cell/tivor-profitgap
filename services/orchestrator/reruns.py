"""Steps 7, 8 and 8a run again after a late or changed answer (owner decision 9 (a), 2026-10-15: "yes, until sign-off:
the step runs again, new locked numbers are built, the change is listed for the reviewer"; CLAUDE.md §9.2 item 93).

The engine calls `after_changes` each tick. Each rule compares when things happened (the last passed gate of a step
row, the last answer a person gave) and makes one row run again (engine.rerun), then returns True:

    step 7    a person answered a step-7 question (pg_answer, or a category typed with pg_label_decide) after step
              7 last passed                                     -> step 7 runs again   (rerun_reason answers_applied)
    step 8    step 7 passed again after step 8 last passed     -> new locked numbers  (answers_applied)
    8a        the labels changed after 8a last passed and step 8 has built on them
                                                                -> 8a runs again on them (efm_changed): its earlier
                                                                   AI proposals are dropped; a person's decided
                                                                   matches stay and are checked again before step 10
                                                                   (services.orchestrator.answers)

Only steps 7, 8 and 8a (harshan's). Later steps that already ran are not marked stale here (item 93's general
machinery is not built). A matching answer that comes after step 10 opened sends step 10 and the steps after it
back and is applied before step 10 opens again (services.orchestrator.answers.reopen_for_late_answers).
"""

from __future__ import annotations

from datetime import datetime

from services.orchestrator.engine import DONE

STEP7_ANSWERED = """
    SELECT max(t) FROM (
        SELECT a.answered_at AS t FROM question_answers a JOIN questions q ON q.id = a.question_id
         WHERE q.job_id = %s AND q.origin_step = 7 AND a.answered_by IS NOT NULL
        UNION ALL
        SELECT decided_at FROM human_decisions WHERE job_id = %s AND kind IN ('decide_label', 'confirm_intake')
    ) x"""


def passed_at(conn, step: dict) -> datetime | None:
    row = conn.execute("SELECT max(decided_at) FROM gate_results WHERE job_step_id = %s AND passed",
                       (step["id"],)).fetchone()
    return row[0] if row else None


def after_changes(conn, job: dict, steps: dict) -> bool:
    from services.orchestrator.engine import rerun
    s7, s8, s8a = steps.get("7"), steps.get("8"), steps.get("8a")
    if s7 is None or s7["status"] not in DONE:
        return False
    t7 = passed_at(conn, s7)
    if t7 is None:
        return False
    answered = conn.execute(STEP7_ANSWERED, (job["id"], job["id"])).fetchone()[0]
    if answered is not None and answered > t7:
        rerun(conn, job, s7, "answers_applied")
        return True
    if s8 is None or s8["status"] not in DONE:
        return False
    t8 = passed_at(conn, s8)
    if t8 is not None and t7 > t8:
        rerun(conn, job, s8, "answers_applied")
        return True
    if s8a is None or s8a["status"] not in DONE or t8 is None:
        return False
    t8a = passed_at(conn, s8a)
    if t8a is not None and t7 > t8a and t8 > t7:
        rerun(conn, job, s8a, "efm_changed")
        return True
    return False
