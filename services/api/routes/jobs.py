"""Jobs (02 §19.5, §19.6; 05 §5, §6.3, §6.4):

    jobs.createDraft      POST /api/jobs/drafts                       first file drop on New job (web only)
    jobs.create           POST /api/jobs                              Start job (pre-flight, reviewer ≠ owner)
    jobs.get              GET  /api/jobs/{job_id}                     Job page view model (05 §5.5)
    jobs.technical        GET  /api/jobs/{job_id}/technical           the 16 steps (Technical details)
    jobs.filesComplete    POST /api/jobs/{job_id}/files-complete      "That's all the files" (CLAUDE.md §9.2 item 28)
    jobs.checkEveryNumber POST /api/jobs/{job_id}/check-every-number  the switch (item 110)
    questions.list        GET  /api/jobs/{job_id}/questions           services/api/routes/questions.py
    signoff.view          GET  /api/jobs/{job_id}/signoff             Sign-off page: the list, who may approve
    signoff.approve       POST /api/jobs/{job_id}/signoff/approve     web only: password + code, signed record
    signoff.sendBack      POST /api/jobs/{job_id}/signoff/send-back   back to step 5, 10 or 12 with a note
    signoffLinks.open     POST /api/signoff-links/{token}/open        the chat hand-off link (single use, its approver)
    sources.catalog       GET  /api/sources                           New job: every data type + two-versions sentence

Every route runs through `run_action` (idempotency, audit row, refusals logged). All words come from the server so
web and chat say the same thing (05 §5). Numbers in JSON are strings; `stage` is the structural stage index.

The old mock endpoints used by apps/dashboard and the dev console (GET /api/jobs, /run, /figures, /extraction) are
kept at the bottom, unchanged, until their real actions are built; they are not registry actions.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import secrets
from pathlib import Path
from typing import Literal

import yaml
from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from pg.core import launch_gate
from pg.core.errors import TivorError
from pg.db import questions as Q
from pg.outputs.jobs import stage_locked
from services.api import mock
from services.api.auth import require_csrf
from services.api.deps import WebUser, current_user, local_only, require_roles
from services.api.idempotency import Ctx, Done, idempotency_key, run_action
from services.api.routes.clients import UUID, is_production, load_client, not_found, reviewer_candidates
from services.api.routes.settings import live_value, snapshot_values
from services.orchestrator.monitor import ai_wait_minutes

router = APIRouter(tags=["jobs"], dependencies=[Depends(require_csrf)])   # CSRF on every write (GETs pass)
REPO = Path(__file__).resolve().parents[3]

# ---- fixed words (05 §5.1-§5.8; CLAUDE.md §9.2 items 105, 106) -------------------------------------------------

STAGES = ["Intake and scope", "Read, verify and lock", "Build financial model", "Diagnose and produce", "Review and publish"]   # the 5 stages (owner, 2026-12-09)
STAGE_SENTENCE = ["We're waiting for the files.", "We're reading your files and checking that the numbers add up.",
                  "We're working out where the money is going.", "The findings are ready for a person to review.",
                  "The dashboard and playbook are ready."]
TWO_VERSIONS = ("Best results: send two versions of the same records, for example the bank statement as PDF and "
                "Excel, or Tally as PDF and Excel. We compare the two. In our tests, this comparison caught the errors "
                "that survived every other check.")
ONE_VERSION_NEED = "Send the same records as Excel too (or PDF): it lets us double-check every line."
SECOND_VERSION_LINE = "Send a second version to make it fully checked."
SCAN_NOTE = "Can't read scans yet: please also send a digital version"
TRUST = {
    "full": ("Fully checked: two sources agree",
             "Two versions of the same records were read separately and every number matches."),
    "single": ("Checked: one source", "The numbers add up and two separate readings agree, but we only had one "
                                      "version of the records. " + SECOND_VERSION_LINE),
    "look": ("Needs a look", "Something didn't match. We're settling it before anything is delivered."),
    "unverified": ("Couldn't verify", "We could not confirm these numbers. Treat them as unchecked."),
    None: ("Not checked yet", "We are still checking. No numbers are confirmed yet."),
}
CHECK_TITLES = ["Totals add up", "Read twice, separately, and both readings agree", "Both versions match",
                "A separate check, done a different way, found no problems"]
KIND = {"pdf": "PDF", "docx": "Word", "doc": "Word", "xlsx": "Excel", "xlsm": "Excel", "xls": "Excel", "xlsb": "Excel",
        "csv": "CSV", "tsv": "CSV", "txt": "Text", "xml_tally": "XML", "xbrl": "XML", "ixbrl": "XML", "ofx": "OFX",
        "connector_json": "Other"}
DATA_TYPE = {"direct": "1", "bankfeed": "2", "export": "3", "document": "4", "scan": "5"}
SOURCES = [
    {"key": "direct", "n": "1", "title": "Connect their accounting software",
     "exactInputs": "QuickBooks Online, Xero, Zoho Books, NetSuite, Sage Intacct, FreshBooks, Tally Prime; or invite us "
                    "as a read-only user", "extensions": [], "readable": True, "status": "only_if_allowed",
     "short": "Connect their accounting software: only if the client allows. Not yet tested by us.",
     "why": "This data comes straight from their system, so we expect it to be the most accurate. We haven't measured "
            "it yet. It goes through the same checks and must match their trial balance and bank closing balances."},
    {"key": "bankfeed", "n": "2", "title": "Connect their bank",
     "exactInputs": "Plaid, MX/Finicity, India Account Aggregator", "extensions": [], "readable": True,
     "status": "later",
     "short": "Connect their bank: only if the client allows. Coming later. Not yet tested by us.",
     "why": "Bank data comes straight from the bank, so we expect it to be very accurate. We haven't measured it yet. "
            "Each month's opening balance plus its transactions must equal the closing balance."},
    {"key": "export", "n": "3", "title": "Export files",
     "exactInputs": "CSV, TSV, TXT (delimited or fixed-width), XLSX, XLSM, XLS (legacy), XML (Tally XML, XBRL, inline "
                    "XBRL), OFX, QFX, .qbo",
     "extensions": [".csv", ".tsv", ".txt", ".xlsx", ".xlsm", ".xls", ".xlsb", ".xml", ".xbrl", ".htm", ".html",
                    ".ofx", ".qfx", ".qbo", ".zip"], "readable": True, "status": "supported",
     "short": "Excel, CSV and other export files: our strongest. No wrong values in our tests.",
     "why": "Excel and CSV gave 0 wrong values in every test, and company filings (XBRL) 150 of 150. Tally XML and bank "
            "OFX/QFX files were only tested on made-up files so far; we test real ones before launch."},
    {"key": "document", "n": "4", "title": "Documents", "exactInputs": "PDF with text, DOCX, DOC",
     "extensions": [".pdf", ".docx", ".doc"], "readable": True, "status": "supported",
     "short": "Word: strong. PDF: the hardest to read. Send a second version if you can.",
     "why": "Word: 1,987 of 1,987 entries were right, and one broken value was only caught by comparing with the PDF "
            "copy. PDF is the weakest type we can read: it has never accepted a wrong number in our tests, but more "
            "lines come to a person to check. Old .doc files: read directly from the original file, with two separate "
            "readers that must agree. Not yet tested on real old Word files, so send a PDF or Excel copy too."},
    {"key": "scan", "n": "5", "title": "Scans and photos",
     "exactInputs": "scanned PDF (no text layer), JPG, JPEG, PNG, HEIC, TIFF",
     "extensions": [".pdf", ".jpg", ".jpeg", ".png", ".heic", ".tif", ".tiff"], "readable": False,
     "status": "accepted_not_read",
     "short": "Scans and photos: we keep them, but can't read them yet. Please also send a digital version.",
     "why": "We can't read scans reliably yet, so we don't guess. We store the file with the job and ask for a digital "
            "version."},
]


def iso(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value.astimezone(dt.timezone.utc).isoformat().replace("+00:00", "Z")
    return value.isoformat()


def stage_bar(stage: int) -> list[dict]:
    return [{"index": i, "name": name, "state": "done" if i < stage else "current" if i == stage else "not_started"}
            for i, name in enumerate(STAGES)]


def trust_view(trust: str | None) -> dict:
    key = None if trust in (None, "not_started", "not_supported") else trust
    label, why = TRUST[key]
    return {"trust": key, "trustLabel": label, "trustWhy": why}


# ---- loading -----------------------------------------------------------------------------------------------------

_JOB_COLS = """j.id::text, j.code, j.client_id::text, c.name, j.owner_id::text, o.display_name, j.reviewer_id::text,
               r.display_name, j.status::text, j.stage, j.trust::text, j.problem_enc, j.ai_vendor::text, j.ai_mode,
               j.files_complete_at, j.clock_started_at, j.gaps_accepted_at, j.check_every_number, j.eta_minutes,
               j.created_at, j.delivered_at, j.draft_expires_at"""
_JOB_KEYS = ("id", "code", "client_id", "client_name", "owner_id", "owner_name", "reviewer_id", "reviewer_name",
             "status", "stage", "trust", "problem", "ai_vendor", "ai_mode", "files_complete_at", "clock_started_at",
             "gaps_accepted_at", "check_every_number", "eta_minutes", "created_at", "delivered_at", "draft_expires_at")


def load_job(conn, job_id: str, ctx: Ctx | None = None) -> dict:
    row = None
    if UUID.match(job_id or ""):
        row = conn.execute(f"""SELECT {_JOB_COLS} FROM jobs j JOIN clients c ON c.id = j.client_id
                               JOIN users o ON o.id = j.owner_id LEFT JOIN users r ON r.id = j.reviewer_id
                               WHERE j.id = %s AND j.status <> 'purged'""", (job_id,)).fetchone()
    if row is None:
        raise not_found("job")
    job = dict(zip(_JOB_KEYS, row))
    if ctx is not None:
        ctx.job_id, ctx.client_id = job["id"], job["client_id"]
    if not conn.execute("SELECT can_see_client(%s::uuid)", (job["client_id"],)).fetchone()[0]:
        raise not_found("job")
    job["problem"] = bytes(job["problem"]).decode("utf-8", "replace") if job["problem"] is not None else ""
    return job


def load_files(conn, job_id: str) -> list[dict]:
    rows = conn.execute(
        """SELECT id::text, original_name_enc, source_type::text, format::text, status, trust::text, twin_group_id,
                  original_ext, uploaded_at FROM files WHERE job_id = %s AND status <> 'excluded'
           ORDER BY uploaded_at, id""", (job_id,)).fetchall()
    out = []
    from pg.crypto.files import file_name
    from services.orchestrator import intake_confirm
    for fid, _name, source, fmt, status, trust, twin, ext, uploaded in rows:
        # Uploads store the name encrypted with the client's key (S3): read it back decrypted (plain legacy names
        # come back as they are). Before, the encrypted bytes were shown as the name (found 2026-11-03).
        out.append({"id": fid, "name": file_name(conn, fid), "source": source, "format": fmt,
                    "status": status, "trust": trust, "twin": twin is not None, "ext": (ext or "").lower(),
                    "uploaded_at": uploaded, "needs_label": _needs_label(conn, fid)})
    return out


def problems_for(conn, job_id: str, files: list[dict]) -> list[str]:
    """Plain words for every step row whose latest check did not pass and that has not passed since: which step,
    which file, which try, and the names of the checks that failed. Never "no problems" while one is open."""
    from services.orchestrator.main import NAMES       # here, not at the top: main loads the step code

    names = {f["id"]: f["name"] for f in files}
    out = []
    for no, sub, fid, attempt, checks in conn.execute(
            """SELECT s.step_no, s.sub_step, s.file_id::text, g.attempt, g.checks
               FROM job_steps s
               JOIN LATERAL (SELECT attempt, passed, checks FROM gate_results WHERE job_step_id = s.id
                             ORDER BY decided_at DESC LIMIT 1) g ON NOT g.passed
               WHERE s.job_id = %s AND s.status::text NOT IN ('passed', 'skipped', 'excluded', 'excluded_unproven')
               ORDER BY s.step_no, s.sub_step NULLS FIRST, s.file_id NULLS FIRST""", (job_id,)):
        failed = [(c.get("note") or "").split(":", 1)[0].strip() or c.get("check_id", "a check")
                  for c in checks or [] if not c.get("pass")]
        where = f" for {names[fid]}" if fid in names else ""
        out.append(f"Step {no}{sub or ''} ({NAMES.get(f'{no}{sub or ""}', 'a step')}) did not pass{where} on try "
                   f"{attempt}: {', '.join(dict.fromkeys(failed)) or 'a check failed'}.")
    return out


def is_scan(f: dict) -> bool:
    return f["status"] == "accepted_not_read" or f["source"] == "scan" or f["format"] == "image"


def _needs_label(conn, file_id: str) -> bool:
    """A card the person has answered waits for the next check: it asks for nothing more."""
    from services.orchestrator import intake_confirm
    card = intake_confirm.card(conn, file_id, "")
    return card is not None and not card["saved"]


def file_row(f: dict) -> dict:
    scan = is_scan(f)
    versions = "2" if f["twin"] else "1"
    if scan:
        kind = "Scan" if f["format"] == "pdf" else "Photo"
        status, note = "cannot", SCAN_NOTE
    else:
        kind = KIND.get(f["format"] or "", "Other")
        if f["status"] == "cannot_read":
            status, note = "cannot", "We can't read this type of file yet."
        elif f["status"] == "unknown":                 # read, but its kind is not settled: the check, then the person
            status, note = "look", ("We can read this file, but we can't tell yet what kind of record it is. We'll ask "
                                    "you if our check can't settle it.")
        elif f["status"] in ("reading", "checked"):
            status, note = ("reading", "We're reading this file.") if f["status"] == "reading" else ("ok", "Checked.")
        else:
            status = "waiting"
            note = ("Ready. Old .doc files are read directly from the original file. A PDF or Excel copy of the same "
                    "records lets us fully check it.") if f["format"] == "doc" else \
                "Ready. We'll identify it now and read it once you start the job."
    not_done = {"value": None, "why": "Not done yet.", "pending": True}   # "…" on the page, not "Not possible"
    third = {"value": None, "why": "Only one version sent, so there was nothing to compare. " + SECOND_VERSION_LINE} \
        if versions == "1" else dict(not_done)
    if scan:
        checks = [{"value": None, "why": "Not possible yet: " + SCAN_NOTE + "."} for _ in CHECK_TITLES]
    else:
        checks = [dict(not_done), dict(not_done), third, dict(not_done)]
    for c, title in zip(checks, CHECK_TITLES):
        c["title"] = title
    return {"id": f["id"], "name": f["name"], "kind": kind, "dataType": DATA_TYPE.get(f["source"], "3"),
            "docReadDirectly": f["format"] == "doc", "versions": versions, "status": status, "note": note,
            "checks": checks, "coverage": None, "trust": trust_view(f["trust"])["trustLabel"]}


def _missing_format(f: dict) -> str:
    return "PDF" if (f["format"] or "") in ("xlsx", "xlsm", "xls", "xlsb", "csv", "tsv") else "Excel"


def owner_needs(job: dict, files: list[dict]) -> list[dict]:
    """The "What we need from you" items for the job owner (05 §5.4; CLAUDE.md §9.2 items 105, 106)."""
    href = f"/jobs/{job['id']}#files"
    if job["status"] in ("delivered", "cancelled", "recalled", "archived"):
        return []
    needs = []
    if not files:
        needs.append({"type": "files", "text": "Add the files for this job.", "href": href, "fileName": None,
                      "askFor": None})
    for f in files:
        if f.get("needs_label"):                     # 04 step 1: code and the check could not settle this file
            needs.append({"type": "fileinfo", "text": f"Tell us what this file is: {f['name']}.",
                          "href": f"/jobs/{job['id']}/questions", "fileName": f["name"], "askFor": None})
        if is_scan(f):
            needs.append({"type": "digital", "text": f"{SCAN_NOTE} of {f['name']}.", "href": href,
                          "fileName": f["name"], "askFor": "digital"})
        elif not f["twin"] and f["status"] not in ("cannot_read", "unknown"):
            needs.append({"type": "files", "text": ONE_VERSION_NEED, "href": href, "fileName": f["name"],
                          "askFor": _missing_format(f)})
    return needs


def reviewer_needs(job: dict, user_id: str) -> list[dict]:
    if job["reviewer_id"] == user_id and job["status"] == "in_review":
        return [{"type": "signoff", "text": "Review and approve this job so it can be delivered.",
                 "href": f"/jobs/{job['id']}/signoff", "fileName": None, "askFor": None}]
    return []


def release_need(release: dict | None, job_id: str) -> list[dict]:
    """Step 10 waits for a Reviewer's release (gate A01): the job page's release card is the place."""
    if not release or not release["canRelease"]:
        return []
    return [{"type": "release", "text": "Look at the checked numbers and release them for analysis.",
             "href": f"/jobs/{job_id}#release", "fileName": None, "askFor": None}]


def scope_need(conn, job: dict) -> list[dict]:
    """Step 2 waits for the job owner's confirmation (04 step 2): the job page's scope card is the place."""
    waiting = conn.execute("""SELECT 1 FROM job_steps WHERE job_id = %s AND step_no = 2 AND sub_step IS NULL
                              AND file_id IS NULL AND status = 'waiting_person'""", (job["id"],)).fetchone()
    return [{"type": "scope", "text": "Check the areas we plan to look at.", "href": f"/jobs/{job['id']}#scope",
             "fileName": None, "askFor": None}] if waiting else []


def plan_need(conn, job: dict) -> list[dict]:
    """A reading plan waits for the job owner's confirmation (04 step 3): the Questions page is the place."""
    n = conn.execute("""SELECT count(*) FROM job_steps WHERE job_id = %s AND step_no = 3 AND file_id IS NOT NULL
                        AND status = 'waiting_person'""", (job["id"],)).fetchone()[0]
    # A plan step 5's diagnosis corrected (services/orchestrator/diagnose_step.py) waits at step 5, not step 3.
    corrected = conn.execute(
        """SELECT count(*) FROM job_steps s
           WHERE s.job_id = %s AND s.step_no = 5 AND s.file_id IS NOT NULL AND s.status = 'waiting_person'
             AND EXISTS (SELECT 1 FROM tasks t JOIN recipes r ON r.proposed_task_id = t.id
                         WHERE t.job_step_id = s.id AND t.kind = 'diagnose' AND r.status = 'tested')""",
        (job["id"],)).fetchone()[0]
    out = [{"type": "format", "text": "Check how we'll read your files.", "href": f"/jobs/{job['id']}/questions",
            "fileName": None, "askFor": None}] if n else []
    if corrected:
        out.append({"type": "format", "text": "We corrected how we read a file: check it and confirm it.",
                    "href": f"/jobs/{job['id']}/questions", "fileName": None, "askFor": None})
    return out


def decision_need(conn, job: dict) -> list[dict]:
    """A step stopped and waits for a person's decision (04 §3.18): the Questions page has the card."""
    n = conn.execute("""SELECT count(*) FROM escalations e JOIN job_steps s ON s.id = e.job_step_id
                        WHERE s.job_id = %s AND e.closed_at IS NULL""", (job["id"],)).fetchone()[0]
    return [{"type": "decision", "text": "A step stopped and needs your decision.",
             "href": f"/jobs/{job['id']}/questions", "fileName": None, "askFor": None}] if n else []


def edit_need(conn, job: dict) -> list[dict]:
    """The person chose "Edit the text" on step 12's card and the sections wait for them (04 §3.18 `edit_text`)."""
    from services.orchestrator.edit_text import waiting

    return [{"type": "playbook_edit", "text": "Edit the playbook: it did not pass its checks.",
             "href": f"/jobs/{job['id']}/playbook", "fileName": None, "askFor": None}] if waiting(conn, job["id"]) else []


def question_need(conn, job: dict) -> list[dict]:
    """Open questions a step asked (shown once tested: status open): the Questions page lists them. Before
    2026-11-19 the job page had no link to them, so a question that held step 7 could only be found by its address."""
    n = conn.execute("SELECT count(*) FROM questions WHERE job_id = %s AND status = 'open'", (job["id"],)).fetchone()[0]
    if not n:
        return []
    text = "Answer 1 question so the job can carry on." if n == 1 else f"Answer {n} questions so the job can carry on."
    return [{"type": "questions", "text": text, "href": f"/jobs/{job['id']}/questions", "fileName": None,
             "askFor": None}]


def needs_for(job: dict, files: list[dict], user_id: str, conn=None) -> list[dict]:
    mine = owner_needs(job, files) if job["owner_id"] == user_id else []
    if conn is not None and job["owner_id"] == user_id and job["status"] not in ("delivered", "cancelled", "recalled",
                                                                                 "archived"):
        mine = (scope_need(conn, job) + plan_need(conn, job) + decision_need(conn, job) + edit_need(conn, job)
                + question_need(conn, job) + mine + records_need(conn, job))
    out = mine + reviewer_needs(job, user_id)
    if conn is not None and not out and job["owner_id"] == user_id:
        out = waiting_fallback(conn, job)
    return out


def records_need(conn, job: dict) -> list[dict]:
    """MR-02 (11 §5.3): one "records" item per required record of the client's industry pack that no file is. Shown
    once at least one file is identified; never holds the clock."""
    from pg.intake.records import ask_text, missing_required
    from pg.prescribe.dashboard_spec import load_pack, pack_ids

    kinds = {r[0] for r in conn.execute("SELECT kind_detected FROM files WHERE job_id = %s AND kind_detected IS NOT NULL",
                                        (job["id"],)).fetchall()}
    if not kinds:
        return []
    row = conn.execute("SELECT dashboard_pack FROM clients WHERE id = %s", (job["client_id"],)).fetchone()
    pid = row[0] if row and row[0] in pack_ids() else "generic"
    return [{"type": "records", "text": ask_text(rec), "href": f"/jobs/{job['id']}#files", "fileName": None,
             "askFor": rec["record_id"]} for rec in missing_required(load_pack(pid)[0], kinds)]


def waiting_fallback(conn, job: dict) -> list[dict]:
    """Waiting is never silent: a step waiting for a person or escalated that no item above names still shows on
    "What we need from you", with the step's own note and a link to the step list (Progress)."""
    if job["status"] in ("delivered", "cancelled", "recalled", "archived"):
        return []
    rows = conn.execute(
        """SELECT step_no, sub_step, status::text, coalesce(escalation_note, '') FROM job_steps
           WHERE job_id = %s AND status::text IN ('waiting_person', 'escalated')
           ORDER BY step_no, sub_step NULLS FIRST LIMIT 5""", (job["id"],)).fetchall()
    out = []
    for step_no, sub, status, note in rows:
        what = "needs your decision" if status == "escalated" else "is waiting for a person"
        text = f"Step {step_no}{sub or ''} {what}" + (f": {note}" if note else ".")
        out.append({"type": "step", "text": text[:300], "href": f"/jobs/{job['id']}/progress", "fileName": None,
                    "askFor": None})
    return out


def stage_note(job: dict, files: list[dict]) -> str:
    if job["stage"] == 0:
        return "We're sorting the files you sent." if files else STAGE_SENTENCE[0]
    if job["stage"] == 4 and job["delivered_at"]:
        return f"Delivered on {job['delivered_at']:%d %b %Y}. The dashboard and playbook are ready."
    return STAGE_SENTENCE[job["stage"]]


def status_line(job: dict, files: list[dict], user_id: str) -> str:
    if job["status"] == "delivered":
        return "Delivered. Ready to open."
    if job["status"] == "in_review":
        return "Waiting for you to approve" if job["reviewer_id"] == user_id \
            else f"Waiting for {job['reviewer_name']} to approve"
    if job["status"] == "waiting_ai":
        return "Waiting for an AI helper"
    if job["stage"] == 0:
        if not files:
            return "Waiting for the files"
        return "Files are in. Checking soon." if job["files_complete_at"] else "Waiting for the rest of the files"
    eta = job["eta_minutes"]
    left = (f" about {eta} min left" if eta < 60 else f" about {round(eta / 60)} hours left") if eta else ""
    return f"{STAGES[job['stage']]}…{left}"


def job_version(job: dict, files: list[dict], extra: str = "") -> str:
    basis = json.dumps([[job[k] for k in ("status", "stage", "trust", "reviewer_id", "check_every_number")],
                        iso(job["files_complete_at"]), iso(job["clock_started_at"]),
                        [[f["id"], f["status"], f["twin"]] for f in files], extra], default=str)
    return "v" + hashlib.sha256(basis.encode()).hexdigest()[:12]


def person(user_id: str | None, name: str | None) -> dict | None:
    return {"id": user_id, "name": name} if user_id else None


def step5_done_for_every_file(conn, job_id: str) -> bool:
    rows = conn.execute("""SELECT status::text FROM job_steps WHERE job_id = %s AND step_no = 5 AND file_id IS NOT NULL""",
                        (job_id,)).fetchall()
    return bool(rows) and all(s in ("passed", "excluded", "excluded_unproven", "skipped") for (s,) in rows)


# ---- sources.catalog ---------------------------------------------------------------------------------------------

def sources_catalog() -> list[dict]:
    """The five data types with each card's confidence wording taken from `evidence/confidence.yaml` (06 U-CONF-04):
    the card says what its backing proves, or "Not yet tested" (`pg.confidence`)."""
    from pg import confidence

    cards = confidence.cards()
    return [dict(t, **cards[t["key"]]) for t in SOURCES]


@router.get("/api/sources")
def sources_catalog_route(user: WebUser = Depends(current_user)):
    return run_action(user, "sources.catalog",
                      lambda conn, ctx: Done({"types": sources_catalog(), "twoVersions": TWO_VERSIONS}))


# ---- jobs.createDraft --------------------------------------------------------------------------------------------

class DraftCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: str


def _may_start_jobs(conn, user: WebUser) -> None:
    if {"analyst", "admin"} & set(user.roles):
        return
    if "reviewer" in user.roles and live_value(conn, "reviewers_can_start_jobs") is True:
        return
    raise TivorError("refused", "REFUSED_ROLE", "Your role in Tivor cannot start jobs.",
                     "Ask an analyst or an admin to start the job.")


def _new_code(conn) -> str:
    for _ in range(5):
        code = f"J-{dt.date.today():%Y}-{secrets.token_hex(3).upper()}"
        if not conn.execute("SELECT 1 FROM jobs WHERE code = %s", (code,)).fetchone():
            return code
    raise TivorError("server", "INTERNAL", "Something went wrong on our side.", "Try again in a minute.", True)


@router.post("/api/jobs/drafts", status_code=201)
def jobs_create_draft(body: DraftCreate, user: WebUser = Depends(current_user), key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        _may_start_jobs(conn, user)
        load_client(conn, body.client_id, refuse_reason="NOT_MEMBER")
        ctx.client_id = body.client_id
        job_id, code, expires = conn.execute(
            """INSERT INTO jobs (client_id, code, owner_id, status, draft_expires_at)
               VALUES (%s, %s, %s, 'draft', now() + interval '24 hours') RETURNING id::text, code, draft_expires_at""",
            (body.client_id, _new_code(conn), user.user_id)).fetchone()
        ctx.job_id = job_id
        return Done({"job": {"id": job_id, "code": code, "status": "draft", "expiresAt": iso(expires)}}, status=201)

    return run_action(user, "jobs.createDraft", work, key=key, body=body.model_dump(), path="/api/jobs/drafts")


# ---- jobs.create -------------------------------------------------------------------------------------------------

class JobCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: str
    problem: str = Field(min_length=6, max_length=600, description="1-3 sentences, the way the owner would say it")
    reviewer_id: str
    ai_vendor: Literal["claude", "chatgpt"] | None = None
    cross_vendor: bool = False
    draft_job_id: str | None = None
    files_complete: bool = False
    check_every_number: bool | None = None
    recheck_of_job_id: str | None = Field(None, description="The delivered job of the same client this job "
                                                            "re-checks (quarterly re-check, 11 §7.8)")


BUSINESS_PLANS = ("claude_team", "claude_enterprise", "chatgpt_business", "chatgpt_enterprise")
VENDOR_NAMES = {"claude": ("claude", "anthropic"), "chatgpt": ("chatgpt", "openai")}
SHOWN = {"claude": "Claude", "chatgpt": "ChatGPT"}


def preflight(why: str, fix: str, check: str) -> TivorError:
    return TivorError("refused", "REFUSED_PREFLIGHT", why, fix, details={"check": check})


def connected_ais(conn, user_id: str) -> dict[str, str]:
    """vendor -> plan tag (03 §4.5) for the person's connected AIs."""
    out: dict[str, str] = {}
    for vendor, plan, verified, org in conn.execute(
            """SELECT a.vendor::text, a.plan_declared::text, a.plan_verified_by IS NOT NULL,
                      coalesce(o.org_connector, false)
               FROM ai_connections a LEFT JOIN oauth_clients o ON o.client_id = a.oauth_client_id
               WHERE a.user_id = %s AND a.status = 'connected'""", (user_id,)).fetchall():
        tag = "business_verified" if org or (plan in BUSINESS_PLANS and verified) else \
            "business_declared" if plan in BUSINESS_PLANS else "unverified"
        rank = ["unverified", "business_declared", "business_verified"]
        if rank.index(tag) >= rank.index(out.get(vendor, "unverified")):
            out[vendor] = tag
    return out


def _pending(value) -> bool:
    """Anything listed under `pending_owner_approval` (a list, or a mapping of lists)."""
    if isinstance(value, dict):
        return any(_pending(v) for v in value.values())
    return bool(value)


def draft_registries() -> list[str]:
    """Registry files still waiting for the owner's approval (CLAUDE.md §9.2 items 101, 129): `status: draft`, or an
    approved file that still lists entries under `pending_owner_approval` (e.g. one new copy.yaml key)."""
    out = []
    for path in sorted((REPO / "registry").rglob("*.yaml")):
        try:
            doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            continue
        if isinstance(doc, dict) and (doc.get("status") == "draft" or _pending(doc.get("pending_owner_approval"))):
            out.append(path.relative_to(REPO).as_posix())
    return out


def check_paperwork(conn, client_id: str, vendor: str) -> None:
    """07 §2.4 rule 2: a production job on a real client needs an engagement letter naming the AI vendor as
    sub-processor, the vendor's DPA on record, and no draft registry file (item 101)."""
    names = VENDOR_NAMES[vendor]
    letter = conn.execute(
        """SELECT 1 FROM engagement_letters WHERE client_id = %s
             AND EXISTS (SELECT 1 FROM unnest(subprocessors) s WHERE lower(s) = ANY(%s))""",
        (client_id, list(names))).fetchone()
    if not letter:
        raise preflight(f"Paperwork missing: no signed engagement letter naming {SHOWN[vendor]} for this client.",
                        "An admin records the signed letter in Settings → Paperwork.", "engagement_letter")
    dpa = conn.execute("SELECT 1 FROM vendor_terms WHERE vendor = %s AND kind = 'dpa' AND effective_from <= current_date",
                       (vendor,)).fetchone()
    if not dpa:
        raise preflight("Paperwork missing: AI vendor agreement not recorded for this client's AI.",
                        "An admin records the AI company's terms in Settings → Paperwork.", "vendor_dpa")
    drafts = draft_registries()
    if drafts:
        raise preflight("Some rule files are still drafts waiting for the owner's approval, so real client jobs "
                        "cannot start yet.", "Ask the owner to approve: " + ", ".join(drafts), "registry_draft")
    launch_gate.check()                       # owner, 2026-11-23: D4 and CI's playbook-docs first (registry/launch_gates.yaml)


def _create_job(conn, user: WebUser, body: JobCreate, ctx: Ctx) -> Done:
    _may_start_jobs(conn, user)
    client = load_client(conn, body.client_id, refuse_reason="NOT_MEMBER")
    ctx.client_id = body.client_id
    synthetic = client[9]
    problem = body.problem.strip()
    if len(problem) < 6:
        raise TivorError("invalid", "SCHEMA", "Please describe the problem in a sentence or two.",
                         "Write it the way the owner would say it.",
                         details={"field_errors": [{"field": "problem", "problem": "too short"}]})
    draft = None
    if body.draft_job_id:
        if UUID.match(body.draft_job_id):
            draft = conn.execute(
                """SELECT id::text FROM jobs WHERE id = %s AND status = 'draft' AND owner_id = %s AND client_id = %s
                     AND (draft_expires_at IS NULL OR draft_expires_at > now()) FOR UPDATE""",
                (body.draft_job_id, user.user_id, body.client_id)).fetchone()
        if draft is None:
            raise not_found("draft job")
        ctx.job_id = draft[0]
    from pg.rediagnosis.actions import recheck_target   # the one rule web and chat share
    recheck_of = recheck_target(conn, body.client_id, body.recheck_of_job_id)
    # 07 §2.4 rule 1: local and staging hold synthetic data only.
    if not synthetic and not is_production():
        raise preflight("This is a test system: jobs can only be started for test clients (sample data).",
                        "Pick a client marked \"Test (sample data)\".", "synthetic_guard")
    # CLAUDE.md §9.2 item 73: the job runs on the owner's one connected AI.
    ais = connected_ais(conn, user.user_id)
    if not ais:
        raise preflight("Connect your AI first.", "Open Settings → My AI helper and connect Claude or ChatGPT.",
                        "ai_connected")
    vendor = body.ai_vendor
    if vendor is None:
        if len(ais) > 1:
            raise TivorError("invalid", "SCHEMA", "Choose which AI runs this job: Claude or ChatGPT.",
                             "Pick one under More options.",
                             details={"field_errors": [{"field": "ai_vendor", "problem": "required with two AIs"}]})
        vendor = next(iter(ais))
    elif vendor not in ais:
        raise TivorError("refused", "REFUSED_WRONG_AI", f"Your {SHOWN[vendor]} is not connected.",
                         "Connect it in Settings → My AI helper, or run the job on the AI you have.")
    # R-065 / W9: real client files need a verified business seat.
    if not synthetic and ais[vendor] != "business_verified":
        raise TivorError("refused", "REFUSED_PLAN", "Real client files need a business AI plan that an admin has "
                         "verified. Your AI can run test jobs with sample data only.",
                         "Ask an admin to verify your business seat in Settings → Team.")
    if not synthetic and is_production():
        check_paperwork(conn, body.client_id, vendor)
    # CLAUDE.md §9.2 item 22 (AT-2.6): someone else must review; analysts never approve.
    if body.reviewer_id == user.user_id:
        raise TivorError("refused", "REFUSED_MAKER_CHECKER", "You can't review your own job.",
                         "Pick someone else to review it.")
    candidates = reviewer_candidates(conn, user.user_id, body.client_id)
    if not candidates:
        raise preflight("No one else can review this job. A team needs a Reviewer or Admin besides the person "
                        "running the job.", "Ask an admin to add a reviewer for this client.", "reviewer_exists")
    if body.reviewer_id not in {c["id"] for c in candidates}:
        raise TivorError("refused", "REFUSED_MAKER_CHECKER", "That person can't review this job.",
                         "Pick one of the people listed under \"Who will review?\".")
    snapshot = snapshot_values(conn)
    upgrade = snapshot.get("cross_vendor_upgrade", "off")
    if body.cross_vendor and upgrade != "per_job" and upgrade != "always":
        raise TivorError("invalid", "SCHEMA", "The other-AI check is switched off in Rules.",
                         "Leave \"Also have the other AI company check this job\" unticked.",
                         details={"field_errors": [{"field": "cross_vendor", "problem": "off in Rules"}]})
    ai_mode = "cross_vendor" if upgrade == "always" or body.cross_vendor else "single"
    check_every = snapshot.get("check_every_number_default", False) if body.check_every_number is None \
        else body.check_every_number
    args = (problem.encode("utf-8"), body.reviewer_id, vendor, ai_mode, json.dumps(snapshot), bool(check_every),
            recheck_of)
    if draft:
        job_id, code = conn.execute(
            """UPDATE jobs SET problem_enc = %s, reviewer_id = %s, ai_vendor = %s, ai_mode = %s,
                              settings_snapshot = %s::jsonb, check_every_number = %s, recheck_of_job_id = %s,
                              status = 'waiting_files', draft_expires_at = NULL
               WHERE id = %s RETURNING id::text, code""", (*args, draft[0])).fetchone()
    else:
        job_id, code = conn.execute(
            """INSERT INTO jobs (client_id, code, owner_id, problem_enc, reviewer_id, ai_vendor, ai_mode,
                                 settings_snapshot, check_every_number, recheck_of_job_id, status)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, 'waiting_files') RETURNING id::text, code""",
            (body.client_id, _new_code(conn), user.user_id, *args)).fetchone()
    ctx.job_id = job_id
    # The step rows (engine.start_job) are written by the orchestrator, never by the API role (job_steps is
    # read-only for tivor_api, 0006_rls_grants.sql); the job_changed signal below tells it a job started.
    clock_started = False
    n_files = conn.execute("SELECT count(*) FROM files WHERE job_id = %s AND status <> 'excluded'",
                           (job_id,)).fetchone()[0]
    if body.files_complete and n_files:
        clock_started = _mark_files_complete(conn, job_id, accept_gaps=False)
        ctx.extra_audit.append({"action": "jobs.filesComplete", "reason": "with Start job"})
    conn.execute("SELECT pg_notify('job_changed', %s)", (job_id,))
    needs = [] if n_files else [{"type": "files_missing", "text": "Add the files for this job.",
                                 "href": f"/jobs/{job_id}#files"}]
    job = load_job(conn, job_id)
    return Done({"job": {"id": job_id, "code": code, "stage": 0, "version": job_version(job, load_files(conn, job_id)),
                         "clock_started": clock_started, "needs": needs}}, status=201)


@router.post("/api/jobs", status_code=201)
def jobs_create(body: JobCreate, user: WebUser = Depends(current_user), key: str = Depends(idempotency_key)):
    return run_action(user, "jobs.create", lambda conn, ctx: _create_job(conn, user, body, ctx), key=key,
                      body=body.model_dump(), path="/api/jobs")


# ---- jobs.filesComplete ------------------------------------------------------------------------------------------

def _mark_files_complete(conn, job_id: str, accept_gaps: bool) -> bool:
    """CLAUDE.md §9.2 item 28. Records the moment; the clock itself starts when intake finds no missing month (Phase 5,
    AT-5.10). Until intake is built the clock starts here, exactly as the chat tool pg_job_files_complete does, so
    both doors behave the same (U7)."""
    conn.execute("""UPDATE jobs SET files_complete_at = now(), clock_started_at = coalesce(clock_started_at, now()),
                           gaps_accepted_at = CASE WHEN %s THEN now() ELSE gaps_accepted_at END,
                           status = CASE WHEN status = 'waiting_files' THEN 'running'::job_status_t ELSE status END
                    WHERE id = %s""", (accept_gaps, job_id))
    return True


class FilesComplete(BaseModel):
    model_config = ConfigDict(extra="forbid")
    accept_gaps: bool = False


@router.post("/api/jobs/{job_id}/files-complete")
def jobs_files_complete(job_id: str, body: FilesComplete, user: WebUser = Depends(current_user),
                        key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        job = load_job(conn, job_id, ctx)
        conn.execute("SELECT 1 FROM jobs WHERE id = %s FOR UPDATE", (job_id,))
        if user.user_id != job["owner_id"]:
            raise TivorError("refused", "REFUSED_ROLE", "Only the person running the job says all files are in.",
                             f"Ask {job['owner_name']}.")
        if job["status"] == "draft":
            raise TivorError("refused", "REFUSED_STAGE_LOCKED", "Start the job first.",
                             "Press Start job on the New job page.")
        if conn.execute("SELECT files_complete_at FROM jobs WHERE id = %s", (job_id,)).fetchone()[0] is not None:
            raise TivorError("changed", "VERSION_MOVED", "This job already has all its files.", "Nothing to do.")
        n = conn.execute("SELECT count(*) FROM files WHERE job_id = %s AND status <> 'excluded'", (job_id,)).fetchone()[0]
        if n == 0:
            raise TivorError("invalid", "INPUTS_NOT_READY", "No files are in this job yet.", "Add the files first.")
        _mark_files_complete(conn, job_id, body.accept_gaps)
        conn.execute("SELECT pg_notify('job_changed', %s)", (job_id,))
        at = conn.execute("SELECT files_complete_at, clock_started_at FROM jobs WHERE id = %s", (job_id,)).fetchone()
        return Done({"job": {"id": job_id, "filesComplete": True, "filesCompleteAt": iso(at[0]),
                             "clockStarted": at[1] is not None, "gapsAccepted": body.accept_gaps,
                             "message": "Thanks. All the files are in, so the clock has started."}},
                    audit_reason="gaps accepted" if body.accept_gaps else None)

    return run_action(user, "jobs.filesComplete", work, key=key, body=body.model_dump(),
                      path=f"/api/jobs/{job_id}/files-complete")


# ---- jobs.cancel -------------------------------------------------------------------------------------------------

class CancelJob(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=300)


NOT_CANCELLABLE = ("delivered", "recalled", "archived", "purged")     # 02 §9: any job that is not delivered


@router.post("/api/jobs/{job_id}/cancel")
def jobs_cancel(job_id: str, body: CancelJob, user: WebUser = Depends(current_user),
                key: str = Depends(idempotency_key)):
    """An admin stops a job (02 §19, 05 §6): nothing is deleted. The job and its files, steps and audit stay; AI work
    still open is cancelled so nobody picks it up, and the job engine leaves a cancelled job alone."""
    def work(conn, ctx: Ctx) -> Done:
        require_roles(user, "admin")
        job = load_job(conn, job_id, ctx)
        conn.execute("SELECT 1 FROM jobs WHERE id = %s FOR UPDATE", (job_id,))
        if job["status"] in NOT_CANCELLABLE:
            raise TivorError("refused", "REFUSED_STAGE_LOCKED", "A delivered job cannot be cancelled.",
                             "Recall it instead, if it needs to change.")
        if job["status"] != "cancelled":
            conn.execute("""UPDATE jobs SET status = 'cancelled', clock_stopped_at = coalesce(clock_stopped_at, now())
                            WHERE id = %s""", (job_id,))
            conn.execute("UPDATE tasks SET status = 'cancelled' WHERE job_id = %s AND status IN ('queued', 'claimed')",
                         (job_id,))
            conn.execute("SELECT pg_notify('job_changed', %s)", (job_id,))
        return Done({"job": {"id": job_id, "status": "cancelled"}}, audit_reason=body.reason.strip())

    return run_action(user, "jobs.cancel", work, key=key, body=body.model_dump(), path=f"/api/jobs/{job_id}/cancel")


# ---- jobs.checkEveryNumber ---------------------------------------------------------------------------------------

class CheckEveryNumber(BaseModel):
    model_config = ConfigDict(extra="forbid")
    on: bool


@router.post("/api/jobs/{job_id}/check-every-number")
def jobs_check_every_number(job_id: str, body: CheckEveryNumber, user: WebUser = Depends(current_user),
                            key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        job = load_job(conn, job_id, ctx)
        if user.user_id != job["owner_id"] and "admin" not in user.roles:
            raise TivorError("refused", "REFUSED_ROLE", "Only the person running the job or an admin can change this.",
                             f"Ask {job['owner_name']} or an admin.")
        if step5_done_for_every_file(conn, job_id) or job["status"] in ("delivered", "cancelled", "approved",
                                                                        "shipping", "in_review"):
            raise TivorError("refused", "REFUSED_STAGE_LOCKED", "Every file has already been checked, so this can't "
                             "change now.", "Nothing to do: the checks are done.")
        conn.execute("UPDATE jobs SET check_every_number = %s WHERE id = %s", (body.on, job_id))
        # Re-planning the AI pass for unfinished files (rerun_reason 'check_every_number') belongs to the step-5
        # orchestrator (Phase 5); the job_changed signal tells it to look.
        conn.execute("SELECT pg_notify('job_changed', %s)", (job_id,))
        return Done({"job": {"id": job_id, "checkEveryNumber": body.on,
                             "message": "We'll check every number against the original pages." if body.on
                             else "We'll check totals, the biggest amounts, boundaries and a random sample."}},
                    audit_reason="on" if body.on else "off")

    return run_action(user, "jobs.checkEveryNumber", work, key=key, body=body.model_dump(),
                      path=f"/api/jobs/{job_id}/check-every-number")


# ---- analysis.release (the job page's "Release for analysis"; step 10's gate A01-A05 and S08) ------------------

RELEASE_ROLES = frozenset({"reviewer", "admin"})


def _current_model(conn, job_id: str) -> tuple[str, int] | None:
    row = conn.execute("""SELECT m.id::text, m.version FROM jobs j JOIN efm_versions m ON m.id = j.current_efm_id
                          WHERE j.id = %s""", (job_id,)).fetchone()
    return None if row is None else (row[0], row[1])


def release_block(conn, job: dict, user: WebUser) -> dict | None:
    """The release card while step 10 waits for a person's release of the job's current locked version: which
    version, whether its figure names need confirming too (no approved metric registry yet, S08), and whether this
    person may do it (an active Reviewer or Admin who is not the job owner, rule W3). None when nothing waits."""
    from pg.analysis.input_gate.evidence import _metric_registry_ids
    from pg.db.queries import analysis_input_gate as q

    step = conn.execute("""SELECT status FROM job_steps WHERE job_id = %s AND step_no = 10 AND sub_step IS NULL
                           AND file_id IS NULL""", (job["id"],)).fetchone()
    model = _current_model(conn, job["id"])
    if step is None or step[0] in ("locked", "passed", "skipped") or model is None:
        return None
    if q.releases(conn, model[0]):
        return None
    may = user.user_id != job["owner_id"] and bool(RELEASE_ROLES & set(user.roles))
    why = None if may else ("Someone else must release it. You ran this job." if user.user_id == job["owner_id"]
                            else "Only a Reviewer or Admin can release it.")
    return {"version": str(model[1]), "confirmNames": _metric_registry_ids() is None, "canRelease": may,
            "blockedReason": why}


class ReleaseForAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(pattern=r"^[1-9][0-9]{0,5}$")       # the version the person saw on the card (item 97)


@router.post("/api/jobs/{job_id}/release-for-analysis")
def jobs_release_for_analysis(job_id: str, body: ReleaseForAnalysis, user: WebUser = Depends(current_user),
                              key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        from pg.analysis.input_gate import confirm_metric_ids, release_for_analysis
        from pg.analysis.input_gate.evidence import _metric_registry_ids
        from pg.db.queries import analysis_input_gate as q

        job = load_job(conn, job_id, ctx)
        model = _current_model(conn, job_id)
        if model is None:
            raise TivorError("refused", "REFUSED_STAGE_LOCKED", "There are no checked numbers to release yet.",
                             "Wait until the numbers are worked out twice (step 8).")
        if str(model[1]) != body.version:
            raise TivorError("changed", "VERSION_MOVED", "The numbers changed since you opened the page.",
                             "Reload the page and look again.")
        done = []
        if not q.releases(conn, model[0]):
            release_for_analysis(conn, job_id, model[1], user.user_id, via="web")   # W3 and role checks inside
            done.append("released")
        if _metric_registry_ids() is None:
            confirm_metric_ids(conn, job_id, model[1], user.user_id, via="web")
            done.append("names confirmed")
        conn.execute("SELECT pg_notify('job_changed', %s)", (job_id,))
        return Done({"job": {"id": job_id, "released": body.version,
                             "message": "Released. The analysis can start once every check before it passes."}},
                    audit_reason=f"version {body.version}: " + (", ".join(done) or "already released"))

    return run_action(user, "analysis.release", work, key=key, body=body.model_dump(),
                      path=f"/api/jobs/{job_id}/release-for-analysis")


def _scope_block(conn, user: WebUser, job_id: str) -> dict | None:
    """The scope card (05 §6.4.4): the same view as scope.get, or None before step 2 has started."""
    from services.api.routes.steps import scope_web     # steps imports load_job from here

    view = scope_web(conn, user, job_id)
    return None if view["status"] in ("not_started", "locked") else view


# ---- jobs.get ----------------------------------------------------------------------------------------------------

@router.get("/api/jobs/{job_id}")
def jobs_get(job_id: str, user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        job = load_job(conn, job_id, ctx)
        if job["status"] == "draft" and job["owner_id"] != user.user_id:
            raise not_found("job")
        files = load_files(conn, job_id)
        locked5 = step5_done_for_every_file(conn, job_id)
        is_owner = job["owner_id"] == user.user_id
        tv = trust_view(job["trust"])
        can_sign = job["status"] == "in_review" and user.user_id != job["owner_id"] \
            and bool({"reviewer", "admin"} & set(user.roles))
        blocked = None if can_sign else (
            "Someone else must approve this job. You ran it." if is_owner else
            "Analysts can't approve jobs." if not {"reviewer", "admin"} & set(user.roles) else
            "The job isn't ready for review yet.")
        eta = job["eta_minutes"]
        release = release_block(conn, job, user)
        view = {
            "id": job["id"], "code": job["code"], "clientId": job["client_id"], "clientName": job["client_name"],
            "problem": job["problem"], "status": job["status"],
            "owner": person(job["owner_id"], job["owner_name"]),
            "reviewer": person(job["reviewer_id"], job["reviewer_name"]),
            "stage": job["stage"], "stageName": STAGES[job["stage"]], "stages": stage_bar(job["stage"]),
            "stageNote": stage_note(job, files), "etaMin": str(eta) if eta is not None else None,
            "aiWaiting": job["status"] == "waiting_ai", "aiWaitMin": str(ai_wait_minutes(conn, job["id"])),
            "ai": job["ai_vendor"],
            "crossVendor": job["ai_mode"] == "cross_vendor",
            "filesComplete": job["files_complete_at"] is not None, "clockStarted": job["clock_started_at"] is not None,
            "canSayFilesComplete": is_owner and bool(files) and job["files_complete_at"] is None
            and job["status"] not in ("draft", "cancelled", "delivered"),
            "missingMonths": [], **tv, "started": iso(job["created_at"]),
            "needs": needs_for(job, files, user.user_id, conn) + release_need(release, job["id"]),
            "release": release,
            "files": [file_row(f) for f in files], "problems": problems_for(conn, job_id, files), "scope": _scope_block(conn, user, job_id),
            "delivered": None,
            "summary": None, "assumptions": [], "canSignOff": can_sign, "signOffBlockedReason": blocked,
            "checkEveryNumber": job["check_every_number"],
            "canChangeCheckEveryNumber": (is_owner or "admin" in user.roles) and not locked5
            and job["status"] not in ("delivered", "cancelled", "approved", "shipping", "in_review"),
            "coverageSummary": None, "nextStep": None, "headsUp": [], "radar": [], "solutions": [],
            "dashboardEdit": _dashboard_line(conn, job), "followups": [], "version": job_version(job, files),
        }
        return Done(view)

    return run_action(user, "jobs.get", work)


# ---- jobs.technical ----------------------------------------------------------------------------------------------

@router.get("/api/jobs/{job_id}/technical")
def jobs_technical(job_id: str, user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        job = load_job(conn, job_id, ctx)
        rows = conn.execute(
            """SELECT step_no, sub_step, file_id::text, area_key, status::text, attempt, max_attempts, started_at,
                      finished_at, skip_reason, escalation_note FROM job_steps WHERE job_id = %s
               ORDER BY step_no, sub_step NULLS FIRST, file_id NULLS FIRST, area_key NULLS FIRST""", (job_id,)).fetchall()
        steps = [{"step": f"{r[0]}{r[1] or ''}", "fileId": r[2], "area": r[3], "status": r[4], "tries": str(r[5]),
                  "maxTries": str(r[6]), "startedAt": iso(r[7]), "finishedAt": iso(r[8]), "skipReason": r[9],
                  "waitingFor": r[10][len("blocked: "):] if r[10] and r[10].startswith("blocked: ") else None}
                 for r in rows]
        from services.api.progress import progress
        return Done({"jobId": job["id"], "code": job["code"], "aiWaitMin": str(ai_wait_minutes(conn, job["id"])),
                     "steps": steps, **progress(conn, job["id"], load_files(conn, job["id"]))})

    return run_action(user, "jobs.technical", work)


# questions.list is services/api/routes/questions.py (the web twin of tools #42 and #43, harshan S7-1).


# ---- sign-off (step 14): signoff.view, signoff.approve (web only), signoff.sendBack ------------------------------
# The list is built and stored by the engine (services/orchestrator/signoff_step.py, pg.signoff.looklist); these
# routes show it and record the person's decision. The step-14 gate checks the approval again before it passes.

SIGNOFF_CHANGED = ("Something changed since you opened this page. Please look again.",
                   "The page reloads the list; tick the box again when you have looked.")


def _look_items(doc: dict | None) -> list[dict]:
    """The stored list as the page's rows (05 §6.6): glyph, bold title, why, and the recommendation line."""
    if not doc:
        return []
    titles = {g["n"]: g["title"] for g in doc["groups"]}
    out = []
    for i in doc["items"]:
        rec = i.get("rec")
        out.append({"glyph": i.get("glyph") or "!", "title": titles.get(i["n"], ""), "why": i["text"],
                    "group": i["group"], "n": str(i["n"]),
                    "rec": None if not rec else {
                        "text": rec["text"], "strength": rec["strength"], "why": rec["why"],
                        "recommend": rec["recommend"],
                        "backToStep": str(rec["back_to_step"]) if rec["back_to_step"] else None},
                    "noRecommendation": i.get("no_recommendation")})
    return out


def _signoff_state(conn, job: dict, user: WebUser) -> dict:
    from pg.signoff import approval as A, looklist

    reason = A.blocked_reason(conn, user.user_id, user.roles, job)
    ready = job["status"] == "in_review"
    doc = looklist.current(conn, job["id"]) if ready else None
    wait = A.build_check_wait(conn, job["id"]) if ready else None
    if reason is None and not ready:
        reason = "The job isn't ready for review yet."
    elif reason is None and doc is None:
        reason = "The list of things to look at is still being prepared. Open this page again in a minute."
    elif reason is None and wait:
        reason = f"{wait} You can read everything meanwhile; approval opens when the wait ends."
    return {"reason": reason, "ready": ready, "doc": doc, "wait": wait}


def _draft_urls(conn, job: dict) -> dict:
    """05 §6.6 item 2: "Open the dashboard draft" and "Open the playbook draft (PDF)", read-only (D179)."""
    from services.api.routes.drafts import draft_links

    d = draft_links(conn, str(job["id"]), job["status"])
    return {"dashboardDraftPath": d["dashboardPath"], "playbookDraftUrl": d["playbookPdfUrl"]}


def _dashboard_line(conn, job: dict) -> dict | None:
    """05 §6.4.9 item 5: from the end of step 12b until approval. The dashboard editor (6.13) is not built, so the
    line links to the read-only draft for everyone ("See the dashboard draft"); `href` is the dashboard app path."""
    from services.api.routes.drafts import draft_links

    path = draft_links(conn, str(job["id"]), job["status"])["dashboardPath"]
    return None if path is None else {"available": True, "canEdit": False, "changes": "", "href": path}


@router.get("/api/jobs/{job_id}/signoff")
def signoff_view(job_id: str, user: WebUser = Depends(current_user)):
    """Who may approve and why not, the "Things to look at" list with its recommendations and the hashes the approve
    call must send back (05 §6.6). Approval itself is web only with password and code (signoff.approve, D-18)."""
    def work(conn, ctx: Ctx) -> Done:
        job = load_job(conn, job_id, ctx)
        is_owner = job["owner_id"] == user.user_id
        if not is_owner and not {"reviewer", "admin"} & set(user.roles):
            raise TivorError("refused", "REFUSED_ROLE", "Analysts can't approve jobs.",
                             "Ask a Reviewer or Admin who did not work on this job.")
        state = _signoff_state(conn, job, user)
        doc = state["doc"] or {}
        rec = doc.get("recommendation")
        vendor = SHOWN.get(job["ai_vendor"] or "", "your team's AI")
        return Done({"jobId": job["id"], "code": job["code"], "clientName": job["client_name"],
                     "owner": person(job["owner_id"], job["owner_name"]),
                     "reviewer": person(job["reviewer_id"], job["reviewer_name"]),
                     "approverRule": live_value(conn, "approver_rule"), "canSignOff": state["reason"] is None,
                     "blockedReason": state["reason"], "ready": state["ready"], "items": _look_items(state["doc"]),
                     "groups": [{"n": str(g["n"]), "title": g["title"], "count": str(g["count"]), "note": g["note"]}
                                for g in doc.get("groups", [])],
                     "recommendation": None if not rec else {
                         "decision": rec["decision"], "text": rec["text"], "why": rec["why"], "proof": rec["proof"],
                         "backToStep": str(rec["back_to_step"]) if rec["back_to_step"] else None},
                     "reasonRequired": bool(rec and rec["decision"] == "send_back"),
                     "approvalWaitReason": state["wait"],
                     "efmSha256": doc.get("efm_sha256") or "", "lookListSha256": doc.get("look_list_sha256") or "",
                     **_draft_urls(conn, job),
                     "honestLine": f"Both readings and the separate check were done by {vendor}, in separate sessions "
                                   "and different ways. The 'Totals add up' check is done by code, so it does not "
                                   "share the AI's blind spots.",
                     "tickRequired": live_value(conn, "signoff_tick_required") is not False})

    return run_action(user, "signoff.view", work)


class SignoffApprove(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str = Field(min_length=1, max_length=500)
    code: str = Field(min_length=1, max_length=12)
    ticked: bool = False
    efm_sha256: str = Field(max_length=64)
    look_list_sha256: str = Field(max_length=64)
    reason: str | None = Field(default=None, max_length=2000)


def _step_up(user: WebUser, password: str, code: str) -> dt.datetime:
    """Password and a fresh one-time code, checked again now (05 §8.2 items 2-3), on a connection of its own so a
    wrong try is kept for the lockout even though the approval is refused."""
    from pg.audit import append
    from pg.auth import clock, provider
    from pg.db.connect import connect

    with connect() as conn:
        check = provider().step_up(conn, user.user_id, password, code)
        append(conn, actor_kind="person", channel="web", action="auth.stepup", outcome="ok" if check.ok else "refused",
               user_id=user.user_id, reason="sign-off" if check.ok else "sign-off: wrong password or code")
    if check.locked_until:
        raise TivorError("rate_limited", "RATE_LIMITED", "Too many tries. Wait 15 minutes, or ask your admin.",
                         "Wait 15 minutes, or ask your admin.")
    if not check.ok:
        raise TivorError("refused", "SESSION_EXPIRED", "That password or code didn't work. Try again.",
                         "Type your password again and the 6-digit code your app shows now.")
    return clock.now()


@router.post("/api/jobs/{job_id}/signoff/approve")
def signoff_approve(job_id: str, body: SignoffApprove, user: WebUser = Depends(current_user),
                    key: str = Depends(idempotency_key)):
    """signoff.approve (web only; there is no AI tool, D-18, X-06). 05 §8.2, checked here in this order so a person
    who may not approve never spends a code: maker-checker (CLAUDE.md §9.2 item 22), the job waits for sign-off, no
    build check inside its wait (step 10b), the page's hashes are the current ones (else 409), the tick box, a reason
    when approving against a send-back recommendation, then password + one-time code; then the signed record."""
    from pg.signoff import approval as A, looklist

    def work(conn, ctx: Ctx) -> Done:
        job = load_job(conn, job_id, ctx)
        conn.execute("SELECT 1 FROM jobs WHERE id = %s FOR UPDATE", (job_id,))
        A.check_eligible(conn, user, job)
        step = conn.execute("""SELECT status::text, started_at FROM job_steps WHERE job_id = %s AND step_no = 14
                                 AND sub_step IS NULL AND file_id IS NULL AND area_key IS NULL""", (job_id,)).fetchone()
        if job["status"] != "in_review" or step is None or step[0] != "waiting_person":
            raise stage_locked("This job is not waiting for sign-off.", "Sign-off opens when the final checks pass.")
        wait = A.build_check_wait(conn, job_id)
        if wait:
            raise stage_locked(wait, "You can read everything meanwhile; approval opens when the wait ends.")
        doc = looklist.current(conn, job_id)
        efm = looklist.efm_sha256(conn, job_id)
        if doc is None or efm is None or doc["efm_sha256"] != efm.hex():
            raise stage_locked("The list of things to look at is still being prepared.",
                               "Open this page again in a minute.")
        if body.efm_sha256 != efm.hex() or body.look_list_sha256 != doc["look_list_sha256"]:
            raise TivorError("changed", "VERSION_MOVED", *SIGNOFF_CHANGED)
        if A.latest_approval(conn, job_id, step[1]) is not None:
            raise TivorError("changed", "VERSION_MOVED", "This job is already approved.", "Open the job to see it.")
        if A.tick_required(conn) and not body.ticked:
            raise TivorError("invalid", "SCHEMA", "Tick \"I have looked at the things above\" first.",
                             "Read the list, tick the box, then approve.")
        reason = (body.reason or "").strip()
        if doc["recommendation"]["decision"] == "send_back" and not reason:
            raise TivorError("invalid", "SCHEMA", "Our recommendation is to send this job back. Tell us in one line "
                             "why you approve it anyway.", "Add your reason, or send the job back with a note.")
        step_up_at = _step_up(user, body.password, body.code)
        made = A.record(conn, job=job, reviewer_id=user.user_id, efm_sha256=efm,
                        look_list_sha256=bytes.fromhex(doc["look_list_sha256"]), step_up_at=step_up_at,
                        ticked=body.ticked, reason=reason or None)
        conn.execute("SELECT pg_notify('job_changed', %s)", (job_id,))
        return Done({"approval": {"id": made["id"], "decision": "approved", "signed": True},
                     "publishing": "after the sign-off step passes"},
                    audit_reason="approved" + (" against our send-back recommendation" if reason else ""))

    safe = {"ticked": body.ticked, "efm_sha256": body.efm_sha256, "look_list_sha256": body.look_list_sha256,
            "reason": body.reason}                       # never the password or the code (05 §8.3)
    return run_action(user, "signoff.approve", work, key=key, body=safe, path=f"/api/jobs/{job_id}/signoff/approve")


class SignoffSendBack(BaseModel):
    model_config = ConfigDict(extra="forbid")
    back_to_step: int
    note: str = Field(min_length=1, max_length=2000)


@router.post("/api/jobs/{job_id}/signoff/send-back")
def signoff_send_back(job_id: str, body: SignoffSendBack, user: WebUser = Depends(current_user),
                      key: str = Depends(idempotency_key)):
    """signoff.sendBack: the same rule as chat's pg_signoff_send_back (pg.outputs.actions, U7): an eligible
    approver, a job waiting for sign-off, step 5, 10 or 12, a note. No password (item 23). The engine marks the
    chosen step and every later one stale on its next pass (services/orchestrator/signoff_step.py)."""
    from pg.outputs.actions import send_back_apply

    def work(conn, ctx: Ctx) -> Done:
        load_job(conn, job_id, ctx)
        conn.execute("SELECT 1 FROM jobs WHERE id = %s FOR UPDATE", (job_id,))
        out = send_back_apply(conn, user, {"job_id": job_id, "back_to_step": body.back_to_step, "reason": body.note},
                              "web", audit=False)
        return Done({"approval": {"id": out["approval_id"], "decision": "sent_back"},
                     "backToStep": out["back_to_step"]}, audit_reason=f"sent back to step {out['back_to_step']}")

    return run_action(user, "signoff.sendBack", work, key=key, body=body.model_dump(),
                      path=f"/api/jobs/{job_id}/signoff/send-back")


@router.post("/api/signoff-links/{token}/open")
def signoff_link_open(token: str, user: WebUser = Depends(current_user)):
    """signoffLinks.open: the hand-off link pg_signoff_start makes (03 #49; 05 §6.6: 30 minutes, single use). Only the
    person it was made for may open it, once, while it is fresh and they may still approve; the page then opens the
    job's sign-off page. Opening it approves nothing: approval stays signoff.approve with password and code."""
    from pg.signoff import approval as A

    def work(conn, ctx: Ctx) -> Done:
        row = conn.execute("""SELECT id::text, job_id::text, user_id::text, expires_at, used_at FROM signoff_links
                              WHERE token_hash = %s""", (hashlib.sha256(token.encode()).digest(),)).fetchone()
        if row is None:
            raise not_found("sign-off link")
        link_id, job_id, owner, expires, used = row
        job = load_job(conn, job_id, ctx)
        if owner != user.user_id:
            raise TivorError("refused", "NOT_MEMBER", "This link was made for someone else.",
                             "Start sign-off in chat to get your own link, or open the job's sign-off page.")
        if used is not None or expires <= dt.datetime.now(dt.timezone.utc):
            raise TivorError("refused", "INTENT_EXPIRED", "This link has expired or was already used.",
                             "Start sign-off in chat again for a new link, or open the job's sign-off page.")
        A.check_eligible(conn, user, job)
        if conn.execute("UPDATE signoff_links SET used_at = now() WHERE id = %s AND used_at IS NULL RETURNING id",
                        (link_id,)).fetchone() is None:
            raise TivorError("refused", "INTENT_EXPIRED", "This link has expired or was already used.",
                             "Start sign-off in chat again for a new link, or open the job's sign-off page.")
        return Done({"jobId": job_id}, audit_reason="sign-off link opened")

    return run_action(user, "signoffLinks.open", work, path="/api/signoff-links/{token}/open")


# ---- legacy mock endpoints (apps/dashboard and the dev console; not registry actions) ---------------------------
# They serve mock data built from development-and-testing/testdata, so they answer only locally (deps.local_only; never in production).

def _job(job_id: str) -> dict:
    """Mock job lookup kept for services/api/routes/uploads.py (part C replaces it) and the endpoints below."""
    if job_id not in mock.JOBS:
        raise not_found("job")
    return mock.JOBS[job_id]


@router.get("/api/jobs", include_in_schema=False, dependencies=[Depends(local_only)])
def list_jobs_mock() -> dict:
    return {"mock": True, "items": [mock.job_view(j) for j in mock.JOBS.values()], "next_cursor": None}


@router.post("/api/jobs/{job_id}/run", include_in_schema=False, dependencies=[Depends(local_only)])
def run_all_steps_mock(job_id: str) -> dict:
    """The no-op walk of steps 0-15, except step 10, which asks the analysis input gate (a mock job has no locked
    model, so it stops there and is never "delivered")."""
    from services.orchestrator.main import run_job

    job = _job(job_id)
    for result in run_job(job):
        job["steps"][result["step"]] = result["status"]
    job["status"] = "delivered" if all(s == "passed" for s in job["steps"].values()) else "running"
    return {"mock": True, **mock.job_view(job)}


@router.get("/api/jobs/{job_id}/figures", include_in_schema=False, dependencies=[Depends(local_only)])
def job_figures_mock(job_id: str) -> dict:
    _job(job_id)
    return {"mock": True, "items": mock.figures(job_id)}


@router.get("/api/jobs/{job_id}/extraction/{file_id}", include_in_schema=False, dependencies=[Depends(local_only)])
def job_extraction_mock(job_id: str, file_id: str) -> dict:
    _job(job_id)
    if file_id not in mock.FILES:
        raise not_found("file")
    return {"mock": True, "extraction": mock.extraction(job_id, file_id)}
