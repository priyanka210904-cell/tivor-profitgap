"""Step 14 "Sign-off", as the job engine runs it (04 step 14, §16; 02 §7.4; 05 §6.6, §8; CLAUDE.md §9.2 items 22,
39, 41, 93; D-18, X-06). Register as STEP_DEFS["14"] = SignoffStep().

The worker is a person, so a try posts no AI work. On every tick while the row waits, the gate:

    1. checks that step 13 (final checks) passed on the job's current locked numbers; otherwise the row waits
       ("blocked") and says why. With no step-13 definition the engine never unlocks step 14 (its prerequisite
       stays "not built yet"), so nothing here is passed by default;
    2. builds the "Things to look at" list by code (pg.signoff.looklist: the 16 groups of 04 §16, the per-item
       recommendations from registry/escalation_rules.yaml and "Our recommendation for this job") and stores it with
       its hash in signoff_lists whenever it changed;
    3. passes only when an `approvals` row (decision approved, made since this try started) holds every check of
       pg.signoff.approval.verify: it names the current EFM hash and the current list hash; the reviewer is not the
       owner, holds Reviewer or Admin, meets approver_rule and did no worker, voter or resolver task; it was made on
       the web with password + one-time code (step_up_at); the tick box was ticked (when required); a reason is
       stored when the job's recommendation was a send-back; the KMS signature verifies; and no build check is still
       inside its wait (step 10b);
    4. otherwise waits for the person (`waiting_person`) with a plain note and the sign-off page link.

A send-back ("Send back with a note" on the web, or chat's pg_signoff_send_back) is an `approvals` row with decision
`sent_back` and the chosen step (5, 10 or 12). The web role may not write job_steps (02 §5.3), so `before_tick` (the
engine's step pre-pass) applies a web send-back on the engine connection: every row from the chosen step on that
already ran turns stale with reason `send_back` (services.orchestrator.rerun.mark_stale, item 93), this row included,
and the engine re-runs them in order; a send-back to step 5 re-freezes when step 5 passes again (items 39, 93), since
step 6 onward is stale too. Chat's send-back marks the rows itself (pg.outputs.actions.send_back_apply); the pre-pass
then finds this row already stale and does nothing.

There is no approve tool for an AI: approval is recorded only by the web route signoff.approve
(services/api/routes/jobs.py), after the password and code are checked on that request.
"""

from __future__ import annotations

from pg.signoff import approval as A
from pg.signoff import looklist
from services.orchestrator.engine import DONE, GateResult, StepCtx, _efm_now, _steps

LINK = "{app}/jobs/{job_id}/signoff"
NO_FINAL_CHECKS = "The final checks (step 13) have not passed, so sign-off cannot start."
NO_MODEL = "This job has no locked numbers, so there is nothing to sign off."
OLD_MODEL = ("The final checks ran on an older version of the locked numbers; they must run again before sign-off.")


def signoff_link(job_id: str) -> str:
    from pg.outputs.delivery import app_url
    return LINK.format(app=app_url(), job_id=job_id)


def pending_send_back(conn, job_id: str, step: dict) -> dict | None:
    """The newest send-back made since this row's try started and not yet applied (the row still waits)."""
    if step.get("status") not in ("waiting_person", "working") or step.get("started_at") is None:
        return None
    row = conn.execute(
        """SELECT id::text, back_to_step FROM approvals WHERE job_id = %s AND decision = 'sent_back'
             AND created_at >= %s ORDER BY created_at DESC, id DESC LIMIT 1""",
        (job_id, step["started_at"])).fetchone()
    return None if row is None else {"id": row[0], "back_to_step": int(row[1])}


class SignoffStep:
    key = "14"

    def make_tasks(self, ctx: StepCtx) -> list[dict]:
        return []                                   # the reviewer is a person: no AI work (D-18)

    def before_tick(self, conn, job: dict, steps: dict) -> bool:
        """Apply a web send-back (see the module text). True when rows changed."""
        step = steps.get(self.key)
        if step is None:
            return False
        back = pending_send_back(conn, job["id"], step)
        if back is None:
            return False
        from pg.audit import append
        from services.orchestrator.rerun import mark_stale

        marked = mark_stale(conn, job["id"], from_step=str(back["back_to_step"]), reason="send_back")
        append(conn, actor_kind="code", channel="code", action="signoff.sendBack.applied", outcome="ok",
               job_id=job["id"], client_id=job["client_id"],
               reason=f"sent back to step {back['back_to_step']}: {len(marked)} step row(s) run again")
        return bool(marked)

    def gate(self, ctx: StepCtx) -> GateResult:
        conn, job_id = ctx.conn, ctx.job["id"]
        steps = _steps(conn, job_id)
        s13 = steps.get("13")
        if s13 is None or s13["status"] not in DONE:
            return GateResult.blocked(NO_FINAL_CHECKS)
        version = _efm_now(conn, job_id)
        if version is None or looklist.efm_sha256(conn, job_id) is None:
            return GateResult.blocked(NO_MODEL)
        if s13.get("efm_version") != version:
            return GateResult.blocked(OLD_MODEL)

        doc = looklist.build(conn, job_id)
        looklist.store(conn, job_id, doc)
        link = signoff_link(job_id)
        wait = A.build_check_wait(conn, job_id)
        job = dict(ctx.job, reviewer_id=str(conn.execute("SELECT reviewer_id FROM jobs WHERE id = %s",
                                                         (job_id,)).fetchone()[0]))
        found = A.latest_approval(conn, job_id, ctx.step.get("started_at"))
        if found is not None:
            checks = A.verify(conn, job, found, doc)
            checks.append({"check_id": "no_build_check_waiting", "pass": wait is None,
                           "note": wait or "no build check is still inside its wait"})
            if all(c["pass"] for c in checks):
                checks.append({"check_id": "look_list_stored", "pass": True,
                               "evidence_key": f"signoff_lists/{doc['look_list_sha256']}",
                               "note": f"{len(doc['items'])} thing(s) to look at; our recommendation: "
                                       f"{doc['recommendation']['text']}"})
                return GateResult.passed(checks)
            failing = ", ".join(c["check_id"].replace("_", " ") for c in checks if not c["pass"])
            return GateResult.waiting_person(
                f"An approval was recorded but it no longer holds ({failing}). A person other than the job owner must "
                f"approve again on the sign-off page: {link}")
        if wait:
            return GateResult.waiting_person(
                f"{wait} The reviewer can read everything meanwhile; approval opens when the wait ends. Sign-off "
                f"page: {link}")
        rec = doc["recommendation"]
        return GateResult.waiting_person(
            f"Waiting for a person other than the job owner to approve on the sign-off page ({link}) with their "
            f"password and one-time code, or to send it back with a note. Our recommendation: {rec['text']}.")
