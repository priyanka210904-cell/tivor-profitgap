"""Steps 6, 7 and 8 in the job engine (02 §9.3; harshan, step 3 of the MCP work, 2026-10-21).

    FreezeStep   step 6, the OLD STAND-IN, no longer registered: the engine runs services/orchestrator/freeze_step.py
                 (2026-10-29), which freezes step 5's stored readings into the same job folder steps 7-8a read
    LabelStep    step 7: posts the label votes and the label check to the queue, then gate G7
    ComputeStep  step 8: builds the locked model, posts the step-8 check to the queue, then gate G8

The engine owns the tries (04 §2.4: it counts them, retries and escalates); each step runs ONE try of the existing
step code (pg.labels.step7.run_step7, pg.efm.step8.run_step8) with a provider that reads the AI work from the queue
instead of the recorded answers. A try is deterministic, so every tick re-derives the same tasks; a task is found
again by the content hash of its input slice, so nothing is posted twice. While AI work is not in, the try stops
(`Pending`), its scratch folder is removed and the step waits; once everything is in, the try completes and is
written once, as the file runs write it.

Stand-ins until step 4 moves steps 6-8 into the database: the locked data, the label memory and the step outputs are
the files under `<data>/jobs/<job code>/` (pg.efm.verify.data_dir). Step 7's questions, recommendations, votes and
outputs are in the database and storage (step 4b, pg.labels.db); a person answers through pg_answer (and
human_decisions for a category, class or date not offered), and the try reads those rows. Label memory is the
label_memory rows (step 4d, pg.labels.memory_db); step 8's passed model is recorded in efm_versions (step 4c).
Step 6's own AI check (freeze_test, the 20-row trace) is not posted: the step-6 stand-in reads the file freeze, because
step 5's outputs (the extraction files the freeze locks) are not in the database yet.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pg.core import canonical
from pg.core.registry import as_int, settings
from pg.efm.verify import data_dir, job_dir_of, stored_log
from pg.labels import db as labels_db
from services.orchestrator.engine import GateResult, StepCtx
from services.orchestrator.queue import post_task
from services.orchestrator.queue.slices import add_slice

SCHEMA_OF = {"classify.v1": ("classify", "v1"), "classify.v2": ("classify", "v2"), "test_findings.v1": ("test_findings", "v1"),
             "recompute.v1": ("recompute", "v1"), "person.v1": ("person", "v1")}


class Pending(Exception):
    """AI work this try needs is not in yet."""


def _db_kind(kind: str) -> str:
    if kind.startswith("person_vote_"):     # part 4.6
        return "person_vote"
    return "label_vote" if kind.startswith("label_vote_") else kind


def find_task(conn, step: dict, kind: str, content: str) -> tuple[str, str] | None:
    """This try's task of `kind` whose first input is exactly `content` (by content hash): (task id, status).

    A cancelled task is not this try's work any more (a late file's re-freeze cancels the queued work of the steps
    after it, 04 §10.4 rule 4): it is never matched, so the try posts the task again instead of waiting for it."""
    row = conn.execute(
        """SELECT t.id::text, t.status::text FROM tasks t JOIN slices s ON s.id = t.input_slice_ids[1]
           WHERE t.job_step_id = %s AND t.kind = %s AND s.sha256 = %s AND t.created_at >= %s
             AND t.status <> 'cancelled'
           ORDER BY t.created_at DESC LIMIT 1""",
        (step["id"], kind, hashlib.sha256(content.encode("utf-8")).digest(), step["started_at"])).fetchone()
    return (row[0], row[1]) if row else None


def accepted(conn, task_id: str) -> tuple[str, dict] | None:
    """The accepted submission of a task: (work session id, payload), or None."""
    row = conn.execute(
        """SELECT s.payload_r2_key, l.work_session_id::text FROM submissions s JOIN leases l ON l.id = s.lease_id
           WHERE s.task_id = %s AND s.verdict = 'accepted' ORDER BY s.received_at DESC LIMIT 1""",
        (task_id,)).fetchone()
    if row is None:
        return None
    from pg.crypto import sealed
    return row[1], json.loads(sealed.get(conn, row[0]).decode("utf-8"))


def category_sheet() -> str:
    """The categories a label vote may pick (registry/labels.yaml; 04 §6.7 classify.v1). Code's own markers are left out."""
    from pg.labels.registry import load_labels
    lines = ["The categories you may choose from. Use the key on the left, or CANNOT_DETERMINE."]
    lines += [f"{key}: {c.label} (money {c.direction})" for key, c in load_labels().categories.items()
              if key not in ("unsorted_assumed", "unknown")]
    return chr(10).join(lines)


def label_test_guide() -> str:
    """The label check's sheet: the exact form code reads a finding's rule test in (pg.labels.tasks._RULE), and the
    categories it may name. (Kamalam, 7cddcae, 2026-11-10; lost in a merge and restored 2026-11-23 on category_sheet.)"""
    return chr(10).join([
        "A finding's rule, when you state one, is {statement, test}. The test must read exactly:",
        "  description contains 'BANK LOAN' => loan_principal_repaid",
        "one piece of text copied from the descriptions, in single quotes (no quote marks inside it), then => and one",
        "category key from the list below. Code applies the test to every record. Otherwise set rule to null.",
        "",
        category_sheet()])


class QueueProvider:
    """Step 7's provider over the queue (in place of pg.labels.tasks.ReplayProvider).

    `prepare(tasks)` (called by run_step7 before each AI point) posts the label votes itself, the three votes of a
    batch each listing the other two as sessions it must differ from (the claim rule reads only a task's own list),
    and collects the label check as a spec for the engine to post (`specs`). `submit(task)` returns the accepted
    submission, or raises Pending while the work is not in."""

    def __init__(self, conn, job_id: str, step: dict) -> None:
        self.conn, self.job_id, self.step = conn, job_id, step
        self.db: dict[str, str] = {}             # step-7 task id -> queue task id
        self.specs: list[dict] = []              # work for the engine to post (the label check)

    def _slice(self, task: dict, kind: str, route: str) -> str:
        return add_slice(self.conn, job_id=self.job_id, kind=kind, route=route, content=task["inputs"])

    def prepare(self, tasks: list[dict]) -> None:
        new_votes = []
        for t in tasks:
            found = find_task(self.conn, self.step, _db_kind(t["kind"]), t["inputs"])
            if found:
                self.db[t["task_id"]] = found[0]
                continue
            schema, version = SCHEMA_OF[t["schema_id"]]
            if t["kind"].startswith(("label_vote_", "person_vote_")):    # person_vote: part 4.6
                sid = self._slice(t, "party_list", "party_list")
                kind = _db_kind(t["kind"])
                inputs = [sid]
                if kind == "label_vote":                 # a vote picks a labels.yaml key, so it needs the list
                    inputs.append(add_slice(self.conn, job_id=self.job_id, kind="fact_sheet", route="fact_sheet",
                                            content=category_sheet()))
                self.db[t["task_id"]] = post_task(
                    self.conn, job_id=self.job_id, step_no=7, kind=kind, role_class="voter",
                    input_slice_ids=inputs, prompt_id=kind, prompt_version=t["prompt_version"],
                    schema_id=schema, schema_version=version, model_tier=t["model_tier"], priority=100,
                    independence_group=t["independence_group"], route_required=["party_list"])
                new_votes.append(t)
            else:                                 # the label check: the engine posts it (StepDef.followups)
                sid = self._slice(t, "records_of", "records_of")
                cats = add_slice(self.conn, job_id=self.job_id, kind="fact_sheet", route="fact_sheet",
                                 content=label_test_guide())  # the rule form code reads, and the labels.yaml keys
                self.specs.append({
                    "kind": "label_test", "role_class": "tester", "input_slice_ids": [sid, cats],
                    "prompt_id": "label_test", "prompt_version": t["prompt_version"], "schema_id": schema,
                    "schema_version": version, "model_tier": t["model_tier"], "priority": 100,
                    "independence_group": t["independence_group"], "route_required": ["records_of"],
                    "differ_session_from": [self.db[x] for x in t["differ_session_from"] if x in self.db]})
        for t in new_votes:                       # every vote of a batch differs from the other two
            others = [self.db[x] for x in t["differ_session_from"] if x in self.db]
            self.conn.execute("UPDATE tasks SET differ_session_from = %s::uuid[] WHERE id = %s",
                              (others, self.db[t["task_id"]]))
        if new_votes or self.specs:
            raise Pending()

    def submit(self, task: dict) -> tuple[str, dict]:
        found = find_task(self.conn, self.step, _db_kind(task["kind"]), task["inputs"])
        if found is None or found[1] != "submitted":
            raise Pending()
        self.db[task["task_id"]] = found[0]
        got = accepted(self.conn, found[0])
        if got is None:
            raise Pending()
        return got


def _checks(result: dict, evidence: str) -> list[dict]:
    """The gate's checks; a failed check carries step 8's plain reason (`why`), which the person's card shows."""
    why = " ".join(result.get("why") or [])
    return [{"check_id": k, "pass": bool(v), "evidence_key": evidence,
             "note": why if (why and not v) else "", **({"plain": True} if why and not v else {})}
            for k, v in sorted((result.get("checks") or {}).items())]


def write_coverage_evidence(conn, job_id: str, job_dir: Path) -> None:
    """The owner's decision on partial years, option B (2026-10-23): step 1's recorded covered period of each file
    (02 `files.period_from` / `period_to`) is the only coverage evidence step 8 uses; a file without one is unproven."""
    from pg.compute.coverage import write_evidence
    rows = conn.execute("""SELECT encode(sha256, 'hex'), period_from, period_to FROM files WHERE job_id = %s""",
                        (job_id,)).fetchall()
    write_evidence(job_dir, [(r[0], r[1], r[2]) for r in rows])


def _job_files(ctx: StepCtx) -> Path:
    return job_dir_of(ctx.conn, ctx.job["id"])


# ---------------------------------------------------------------- step 6 (stand-in)

class FreezeStep:
    """STAND-IN for step 6 (04 §3 step 6): passes when the job's files already hold a passed step-6 freeze (the file
    freeze the console and the samples run); otherwise the row waits and says why. Never passes by default."""
    key = "6"

    def make_tasks(self, ctx: StepCtx) -> list[dict]:
        return []

    def gate(self, ctx: StepCtx) -> GateResult:
        from pg.freeze import db as fact_db
        from pg.compute.inputs import latest_fact_store

        jd = _job_files(ctx)
        gate_file = jd / "step6" / "gate.json"
        if gate_file.exists() and canonical.read(gate_file).get("status") == "passed":
            # stand-in: the job's files name the job by its database code, as the model must (04 §10.3)
            code = ctx.conn.execute("SELECT code FROM jobs WHERE id = %s", (ctx.job["id"],)).fetchone()[0]
            job = canonical.read(jd / "job.json")
            if job.get("job_code") != code:
                canonical.write(jd / "job.json", dict(job, job_code=code))
            # step 4a: the locked data is recorded in the database and stored, encrypted (fact_store_versions)
            fs_id = fact_db.record(ctx.conn, ctx.job["id"], latest_fact_store(jd), trace_passed=True)
            return GateResult.passed([
                {"check_id": "file_freeze_passed", "pass": True, "evidence_key": "step6/gate.json",
                 "note": "stand-in: the freeze of the job's files passed"},
                {"check_id": "fact_store_recorded", "pass": True, "evidence_key": f"fact_store_versions/{fs_id}",
                 "note": "the locked data is recorded and stored, encrypted with the client's key"}])
        return GateResult.blocked("step 6 locks step 5's outputs, which are not in the database yet; the job's "
                                  "files hold no passed freeze")


# ---------------------------------------------------------------- step 7

class LabelStep:
    """Step 7 (04 §3 step 7, §9): one try of run_step7 with the queue provider. The engine counts the tries; a retry
    sends the names the tester found wrong back to a fresh vote, as the file runner does."""
    key = "7"

    def __init__(self) -> None:
        # (step id, attempt, started_at) -> (the person's answers hash, the completed try's result): while a question
        # waits for a person, the engine looks again every tick; the try runs again only when the answers changed
        self._done: dict[tuple, tuple[str, dict]] = {}

    def _try(self, ctx: StepCtx) -> tuple[dict | None, QueueProvider]:
        from pg.labels.memory_db import DbLabelMemory
        from pg.labels.step7 import run_step7

        jd = _job_files(ctx)
        step, attempt = ctx.step, ctx.step["attempt"]
        provider = QueueProvider(ctx.conn, ctx.job["id"], step)
        tag = f"E{str(step['id'])[:8]}"
        runs = jd / "step7" / "runs"
        send_back, previous = frozenset(), None
        prior = sorted(runs.glob(f"{tag}-A{attempt - 1}-R*")) if attempt > 1 else []
        if prior:                                 # 04 §3 step 7 "Retries": wrong names go back to a fresh vote
            last = canonical.read(prior[-1] / "try.json")
            previous = last["failing_set"]
            send_back = frozenset(last["sent_back"]) | frozenset((previous or {}).get("wrong_label_names", []))
        job = canonical.read(jd / "job.json")
        # 04 §3.18 label_by_hand (owner 2026-10-27): every name a person chose to label by hand on this step's cards
        by_hand = frozenset(n for (payload,) in ctx.conn.execute(
            "SELECT payload_enc FROM human_decisions WHERE job_step_id = %s AND kind = 'label_by_hand'", (step["id"],))
            for n in json.loads(bytes(payload)).get("names", []))
        # step 4b: the person's answers are rows (pg_answer, human_decisions); the timeout counts from the first ask
        answers, first = labels_db.read_answers(ctx.conn, ctx.job["id"])
        limit = int(settings()["questions_timeout_minutes"])
        elapsed = first is not None and (datetime.now(timezone.utc) - datetime.fromisoformat(first)).total_seconds() \
            >= limit * 60
        key = (str(step["id"]), attempt, str(step["started_at"]))
        # 04 §8: the client's fact file is checked before labelling; a fact added since the last try counts as a change
        from pg.facts import write_job_facts
        facts = write_job_facts(ctx.conn, ctx.job["client_id"], jd / "facts.json")
        answers_hash = canonical.digest({"answers": answers, "elapsed": elapsed, "by_hand": sorted(by_hand),
                                         "facts": facts})
        if key in self._done and self._done[key][0] == answers_hash:
            return self._done[key][1], provider          # nothing changed since this try last completed
        # step 4d: label memory is the job's client's rows and the cross-client rows (label_memory, item 61)
        memory = DbLabelMemory(ctx.conn, ctx.job["client_id"], as_int(settings()["labels"]["memory_min_clients"]))
        scratch = runs / f"{tag}-A{attempt}.tmp"
        shutil.rmtree(scratch, ignore_errors=True)
        try:
            result = run_step7(jd, job=job, facts=facts,
                               memory=memory, provider=provider, answers=answers, timeout_elapsed=elapsed,
                               attempt=attempt, send_back=send_back, previous_failing=previous, try_dir=scratch,
                               by_hand=by_hand, max_tries=step["max_attempts"])
        except Pending:
            shutil.rmtree(scratch, ignore_errors=True)
            return None, provider
        n = len(list(runs.glob(f"{tag}-A{attempt}-R*"))) + 1
        done_dir = runs / f"{tag}-A{attempt}-R{n:02d}"
        scratch.rename(done_dir)                                   # a completed try is kept, never rewritten
        self._record(ctx, jd, done_dir, provider)
        self._done[key] = (answers_hash, result)
        return result, provider

    @staticmethod
    def _record(ctx: StepCtx, jd: Path, done_dir: Path, provider: QueueProvider) -> None:
        """Step 4b: the completed try's questions, timeouts, votes and files go to the database and storage."""
        if (done_dir / "questions.json").exists():          # a try that stopped early (data changed) asks nothing
            questions = canonical.read(done_dir / "questions.json")
            names = {n["party_key"]: n["name_as_printed"] for n in canonical.read(done_dir / "names.json")}
            fork_of = labels_db.record_questions(ctx.conn, ctx.job["id"], questions, names,
                                                 asked_at=datetime.now(timezone.utc).isoformat())
            labels_db.record_timeouts(ctx.conn, ctx.job["id"], questions, fork_of)
        if (done_dir / "label_votes.json").exists():
            labels_db.record_votes(ctx.conn, ctx.job["id"], done_dir, provider.db)
        if (done_dir / "names.json").exists():              # Task C: the pseudonym map of steps 9-13 (02 §5.4)
            labels_db.record_pseudonyms(ctx.conn, ctx.job["id"], done_dir)
        labels_db.record_outputs(ctx.conn, ctx.job["id"], done_dir)

    def make_tasks(self, ctx: StepCtx) -> list[dict]:
        return self._try(ctx)[1].specs

    def followups(self, ctx: StepCtx) -> list[dict]:
        return self._try(ctx)[1].specs

    def gate(self, ctx: StepCtx) -> GateResult:
        result, _ = self._try(ctx)
        if result is None:
            return GateResult.blocked("waiting for the label votes or the label check")
        if result["status"] == "passed":     # decision 19 (a): what this gate vouched for, kept in gate_results
            from pg.efm.trust import step7_checks
            g7 = canonical.read(_job_files(ctx) / "step7" / "gate.json")
            return GateResult.passed(_checks(result, "step7/gate.json")
                                     + step7_checks(g7["fact_store"], g7["labels_sha256"]))
        if result["status"] == "waiting_person":
            return GateResult.waiting_person("label questions are waiting for a person")
        return GateResult.failed(_checks(result, "step7/gate.json"))


# ---------------------------------------------------------------- step 8

class ComputeStep:
    """Step 8 (04 §3 step 8, §10): run_step8 with the step-8 check taken from the queue. One try (04 §2.4)."""
    key = "8"

    def _source(self, ctx: StepCtx, specs: list[dict], with_tester: bool = True):
        conn, step = ctx.conn, ctx.step

        def source(verify, task: dict) -> dict[str, Any]:
            if not with_tester:                           # part 1 of "Compute": the AI check runs once, at the end
                return {"pending": True}                  # of part 2, on the final model (owner, 2026-12-09)
            row = conn.execute(
                """SELECT id::text, status::text FROM tasks WHERE job_step_id = %s AND kind = 'compute_test'
                   AND created_at >= %s ORDER BY created_at DESC LIMIT 1""", (step["id"], step["started_at"])).fetchone()
            if row is None:
                content = json.dumps({"metrics_to_recompute": task["metrics_to_recompute"]}, sort_keys=True)
                sid = add_slice(conn, job_id=ctx.job["id"], kind="verify_api", route="verify_api", content=content)
                specs.append({"kind": "compute_test", "role_class": "tester", "input_slice_ids": [sid],
                              "prompt_id": "compute_test", "prompt_version": task["prompt_version"],
                              "schema_id": "recompute", "schema_version": "v1", "model_tier": task["model_tier"],
                              "priority": 100, "route_required": ["verify_api"]})
                return {"pending": True}
            got = accepted(conn, row[0]) if row[1] == "submitted" else None
            if got is None:
                return {"pending": True}
            verify.log = stored_log(conn, row[0])
            return {"submission": got[1], "served": [q["query_id"] for q in verify.log], "failed": []}
        return source

    def _run(self, ctx: StepCtx) -> tuple[dict, list[dict]]:
        from pg.efm.step8 import run_step8
        from pg.efm.trust import trusted_inputs
        from pg.facts import write_job_facts
        specs: list[dict] = []
        # facts.json again: a person's "go ahead without bank records" (decision E) is recorded after step 7 wrote it
        write_job_facts(ctx.conn, ctx.job["client_id"], _job_files(ctx) / "facts.json")
        write_coverage_evidence(ctx.conn, ctx.job["id"], _job_files(ctx))
        no_bank_answers_to_facts(ctx.conn, ctx.job["id"], _job_files(ctx))
        return run_step8(_job_files(ctx), tester_source=self._source(ctx, specs, with_tester=False),
                         trusted=trusted_inputs(ctx.conn, ctx.job["id"])), specs

    def make_tasks(self, ctx: StepCtx) -> list[dict]:
        return []                                         # code only; the AI check is part 2's (steps8a.py)

    def gate(self, ctx: StepCtx) -> GateResult:
        """Part 1 of "Compute" (steps 8 and 8a, owner 2026-12-09): both engines byte-equal, the X-tests and the
        model's hash. The compute tester, the required-figure questions and recording the model happen once, at the
        end of part 2, on the final model (with the accepted matches, or this same version when there are none)."""
        result, _ = self._run(ctx)
        if result["status"] == "waiting_ai":             # every check but the tester's: part 1 is done
            code = {k: v for k, v in (result.get("checks") or {}).items() if not k.startswith("tester_")}
            if all(code.values()):
                return GateResult.passed(_checks({"checks": code}, "step8/gate.json") + [
                    {"check_id": "tester_at_end", "pass": True, "evidence_key": "step8/gate.json",
                     "note": f"model version {result['efm_version']} built; the AI check of the headline figures "
                             "runs once on the final model, at the end of match review"}])
            result = dict(result, status="escalated")
        if result["status"] == "passed":
            # Phase B (2026-11-19): step 10 needs the required figures (S09); ask about each missing one here, before
            # the model is recorded, instead of finding out two steps later
            state, note, _ = required_hold(ctx.conn, ctx.job, _job_files(ctx), result)
            if state == "waiting":
                return GateResult.waiting_person(note)
            if state == "send_back":
                return GateResult.failed(_checks(result, "step8/gate.json") + [
                    {"check_id": "required_figures", "pass": False, "evidence_key": "step8/efm", "note": note}])
            efm_id = self._record(ctx, result)
            return GateResult.passed(_checks(result, "step8/gate.json") + [
                {"check_id": "model_recorded", "pass": True, "evidence_key": f"efm_versions/{efm_id}",
                 "note": "the locked model is recorded and stored, encrypted with the client's key"},
                {"check_id": "required_figures", "pass": True, "evidence_key": "step8/signoff_items.json",
                 "note": note}])
        if result["status"] == "escalated" and result.get("checks", {}).get("engines_byte_equal", True):
            held = no_bank_hold(ctx.conn, ctx.job["id"], _job_files(ctx), result)
            if held:
                return GateResult.waiting_person(held)
        return GateResult.failed(_checks(result, "step8/gate.json"))

    @staticmethod
    def _record(ctx: StepCtx, result: dict) -> str:
        """Step 4c: the passed model version goes to efm_versions and storage; the step row and the job name it."""
        from pg.efm import db as efm_db
        out = _job_files(ctx) / "step8"
        ev = canonical.read(out / "evidence.json")
        efm_id = efm_db.record(ctx.conn, ctx.job["id"], out / "efm" / f"v{result['efm_version']}",
                               engine_py_sha=ev["engine_py_sha256"], engine_sql_sha=ev["engine_sql_sha256"],
                               engines_equal=bool(ev["engines_equal"]),
                               xtests_passed=bool(result["checks"]["all_blocking_xtests_pass"]))
        ctx.conn.execute("UPDATE job_steps SET efm_version = %s WHERE id = %s", (result["efm_version"], ctx.step["id"]))
        ctx.conn.execute("UPDATE jobs SET current_efm_id = %s WHERE id = %s", (efm_id, ctx.job["id"]))
        return efm_id


# ---------------------------------------------------------------- step 8: years with no bank records (decision E)
#
# Owner decision E (2026-10-20): a fiscal year with no bank records blocks X-01, X-02, X-04 and the cash X-05 and asks
# a person (pg.xtests.gap_question, subject `xtest:no_bank_records@<fy>`). Only a named person's "go ahead" turns those
# rows into not_measurable. The engine used to escalate such a try with only "report a bug" offered and the question
# never reached the job, so nobody could answer it. Now: a try whose only failures are those rows holds the step for a
# person (waiting_person) and shows the question; the person's answer C ("go ahead") becomes the job-scoped
# `question_answer` fact run_xtests reads. A (hold, the conservative option; also what "skip" means) keeps the step
# held: nothing ever goes ahead by itself. B (send back) ends the hold and the step escalates as before.

NO_BANK = "xtest:no_bank_records@"
_NO_BANK_ROWS = {"X-01", "X-02", "X-04", "X-05"}
_NO_BANK_CHECKS = {"x01_categories_equal_money_out", "x04_sources_equal_uses", "x05_closing_equals_next_opening",
                   "all_blocking_xtests_pass"}


def _no_bank_fork(subject: str) -> str:
    return f"8:X-01:{subject}"


def _no_bank_answers(conn, job_id: str) -> dict[str, tuple[str, str | None]]:
    """subject -> (latest answer, who answered; None = no person) for this job's no-bank-records questions."""
    rows = conn.execute(
        """SELECT DISTINCT ON (q.id) q.fork_key, a.answer, a.answered_by::text
             FROM questions q JOIN question_answers a ON a.question_id = q.id
            WHERE q.job_id = %s AND q.origin_step = 8 AND q.fork_key LIKE %s
            ORDER BY q.id, a.answered_at DESC, a.id DESC""", (job_id, _no_bank_fork(NO_BANK) + "%")).fetchall()
    return {fork.split(":", 2)[2]: (answer.strip(), by) for fork, answer, by in rows}


def no_bank_answers_to_facts(conn, job_id: str, job_dir: Path) -> None:
    """Every "go ahead" a named person gave on this job becomes a job-scoped `question_answer` fact in facts.json (the
    one run_xtests reads); a changed answer takes its fact away again. facts.json is rewritten only when it changes."""
    from pg.xtests import GO_AHEAD
    path = job_dir / "facts.json"
    facts = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    keep = [f for f in facts if f.get("origin") != "step8_answer"]
    for subject, (answer, by) in sorted(_no_bank_answers(conn, job_id).items()):
        if answer != "C" or not by:
            continue
        fid = "F8-" + hashlib.sha256(f"{job_id}:{subject}:{by}".encode()).hexdigest()[:10]
        keep.append({"fact_id": fid, "origin": "step8_answer", "job_id": job_id, "kind": "question_answer",
                     "subject": subject, "statement": "A named person chose to go ahead without this year's bank "
                                                      "records; its bank figures stay not measurable.",
                     "value": {"type": "enum", "v": GO_AHEAD}, "scope": {"periods": []},
                     "confidence": "worker_assumed", "status": "active", "recorded_by": by})
    if keep != facts:
        canonical.write(path, keep)


def _record_no_bank_questions(conn, job_id: str, rows: list[dict]) -> None:
    """Put each year's question on the job, open, once (pg_questions and the console list it; pg_answer answers it)."""
    from pg.crypto.envelope import encrypt_value
    from pg.crypto.keys import client_dek
    client_id = str(conn.execute("SELECT client_id FROM jobs WHERE id = %s", (job_id,)).fetchone()[0])
    dek, _ = client_dek(conn, client_id)
    for ordinal, row in enumerate(rows, start=1):
        q = row["question"]
        fork = _no_bank_fork(q["subject"])
        if conn.execute("SELECT 1 FROM questions WHERE job_id = %s AND fork_key = %s", (job_id, fork)).fetchone():
            continue
        qid = str(uuid.uuid4())
        year = q["subject"][len(NO_BANK):]
        text = f"{q['text_tpl']} ({year})"
        conn.execute(
            """INSERT INTO questions (id, job_id, client_id, fork_key, kind, origin_step, ordinal, text_enc,
                                      conservative_option, status)
               VALUES (%s, %s, %s, %s, %s, 8, %s, %s, %s, 'open')""",
            (qid, job_id, client_id, fork, q.get("kind", "gap"), ordinal,
             encrypt_value(dek, text.encode("utf-8"), table="questions", column="text_enc", row_id=qid),
             q["conservative_option"]))
        for o in q["options"]:
            conn.execute(
                """INSERT INTO question_options (question_id, client_id, option_key, label_enc, effect_ref,
                                                 effect_none_reason, recommended) VALUES (%s, %s, %s, %s, NULL, %s, false)""",
                (qid, client_id, o["id"],
                 encrypt_value(dek, o["label"].encode("utf-8"), table="question_options", column="label_enc",
                               row_id=f"{qid}:{o['id']}"),
                 o.get("effect_none_reason") or "no_figure_yet"))


def no_bank_hold(conn, job_id: str, job_dir: Path, result: dict) -> str | None:
    """When a step-8 try failed ONLY because of years with no bank records, put their questions on the job and return
    the waiting note; otherwise None (the step escalates as before). Never passes anything."""
    if any(not ok and k not in _NO_BANK_CHECKS for k, ok in (result.get("checks") or {}).items()):
        return None
    out = job_dir / "step8"
    asked = [x for x in canonical.read(out / "xtest_questions.json")
             if str((x.get("question") or {}).get("subject", "")).startswith(NO_BANK)]
    years = {x["question"]["subject"][len(NO_BANK):] for x in asked}
    if not years:
        return None
    failing = [x for x in canonical.read(out / "evidence.json")["xtests"] if x["type"] == "block" and x["result"] == "fail"]

    def covered(x: dict) -> bool:
        if x["id"] not in _NO_BANK_ROWS or x["detail"].get("ledger"):    # a per-ledger X-05 is not a cash gap
            return False
        return x["period"] == "ALL" or any(p in years for p in x["period"].split("->"))
    if not failing or not all(covered(x) for x in failing):
        return None
    answers = _no_bank_answers(conn, job_id)
    if any(answers.get(x["question"]["subject"], ("",))[0] == "B" for x in asked):
        return None                                   # a person chose "send it back": the step escalates
    _record_no_bank_questions(conn, job_id, asked)
    return ("no bank records cover " + ", ".join(sorted(years)) + ": a person decides whether to go ahead without "
            "them (their bank figures then stay not measurable)")


# ---------------------------------------------------------------- step 8: required figures step 10 needs (Phase B)
#
# Step 10's input check (S09) needs sales, and any figure the model declares required, in every full fiscal year. A
# figure that is not measurable used to pass step 8 and stop the job at step 10. Now step 8 asks a person about each
# one before it records the model, with the model's own reason (C7 #28: not measurable, shown with its reason):
#   A  hold: wait for better records (the conservative option; also what "skip" means). Nothing goes ahead by itself.
#   B  send it back: the step fails and escalates, so the files can be read again (e.g. a new reading rule).
#   C  go ahead: the figure stays not measurable with its reason and is listed for sign-off; S09 accepts it.

REQUIRED_FORK = "8:S09:required_missing@"
_REASON_TEXT = {
    "no_printed_rate": "the sales register holds invoices in another currency and no exchange rate is printed or "
                       "written in the file for them",
    "source_missing": "no record that covers this period was sent",
}
_REQUIRED_OPTIONS = (("A", "Hold the job until better records are sent"),
                     ("B", "Send it back so the files are read again"),
                     ("C", "Go ahead without it: it stays not measurable, with its reason, and is listed for sign-off"))


def _required_answers(conn, job_id: str) -> dict[str, tuple[str, str | None]]:
    """"<metric>@<period>" -> (latest answer, who answered; None = no person)."""
    rows = conn.execute(
        """SELECT DISTINCT ON (q.id) q.fork_key, a.answer, a.answered_by::text
             FROM questions q JOIN question_answers a ON a.question_id = q.id
            WHERE q.job_id = %s AND q.origin_step = 8 AND q.fork_key LIKE %s
            ORDER BY q.id, a.answered_at DESC, a.id DESC""", (job_id, REQUIRED_FORK + "%")).fetchall()
    return {fork[len(REQUIRED_FORK):]: (str(answer).strip(), by) for fork, answer, by in rows}


def _record_required_questions(conn, job_id: str, items: list[dict]) -> None:
    """Each missing required figure's question on the job, open, once (pg_questions lists it; pg_answer answers it)."""
    from pg.crypto.envelope import encrypt_value
    from pg.crypto.keys import client_dek
    client_id = str(conn.execute("SELECT client_id FROM jobs WHERE id = %s", (job_id,)).fetchone()[0])
    dek, _ = client_dek(conn, client_id)
    for ordinal, it in enumerate(items, start=1):
        fork = REQUIRED_FORK + it["key"]
        if conn.execute("SELECT 1 FROM questions WHERE job_id = %s AND fork_key = %s", (job_id, fork)).fetchone():
            continue
        qid = str(uuid.uuid4())
        text = f"{it['name']} has no figure for {it['period']}: {it['why']}. The analysis needs it. What should we do?"
        conn.execute(
            """INSERT INTO questions (id, job_id, client_id, fork_key, kind, origin_step, ordinal, text_enc,
                                      conservative_option, status)
               VALUES (%s, %s, %s, %s, 'gap', 8, %s, %s, 'A', 'open')""",
            (qid, job_id, client_id, fork, ordinal,
             encrypt_value(dek, text.encode("utf-8"), table="questions", column="text_enc", row_id=qid)))
        for key, label in _REQUIRED_OPTIONS:
            conn.execute(
                """INSERT INTO question_options (question_id, client_id, option_key, label_enc, effect_ref,
                                                 effect_none_reason, recommended) VALUES (%s, %s, %s, %s, NULL, %s, false)""",
                (qid, client_id, key,
                 encrypt_value(dek, label.encode("utf-8"), table="question_options", column="label_enc",
                               row_id=f"{qid}:{key}"), "no_figure_yet"))


def required_decision(conn, job_id: str, client_id: str, doc: dict) -> tuple[str, str, list[dict]]:
    """("pass" | "waiting" | "send_back", note, items) for one locked model file: each required figure with no value
    and the latest person's answer about it. "waiting" records the open questions (once each). Never passes a missing
    figure by itself: each one needs a named person's "go ahead" (C). Step 8 asks before it records the model; step 10
    asks the same questions (same fork keys) for a model recorded before step 8 asked (2026-11-20)."""
    from pg.analysis.input_gate.checks import missing_required
    country, fy_start, week_end = conn.execute(
        "SELECT country::text, fy_start_month, fy_week_end FROM clients WHERE id = %s", (client_id,)).fetchone()
    missing = missing_required(doc, country=country, fy_start_month=fy_start, fy_week_end=week_end)
    if not missing:
        return "pass", "every required figure has a value in every full fiscal year", []
    names = {m["id"]: (m.get("display_name") or m["id"], m.get("if_missing")) for m in doc["metrics"]}
    answers = _required_answers(conn, str(job_id))
    items = []
    for m in missing:
        key = f"{m['metric']}@{m['period']}"
        name, if_missing = names.get(m["metric"], (m["metric"], None))
        if m["reason"] == "source_missing" and if_missing:
            why = if_missing.rstrip(".")
            why = why[:1].lower() + why[1:]
        else:
            why = _REASON_TEXT.get(m["reason"], f"it is not measurable ({m['reason']})")
        items.append({"key": key, "name": name, "period": m["period"], "reason": m["reason"], "why": why,
                      "answer": answers.get(key, ("", None))})
    sent_back = [it["key"] for it in items if it["answer"][0] == "B" and it["answer"][1]]
    if sent_back:
        return "send_back", "a person chose to send the files back for: " + ", ".join(sent_back), items
    waiting = [it for it in items if not (it["answer"][0] == "C" and it["answer"][1])]
    if waiting:
        _record_required_questions(conn, str(job_id), waiting)
        return "waiting", ("required figures have no value: " + ", ".join(it["key"] for it in waiting) +
                           "; a person decides whether to hold, send the files back or go ahead without them"), items
    return "pass", ("required figures with no value, each gone ahead without by a named person: "
                    + ", ".join(it["key"] for it in items)), items


def list_gone_ahead(job_dir: Path, items: list[dict]) -> None:
    """The figures a named person went ahead without, on the sign-off list (step8/signoff_items.json)."""
    out = job_dir / "step8" / "signoff_items.json"
    listed = [x for x in (canonical.read(out) if out.exists() else []) if x.get("kind") != "required_figure_go_ahead"]
    listed += [{"kind": "required_figure_go_ahead", "metric": it["key"].split("@")[0], "period": it["period"],
                "reason": it["reason"], "text": f"{it['name']} has no figure for this period ({it['why']}). A named "
                                                "person chose to go ahead without it; it is not measurable."}
               for it in items]
    canonical.write(out, listed)


def required_hold(conn, job: dict, job_dir: Path, result: dict) -> tuple[str, str, list[str]]:
    """("pass" | "waiting" | "send_back", note, keys gone ahead without) for a passed step-8 try."""
    doc = canonical.read(job_dir / "step8" / "efm" / f"v{result['efm_version']}" / "efm.json")
    state, note, items = required_decision(conn, str(job["id"]), str(job["client_id"]), doc)
    if state != "pass" or not items:
        return state, note, []
    list_gone_ahead(job_dir, items)
    return "pass", note, [it["key"] for it in items]
