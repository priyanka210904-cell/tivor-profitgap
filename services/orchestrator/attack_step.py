"""Step 11 Attack (red team), as the job engine runs it (04 Step 11, §13; 02 §9.3). The logic is pg.attack's
(package allow-list, issue ledger, rounds, gate G11), run on the job's Postgres world through pg.attack.pgjob.PgJob.

Once step 10 passed for the job's current locked version (an accepted `analyse` submission of that version):

    1. ledger.start builds round 1's claims package from the accepted analysis and the locked model (allow-list
       only: never the analyst's basis, notes, hypotheses or tree) and runs code's own attack (RC-1..RC-8);
    2. `attack_story` (redteam.v3) and `attack_claims` (redteam_claims.v3), testers, `judgment`, each in a fresh
       session that differs from both analysts' (another person preferred), served the package on route
       claims_package (the claim checker also verify_api); on a cross-vendor job they need the other AI (item 31);
    3. once both are in and an issue is open: `analyst_reply` (analyst_respond.v2), worker, in a fresh session;
    4. when every open blocking issue has a reply: ledger.next_round (rounds 2 and 3, fresh tasks, rebuilt package
       with the replies rendered); the same open set twice or blockers after round 3 escalate to a person;
    5. gate G11 = ledger.gate. Judgment issues wait for a person (pg_issue_judge; the decision is carried into the
       ledger by PgJob.apply_judgments): the step reports waiting_person and never passes on its own.

Submissions are checked by pg.attack.submit (handle_attack / handle_reply). Idempotent across ticks: work is posted
only when none of the current round is open. Work of an older version never counts: the ledger is per version.
"""

from __future__ import annotations

import json

import psycopg

from pg.analysis import step10_data as D
from pg.core.errors import TivorError
from pg.core.log import get_logger
from pg.diagnose.scope import GateError
from services.orchestrator.analyse_step import _current_version, _slices, blind_vendor
from services.orchestrator import retry_feedback
from services.orchestrator.engine import GateResult, StepCtx
from services.orchestrator.routes import ROUTES

log = get_logger(__name__)

NO_MODEL = "No locked model yet: step 8 has not built one, so the attack cannot start."
STORY = dict(kind="attack_story", role_class="tester", prompt_id="attack_story", prompt_version="v3",
             schema_id="redteam", schema_version="v3", model_tier="judgment", priority=200)
CLAIMS = dict(kind="attack_claims", role_class="tester", prompt_id="attack_claims", prompt_version="v3",
              schema_id="redteam_claims", schema_version="v3", model_tier="judgment", priority=200)   # v3: D116
REPLY = dict(kind="analyst_reply", role_class="worker", prompt_id="analyst_reply", prompt_version="v2",
             schema_id="analyst_respond", schema_version="v2", model_tier="judgment", priority=200)
SPECS = {"attack_story": (STORY, "11"), "attack_claims": (CLAIMS, "11/claims")}
# The submit numeral scan reads every digit in prose as a typed number, ids included (J-2026-41D95A, 2026-12-02:
# attack_claims was refused for "F01", "X-13" and record ids written in its text). The id fields carry the links.
PROSE_RULE = ("Rule the server checks on submit (a breach loses the try): no digits anywhere in your text fields, "
              "ids included. Never write a claim, finding, check or record id (such as F-ids, X-ids or record ids) "
              "or any number in a sentence; put ids only in their own fields (claim_id, issue_id, query_ids, refs) "
              "and say 'this claim' or 'the finding on card payments' in the text. No number words either: never "
              "one, two, three ... ninety, hundred, thousand, lakh, crore, half, double, twice, triple, percent. "
              "Absence checks (story attack): the package's absence_claims list is complete. Give exactly one "
              "absence_checks entry per item in it, copying its claim_id and ref exactly (an nr: or schema: "
              "reference), and no entry for any other claim: the server refuses any other ref. When the files list "
              "shows the item was received after all, keep the same ref, answer true_per_files no, name the received "
              "file in the note and raise an absence_claim_false issue. If you think another claim says data is "
              "missing, raise it as an issue on that claim instead of adding an absence check.")
# J-2026-41D95A (2026-12-03): the brief asks the attacker to find absence claims itself, so two separate sessions
# added checks for claims outside the package list (refs X-04@FY25-26, files_list:received) and were refused
# BAD_SHAPE, which escalated step 11 twice. The code's rule (ledger.check_attack: the package list, nr:/schema: refs)
# is unchanged; it is now served to the attacker.
VERIFY_NOTE = ("pg_verify for this task (read-only, SQL path; 20 rows a call, 200 calls): recompute {metric_id, "
               "period_id} | explain {metric_id, period_id} | records {filter, order, limit} | controls {file_id} | "
               "open_locator {file_id, locator} | sources_uses {period_id} | change_breakdown {period_id}. Cite each query_id "
               "you rely on.")


def _analysis_ready(conn, job_id: str, version: int) -> bool:
    return any(t.accepted for t in D.step10_tasks(conn, job_id, version, "analyse"))


def _step11_tasks(conn, job_id: str, version: int) -> list[tuple[str, str, str, str]]:
    return conn.execute("""SELECT id::text, kind, status::text, coalesce(independence_group, '') FROM tasks
                           WHERE job_id = %s AND step_no = 11 AND efm_version = %s ORDER BY created_at, id""",
                        (job_id, version)).fetchall()


def g11(conn, job_id: str) -> dict:
    """Gate G11 as it stands for the job's current version (a view: nothing is saved)."""
    from pg.attack import ledger
    from pg.attack.pgjob import PgJob

    return ledger.gate(PgJob(conn, job_id))


class AttackStep:
    key = "11"

    # --- the work -----------------------------------------------------------------------------------------------
    def _attacker(self, ctx: StepCtx, job, kind: str, round_no: int, earlier: list[str]) -> dict:
        from pg.attack import package

        conn, job_id = ctx.conn, ctx.job["id"]
        spec, route_key = SPECS[kind]
        pkg = package.attacker_view(package.load(job, round_no))      # never another task's query ids
        inputs = _slices(conn, job_id, "claims_package", "claims_package",
                         json.dumps(pkg, sort_keys=True, ensure_ascii=False, indent=1))
        if kind == "attack_claims":
            ids = sorted({c for cl in pkg["claims"] for c in cl.get("cites", []) if c.startswith("m:")})
            inputs += _slices(conn, job_id, "verify_api", "verify_api",
                              "\n".join([VERIFY_NOTE, f"Locked model version {job.version}; figures the claims cite:"]
                                        + ids))
        inputs += _slices(conn, job_id, "fact_sheet", "fact_sheet", PROSE_RULE)
        pair = ROUTES[route_key]
        return dict(spec, input_slice_ids=inputs, independence_group=job.group(round_no), efm_version=job.version,
                    differ_session_from=earlier, prefer_other_person_from=earlier,
                    route_required=list(pair.required), route_forbidden=list(pair.forbidden),
                    vendor_required=blind_vendor(conn, job_id))

    def _reply(self, ctx: StepCtx, job, round_no: int, earlier: list[str]) -> dict:
        from pg.attack import ledger

        served = ledger.inputs(job, "analyst_reply")
        inputs = _slices(ctx.conn, ctx.job["id"], "claims_package", "claims_package",
                         json.dumps(served, sort_keys=True, ensure_ascii=False, indent=1))
        # an evidence reply must cite pg_verify query ids run by this task (ledger.submit_reply), so the reply is
        # served the verify route too, as the claim checker is (audit 2026-12-02: it was served the package only)
        ids = sorted({c for cl in (served.get("claims_package") or {}).get("claims", [])
                      for c in cl.get("cites", []) if c.startswith("m:")})
        inputs += _slices(ctx.conn, ctx.job["id"], "verify_api", "verify_api",
                          "\n".join([VERIFY_NOTE, f"Locked model version {job.version}; figures the claims cite:"]
                                    + ids))
        inputs += _slices(ctx.conn, ctx.job["id"], "fact_sheet", "fact_sheet", PROSE_RULE)
        back = retry_feedback.text(ctx.conn, ctx.step, "analyst_reply")
        if back:                                          # a retry is told what the last reply was refused for
            inputs += _slices(ctx.conn, ctx.job["id"], "fact_sheet", "fact_sheet", back)
        return dict(REPLY, input_slice_ids=inputs, independence_group=job.group(round_no), efm_version=job.version,
                    differ_session_from=earlier)

    def _next(self, ctx: StepCtx, job) -> list[dict]:
        from pg.attack import ledger

        conn, job_id = ctx.conn, ctx.job["id"]
        if not ledger._step(job):
            ledger.start(job)
        st = ledger._step(job)
        if st["status"] in ("escalated", "passed"):
            return []
        job.apply_judgments()
        rnd = st["round"]
        tasks = _step11_tasks(conn, job_id, job.version)
        if any(s in ("queued", "claimed") and g == job.group(rnd) for _, _, s, g in tasks):
            return []
        analysts = [t.id for t in D.step10_tasks(conn, job_id, job.version)]
        earlier = analysts + [i for i, _, _, _ in tasks]                  # fresh sessions, never an analyst's
        if st["status"] == "attacking":
            return [self._attacker(ctx, job, k, rnd, earlier) for k in ledger.ATTACKERS if k not in st["submitted"]]
        rows = ledger.issues(job)
        open_rows = [i for i in rows if i["status"] == "open"]
        replied_once = any(k == "analyst_reply" and g == job.group(rnd) for _, k, _, g in tasks)
        if any(i["severity"] in ledger.BLOCKING or i["kind"] == "judgment" for i in open_rows) or \
                (open_rows and not replied_once):
            return [self._reply(ctx, job, rnd, earlier)]
        # Only a blocking issue left open (handled above) or no blocking evidence issue at all holds the next round.
        # A minor issue the analyst left unanswered used to hold it too, so blocking replies waiting for round
        # confirmation never got it and G11 stayed blocked (audit 2026-12-02, J-2026-41D95A).
        if not ledger._blocking_open(rows):
            return []
        try:
            ledger.next_round(job)
        except GateError as err:
            log.info("step 11: no next round", extra={"job_id": job_id, "reason": err.code})
            return []
        nxt = ledger._step(job)["round"]
        return [self._attacker(ctx, job, k, nxt, earlier) for k in ledger.ATTACKERS]

    def make_tasks(self, ctx: StepCtx) -> list[dict]:
        from pg.attack.pgjob import PgJob

        version = _current_version(ctx.conn, ctx.job["id"])
        if version is None or not _analysis_ready(ctx.conn, ctx.job["id"], version):
            return []
        job = PgJob(ctx.conn, ctx.job["id"], version)
        try:
            with ctx.conn.transaction():             # a savepoint: half-built inputs never stay behind
                specs = self._next(ctx, job)
                job.sync_issues()
        except (psycopg.Error, OSError, TivorError, GateError) as exc:
            log.error("step 11 could not prepare the attack work",
                      extra={"job_id": ctx.job["id"], "efm_version": version, "error": type(exc).__name__,
                             "detail": str(exc)[:300]})
            return []
        job.flush()
        return specs

    def followups(self, ctx: StepCtx) -> list[dict]:
        """Called when none of this try's work is open: the next attackers, the analyst's reply or the next round."""
        return self.make_tasks(ctx)

    # --- the gate -----------------------------------------------------------------------------------------------
    def gate(self, ctx: StepCtx) -> GateResult:
        from pg.attack import ledger
        from pg.attack.pgjob import PgJob

        conn, job_id = ctx.conn, ctx.job["id"]
        version = _current_version(conn, job_id)
        if version is None:
            return GateResult.blocked(NO_MODEL)
        if not _analysis_ready(conn, job_id, version):
            return GateResult.blocked(f"Waiting for the accepted analysis of version {version} (step 10).")
        job = PgJob(conn, job_id, version)
        try:
            with conn.transaction():
                pending = job.apply_judgments()
                st = ledger._step(job)
                result = ledger.gate(job) if st else None
                job.sync_issues()
        except (psycopg.Error, OSError, TivorError, GateError) as exc:
            log.error("step 11 could not run gate G11", extra={"job_id": job_id, "error": type(exc).__name__})
            return GateResult.blocked("Gate G11 could not run. It will run again on the next pass.")
        job.flush()
        if result is None:
            return GateResult.blocked("The attack has not started yet.")
        if st["status"] == "escalated":       # the ledger's own limit (same open set twice / round 3) was reached
            return GateResult.bug([{"check_id": "g11", "pass": False, "note": st.get("escalation") or "escalated"}])
        if result["passed"]:
            counts = result["counts"]
            return GateResult.passed([
                {"check_id": "g11", "pass": True, "note": f"round {result['round']}: no blocking issue open or "
                 f"replied; {counts['fixed_verified']} fixed and verified by code, {counts['judged']} judged by a "
                 f"person, {result['minor_logged']} minor logged"},
                {"check_id": "attackers_submitted", "pass": True, "note": "both attackers of the latest round, with "
                 "every recommendation and all 12 K-1 patterns checked"},
                {"check_id": "code_checks", "pass": True, "note": "RC-1..RC-8 clean on the claims as they now stand"},
            ])
        rows = ledger.issues(job)
        waiting = [i["id"] for i in rows if i["kind"] == "judgment" and i["status"] == "replied"
                   and i["severity"] in ledger.BLOCKING]
        other = [p for p in result["problems"] if not any(p.startswith(w + " ") for w in waiting)]
        if waiting and not other:
            note = (f"{len(waiting)} judgment call{'s' if len(waiting) != 1 else ''} wait for a person "
                    f"(Judgment calls, pg_issue_judge): {', '.join(waiting)}")
            return GateResult.waiting_person(note + (f"; {'; '.join(pending)}" if pending else ""))
        return GateResult.blocked("; ".join(other + pending)[:900])
