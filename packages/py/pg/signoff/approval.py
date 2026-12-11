"""Who may approve, and the signed approval record (02 §7.4; 04 step 14, §16; 05 §6.6, §8.2; CLAUDE.md §9.2 item 22).

    check_eligible(conn, user, job)            # raises REFUSED_MAKER_CHECKER (the one maker-checker rule in code)
    blocked_reason(conn, user, job)            # the same rule as a plain sentence for the page, or None
    build_check_wait(conn, job_id)             # None, or the plain reason approval must wait (step 10b)
    record(conn, ...)                          # the approval row, signed with the KMS signing key (web only)
    verify(conn, job, approval) -> checks      # what the step-14 gate checks before it passes

There is no approve tool for an AI (D-18, X-06): `record` is called only by the web route signoff.approve after the
person's password and a fresh one-time code were checked on that same request. The database trigger
(approvals_maker_checker, 0001) checks the maker-checker rule a second time.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from pg.core import canonical
from pg.core.errors import TivorError

SIGNED_FIELDS = ("job_id", "efm_sha256", "look_list_sha256", "reviewer_id", "decision", "step_up_at", "created_at")


def _setting(conn, key: str, default: Any) -> Any:
    row = conn.execute("SELECT value FROM settings WHERE key = %s", (key,)).fetchone()
    return default if row is None or row[0] is None else row[0]


def tick_required(conn) -> bool:
    return _setting(conn, "signoff_tick_required", True) is not False


def _strict(conn) -> bool:
    value = _setting(conn, "strict_reviewer_independence", True)
    if isinstance(value, dict):
        value = value.get("enabled", True)
    return value is not False


def did_work(conn, job_id: str, user_id: str) -> bool:
    """An accepted worker, voter or resolver task on the job (tester tasks are allowed and listed)."""
    return conn.execute(
        """SELECT 1 FROM submissions s JOIN tasks t ON t.id = s.task_id
           WHERE t.job_id = %s AND s.user_id = %s AND t.role_class IN ('worker', 'voter', 'resolver')
             AND s.verdict = 'accepted' LIMIT 1""", (job_id, user_id)).fetchone() is not None


def blocked_reason(conn, user_id: str, roles, job: dict) -> str | None:
    """The plain reason this person may not approve this job, or None (05 §6.6 "Who can approve")."""
    roles = set(roles or ())
    if user_id == job["owner_id"]:
        return "Someone else must approve this job. You ran it."
    if not {"reviewer", "admin"} & roles:
        return "Only a reviewer or an admin can approve a job."
    rule = _setting(conn, "approver_rule", "any_eligible")
    if rule == "assigned_only" and user_id != job.get("reviewer_id"):
        return "Only the reviewer picked for this job can approve it."
    if rule == "admins_only" and "admin" not in roles:
        return "Only an admin can approve jobs."
    if _strict(conn) and did_work(conn, job["id"], user_id):
        return "You worked on this job, so you can't approve it. Another reviewer can."
    return None


def check_eligible(conn, user, job: dict) -> None:
    """CLAUDE.md §9.2 item 22: raises REFUSED_MAKER_CHECKER when `user` may not approve or send back `job`."""
    if blocked_reason(conn, user.user_id, user.roles, job) is not None:
        raise TivorError("refused", "REFUSED_MAKER_CHECKER",
                         "You cannot sign off this job: a different person must check work they did not make.",
                         "Ask an eligible reviewer or admin to start sign-off.")


def build_check_wait(conn, job_id: str) -> str | None:
    """Why approval must wait, or None. Step 10b: a build check still inside its wait. Re-check jobs (04 §16 group 17,
    change request H-3): a figure of last quarter that changed and no person has confirmed yet. The page, the approve
    action and the step-14 gate all ask this one question."""
    from pg.prescribe.handoff import delivery_readiness

    (open_restated,) = conn.execute(
        "SELECT count(*) FROM rediag_restatements WHERE job_id = %s AND confirmed_by IS NULL", (job_id,)).fetchone()
    if open_restated:
        return (f"{open_restated} figure(s) of last quarter changed in this quarter's records and a person has not "
                "confirmed them yet. Confirm them on the job page first.")
    ready = delivery_readiness(conn, job_id)
    return None if ready["ready"] else ready["reason"]


def efm_now(conn, job_id: str) -> bytes | None:
    from pg.signoff.looklist import efm_sha256
    return efm_sha256(conn, job_id)


def signed_body(row: dict) -> bytes:
    """The canonical JSON of exactly the 02 §7.4 fields (hashes as hex, times as ISO-8601 UTC)."""
    def iso(t):
        return t.astimezone(dt.timezone.utc).isoformat() if t is not None else None
    return canonical.dumps({"job_id": str(row["job_id"]), "efm_sha256": bytes(row["efm_sha256"]).hex(),
                            "look_list_sha256": bytes(row["look_list_sha256"]).hex(),
                            "reviewer_id": str(row["reviewer_id"]), "decision": row["decision"],
                            "step_up_at": iso(row["step_up_at"]), "created_at": iso(row["created_at"])})


def record(conn, *, job: dict, reviewer_id: str, efm_sha256: bytes, look_list_sha256: bytes, step_up_at: dt.datetime,
           ticked: bool, reason: str | None) -> dict:
    """Insert the signed approval (decision 'approved', via 'web'). The caller has checked everything first."""
    from pg.crypto import get_kms
    from pg.crypto.envelope import encrypt_value
    from pg.crypto.keys import client_dek

    approval_id = str(uuid.uuid4())
    created = conn.execute("SELECT now()").fetchone()[0]
    row = {"job_id": job["id"], "efm_sha256": efm_sha256, "look_list_sha256": look_list_sha256,
           "reviewer_id": reviewer_id, "decision": "approved", "step_up_at": step_up_at, "created_at": created}
    kms = get_kms()
    signature = kms.sign(kms.key_id, signed_body(row))
    reason_enc = None
    if reason:
        dek, _ = client_dek(conn, job["client_id"])
        reason_enc = encrypt_value(dek, reason.encode("utf-8"), table="approvals",
                                   column="reason_against_recommendation_enc", row_id=approval_id)
    conn.execute(
        """INSERT INTO approvals (id, job_id, client_id, reviewer_id, efm_sha256, look_list_sha256, decision, via,
                                  step_up_at, signature, kms_sign_key_id, created_at, ticked,
                                  reason_against_recommendation_enc)
           VALUES (%s, %s, %s, %s, %s, %s, 'approved', 'web', %s, %s, %s, %s, %s, %s)""",
        (approval_id, job["id"], job["client_id"], reviewer_id, efm_sha256, look_list_sha256, step_up_at, signature,
         kms.key_id, created, ticked, reason_enc))
    return {"id": approval_id, "decision": "approved", "signed": True, "created_at": created}


def signature_ok(row: dict) -> bool:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    from pg.crypto import get_kms
    if not row.get("signature") or not row.get("kms_sign_key_id"):
        return False
    try:
        public = serialization.load_der_public_key(get_kms().get_public_key(row["kms_sign_key_id"]))
    except Exception:                                   # unknown or disabled key: the record cannot be trusted
        return False
    try:
        public.verify(bytes(row["signature"]), signed_body(row), ec.ECDSA(hashes.SHA256()))
        return True
    except InvalidSignature:
        return False


def latest_approval(conn, job_id: str, since: dt.datetime | None) -> dict | None:
    row = conn.execute(
        """SELECT id::text, job_id::text, reviewer_id::text, efm_sha256, look_list_sha256, decision, via, step_up_at,
                  signature, kms_sign_key_id, created_at, ticked, reason_against_recommendation_enc IS NOT NULL
           FROM approvals WHERE job_id = %s AND decision = 'approved'
             AND (%s::timestamptz IS NULL OR created_at >= %s::timestamptz)
           ORDER BY created_at DESC, id DESC LIMIT 1""", (job_id, since, since)).fetchone()
    if row is None:
        return None
    keys = ("id", "job_id", "reviewer_id", "efm_sha256", "look_list_sha256", "decision", "via", "step_up_at",
            "signature", "kms_sign_key_id", "created_at", "ticked", "has_reason")
    return dict(zip(keys, row))


def verify(conn, job: dict, approval: dict, look_list: dict | None) -> list[dict]:
    """The step-14 gate's checks on one approval row (each {check_id, pass, note}); all must pass."""
    efm = efm_now(conn, job["id"])
    roles = conn.execute("SELECT roles::text[] FROM users WHERE id = %s AND status = 'active'",
                         (approval["reviewer_id"],)).fetchone()
    blocked = blocked_reason(conn, approval["reviewer_id"], roles[0] if roles else (), job)
    rec = (look_list or {}).get("recommendation") or {}
    checks = [
        {"check_id": "efm_current", "pass": efm is not None and bytes(approval["efm_sha256"]) == efm,
         "note": "the approval names the current locked numbers"},
        {"check_id": "look_list_current", "pass": look_list is not None
         and bytes(approval["look_list_sha256"]).hex() == look_list.get("look_list_sha256"),
         "note": "the approval names the current list of things to look at"},
        {"check_id": "maker_checker", "pass": blocked is None,
         "note": blocked or "a person other than the owner, who did no worker, voter or resolver task"},
        {"check_id": "step_up", "pass": approval["via"] == "web" and approval["step_up_at"] is not None,
         "note": "password and a fresh one-time code on the web page"},
        {"check_id": "ticked", "pass": bool(approval["ticked"]) or not tick_required(conn),
         "note": "the box \"I have looked at the things above\" was ticked"},
        {"check_id": "reason_against_recommendation",
         "pass": rec.get("decision") != "send_back" or bool(approval["has_reason"]),
         "note": "approving against a send-back recommendation carries the reviewer's reason"},
        {"check_id": "signature", "pass": signature_ok(approval), "note": "the record is signed with the KMS key"},
    ]
    return checks
