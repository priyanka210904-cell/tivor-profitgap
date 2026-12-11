"""Where step 8 reads the fingerprints it trusts (owner decision 19 (a), 2026-10-15: "the database tables only the job
runner writes", 02 §5.3-5.4; audit fix 2), when the job engine runs it.

    trusted = trusted_inputs(conn, job_id)
    run_step8(job_dir, ..., trusted=trusted)

    step6_merkle_root     the locked data step 6 recorded: the job's latest `fact_store_versions` row
    step7_fact_store      the locked data step 7's gate vouched for, and
    step7_labels_sha256   the labels it vouched for: evidence on step 7's latest passed `gate_results` row
                          (checks `locked_data_vouched`, `labels_vouched`, written by the engine's step-7 gate)
    lists_sha256          the accepted and pinned match lists code last wrote (sub-step 8a, a person's answers): the
                          latest `match.lists_recorded` row of the append-only audit log (S4), or None when code
                          never wrote them

A value that is missing stays None; step 8 then refuses (a missing anchor is a stop, never a pass). The job's files
are never the anchor here: the console's file runner keeps reading its gate files until it moves to the database.
"""

from __future__ import annotations

from typing import Any

from pg.core import canonical

LOCKED = "locked_data_vouched"
LABELS = "labels_vouched"
LISTS_ACTION = "match.lists_recorded"


def step7_checks(fact_store: str, labels_sha256: str) -> list[dict[str, Any]]:
    """The two checks step 7's gate adds on a pass: what it vouched for, as evidence the engine stores."""
    return [{"check_id": LOCKED, "pass": True, "evidence_key": f"fact_store:{fact_store}",
             "note": "the locked data these labels were made on"},
            {"check_id": LABELS, "pass": True, "evidence_key": f"labels_sha256:{labels_sha256}",
             "note": "the labels this gate passed"}]


def lists_digest(fingerprint: dict[str, str]) -> bytes:
    return bytes.fromhex(canonical.digest(fingerprint))


def record_lists(conn, job_id: str, fingerprint: dict[str, str], by: str) -> None:
    """Code wrote the match lists: an audit row carries their fingerprint (output_sha256)."""
    from pg.audit import append
    client_id = conn.execute("SELECT client_id::text FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
    append(conn, actor_kind="code", channel="code", action=LISTS_ACTION, outcome="ok", job_id=job_id,
           client_id=client_id, output_sha256=lists_digest(fingerprint), reason=f"written by {by}")


def trusted_inputs(conn, job_id: str) -> dict[str, Any]:
    row = conn.execute("""SELECT merkle_root FROM fact_store_versions WHERE job_id = %s
                          ORDER BY version DESC LIMIT 1""", (job_id,)).fetchone()
    out: dict[str, Any] = {"step6_merkle_root": bytes(row[0]).hex() if row else None,
                           "step7_fact_store": None, "step7_labels_sha256": None, "lists_sha256": None}
    gate = conn.execute(
        """SELECT g.checks FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
           WHERE s.job_id = %s AND s.step_no = 7 AND s.sub_step IS NULL AND s.file_id IS NULL AND s.area_key IS NULL
             AND g.passed ORDER BY g.decided_at DESC, g.attempt DESC LIMIT 1""", (job_id,)).fetchone()
    for c in (gate[0] if gate else []):
        key = c.get("evidence_key") or ""
        if c.get("check_id") == LOCKED and key.startswith("fact_store:"):
            out["step7_fact_store"] = key.split(":", 1)[1]
        if c.get("check_id") == LABELS and key.startswith("labels_sha256:"):
            out["step7_labels_sha256"] = key.split(":", 1)[1]
    lists = conn.execute("""SELECT output_sha256 FROM audit_events WHERE job_id = %s AND action = %s
                            ORDER BY seq DESC LIMIT 1""", (job_id, LISTS_ACTION)).fetchone()
    if lists and lists[0] is not None:
        out["lists_sha256"] = bytes(lists[0]).hex()
    return out
