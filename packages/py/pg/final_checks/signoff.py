"""Sign-off list group 8 (04 §16): "Final-check tester flags not fixed", and every final check that did not run.

    items = signoff_group8(conn, job_id)     # [{"group": "final_checks", "text": ...}], [] when nothing to show

Read from step 13's latest passed gate record on the job (the checks it stored): a check with status `not_run`
(its input could not be made where the step ran) and a visual-tester flag the gate sent to the reviewer
(`for_reviewer`). Plain words, no internal ids beyond the check's name in 04 §15.
"""

from __future__ import annotations

FOR_REVIEWER = "for_reviewer"


def check_state(c: dict) -> str:
    """One check row's state, in either shape: dev's (`status`) or step 13's (`final_step.py`: `pass`, and
    `not_run: true` with `pass: null` for a check that could not run). A check with no result is never a pass."""
    if c.get("status"):
        return str(c["status"])
    if c.get("not_run") or c.get("pass") is None:
        return "not_run"
    return "passed" if c.get("pass") is True else "failed"


def why_not_run(c: dict) -> str:
    note = str(c.get("note") or "")
    return note[len("not run: "):] if note.lower().startswith("not run: ") else note


def open_checks(conn, job_id: str) -> list[dict]:
    """The checks of step 13's latest passed gate record that the reviewer must see: `not_run` and `for_reviewer`."""
    row = conn.execute(
        """SELECT g.checks FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
           WHERE s.job_id = %s AND s.step_no = 13 AND s.sub_step IS NULL AND s.file_id IS NULL
             AND s.area_key IS NULL AND g.passed AND g.gate_key IS NULL
           ORDER BY g.decided_at DESC LIMIT 1""", (job_id,)).fetchone()
    return [c for c in (row[0] if row else None) or [] if check_state(c) in ("not_run", FOR_REVIEWER)]


def signoff_group8(conn, job_id: str) -> list[dict]:
    items = []
    for c in open_checks(conn, job_id):
        if check_state(c) == "not_run":
            items.append({"group": "final_checks",
                          "text": f"Final check {c.get('check_id')} did not run: {why_not_run(c)}"})
        elif check_state(c) == FOR_REVIEWER:
            items.append({"group": "final_checks",
                          "text": f"The final visual check flagged something that was not fixed: {c.get('note')}"})
    return items
