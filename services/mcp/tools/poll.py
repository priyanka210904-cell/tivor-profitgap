"""#82 pg_poll (03 §8.2, class R) and the server-side handle API for long work (03 §5.7).

A tool whose work might take longer than 60 seconds makes a handle and returns at once:

    from services.mcp.tools.poll import make_handle, pending_reply     # import inside the function (see below)
    handle = make_handle(conn, me.user_id, "page_render", client_id=cid, job_id=jid, eta_s=90)
    return pending_reply(handle, eta_s=90)              # {"handle", "eta_s", "status": "pending", ...}

Background code then calls `set_progress(conn, handle, done=, total=)` (optional) and finally
`complete_handle(conn, handle, result)` or `complete_handle(conn, handle, error={"message", "fix"})`.
A result that is ready at once but too big for one reply can be stored with `make_handle(..., result=...)`.

Rules: a handle belongs to the person whose call made it; another person's handle, a malformed or unknown one is
NOT_FOUND (never says which); an expired one is NOT_FOUND saying it expired. Pending answers carry `retry_after_s`
and the poll cap; an early repeat (before retry_after_s) or a poll past the cap is RATE_LIMITED. A finished result
is always returned. Results are stored encrypted with the client key when the handle names a client.

Import note: this module registers the tool on `mcp`, so modules imported by services/mcp/server.py must import
`make_handle` inside a function, not at module top (server.py is not finished loading at that point).
"""

from __future__ import annotations

import json
import uuid
from typing import Any, TypedDict

from pg.core.errors import TivorError
from pg.crypto.envelope import decrypt_value, encrypt_value
from pg.crypto.keys import client_dek
from pg.db.connect import connect
from services.mcp.caller import current_caller, visible_clients
from services.mcp.server import mcp

PREFIX = "hd_"
DEFAULT_TTL_MINUTES = 60           # a handle (pending or done) is served for this long; default, owner can change
DONE_GRACE_MINUTES = 15            # a result finished near the end of its life stays this long after completion
DEFAULT_MAX_POLLS = 60
MIN_RETRY_S, MAX_RETRY_S = 5, 60


# --- the server-side API ---------------------------------------------------------------------------------------

def _id(handle: str) -> uuid.UUID | None:
    if not isinstance(handle, str) or not handle.startswith(PREFIX):
        return None
    try:
        value = uuid.UUID(hex=handle[len(PREFIX):])
    except ValueError:
        return None
    return value if handle[len(PREFIX):] == value.hex else None


def _seal(conn, client_id: str | None, row_id: str, column: str, value: Any) -> bytes:
    data = json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")
    if client_id is None:
        return data
    dek, _ = client_dek(conn, client_id)
    return encrypt_value(dek, data, table="handles", column=column, row_id=row_id)


def _open(conn, client_id: str | None, row_id: str, column: str, blob) -> Any:
    if blob is None:
        return None
    data = bytes(blob)
    if client_id is not None:
        dek, _ = client_dek(conn, client_id, create=False)
        data = decrypt_value(dek, data, table="handles", column=column, row_id=row_id)
    return json.loads(data)


def make_handle(conn, user_id: str, kind: str, *, client_id: str | None = None, job_id: str | None = None,
                eta_s: int = 30, ttl_minutes: int = DEFAULT_TTL_MINUTES, max_polls: int = DEFAULT_MAX_POLLS,
                result: Any = None) -> str:
    """Create a handle for `user_id` (the caller of the tool that started the work) and return it ("hd_<32 hex>").
    With `result`, the handle is created already done (e.g. an output too big for one reply)."""
    row_id = uuid.uuid4()
    conn.execute(
        """INSERT INTO handles (id, user_id, client_id, job_id, kind, eta_s, max_polls, expires_at)
           VALUES (%s, %s, %s, %s, %s, %s, %s, now() + make_interval(mins => %s))""",
        (row_id, user_id, client_id, job_id, kind, int(eta_s), int(max_polls), int(ttl_minutes)))
    handle = PREFIX + row_id.hex
    if result is not None:
        complete_handle(conn, handle, result)
    return handle


def set_progress(conn, handle: str, *, done: int, total: int | None = None) -> None:
    """Record structural progress (pages, files) for a pending handle."""
    conn.execute("UPDATE handles SET progress_done = %s, progress_total = %s WHERE id = %s AND status = 'pending'",
                 (int(done), None if total is None else int(total), _id(handle)))


def complete_handle(conn, handle: str, result: Any = None, *, error: dict | None = None) -> None:
    """Finish a handle with its result (any JSON value; numbers as strings, CLAUDE.md N3), or mark it failed with
    `error={"message": ..., "fix": ...}` in plain words. A handle finishes once; later calls change nothing."""
    row_id = _id(handle)
    row = conn.execute("SELECT client_id::text, status FROM handles WHERE id = %s FOR UPDATE", (row_id,)).fetchone()
    if row is None:
        raise ValueError(f"unknown handle {handle!r}")
    client_id, status = row
    if status != "pending":
        return
    if error is not None:
        sealed = _seal(conn, client_id, str(row_id), "error_enc",
                       {"message": str(error.get("message", "The work could not be finished.")),
                        "fix": str(error.get("fix", "Try again, or report a problem."))})
        conn.execute("""UPDATE handles SET status = 'failed', error_enc = %s, completed_at = now(),
                          expires_at = greatest(expires_at, now() + make_interval(mins => %s)) WHERE id = %s""",
                     (sealed, DONE_GRACE_MINUTES, row_id))
        return
    sealed = _seal(conn, client_id, str(row_id), "result_enc", result)
    conn.execute("""UPDATE handles SET status = 'done', result_enc = %s, completed_at = now(),
                      expires_at = greatest(expires_at, now() + make_interval(mins => %s)) WHERE id = %s""",
                 (sealed, DONE_GRACE_MINUTES, row_id))


def retry_after(eta_s: int) -> int:
    return max(MIN_RETRY_S, min(MAX_RETRY_S, int(eta_s) // 2 or MIN_RETRY_S))


def pending_reply(handle: str, eta_s: int, max_polls: int = DEFAULT_MAX_POLLS) -> dict:
    """What a tool returns when it hands work to the background."""
    return {"handle": handle, "eta_s": int(eta_s), "status": "pending", "retry_after_s": retry_after(eta_s),
            "max_polls": max_polls,
            "note": "This takes longer than a minute. Call pg_poll with the handle after retry_after_s seconds."}


# --- the tool ----------------------------------------------------------------------------------------------------

class Progress(TypedDict):
    done: int
    total: int | None


class PollError(TypedDict):
    message: str
    fix: str


class PollResult(TypedDict):
    handle: str
    status: str                     # pending | done | failed
    retry_after_s: int | None
    max_polls: int
    polls_left: int
    progress: Progress | None
    result: Any
    error: PollError | None
    note: str


def _not_found(expired: bool = False) -> TivorError:
    if expired:
        return TivorError("not_found", "NOT_FOUND", "That request has expired.",
                          "Run the original tool again to start the work afresh.")
    return TivorError("not_found", "NOT_FOUND", "That request was not found.",
                      "Use the handle exactly as the earlier tool returned it, in the same person's chat.")


@mcp.catalog_tool
def pg_poll(handle: str) -> PollResult:
    me = current_caller()
    row_id = _id(handle)
    if row_id is None:
        raise _not_found()
    with connect() as conn:
        row = conn.execute(
            """SELECT user_id::text, client_id::text, status, eta_s, progress_done, progress_total, result_enc,
                      error_enc, poll_count, max_polls, expires_at < now()
               FROM handles WHERE id = %s FOR UPDATE""",
            (row_id,)).fetchone()
        if row is None or row[0] != me.user_id:
            raise _not_found()
        (_, client_id, status, eta_s, p_done, p_total, result_enc, error_enc, polls, max_polls, expired) = row
        if client_id is not None and client_id not in visible_clients(conn, me.user_id):
            raise _not_found()
        if expired:
            raise _not_found(expired=True)
        wait = retry_after(eta_s)
        if status == "pending":
            if polls >= max_polls:
                raise TivorError("rate_limited", "RATE_LIMITED",
                                 "This request has been checked as often as allowed.",
                                 "Stop checking. Tell the person the work is still running and to ask again later.",
                                 retryable=False, details={"retry_after_s": None})
            early = conn.execute(
                """SELECT greatest(0, ceil(extract(epoch FROM last_polled_at + make_interval(secs => %s) - now())))::int
                   FROM handles WHERE id = %s AND last_polled_at IS NOT NULL""", (wait, row_id)).fetchone()
            if early and early[0] > 0:
                raise TivorError("rate_limited", "RATE_LIMITED", "That was checked too soon.",
                                 f"Wait at least {early[0]} seconds before checking again.",
                                 retryable=True, details={"retry_after_s": early[0]})
        polls += 1
        conn.execute("UPDATE handles SET poll_count = %s, last_polled_at = now() WHERE id = %s", (polls, row_id))
        progress = None if p_done is None else {"done": p_done, "total": p_total}
        out: PollResult = {"handle": handle, "status": status, "retry_after_s": None, "max_polls": max_polls,
                           "polls_left": max(0, max_polls - polls), "progress": progress, "result": None,
                           "error": None, "note": ""}
        if status == "pending":
            out["retry_after_s"] = wait
            out["note"] = f"Still working. Check again in {wait} seconds at the earliest."
        elif status == "done":
            out["result"] = _open(conn, client_id, str(row_id), "result_enc", result_enc)
            out["note"] = "Finished."
        else:
            out["error"] = _open(conn, client_id, str(row_id), "error_enc", error_enc)
            out["note"] = "The work could not be finished."
    return out
