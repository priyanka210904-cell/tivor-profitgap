"""Verify the audit log's hash chain (02 §8 "Verify"; 07 §7.3; AT-2.4).

    python -m ops.audit.verify                  walk the whole chain
    python -m ops.audit.verify --from-seq 5000  start at seq 5000 (trusts the stored fingerprint of seq 4999)

Prints `OK: <n> rows ...` and exits 0, or names the first broken row (seq, when it was written, what differs) and
exits 1. Exit 2 means the check could not run (no database, bad arguments).

Plain words: every row of the log carries a fingerprint of its own contents plus the previous row's fingerprint.
This walks the rows in order and recomputes each fingerprint with the same code that wrote it (`pg.audit`). An
edited row no longer matches its fingerprint; a deleted row leaves a gap in the numbering and a broken link.

The walk reads one consistent snapshot, so rows appended while it runs are simply not part of this check.
Pass a connection (`verify_chain(conn)`) to check inside an open transaction, e.g. a tamper test on a copy.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _bootstrap() -> None:
    """Make `pg` importable and read .env when run as `python -m ops.audit.verify` from the repo root."""
    for path in (str(REPO_ROOT / "packages" / "py"), str(REPO_ROOT)):
        if path not in sys.path:
            sys.path.insert(0, path)
    env_file = REPO_ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_bootstrap()

from pg.audit import _FIELDS, _GENESIS, canonical_json  # noqa: E402  (the writer's own hashing, reused as is)

_ENUMS = {"actor_kind", "channel", "outcome", "vendor"}
_COLUMNS = ", ".join(f"{f}::text AS {f}" if f in _ENUMS else f for f in _FIELDS)
_MAX_BREAKS = 20


@dataclass(frozen=True)
class Break:
    seq: int
    at: str               # when the row says it was written (ISO 8601 UTC), or "" for a missing row
    problem: str


@dataclass
class Result:
    rows: int = 0
    first_seq: int | None = None
    last_seq: int | None = None
    head_hash: str = ""
    anchors_checked: int = 0
    breaks: list[Break] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.breaks

    @property
    def first_break(self) -> Break | None:
        return min(self.breaks, key=lambda b: b.seq) if self.breaks else None


def row_hash(prev_hash: bytes, seq: int, event: dict) -> bytes:
    """The fingerprint exactly as `pg.audit.append` computes it."""
    return hashlib.sha256(prev_hash + canonical_json(event | {"seq": seq})).digest()


def verify_chain(conn, *, from_seq: int | None = None, batch: int = 5000) -> Result:
    """Walk audit_events in seq order on `conn` (inside its current transaction) and report every break.

    Starting point: seq 1 from the genesis fingerprint; or, when the oldest rows were removed by retention, the
    re-anchor in audit_anchors at (first seq - 1); or `from_seq`, trusting the stored fingerprint of the row
    before it. A break does not stop the walk: the stored fingerprint is carried on, so one edited row is
    reported once, not as a cascade."""
    result = Result()
    anchors = _anchors(conn)
    lowest = conn.execute("SELECT min(seq) FROM audit_events").fetchone()[0]
    if lowest is None:
        return result
    start = max(from_seq or lowest, lowest)
    expected_prev = _starting_hash(conn, start, from_seq, anchors, result)

    expected_seq = start
    prev_seq: int | None = None
    with conn.cursor(name="audit_verify_walk") as cur:
        cur.itersize = batch
        cur.execute(f"""SELECT seq, at, prev_hash, row_hash, {_COLUMNS}
                          FROM audit_events WHERE seq >= %s ORDER BY seq, at""", (start,))
        names = [d.name for d in cur.description]
        for record in cur:
            row = dict(zip(names, record))
            seq, at = row["seq"], row["at"].isoformat()
            stored_prev, stored_hash = bytes(row["prev_hash"]), bytes(row["row_hash"])
            event = {f: row[f] for f in _FIELDS}

            if seq == prev_seq:
                _add(result, seq, at, f"seq {seq} appears twice; a row was inserted outside the normal writer")
            elif seq > expected_seq:
                missing = f"seq {expected_seq}" if seq == expected_seq + 1 else f"seq {expected_seq} to {seq - 1}"
                _add(result, expected_seq, "", f"row {missing} is missing (the log jumps from seq "
                                               f"{expected_seq - 1} to {seq}): deleted or never written")
            elif stored_prev != expected_prev:
                _add(result, seq, at, f"prev_hash does not match the fingerprint of seq {seq - 1}: the row before "
                                      f"it was changed or replaced")

            if row_hash(stored_prev, seq, event) != stored_hash:
                _add(result, seq, at, "row content was changed after it was written: the stored row_hash does not "
                                      "match the row's fields (" + _describe(row) + ")")

            anchor = anchors.get(seq)
            if anchor is not None:
                result.anchors_checked += 1
                anchor_id, head = anchor
                if head != stored_hash:
                    _add(result, seq, at, f"anchor {anchor_id} recorded a different fingerprint for seq {seq} "
                                          f"({head.hex()[:16]}... vs {stored_hash.hex()[:16]}... in the table)")

            result.rows += 1
            result.first_seq = seq if result.first_seq is None else result.first_seq
            result.last_seq = seq
            result.head_hash = stored_hash.hex()
            expected_prev, prev_seq, expected_seq = stored_hash, seq, seq + 1
    return result


def _anchors(conn) -> dict[int, tuple[int, bytes]]:
    rows = conn.execute("SELECT id, up_to_seq, head_hash FROM audit_anchors ORDER BY id").fetchall()
    return {up_to: (anchor_id, bytes(head)) for anchor_id, up_to, head in rows}


def _starting_hash(conn, start: int, from_seq: int | None, anchors, result: Result) -> bytes:
    if start == 1:
        return _GENESIS
    if from_seq is not None and from_seq > 1:
        before = conn.execute("SELECT row_hash FROM audit_events WHERE seq = %s", (start - 1,)).fetchone()
        if before is not None:
            return bytes(before[0])
    if start - 1 in anchors:                     # oldest partitions dropped by retention, re-anchored (02 §15)
        return anchors[start - 1][1]
    _add(result, start - 1, "", f"rows before seq {start} are missing and no anchor at seq {start - 1} "
                                f"accounts for them")
    first = conn.execute("SELECT prev_hash FROM audit_events WHERE seq = %s", (start,)).fetchone()
    return bytes(first[0]) if first else _GENESIS


def _describe(row: dict) -> str:
    parts = [f"action={row['action']}", f"outcome={row['outcome']}"]
    for key in ("user_id", "job_id", "client_id"):
        if row.get(key) is not None:
            parts.append(f"{key}={row[key]}")
    return ", ".join(parts)


def _add(result: Result, seq: int, at: str, problem: str) -> None:
    if len(result.breaks) < _MAX_BREAKS:
        result.breaks.append(Break(seq, at, problem))


def report(result: Result) -> str:
    if result.ok:
        if not result.rows:
            return "OK: 0 rows (the audit log is empty)."
        return (f"OK: {result.rows} rows checked (seq {result.first_seq} to {result.last_seq}), chain intact; "
                f"{result.anchors_checked} anchors match; head {result.head_hash[:16]}...")
    first = result.first_break
    when = f" (written {first.at})" if first.at else ""
    lines = [f"BROKEN at seq {first.seq}{when}: {first.problem}",
             f"{result.rows} rows read; {len(result.breaks)} problem(s) found"
             f"{' (first ' + str(_MAX_BREAKS) + ' listed)' if len(result.breaks) >= _MAX_BREAKS else ''}:"]
    lines += [f"  seq {b.seq}: {b.problem}" for b in sorted(result.breaks, key=lambda b: b.seq)]
    lines.append("Next: follow ops/audit/RUNBOOK.md (07 RB-11): freeze writes, compare with the anchors, investigate.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ops.audit.verify", description=__doc__.splitlines()[0])
    parser.add_argument("--from-seq", type=int, default=None, help="start at this seq (default: the oldest row)")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    if args.from_seq is not None and args.from_seq < 1:
        print("--from-seq must be 1 or more", file=sys.stderr)
        return 2
    try:
        from pg.db.connect import connect

        with connect() as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            result = verify_chain(conn, from_seq=args.from_seq)
    except Exception as exc:                     # no database, no rights: the check did not run
        print(f"Could not check the audit log: {exc}", file=sys.stderr)
        return 2
    print(report(result))
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
