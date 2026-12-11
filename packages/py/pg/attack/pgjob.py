"""The bridge from pg.attack (written on the file-based Diagnose job store) to the Postgres world of the job engine.

    job = PgJob(conn, job_id)               # the job's current locked version, or PgJob(conn, job_id, efm_version)
    ledger.start(job); ledger.gate(job)     # pg.attack's own logic, unchanged
    job.sync_issues(); job.flush()          # the ledger's rows into `issues`; the ledger documents into storage

PgJob has the methods pg.attack expects of a job store, backed by Tivor's own records:

    accepted_analysis()   the accepted step-10 `analyse` submission of this version (pg.analysis.step10_data); the
                          package builder takes only its findings, recommendations and storyline (allow-list)
    locked_model()        the step-8 model of this version, re-verified against its locked fingerprint, seen through
                          pg.diagnose.locked_view.LockedView (the interface pg.attack's checks use)
    sql_values(model)     RC-2's SQL-engine values: step 8's record that the two independent engines matched exactly
                          (efm_versions.engines_equal); without that record no value counts as reproduced
    verify_known / verify_replay   attacker and analyst queries in `verify_queries` (pg_verify stores them per task);
                          a replay re-runs the stored query through pg.efm.verify and compares the result fingerprint;
                          a query that cannot be re-run is not reproduced (never assumed)
    files() / record_schema() / header() / facts()   the files list with its Not received line, the record schema,
                          the problem sentence and the active client facts: the same lists step 10 served
    load / save / state / save_state   the ledger's own documents (issue ledger, packages, revisions, round state),
                          under storage key jobs/<job>/attack/v<version>/…, buffered until flush(); a refused
                          submission therefore leaves nothing behind (the engine counts the failed try, 04 §2.4)

Issues live in the `issues` table (02 DDL): status, severity, kind, finding_kind, text and round mirror the ledger;
the ledger's own id (ISS-<round>-<S|C|K>-<n>, served to the analyst) and the claim are kept in `figure_refs` as
`ledger:<id>` and `claim:<claim_id>` (default, owner can change: the table has no columns for them). No path here
sets `judged`: that is pg_issue_judge (a named person); `apply_judgments` only carries the person's recorded
decision into the ledger.
"""

from __future__ import annotations

import copy
import json
from typing import Any

from pg.analysis import step10_data as D
from pg.audit import append
from pg.core.errors import TivorError
from pg.diagnose.scope import GateError
from pg.storage import get_bytes, put_bytes

ATTACK_STEP = 11
NO_REASON = "followed our recommendation (no reason given)"


class PgJob:
    def __init__(self, conn, job_id: str, efm_version: int | None = None) -> None:
        row = conn.execute("""SELECT j.client_id::text, m.version FROM jobs j
                              LEFT JOIN efm_versions m ON m.id = j.current_efm_id WHERE j.id = %s""",
                           (job_id,)).fetchone()
        if row is None:
            raise TivorError("not_found", "NOT_FOUND", "That job was not found.", "Check the job id.")
        self.conn, self.id, self.client_id = conn, str(job_id), row[0]
        self.version: int | None = efm_version if efm_version is not None else row[1]
        self.current_version: int | None = row[1]
        self._docs: dict[str, Any] = {}
        self._dirty: set[str] = set()
        self._model = None
        self._aliases: dict[str, str] | None = None
        self._display_defs: dict[str, dict] | None = None

    # --- the job-store interface pg.attack uses -------------------------------------------------------------------
    def aliases(self) -> dict[str, str]:
        """party_key -> the alias step 7 stored (D155): what AI work in steps 9 to 12 prints for a party."""
        if self._aliases is None:
            from pg.efm.verify import job_dir_of
            from pg.render.load import alias_map

            self._aliases = alias_map(self.conn, self.id, self.client_id, job_dir_of(self.conn, self.id))
        return self._aliases

    def _key(self, path: str) -> str:
        return f"jobs/{self.id}/attack/v{self.version}/{path}"

    def load(self, path: str, default: Any = None) -> Any:
        if path not in self._docs:
            try:
                self._docs[path] = json.loads(get_bytes(self._key(path)))
            except (OSError, KeyError, ValueError):
                return copy.deepcopy(default)
        return copy.deepcopy(self._docs[path])

    def save(self, path: str, data: Any) -> None:
        self._docs[path] = copy.deepcopy(data)
        self._dirty.add(path)

    def state(self) -> dict:
        return self.load("state.json", {"steps": {}})

    def save_state(self, st: dict) -> None:
        self.save("state.json", st)

    def flush(self) -> None:
        for path in sorted(self._dirty):
            put_bytes(self._key(path), json.dumps(self._docs[path], sort_keys=True, ensure_ascii=False).encode())
        self._dirty.clear()

    def audit(self, event: str, **fields: Any) -> None:
        append(self.conn, actor_kind="code", channel="code", action=f"attack.{event}", outcome="ok", job_id=self.id,
               client_id=self.client_id, reason=json.dumps(fields, sort_keys=True, default=str)[:500])

    def accepted_analysis(self) -> dict:
        tasks = [t for t in D.step10_tasks(self.conn, self.id, self.version, "analyse") if t.accepted]
        payload = D.accepted_payload(self.conn, tasks[-1].id) if tasks else None
        if payload is None:
            raise GateError([f"the step-10 analysis of version {self.version} is not accepted yet"],
                            "INPUTS_NOT_READY")
        sub = copy.deepcopy(payload)
        for rec in sub.get("recommendations") or []:          # analyst_tree names a metric proof as <id>@<period>;
            for e in (rec.get("recommendation") or {}).get("evidence") or []:   # pg.attack resolves m:<id>@<period>
                e["ref"] = metric_ref(e)
        model = self.locked_model()
        return {"submission": sub, "efm_sha256": model.efm["efm_sha256"], "efm_version": self.version,
                "task_id": tasks[-1].id, "code_findings": []}

    def locked_model(self):
        if self._model is None:
            from pg.analysis.input_gate import contract
            from pg.db.queries import analysis_input_gate as q
            from pg.diagnose.locked_view import LockedView

            rows = q.model_versions(self.conn, self.id, self.version)
            if len(rows) != 1:
                raise GateError([f"no locked model version {self.version}"], "INPUTS_NOT_READY")
            from pg.analysis.input_gate.evidence import _read as read_model   # step 8 stores it encrypted (S3)

            raw, error = read_model(rows[0]["r2_key"], self.conn, rows[0]["client_id"])
            if raw is None:
                raise GateError([f"the stored model file could not be read ({error})"], "INPUTS_NOT_READY")
            doc = contract.parse_strict(raw)
            sha = bytes(rows[0]["sha256"]).hex()
            if contract.model_sha256(doc) != sha:
                raise GateError(["the stored model no longer matches its locked fingerprint"], "MODEL_CHANGED")
            info = D.client_info(self.conn, self.id)
            doc = dict(doc, efm_sha256=sha, efm_version=self.version)
            self._model = LockedView(doc, country=info.country, fy_start_month=info.fy_start_month,
                      fy_week_end=info.fy_week_end)
            self._engines_equal = bool(rows[0]["engines_equal"])
        return self._model

    def sql_values(self, model) -> dict[str, str]:
        """Step 8 locks a version only when the Python and the independent DuckDB engine gave every figure exactly
        (N12; efm_versions.engines_equal). That record is RC-2's SQL value; without it nothing is reproduced.
        Default, owner can change: a live per-figure SQL re-run waits for step 8's stored SQL-engine output."""
        self.locked_model()
        if not self._engines_equal:
            return {}
        return {f"{m['id']}@{m['period']}": m["value"] for m in model.efm.get("metrics") or []
                if isinstance(m.get("value"), str)}

    def display_definition(self, mid: str) -> dict:
        """A metric's definition from the product registry (registry/metrics.yaml), for the display settings the
        AI-facing renderer uses (decimal places, sign). A real job never reads the Diagnose stream's own copy
        (owner decision 4 of 2026-12-01). A table row (`category_out[rent]`) or an unknown id gives {} (defaults)."""
        if "[" in mid:
            return {}
        if self._display_defs is None:
            import yaml

            from pg.analysis.input_gate import evidence

            rows = (yaml.safe_load(evidence.METRICS_REGISTRY.read_text(encoding="utf-8")) or {}).get("metrics") or []
            self._display_defs = {m["id"]: m for m in rows if isinstance(m, dict) and "id" in m}
        return dict(self._display_defs.get(mid) or {})

    def metric_definition(self, mid: str) -> dict:
        """The package's metric_definitions row from the product registry (registry/metrics.yaml, the file the
        analysis input gate reads); fields stay empty when the registry does not define them."""
        import yaml

        from pg.analysis.input_gate import evidence

        d: dict = {}
        try:
            rows = (yaml.safe_load(evidence.METRICS_REGISTRY.read_text(encoding="utf-8")) or {}).get("metrics") or []
            d = next((m for m in rows if isinstance(m, dict) and m.get("id") == mid), {})
        except OSError:
            pass
        return {"metric_id": mid, "display_name": d.get("display_name") or mid.replace("_", " "),
                "definition": d.get("definition"), "includes": d.get("includes"), "excludes": d.get("excludes")}

    def group(self, round_no: int) -> str:
        """tasks.independence_group of one round's step-11 work (each round has fresh tasks)."""
        return f"{self.id}/attack/v{self.version}/r{round_no}"

    def verify_known(self, task_kind: str, round_no: int) -> set[str]:
        return {r[0] for r in self.conn.execute(
            """SELECT q.id FROM verify_queries q JOIN tasks t ON t.id = q.task_id
               WHERE t.job_id = %s AND t.kind = %s AND t.independence_group = %s""",
            (self.id, task_kind, self.group(round_no))).fetchall()}

    def verify_replay(self, query_id: str) -> bool:
        row = self.conn.execute("""SELECT fn, args, result_sha256, efm_sha256, task_id::text FROM verify_queries
                                   WHERE id = %s AND job_id = %s""", (query_id, self.id)).fetchone()
        if row is None or row[3] is None or bytes(row[3]).hex() != self.locked_model().efm["efm_sha256"]:
            return False
        try:
            from pg.core import canonical
            from pg.efm.verify import JobModel, job_dir_of

            model = JobModel(job_dir_of(self.conn, self.id))
            if model.efm.get("efm_sha256") != self.locked_model().efm["efm_sha256"]:
                return False
            rows, _ = model.verifier(row[4], False).page(row[0], row[1] or {})
            return canonical.digest(rows) == bytes(row[2]).hex()
        except Exception:      # noqa: BLE001  a query code cannot re-run is not reproduced (never assumed)
            return False

    def files(self) -> dict:
        received = self.conn.execute(
            """SELECT id::text, kind_detected FROM files WHERE job_id = %s AND kind_detected IS NOT NULL
                 AND status <> ALL(%s) ORDER BY uploaded_at, id""", (self.id, list(D.UNREADABLE))).fetchall()
        return {"received": [{"file_id": f, "doc_type": k, "name": f"file {f[:8]}"} for f, k in received],
                "not_received": [dict(i, doc_type=i["item_id"]) for i in D.not_received(self.conn, self.id)]}

    def record_schema(self) -> dict:
        """The fields the job's locked records fill, per record type (step10_data.record_schema: the same truth
        step 10 served and checked against). Read once per PgJob."""
        if getattr(self, "_schema", None) is None:
            self._schema = D.record_schema(self.conn, self.id)
        return self._schema

    def header(self) -> dict:
        try:
            sentence = json.loads(get_bytes(f"jobs/{self.id}/scope.json")).get("problem_sentence")
        except (OSError, KeyError, ValueError):
            sentence = None
        if not sentence:
            row = self.conn.execute("SELECT problem_enc FROM jobs WHERE id = %s", (self.id,)).fetchone()
            sentence = bytes(row[0]).decode("utf-8", "replace") if row and row[0] else ""
        return {"owner_question": sentence}

    def facts(self) -> dict:
        rows = self.conn.execute("""SELECT fact_code, kind, subject FROM client_facts_current
                                    WHERE client_id = %s AND status = 'active' ORDER BY fact_code""",
                                 (self.client_id,)).fetchall()
        return {"facts": [{"fact_code": c, "kind": k, "subject": s} for c, k, s in rows]}

    # --- the Postgres side of the ledger ------------------------------------------------------------------------
    def round_task(self, kind: str, round_no: int) -> str | None:
        row = self.conn.execute(
            """SELECT id::text FROM tasks WHERE job_id = %s AND step_no = %s AND kind = %s
                 AND independence_group = %s ORDER BY (status = 'submitted') DESC, created_at DESC LIMIT 1""",
            (self.id, ATTACK_STEP, kind, self.group(round_no))).fetchone()
        return row[0] if row else None

    def sync_issues(self) -> None:
        """Every ledger row into `issues`. A row is inserted once its raising task exists (code's own RC issues are
        stored against the round's claim-checker task, default, owner can change: raised_by_task is NOT NULL).
        A status the person set (judged) is never overwritten here."""
        from pg.attack import ledger

        rows = ledger.issues(self)
        changed = False
        for i in rows:
            closed = i["status"] in ("fixed_verified", "caveat_printed")
            if not i.get("db_id"):
                if i["status"] == "judged":
                    continue
                task = i.get("task_id") or self.round_task(
                    "attack_claims" if i["raised_by"] == "code" else i["raised_by"], i["round"])
                if task is None:
                    continue
                refs = [f"ledger:{i['id']}", f"claim:{i['claim_id']}"] + ([f"check:{i['check']}"] if i.get("check")
                                                                          else [])
                i["db_id"] = str(self.conn.execute(
                    """INSERT INTO issues (job_id, client_id, raised_by_task, severity, kind, finding_kind, text_enc,
                                           figure_refs, round, status, closed_by_code, closed_at)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, CASE WHEN %s THEN now() END)
                       RETURNING id""",
                    (self.id, self.client_id, task, i["severity"], i["kind"], i["finding_kind"],
                     i["text"].encode("utf-8"), refs, i["round"], i["status"], bool(i["closed_by_code"]), closed)
                ).fetchone()[0])
                i["task_id"] = task
                changed = True
                continue
            if i["status"] == "judged":
                continue
            self.conn.execute(
                """UPDATE issues SET status = %s, severity = %s, closed_by_code = %s,
                                     closed_at = CASE WHEN %s THEN coalesce(closed_at, now()) END
                   WHERE id = %s AND status <> 'judged'""",
                (i["status"], i["severity"], bool(i["closed_by_code"]), closed, i["db_id"]))
        if changed:
            ledger._save_issues(self, rows)

    def apply_judgments(self) -> list[str]:
        """Carry each person's pg_issue_judge decision (human_decisions kind judge_issue) into the ledger, where
        ledger.judge applies it (withdraw / caveat effects, sign-off items). Returns problems for decisions the
        ledger cannot take yet (e.g. judged before the analyst's recommendation was in)."""
        from pg.attack import ledger

        problems = []
        if not ledger._step(self) or ledger._step(self)["status"] in ("passed", "escalated"):
            return problems
        for i in ledger.issues(self):
            if not i.get("db_id") or i["status"] == "judged":
                continue
            row = self.conn.execute("SELECT status FROM issues WHERE id = %s", (i["db_id"],)).fetchone()
            if row is None or row[0] != "judged":
                continue
            decision = self._decision(i["db_id"])
            if decision is None:
                problems.append(f"{i['id']}: judged, but the person's decision is not on record")
                continue
            choice, note, by = decision
            try:
                ledger.judge(self, i["id"], choice, by, note or NO_REASON)
            except GateError as err:
                problems.append(f"{i['id']}: " + "; ".join(err.problems))
        return problems

    def _decision(self, issue_db_id: str) -> tuple[str, str, str] | None:
        for payload, by in self.conn.execute(
                """SELECT payload_enc, decided_by::text FROM human_decisions WHERE job_id = %s AND kind = 'judge_issue'
                   ORDER BY decided_at DESC, id DESC""", (self.id,)).fetchall():
            try:
                p = json.loads(bytes(payload))
            except ValueError:
                continue
            if p.get("issue_id") == issue_db_id:
                return p.get("decision"), (p.get("note") or "").strip(), by
        return None

    def ledger_id(self, db_id: str) -> str | None:
        from pg.attack import ledger
        return next((i["id"] for i in ledger.issues(self) if i.get("db_id") == db_id), None)


def metric_ref(e: dict) -> str:
    """A proof item's reference as pg.attack resolves it: a metric `<id>@<period>` becomes `m:<id>@<period>`."""
    ref = e.get("ref")
    if e.get("kind") == "metric" and isinstance(ref, str) and "@" in ref and ":" not in ref.split("@", 1)[0]:
        return f"m:{ref}"
    return ref
