"""Settings → Activity log (05 §6.7.5; 02 §19.5 `audit.query`, R-107, CLAUDE.md S4).

    GET /api/activity?limit=&cursor=&person=&job=&outcome=     (also at the spec path GET /api/audit)
    → {"items": [{"id","at","who","what","outcome","reason","channel","job_id","client_id","client","text"}],
       "next_cursor": "…" | null}

Admins see every row; everyone else sees only their own (asking for another person's rows is refused and logged).
Newest first, cursor pagination (02 §19.2: limit 1..50, default 20). Rows are read through the database function
`audit_activity()` (db/migrations/0008_audit_role.sql), which applies the same who-sees-what rule in the database.

Every row is plain words (05 §3.2, §3.3): "Priya Raman: Tried to approve a job for Sample Textiles. Not allowed:
someone else must approve a job you ran." A refusal's reason is the plain message for its reason code (02 §19.4);
free-text reasons are shown only when they are plain words, otherwise a general sentence. Chat-made actions end
with "(in Claude)" or "(in ChatGPT)".
"""

from __future__ import annotations

import base64
import re
import uuid

from fastapi import APIRouter, Depends, Request

from pg.core.errors import TivorError
from services.api.deps import WebUser, audit, current_user, require_roles, user_conn

router = APIRouter()

ALLOWED_PARAMS = {"limit", "cursor", "person", "job", "outcome"}
OUTCOMES = {"ok", "refused", "error"}
DEFAULT_LIMIT, MAX_LIMIT = 20, 50

# ---------------------------------------------------------------- plain words

# 05-UI.md §3.2 (the only list). Used here only as a guard on free-text reasons written by other code.
BANNED_WORDS = (
    "gate", "layer", "tester", "test agent", "route", "vendor", "model", "llm", "lane", "recipe", "template",
    "parser", "locator", "schema", "extraction", "extract", "reconciliation", "reconcile", "mcp", "connector",
    "task", "lease", "worker", "provenance", "pipeline", "step", "g5", "g14", "unproven", "proved", "needs review",
    "confidence", "accuracy", "agent", "orchestrator", "hash", "efm", "freeze", "override", "accept anyway",
    "radar", "module", "registry", "lever", "guarantee", "guaranteed", "back-test", "backtest", "champion",
    "challenger", "drift", "structural break", "interval", "quantile", "probability", "token", "oauth", "api",
)
_BANNED_RE = re.compile(r"\b(" + "|".join(re.escape(w) for w in BANNED_WORDS) + r")\b", re.IGNORECASE)

# The closed reason list of 02 §19.4, each as the end of "Not allowed: …" (05 §3.3 "Refusals are explained").
REASON_WORDS = {
    "SESSION_EXPIRED": "the sign-in had run out.",
    "REFUSED_SCOPE": "that is outside what this sign-in may do.",
    "REFUSED_IP": "the request came from an address that is not allowed.",
    "REFUSED_DOOR_OFF": "that way in is switched off.",
    "REFUSED_FLAG": "that feature is switched off.",
    "REFUSED_ACTION_TYPE": "that kind of action is not allowed for this role.",
    "NOT_MEMBER": "this person is not on that client's team.",
    "REFUSED_ROLE": "this person's role in Tivor cannot do this.",
    "REFUSED_MAKER_CHECKER": "someone else must approve a job you ran.",
    "REFUSED_PLAN": "a personal AI plan can only work on sample clients, not real ones.",
    "REFUSED_PRESENCE": "nobody was signed in and present to watch this AI work.",
    "REFUSED_STAGE_LOCKED": "an earlier stage of the job has not passed its checks yet.",
    "REFUSED_SAME_SESSION": "this check must be done in a separate, fresh chat.",
    "REFUSED_SAME_ROUTE": "this check must be done a different way from the first reading.",
    "REFUSED_CANARY": "this chat had seen work it must stay independent from.",
    "REFUSED_PREFER_OTHER_PERSON": "this check is kept for a different person for a while.",
    "REFUSED_LEASE_CAP": "this person already holds as much AI work as allowed at once.",
    "REFUSED_BUDGET": "this person's monthly AI-work hours are used up.",
    "REFUSED_WRONG_AI": "this job runs on a different AI, or no AI is connected yet.",
    "REFUSED_MODEL": "Tivor does not accept work from that version of the AI.",
    "REFUSED_PREFLIGHT": "the checks before starting a real client job were not complete.",
    "REFUSED_SECOND_WRITER": "someone else is already writing this report.",
    "REFUSED_LEGAL_HOLD": "this client's records are on legal hold.",
    "JOB_BUSY": "the job was busy with another change.",
    "LEASE_EXPIRED": "the time to finish this piece of AI work ran out.",
    "RETRY_LIMIT": "the number of tries for this part of the job was used up.",
    "INTENT_EXPIRED": "the confirmation ran out after 10 minutes.",
    "NONCE_MISSING": "only the person can confirm this, by pressing Confirm.",
    "NOT_FOUND": "it was not found, or this person cannot see it.",
    "VERSION_MOVED": "the job changed in the meantime.",
    "DUPLICATE_FILE": "the same file is already in this job.",
    "DRAFT_EXISTS": "a matching draft already exists.",
    "SCHEMA": "some details were missing or not allowed.",
    "NUMERAL_SCAN": "the AI typed a number itself; numbers must come from our calculations.",
    "LOCATOR_MISMATCH": "a number did not match the original file at the place given.",
    "IDEMPOTENCY_KEY_REUSED": "this request was already used for something else.",
    "EVIDENCE_UNCONFIRMED": "a figure behind the recommendation could not be confirmed in the original.",
    "COVERAGE_INCOMPLETE": "not every number that had to be checked against the original was checked.",
    "SOLUTION_NOT_TESTED": "the suggested fix had not had its separate check.",
    "ASSUMPTION_IN_HEADLINE": "an assumption was used in a headline.",
    "INTERNAL_ID_IN_TEXT": "the text showed an internal reference.",
    "OPEN_READING_AS_FACT": "an unsettled reading was stated as a fact.",
    "ABSENCE_CLAIM_FALSE": "the text said something was missing when it was not.",
    "MATCH_NOT_TIED": "the payment and the invoices named do not add up exactly.",
    "MATCH_DEDUCTION_NOT_RECORD": "a deduction named is not one of the records.",
    "MATCH_DEDUCTION_WRONG_KIND": "a deduction named is not the kind of record claimed, or not for these invoices.",
    "MATCH_DEDUCTION_REUSED": "a deduction was used more than once.",
    "MATCH_INVOICE_OVERDRAWN": "an invoice would be paid more than what is left open on it.",
    "MATCH_PARTY_UNLINKED": "an invoice or deduction belongs to another customer with no confirmed link.",
    "MATCH_CURRENCY_NO_RECORD": "matching across currencies is not done yet.",
    "MATCH_RECEIPT_NOT_ELIGIBLE": "this payment cannot be matched here (already matched, held, or for a person to choose).",
    "MATCH_TOO_MANY_INVOICES": "more invoices were named than one payment may pay.",
    "MATCH_ALLOCATION_MISSTATED": "the payment pays the last invoice in full, so it is not a part payment.",
    "INPUTS_NOT_READY": "the files or answers it needs are not ready yet.",
    "RATE_LIMITED": "too many requests in a short time.",
    "QUEUE_EMPTY": "there was no AI work waiting.",
    "QUOTA_EXCEEDED": "the daily limit was reached.",
    "INTERNAL": "something went wrong on our side.",
}
GENERAL_REFUSAL = "Tivor's rules do not allow this."
GENERAL_ERROR = "something went wrong on our side."

# What the person did, as the start of a sentence (02 §19.5 action ids; MCP tool names as "tool.<name>").
ACTION_WORDS = {
    "auth.password": "Signed in with a password", "auth.totp": "Entered a sign-in code",
    "auth.enrol": "Set up a password and code app", "auth.logout": "Signed out", "auth.login": "Signed in",
    "me.get": "Opened their profile", "presence.checkin": "Checked in as present", "home.get": "Opened Home",
    "clients.list": "Looked at the client list", "clients.create": "Added a client",
    "clients.get": "Opened a client", "clients.update": "Changed a client's details",
    "clients.dashboardStyle": "Changed a client's dashboard style", "clients.dashboardStyles": "Looked at the dashboard styles",
    "clients.delete": "Asked to delete a client's records", "clients.legalHold": "Changed a client's legal hold",
    "clients.sources": "Changed a client's record sources", "facts.list": "Looked at a client's facts",
    "facts.add": "Added a client fact", "reviewers.candidates": "Looked for a reviewer",
    "checklist.draft": "Drafted the client's file checklist", "connectors.status": "Looked at a client's connections",
    "connectLinks.create": "Made a connect link for a client", "connectors.revoke": "Disconnected a client's system",
    "jobs.createDraft": "Started a new job draft", "jobs.create": "Started a job", "jobs.get": "Opened a job",
    "jobs.technical": "Opened a job's details", "jobs.filesComplete": "Said all the files are in",
    "jobs.aiSwitch": "Switched the AI for a job", "jobs.checkEveryNumber": "Changed the check-every-number switch",
    "jobs.cancel": "Cancelled a job", "uploads.create": "Started an upload", "uploads.complete": "Uploaded a file",
    "uploads.remove": "Removed a file", "uploadLinks.create": "Made an upload link",
    "uploadLinks.open": "Opened an upload link", "files.viewLink": "Opened a file",
    "intake.confirm": "Confirmed a file's details", "scope.get": "Looked at the areas to check",
    "scope.confirm": "Confirmed the areas to check", "recipe.get": "Looked at how a file is read",
    "recipe.confirm": "Confirmed how a file is read", "recipe.map": "Matched a file's columns",
    "checks.detail": "Looked at a file's checks", "verification.get": "Looked at a file's checks",
    "recommendations.get": "Looked at a recommendation", "evidence.open": "Opened the proof for a recommendation",
    "disagreements.resolve": "Settled a difference between two readings",
    "escalation.decide": "Decided what to do about a problem", "gate.decision": "Decided what to do about a file",
    "gate.decide": "Ran the checks for a stage", "retry.request": "Asked for another try",
    "freeze.redo": "Locked the numbers again", "labels.queue": "Looked at the sorting questions",
    "labels.decide": "Sorted some records", "compute.status": "Looked at the calculations",
    "questions.list": "Looked at the questions", "questions.answer": "Answered a question",
    "questions.finish": "Finished the questions", "issues.judge": "Decided on an issue",
    "verify.query": "Looked up some numbers", "finalCheck.status": "Looked at the final checks",
    "signoff.view": "Opened the sign-off page", "signoff.approve": "Tried to approve a job",
    "signoff.sendBack": "Sent a job back", "signoff.remind": "Sent a sign-off reminder",
    "outputs.links": "Opened the finished reports", "ai.status": "Looked at their AI helper",
    "ai.test": "Tested their AI helper", "ai.instructions": "Opened the AI helper instructions",
    "ai.disconnect": "Disconnected their AI helper", "aiWork.mine": "Looked at their AI work",
    "aiWork.release": "Gave back a piece of AI work", "aiWork.releaseFor": "Gave back someone's AI work",
    "team.list": "Looked at the team", "team.invite": "Invited someone to the team",
    "team.change": "Changed a team member's access", "rules.get": "Looked at the rules",
    "rules.update": "Changed a rule", "audit.query": "Opened the activity log",
    "audit.exportLink": "Downloaded the activity log", "explore.search": "Searched a job's records",
    "explore.record": "Opened a record", "explore.figure": "Opened where a number came from",
    "explore.matches": "Looked at how records match", "asks.create": "Asked their AI helper something",
    "asks.list": "Looked at their questions for the AI helper", "problems.report": "Reported a problem",
    "viewers.list": "Looked at a client's dashboard viewers", "viewers.invite": "Invited a client viewer",
    "viewers.suspend": "Suspended a client viewer", "publications.withdraw": "Withdrew a published dashboard",
    "paperwork.record": "Recorded paperwork", "notifications.prefs": "Changed their notifications",
    "metrics.calculate": "Calculated the job's figures", "model.release": "Released the locked numbers",
    "intent.prepare": "Prepared a change to confirm", "intent.commit": "Confirmed a change",
    "task.claim": "Took a piece of AI work", "buildCheck.answer": "Answered a build check",
    "opportunity.update": "Moved an opportunity", "followup.done": "Marked a follow-up done",
    "dashboard.edit": "Changed a dashboard's layout",
}
TOOL_WORDS = {
    "pg_task_claim": "Took a piece of AI work", "pg_task_release": "Gave back a piece of AI work",
    "pg_task_inputs": "Opened the files for a piece of AI work", "pg_task_brief": "Opened the instructions for "
    "a piece of AI work", "pg_task_heartbeat": "Kept a piece of AI work open", "pg_tasks_list": "Looked at AI work",
    "pg_whoami": "Checked who is signed in", "pg_session_start": "Started a fresh chat for AI work",
    "pg_checkin": "Checked in as present", "pg_checkin_prepare": "Prepared a check-in",
    "pg_job_create": "Started a job", "pg_job_get": "Opened a job", "pg_jobs_list": "Looked at jobs",
    "pg_home": "Opened Home", "pg_clients_list": "Looked at the client list", "pg_client_get": "Opened a client",
    "pg_answer": "Answered a question", "pg_questions": "Looked at the questions",
    "pg_signoff_start": "Opened the sign-off page", "pg_verify": "Looked up some numbers",
    "pg_report_problem": "Reported a problem", "pg_upload_link_create": "Made an upload link",
}
_CHAT_NAMES = {"claude": "Claude", "chatgpt": "ChatGPT"}


def _plain_or(text: str | None, fallback: str) -> str:
    if text and _BANNED_RE.search(text) is None and not re.search(r"[_{}<>]|\b(?!AI\b)[A-Z]{2,}\b", text):
        return text
    return fallback


def action_words(action: str) -> str:
    if action in ACTION_WORDS:
        return ACTION_WORDS[action]
    if action.startswith("tool."):
        tool = action[len("tool."):]
        return TOOL_WORDS.get(tool) or TOOL_WORDS.get(tool.removesuffix("_prepare")) or "Used Tivor from chat"
    words = re.sub(r"([a-z])([A-Z])", r"\1 \2", action).replace(".", " ").replace("_", " ").strip().lower()
    return _plain_or(words.capitalize(), "Did something in Tivor") if words else "Did something in Tivor"


def reason_words(outcome: str, reason: str | None) -> str | None:
    """The plain explanation that follows "Not allowed: " (refusals) or "It did not work: " (errors)."""
    if outcome == "ok":
        return None
    code = (reason or "").split(":", 1)[0].strip()
    if code in REASON_WORDS:
        return REASON_WORDS[code]
    fallback = GENERAL_REFUSAL if outcome == "refused" else GENERAL_ERROR
    text = _plain_or((reason or "").strip(), "")
    if not text:
        return fallback
    text = text[0].lower() + text[1:]
    return text if text.endswith(".") else text + "."


def who_words(row: dict) -> str:
    if row["actor_kind"] == "system" or (row["user_id"] is None and row["actor_kind"] in ("code", "system")):
        return "Tivor"
    if row["actor_kind"] == "client_viewer":
        return "A client viewer"
    name = row["display_name"] or ("Someone" if row["user_id"] else "Tivor")
    return name


def _item(row: dict) -> dict:
    who = who_words(row)
    what = action_words(row["action"])
    reason = reason_words(row["outcome"], row["reason"])
    channel = (f"in {_CHAT_NAMES[row['vendor']]}" if row["channel"] == "mcp" and row["vendor"] in _CHAT_NAMES
               else "in chat" if row["channel"] == "mcp" else None)
    sentence = what + (f" for {row['client_name']}" if row["client_name"] else "") + "."
    if row["outcome"] == "refused":
        sentence += f" Not allowed: {reason}"
    elif row["outcome"] == "error":
        sentence += f" It did not work: {reason}"
    if channel:
        sentence += f" ({channel})"
    return {
        "id": f"ae_{row['seq']}",
        "at": row["at"].isoformat().replace("+00:00", "Z"),
        "who": who,
        "what": what,
        "outcome": row["outcome"],
        "reason": reason,
        "channel": channel,
        "job_id": str(row["job_id"]) if row["job_id"] else None,
        "client_id": str(row["client_id"]) if row["client_id"] else None,
        "client": row["client_name"],
        "text": f"{who}: {sentence}",
    }


# ---------------------------------------------------------------- query parsing

def _invalid(message: str, fix: str) -> TivorError:
    return TivorError("invalid", "SCHEMA", message, fix)


def _uuid_param(value: str | None, what: str) -> str | None:
    if value is None or value == "":
        return None
    try:
        return str(uuid.UUID(value))
    except ValueError:
        raise _invalid(f"That {what} was not recognised.", f"Pick the {what} from the list and try again.") from None


def encode_cursor(seq: int) -> str:
    return base64.urlsafe_b64encode(f"seq:{seq}".encode()).decode().rstrip("=")


def decode_cursor(cursor: str | None) -> int | None:
    if not cursor:
        return None
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        kind, seq = raw.split(":", 1)
        if kind != "seq" or not seq.isdigit() or int(seq) < 1:
            raise ValueError
        return int(seq)
    except ValueError:
        raise _invalid("That page link has run out.", "Open the activity log again from the start.") from None


def _limit(value: str | None) -> int:
    if value is None or value == "":
        return DEFAULT_LIMIT
    if not value.isdigit() or not 1 <= int(value) <= MAX_LIMIT:
        raise _invalid("Ask for between 1 and 50 rows at a time.", "Change the number of rows and try again.")
    return int(value)


# ---------------------------------------------------------------- the endpoint

ROW_NAMES = ("seq", "at", "actor_kind", "user_id", "display_name", "vendor", "channel", "action", "client_id",
             "client_name", "job_id", "outcome", "reason")


def activity_rows(conn, person: str | None, job: str | None, outcome: str | None, before: int | None,
                  limit: int) -> list[dict]:
    """Rows of the database's `audit_activity()` (admins: every row; others: their own, by `app.user_id`), newest
    first. Shared by `audit.query` (web) and `pg_audit_query` (MCP #79); `item()` turns a row into plain words."""
    rows = conn.execute(
        """SELECT seq, at, actor_kind, user_id, display_name, vendor, channel, action, client_id,
                  client_name, job_id, outcome, reason
             FROM audit_activity(%s::uuid, %s::uuid, %s, %s, %s)""",
        (person, job, outcome, before, limit)).fetchall()
    return [dict(zip(ROW_NAMES, r)) for r in rows]


item = _item


@router.get("/api/activity")
@router.get("/api/audit")
def activity(request: Request, user: WebUser = Depends(current_user)) -> dict:
    params = request.query_params
    unknown = sorted(set(params) - ALLOWED_PARAMS)
    if unknown:
        raise _invalid("Some filters are not allowed.", "Use person, job, outcome, limit and cursor only.")
    limit = _limit(params.get("limit"))
    before = decode_cursor(params.get("cursor"))
    person = _uuid_param(params.get("person"), "person")
    job = _uuid_param(params.get("job"), "job")
    outcome = params.get("outcome") or None
    if outcome is not None and outcome not in OUTCOMES:
        raise _invalid("That filter was not recognised.", "Choose All, Refused only or Only me.")

    with user_conn(user) as conn:
        if person is not None and person != user.user_id:
            try:
                require_roles(user, "admin")          # 05 §6.7.5: others see only their own entries
            except TivorError as err:
                audit(conn, user, "audit.query", "refused", reason=err.reason, job_id=job)
                conn.commit()                         # keep the refusal row (S3, S4) before raising
                raise
        rows = activity_rows(conn, person, job, outcome, before, limit + 1)
    page, more = rows[:limit], len(rows) > limit
    return {"items": [_item(r) for r in page], "next_cursor": encode_cursor(page[-1]["seq"]) if more else None}
