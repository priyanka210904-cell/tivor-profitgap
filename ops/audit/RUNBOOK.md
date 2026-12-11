# Audit log: verify the chain, and what to do if it breaks

Spec: `build/02-ARCHITECTURE.md` §8 (hash chain), §5.3 (roles), §15 (retention); `build/07-PRODUCTION.md` §7.3,
M11, RB-11. Acceptance: AT-2.4 (`development-and-testing/tests/security/audit/test_audit_chain_verify.py`).

## What protects the log

| Layer | Where | What it stops |
|---|---|---|
| Hash chain | `pg.audit.append` (lock 4242): `row_hash = sha256(prev_hash + canonical_json(fields + seq))` | Any edit, insert or delete shows up when the chain is walked |
| Row trigger `audit_append_only` | `0001_init.sql` | UPDATE / DELETE by anyone, owner and superusers included |
| TRUNCATE triggers | `0008_audit_role.sql` | Emptying `audit_events`, `audit_events_default` or `audit_anchors` |
| Privileges | `0006_rls_grants.sql`, `0008_audit_role.sql` | Service roles hold INSERT (+ SELECT for the chain head) only; `tivor_api` reads only `seq, row_hash` |
| Activity log reads | `audit_activity()` (SECURITY DEFINER, `0008`) | Admins see all rows, others only their own; the API never reads audit content directly |
| Anchors | `audit_anchors` (+ R2 `pg-audit`, object lock; Phase 9) | Rewriting the whole chain from some row onward |

Only a superuser who switches triggers off (`session_replication_role = replica`, or `ALTER TABLE ... DISABLE
TRIGGER`) can change a row. The chain walk then names the row.

## Verify

```
python -m ops.audit.verify                   # the whole chain, from seq 1 (or from the retention re-anchor)
python -m ops.audit.verify --from-seq 5000   # from seq 5000, trusting the stored fingerprint of seq 4999
```

- `OK: <n> rows checked (seq a to b), chain intact; <k> anchors match; head <hash>` → exit 0.
- `BROKEN at seq <n> (written <time>): <what differs>` plus a list of every problem found (up to 20) → exit 1.
  What differs is one of: the row's content no longer matches its fingerprint (edited); a row is missing (deleted);
  `prev_hash` does not link to the row before (row before replaced); a seq appears twice; an anchor recorded a
  different fingerprint for that seq.
- Exit 2: the check could not run (no database, no rights, bad arguments).

It reads one snapshot (`REPEATABLE READ, READ ONLY`); rows appended while it runs are not part of that check.
From Python: `ops.audit.verify.verify_chain(conn, from_seq=None)` returns a `Result` (`ok`, `rows`,
`first_break.seq`, `first_break.problem`); it runs inside the caller's transaction, so a tamper test can edit a
row, verify and roll back.

## If it reports BROKEN (07 RB-11, SEV1)

1. Do not "fix" the row. Rows are never edited, also not to repair them.
2. Freeze writes to the affected range: put `api` and `mcp` in read-only maintenance mode.
3. Compare with the anchors (`audit_anchors`, and the write-once copies in R2 `pg-audit` once Phase 9 adds them):
   the last anchor whose `head_hash` still matches tells you the newest point known to be good.
4. Investigate as possible tampering (RB-06 / RB-01): who had superuser or owner access, Postgres logs for
   `session_replication_role` or `DISABLE TRIGGER`, and the restore drill copy (07 §9) for the original rows.
5. Restore from point-in-time recovery into a separate project if rows were lost; record everything in the incident.

## Notes for later phases

- The monthly partition job (Phase 9, 02 §15) must add the TRUNCATE trigger to every new partition:
  `CREATE TRIGGER audit_no_truncate BEFORE TRUNCATE ON <partition> FOR EACH STATEMENT EXECUTE FUNCTION forbid_change();`
  (the row trigger is inherited automatically; statement triggers are not).
- Retention drops whole partitions only after writing the dropped partition's last `row_hash` to `audit_anchors`;
  the verify then starts from that re-anchor.
- The daily `audit.verify` code job (02 §11) and the M11 alert call `verify_chain` from the last verified anchor.
