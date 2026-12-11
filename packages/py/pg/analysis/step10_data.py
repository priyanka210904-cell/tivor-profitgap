"""What step 10 (Analyse) serves and checks against, read from Tivor's own records (04 §12, 03 §6.4; SCHEMAS
§11.2). One place, so the slices served to the analysts and the submit checks use the same lists.

    record_schema(conn, job_id)       # {record_type: [field, ...]} for the record types this job's files carry
    not_received(conn, job_id)        # [{item_id, what}]: the "Not received" line of the files list
    analysis_questions()              # the catalogue registry/analysis_questions.yaml, by id
    step10_tasks(conn, job_id, ...)   # step-10 analysis tasks of one locked model version, with their verdicts

Record schema: for the types the job's readable files were identified as (files.kind_detected), the fields that at
least one of the job's locked records of that type fills (`locked_fields`: the frozen records of the fact store the
newest locked model was built on). A field the type's 04 §6.2/§6.3 template has but every locked record leaves empty
is not carried, so "the registers carry no quantity" is a true absence (J-2026-F221E9, PROGRESS D125). Only a type
with no locked records yet (no fact store, or no file of that type in it) falls back to the template
(pg.recipes.grammar, the one list). Not received: until the step-0 checklist stores the
records it expected (no table holds that list yet), an item is a 04 §6.3 record type with no readable file in this
job, item id = the record type (PROGRESS.md, Deviations). Both are worked out again at submit time from the same
rows, so code checks an absence claim against exactly what was served.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from pg.recipes.grammar import COMMON_FIELDS, DOC_TYPE_FIELDS, SIGN_FIELDS

UNREADABLE = ("excluded", "cannot_read", "accepted_not_read")
SIGN_ANY = frozenset().union(*SIGN_FIELDS.values())
EXPORT_FACT_WORDS = ("export",)            # a client fact whose subject names exports marks an exporter


def _received_types(conn, job_id: str) -> list[str]:
    rows = conn.execute(
        """SELECT DISTINCT kind_detected FROM files WHERE job_id = %s AND kind_detected IS NOT NULL
             AND status <> ALL(%s)""", (job_id, list(UNREADABLE))).fetchall()
    return sorted(r[0] for r in rows)


# Columns of a frozen record that are bookkeeping, not fields read from the file (pg.freeze.store).
RECORD_META = frozenset({"record_id", "seq", "file_id", "locator_json", "printed_json", "flags_json",
                         "inventory_ids_json"})
_EMPTY_JSON = (None, "", [], {})


def blank(value) -> bool:
    """A value that holds nothing: None, text of only spaces, an empty list or object. A number (zero too) or a
    yes/no is a value. Exact and code-decided: this is what "every locked record leaves the field empty" means."""
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, tuple, dict)):
        return len(value) == 0
    return False


def _locked_store(job_dir: Path) -> Path | None:
    """The fact store the newest locked model was built on (step8/efm_versions.json `fact_store_id` fs-<n>:…), else
    the newest fact store; None when the job has no frozen records yet."""
    from pg.compute.inputs import latest_fact_store
    try:
        rows = json.loads((job_dir / "step8" / "efm_versions.json").read_text(encoding="utf-8"))
        m = re.match(r"fs-(\d+):", str(rows[-1].get("fact_store_id") or ""))
        if m and (job_dir / "step6" / "fact_store" / f"v{m.group(1)}" / "manifest.json").exists():
            return job_dir / "step6" / "fact_store" / f"v{m.group(1)}"
    except (OSError, ValueError, IndexError, AttributeError):
        pass
    try:
        store = latest_fact_store(job_dir)
    except FileNotFoundError:
        return None
    return store if (store / "manifest.json").exists() else None


def locked_fields(conn, job_id: str) -> dict[str, set[str]]:
    """{record_type: fields at least one locked record of that type fills}. A field counts when a record has a
    non-blank value in its column (a `<name>_json` column counts by its JSON), in one of its invoice lines
    (`lines` itself and the line fields qty, unit, rate, value, description), or as printed characters read for it
    (`printed`, `<name>#<n>` continuation keys count for `<name>`). {} when the job has no locked records yet."""
    from pg.efm.verify import job_dir_of
    from pg.freeze.store import read_records
    try:
        store = _locked_store(job_dir_of(conn, job_id))
    except Exception:          # noqa: BLE001  no job folder: no locked records (the template applies)
        return {}
    if store is None:
        return {}
    out: dict[str, set[str]] = {}
    manifest = json.loads((store / "manifest.json").read_text(encoding="utf-8"))
    for f in manifest.get("files", []):
        path = store / "records" / f"{f['file_id']}.parquet"
        if not path.exists():
            continue
        have = out.setdefault(f["doc_type"], set())
        for rec in read_records(path):
            for col, value in rec.items():
                if col in RECORD_META:
                    continue
                if col.endswith("_json"):
                    try:
                        value = json.loads(value) if isinstance(value, str) else value
                    except ValueError:
                        pass
                    col = col[:-5]
                if col == "lines" and isinstance(value, list):
                    for line in value:
                        have.update(k for k, v in (line or {}).items() if not blank(v))
                if not blank(value):
                    have.add(col)
            try:
                printed = json.loads(rec.get("printed_json") or "{}")
            except ValueError:
                printed = {}
            have.update(k.split("#", 1)[0] for k, v in printed.items() if not blank(v))
    return out


def record_schema(conn, job_id: str) -> dict[str, list[str]]:
    """{record_type: sorted fields} for every record type among the job's readable files: the fields its locked
    records fill (`locked_fields`), or the type's template while the job has no locked records of that type."""
    locked = locked_fields(conn, job_id)
    out = {}
    for t in _received_types(conn, job_id):
        if t in DOC_TYPE_FIELDS:
            out[t] = sorted(locked[t]) if t in locked else sorted(DOC_TYPE_FIELDS[t] | COMMON_FIELDS | SIGN_ANY)
    return out


def not_received(conn, job_id: str) -> list[dict[str, str]]:
    have = set(_received_types(conn, job_id))
    return [{"item_id": t, "what": f"{t.replace('_', ' ')} records"} for t in sorted(DOC_TYPE_FIELDS) if t not in have]


def schema_field_absent(schema: dict[str, list[str]], ref: str) -> tuple[bool, str]:
    """For `schema:<record_type>.<field>`: (True, "") when the job's records truly lack that field (no locked
    record of that type fills it; `record_schema`), else (False, why). A known record type the job has no file of
    lacks every field."""
    record_type, _, fld = ref.partition(".")
    if record_type not in DOC_TYPE_FIELDS or not fld:
        return False, f"schema:{ref} names no known record type and field (<record_type>.<field>)"
    if fld in schema.get(record_type, ()):
        return False, f"{record_type} records in this job carry the field {fld} (at least one locked record fills it)"
    return True, ""


def analysis_questions() -> dict[str, dict]:
    from pg.diagnose import registry
    return registry.analysis_questions()


def mandatory_question_ids() -> list[str]:
    from pg.diagnose import registry
    return registry.mandatory_question_ids()


def confirmed_areas(conn, job_id: str) -> list[str]:
    return [r[0] for r in conn.execute(
        """SELECT area_key FROM job_areas WHERE job_id = %s AND confirmed_at IS NOT NULL
           ORDER BY length(area_key), area_key""", (job_id,)).fetchall()]


def job_questions(conn, job_id: str) -> set[str]:
    """Ids a step-10 answer may name for a step-9 question: the question's id or its fork key."""
    out: set[str] = set()
    for qid, fork in conn.execute("SELECT id::text, fork_key FROM questions WHERE job_id = %s", (job_id,)).fetchall():
        out |= {qid, fork}
    return out


@dataclass(frozen=True)
class ClientInfo:
    client_id: str
    country: str
    fy_start_month: int
    industry_group: str | None
    fy_week_end: str | None = None   # a 52/53-week year (pg.core.periods)


def client_info(conn, job_id: str) -> ClientInfo:
    row = conn.execute("""SELECT c.id::text, c.country, c.fy_start_month, c.industry_group, c.fy_week_end FROM jobs j
                          JOIN clients c ON c.id = j.client_id WHERE j.id = %s""", (job_id,)).fetchone()
    return ClientInfo(row[0], row[1], row[2], row[3], row[4])


def fact_codes(conn, client_id: str) -> tuple[frozenset[str], bool]:
    """(active fact codes, exporter?) of the client's fact file."""
    rows = conn.execute("""SELECT fact_code, subject FROM client_facts_current
                           WHERE client_id = %s AND status = 'active'""", (client_id,)).fetchall()
    exporter = any(any(w in (subject or "").lower() for w in EXPORT_FACT_WORDS) for _, subject in rows)
    return frozenset(r[0] for r in rows), exporter


@dataclass(frozen=True)
class AnalysisTask:
    id: str
    kind: str
    status: str
    efm_version: int | None
    accepted: bool


def step10_tasks(conn, job_id: str, efm_version: int | None = None, kind: str | None = None) -> list[AnalysisTask]:
    """Step-10 analysis tasks (kinds analyse / analyse_blind) of the job, oldest first; only those of one locked
    model version when `efm_version` is given. `accepted` = an accepted submission exists whose owner checks ran
    (one stored with the flag `owner_checks_not_built`, before pg.analysis.submit existed, never counts)."""
    rows = conn.execute(
        """SELECT t.id::text, t.kind, t.status::text, t.efm_version,
                  EXISTS (SELECT 1 FROM submissions s WHERE s.task_id = t.id AND s.verdict = 'accepted'
                            AND NOT s.reasons @> '[{"flag": "owner_checks_not_built"}]'::jsonb)
           FROM tasks t WHERE t.job_id = %s AND t.step_no = 10 AND t.kind IN ('analyse', 'analyse_blind')
             AND (%s::int IS NULL OR t.efm_version = %s::int) AND (%s::text IS NULL OR t.kind = %s::text)
           ORDER BY t.created_at, t.id""", (job_id, efm_version, efm_version, kind, kind)).fetchall()
    return [AnalysisTask(*r) for r in rows]


def accepted_payload(conn, task_id: str) -> dict | None:
    """The stored payload of a task's latest accepted submission (None when none is accepted)."""
    from pg.crypto import sealed

    row = conn.execute("""SELECT payload_r2_key FROM submissions WHERE task_id = %s AND verdict = 'accepted'
                          ORDER BY attempt DESC, received_at DESC LIMIT 1""", (task_id,)).fetchone()
    return None if row is None else json.loads(sealed.get(conn, row[0]))


def accepted_blind(conn, job_id: str, efm_version: int) -> tuple[str, dict] | None:
    """(task id, breadth.v1 payload) of the latest accepted blind analysis of that exact version."""
    for t in reversed(step10_tasks(conn, job_id, efm_version, "analyse_blind")):
        if t.accepted:
            payload = accepted_payload(conn, t.id)
            if payload is not None:
                return t.id, payload
    return None


def must_answer_items(blind: dict | None) -> list[dict[str, str]]:
    """04 §12.2 item 4: every leaf_ref of the blind tree and of its must_answer list, with the blind's reason.
    Served to the analyst as refs and reasons only, never the blind tree itself."""
    if not blind:
        return []
    parents = {n.get("parent") for n in blind.get("tree") or []}
    items: dict[str, dict[str, str]] = {}
    for n in blind.get("tree") or []:
        if n.get("node_id") not in parents and n.get("leaf_ref"):
            items.setdefault(n["leaf_ref"], {"leaf_ref": n["leaf_ref"], "why": "a branch of the blind analysis"})
    for m in blind.get("must_answer") or []:
        items[m["leaf_ref"]] = {"leaf_ref": m["leaf_ref"], "why": m["why"]}
    return sorted(items.values(), key=lambda x: x["leaf_ref"])
