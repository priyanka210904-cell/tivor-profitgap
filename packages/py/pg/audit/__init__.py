"""The audit log: one append-only, hash-chained line per action (CLAUDE.md S4; 02-ARCHITECTURE.md §8).

Every event has exactly the columns of `audit_events` (02 §5.5, `db/migrations/0001_init.sql`). Each row's hash covers
the previous row's hash and the row itself: `row_hash = sha256(prev_hash + canonical_json(fields + {seq}))`, the first
row chaining from 32 zero bytes, so changing or deleting an old line breaks every hash after it.

Client content is never put in the log, only ids and hashes (02 §8): pass client text through `input_sha256` /
`output_sha256`, never through `reason`.

Stand-in: the steps are not wired to Postgres yet, so `append` writes the same rows, hashed the same way, to a JSON
lines file per job (`<job>/audit/audit_events.jsonl`). When the database exists the rows go to `audit_events` inside
the caller's transaction instead.

    event = audit.event(action="labels.tester_rule.apply", actor_kind="code", channel="code", outcome="ok", ...)
    audit.append(job_dir, event)

With the database (copied from kamal/mcp, 2026-10-21): `append(conn, actor_kind=..., channel=..., action=...,
outcome=..., **fields)` writes the same chain to `audit_events` inside the caller's transaction; `append_now`
opens its own. `append` picks the file chain when its first argument is a job folder and the database chain when
it is a connection, so both kinds of caller keep working while the steps move to the database.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psycopg

from pg.core import canonical
from pg.db.connect import connect

FIELDS = ("at", "actor_kind", "user_id", "role", "vendor", "oauth_client_id", "mcp_session_id", "channel", "action",
          "client_id", "job_id", "task_id", "attempt", "input_sha256", "output_sha256", "outcome", "reason", "ip_hash")
ACTORS = ("person", "ai_session", "code", "client_viewer", "system")        # actor_t
CHANNELS = ("web", "mcp", "code", "dashboard", "connector", "system", "api")  # channel_t
OUTCOMES = ("ok", "refused", "error")                                       # outcome_t
GENESIS = bytes(32)


class AuditError(ValueError):
    pass


def event(*, action: str, actor_kind: str, channel: str, outcome: str, at: str | None = None,
          **fields: Any) -> dict[str, Any]:
    """An `audit_events` row without its chain columns (seq, prev_hash, row_hash). Unknown columns are refused."""
    unknown = set(fields) - set(FIELDS)
    if unknown:
        raise AuditError(f"not audit_events columns: {sorted(unknown)}")
    if actor_kind not in ACTORS or channel not in CHANNELS or outcome not in OUTCOMES:
        raise AuditError(f"bad actor_kind, channel or outcome: {actor_kind!r}, {channel!r}, {outcome!r}")
    row = {k: None for k in FIELDS}
    row.update(fields, action=action, actor_kind=actor_kind, channel=channel, outcome=outcome,
               at=at or datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z"))
    return row


def sha256_of(obj: Any) -> str:
    """The hash to put in `input_sha256` / `output_sha256` (canonical JSON, so the same data gives the same hash)."""
    return canonical.digest(obj)


def _row_hash(prev_hash: bytes, row: dict[str, Any], seq: int) -> bytes:
    return hashlib.sha256(prev_hash + canonical.dumps(dict(row, seq=seq))).digest()


def log_path(job_dir: Path) -> Path:
    return job_dir / "audit" / "audit_events.jsonl"


def read(job_dir: Path) -> list[dict[str, Any]]:
    path = log_path(job_dir)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _append_file(job_dir: Path, row: dict[str, Any]) -> dict[str, Any]:
    """Append one event to the job's chain and return it with `seq`, `prev_hash` and `row_hash` (hex)."""
    if set(row) != set(FIELDS):
        raise AuditError("an audit row must have exactly the audit_events columns (use audit.event)")
    rows = read(job_dir)
    seq = rows[-1]["seq"] + 1 if rows else 1
    prev = bytes.fromhex(rows[-1]["row_hash"]) if rows else GENESIS
    stored = dict(row, seq=seq, prev_hash=prev.hex(), row_hash=_row_hash(prev, row, seq).hex())
    path = log_path(job_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab") as f:
        f.write(canonical.dumps(stored) + b"\n")
    return stored


def verify(job_dir: Path) -> list[str]:
    """Re-walk the chain (02 §8 "Verify"). Returns the problems found; empty means the chain is intact."""
    problems, prev = [], GENESIS
    for n, stored in enumerate(read(job_dir), start=1):
        row = {k: stored.get(k) for k in FIELDS}
        if stored.get("seq") != n:
            problems.append(f"line {n}: seq is {stored.get('seq')}, expected {n}")
        if stored.get("prev_hash") != prev.hex():
            problems.append(f"line {n}: prev_hash does not match the line before")
        expected = _row_hash(prev, row, n)
        if stored.get("row_hash") != expected.hex():
            problems.append(f"line {n}: row_hash does not match its content")
        prev = bytes.fromhex(stored["row_hash"]) if isinstance(stored.get("row_hash"), str) else expected
    return problems


# ---------------------------------------------------------------- the database chain (kamal/mcp)

_CHAIN_LOCK = 4242          # 02 §8: one advisory lock serialises chain writers
_GENESIS = b"\x00" * 32

_FIELDS = ("actor_kind", "user_id", "role", "vendor", "oauth_client_id", "mcp_session_id", "channel", "action",
           "client_id", "job_id", "task_id", "attempt", "input_sha256", "output_sha256", "outcome", "reason",
           "ip_hash")


def _canonical(value: Any) -> Any:
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex()
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


def canonical_json(fields: dict[str, Any]) -> bytes:
    """Sorted keys, UTF-8, no floats (02 §8)."""
    clean = {k: _canonical(v) for k, v in fields.items()}
    for k, v in clean.items():
        if isinstance(v, float):
            raise TypeError(f"audit field {k} is a float; use a string")
    return json.dumps(clean, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _append_db(conn: psycopg.Connection, *, actor_kind: str, channel: str, action: str, outcome: str,
               **fields: Any) -> int | None:
    """Append one row to the chain inside the caller's transaction. Returns its seq; inside `deferred(conn)` the
    row is held until the end of the deferral and None is returned."""
    unknown = set(fields) - set(_FIELDS)
    if unknown:
        raise ValueError(f"unknown audit fields: {sorted(unknown)}")
    if _DEFERRED.get(id(conn)) is _HOLD:
        conn.execute("INSERT INTO pg_audit_held (fields) VALUES (%s::jsonb)",
                     (json.dumps(_held_json(fields | {"actor_kind": actor_kind, "channel": channel, "action": action,
                                                      "outcome": outcome})),))
        return None
    return _write_db(conn, actor_kind=actor_kind, channel=channel, action=action, outcome=outcome, **fields)


# Rows a long transaction holds back until just before it commits (the job engine's tick, 2026-12-01): the chain
# lock is then held for moments, not for the whole pass. They wait in a temporary table of the same transaction, so a
# rolled-back savepoint or transaction drops them exactly as it would drop a written row. Each row keeps its time: `at`
# is now(), the transaction's start, whenever it is written.
_DEFERRED: dict[int, object] = {}
_HOLD, _WRITING = object(), object()


def _held_json(fields: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for k, v in fields.items():
        if isinstance(v, float):
            raise TypeError(f"audit field {k} is a float; use a string")
        out[k] = {"$bytes": bytes(v).hex()} if isinstance(v, (bytes, bytearray, memoryview)) else \
            str(v) if isinstance(v, uuid.UUID) else v
    return out


def _from_held(fields: dict[str, Any]) -> dict[str, Any]:
    return {k: bytes.fromhex(v["$bytes"]) if isinstance(v, dict) and "$bytes" in v else v for k, v in fields.items()}


def flush(conn: psycopg.Connection) -> None:
    """Write the rows this connection holds back, in order, under the chain lock; later rows are written at once."""
    if _DEFERRED.get(id(conn)) is not _HOLD:
        return
    _DEFERRED[id(conn)] = _WRITING
    held = conn.execute("SELECT fields FROM pg_audit_held ORDER BY n").fetchall()
    for (fields,) in held:
        _write_db(conn, **_from_held(fields))
    conn.execute("DELETE FROM pg_audit_held")


class deferred:
    """`with deferred(conn): ...`: audit rows written on `conn` inside the block are held and written when the block
    ends, before the caller commits. Nested use is a no-op. On an error nothing is written (the transaction rolls
    back). A caller that needs a row's number uses `append_seq`, which writes the held rows first."""

    def __init__(self, conn: psycopg.Connection) -> None:
        self.conn, self.owner = conn, False

    def __enter__(self) -> "deferred":
        if id(self.conn) not in _DEFERRED:
            self.conn.execute("""CREATE TEMP TABLE IF NOT EXISTS pg_audit_held (n bigserial PRIMARY KEY,
                                   fields jsonb NOT NULL) ON COMMIT DELETE ROWS""")
            _DEFERRED[id(self.conn)] = _HOLD
            self.owner = True
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if not self.owner:
            return
        try:
            if exc_type is None:
                flush(self.conn)
        finally:
            _DEFERRED.pop(id(self.conn), None)


def append_seq(conn: psycopg.Connection, **fields: Any) -> int:
    """Append one row and return its seq, also inside `deferred(conn)` (the held rows are written first)."""
    flush(conn)
    seq = _append_db(conn, **fields)
    assert seq is not None
    return seq


def _write_db(conn: psycopg.Connection, *, actor_kind: str, channel: str, action: str, outcome: str,
              **fields: Any) -> int:
    event = {k: fields.get(k) for k in _FIELDS} | {
        "actor_kind": actor_kind, "channel": channel, "action": action, "outcome": outcome}
    for k in ("input_sha256", "output_sha256"):   # bytea columns: a hex digest (sha256_of) is stored and hashed as
        if isinstance(event[k], str):             # the bytes it names, or the stored row never re-hashes the same
            event[k] = bytes.fromhex(event[k])
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (_CHAIN_LOCK,))
    last = conn.execute("SELECT seq, row_hash FROM audit_events ORDER BY seq DESC LIMIT 1").fetchone()
    prev_seq, prev_hash = (last[0], bytes(last[1])) if last else (0, _GENESIS)
    seq = prev_seq + 1
    row_hash = hashlib.sha256(prev_hash + canonical_json(event | {"seq": seq})).digest()
    columns = list(event) + ["seq", "prev_hash", "row_hash"]
    placeholders = ", ".join(
        f"%s::{_CASTS[c]}" if c in _CASTS else "%s" for c in columns)
    conn.execute(
        f"INSERT INTO audit_events ({', '.join(columns)}) VALUES ({placeholders})",
        [event[c] for c in event] + [seq, prev_hash, row_hash],
    )
    return seq


def append_now(*, lock_timeout: str | None = None, **kwargs: Any) -> int:
    """Append in a transaction of its own (for refusals that have no surrounding transaction).
    `lock_timeout` (e.g. '10s') bounds the wait for the chain lock; without it the wait is unbounded."""
    with connect() as conn:
        if lock_timeout is not None:
            conn.execute(f"SET LOCAL lock_timeout = '{lock_timeout}'")
        return _append_db(conn, **kwargs)


def holds_chain_lock(conn: psycopg.Connection) -> bool:
    """True when this connection's open transaction has already appended to the chain (it holds the chain
    lock until it ends): callers then do their own audit writes in this transaction, never on a second connection
    that would wait for this one. Rows held back by `deferred` count as appended: they are part of this
    transaction's audit (the lock itself is taken only when they are written)."""
    if _DEFERRED.get(id(conn)) is _HOLD and conn.execute("SELECT EXISTS (SELECT 1 FROM pg_audit_held)").fetchone()[0]:
        return True
    return conn.execute(
        """SELECT EXISTS (SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND pid = pg_backend_pid()
                            AND granted AND classid = 0 AND objid = %s AND objsubid = 1)""",
        (_CHAIN_LOCK,)).fetchone()[0]


_CASTS = {"actor_kind": "actor_t", "channel": "channel_t", "outcome": "outcome_t", "vendor": "vendor_t"}


def append(target: Any, row: dict[str, Any] | None = None, **fields: Any) -> Any:
    """One audit line. `append(job_dir, audit.event(...))`: the per-job file chain (stand-in until the steps use the
    database). `append(conn, actor_kind=..., ...)`: the `audit_events` chain in the caller's transaction."""
    if isinstance(target, (str, Path)):
        if row is None or fields:
            raise AuditError("the file chain takes one row made by audit.event")
        return _append_file(Path(target), row)
    if row is not None:
        raise AuditError("the database chain takes keyword fields, not a row")
    return _append_db(target, **fields)
