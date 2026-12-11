"""Idempotency keys and the one way a route runs an action (02 §19.2, §19.3, §19.4; CLAUDE.md S4).

    @router.post("/api/jobs", status_code=201)
    def create_job(body: JobCreate, user: WebUser = Depends(current_user), key: str = Depends(idempotency_key)):
        return run_action(user, "jobs.create", lambda conn, ctx: ..., key=key, body=body.model_dump())

- `idempotency_key` (a FastAPI dependency) requires the `Idempotency-Key` header on every write.
- `run_action` opens the person's connection (deps.user_conn), replays a stored response for the same key and the
  same request, refuses the same key with a different request (422 IDEMPOTENCY_KEY_REUSED, "This request was already
  used for something else"), runs the work, writes one audit row (deps.audit) and stores the response for 24 hours
  in `idempotency_keys`, all in one transaction.
- A refusal (TivorError) rolls the work back, then writes its own audit row in a fresh transaction and returns the
  error envelope with `audit_id` (S4: refused actions are logged too).

Stored responses are JSON bytes (`response_enc`); they hold the same view the person already received. Encrypting
them with the client key is part C's crypto (noted in the Phase 2 report).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Callable

from fastapi import Header
from fastapi.responses import JSONResponse

from pg.core.errors import TivorError
from services.api.deps import WebUser, audit, user_conn

KEEP_HOURS = 24
_LOCK_NS = 4243            # advisory-lock namespace for one (person, key) pair


class AuditedError(TivorError):
    """A refusal that has been written to the audit log; its envelope carries `audit_id` (02 §19.4)."""

    def __init__(self, err: TivorError, audit_id: str | None):
        super().__init__(err.code, err.reason, err.message, err.fix, err.retryable, err.details)
        self.audit_id = audit_id

    def to_envelope(self) -> dict[str, Any]:
        env = super().to_envelope()
        env["error"]["audit_id"] = self.audit_id
        details = {"field_errors": None, "retry_after_s": None, "existing_draft": None, "allowed_range": None}
        env["error"]["details"] = details | (self.details or {})
        return env


def idempotency_key(idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")) -> str:
    key = (idempotency_key or "").strip()
    if not key:
        raise TivorError("invalid", "SCHEMA", "This request needs an Idempotency-Key header.",
                         "Send a new random key (a UUID) with every click.")
    if len(key) > 200:
        raise TivorError("invalid", "SCHEMA", "The Idempotency-Key header is too long.",
                         "Send a UUID as the Idempotency-Key.")
    return key


@dataclass
class Ctx:
    """What the work found out, so a refusal's audit row names the job and client too."""
    client_id: str | None = None
    job_id: str | None = None
    extra_audit: list[dict] = field(default_factory=list)   # more rows to write on success (e.g. one per rule changed)


@dataclass
class Done:
    body: dict
    status: int = 200
    audit_reason: str | None = None


def _sha(data: Any) -> bytes:
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"), default=str).encode()).digest()


def _last_audit_id(conn) -> str | None:
    """The seq of the row this transaction just wrote. The API role may not be allowed to read audit_events (part A
    gives reads to pg_audit_reader only); then there is no id to show, and nothing else breaks."""
    try:
        with conn.transaction():
            row = conn.execute("SELECT seq FROM audit_events ORDER BY seq DESC LIMIT 1").fetchone()
        return f"ae_{row[0]}" if row else None
    except Exception:
        return None


def audit_refusal(user: WebUser, action_id: str, err: TivorError, ctx: Ctx | None = None) -> AuditedError:
    ctx = ctx or Ctx()
    try:
        with user_conn(user) as conn:
            audit(conn, user, action_id, "refused", reason=err.reason, client_id=ctx.client_id, job_id=ctx.job_id)
            audit_id = _last_audit_id(conn)
    except Exception:          # the refusal itself must still reach the person
        audit_id = None
    return AuditedError(err, audit_id)


def run_action(user: WebUser, action_id: str, work: Callable[[Any, Ctx], Done], *, key: str | None = None,
               body: Any = None, path: str = "") -> JSONResponse:
    """Run one registry action for one person: idempotency, the work, the audit row, all in one transaction."""
    ctx = Ctx()
    try:
        with user_conn(user) as conn:
            request_sha = key_hash = None
            if key is not None:
                key_hash = hashlib.sha256(key.encode()).digest()
                request_sha = _sha({"action": action_id, "path": path, "body": body})
                conn.execute("SELECT pg_advisory_xact_lock(%s, hashtext(%s))", (_LOCK_NS, f"{user.user_id}:{key}"))
                conn.execute("""DELETE FROM idempotency_keys WHERE user_id = %s AND key_hash = %s
                                  AND created_at < now() - make_interval(hours => %s)""",
                             (user.user_id, key_hash, KEEP_HOURS))
                stored = conn.execute("""SELECT action_id, request_sha, response_enc FROM idempotency_keys
                                         WHERE user_id = %s AND key_hash = %s""", (user.user_id, key_hash)).fetchone()
                if stored is not None:
                    if stored[0] != action_id or bytes(stored[1]) != request_sha:
                        raise TivorError("invalid", "IDEMPOTENCY_KEY_REUSED",
                                         "This request was already used for something else.",
                                         "Try again; the page makes a new key for every click.")
                    saved = json.loads(bytes(stored[2]))
                    return JSONResponse(saved["body"], status_code=saved["status"],
                                        headers={"Idempotent-Replay": "true"})
            done = work(conn, ctx)
            audit(conn, user, action_id, "ok", reason=done.audit_reason, client_id=ctx.client_id, job_id=ctx.job_id)
            for row in ctx.extra_audit:
                audit(conn, user, row.get("action", action_id), "ok", reason=row.get("reason"),
                      client_id=row.get("client_id", ctx.client_id), job_id=row.get("job_id", ctx.job_id))
            if key is not None:
                conn.execute("""INSERT INTO idempotency_keys (key_hash, user_id, action_id, request_sha, response_enc)
                                VALUES (%s, %s, %s, %s, %s)""",
                             (key_hash, user.user_id, action_id, request_sha,
                              json.dumps({"status": done.status, "body": done.body}, default=str).encode()))
            return JSONResponse(done.body, status_code=done.status)
    except AuditedError:
        raise
    except TivorError as err:
        raise audit_refusal(user, action_id, err, ctx) from None
