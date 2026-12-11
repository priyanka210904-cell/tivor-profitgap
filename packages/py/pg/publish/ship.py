"""Step 15 ship (04 §18.1; 02 §13.2, §13.3; CLAUDE.md S3, S7): publish the approved dashboard files to Tivor's
protected storage for the client's area, and roll back.

    approval(conn, job_id)                    the valid approval on the current locked version, or (None, why)
    approved_files(conn, job_id, approval)    the approved renders (data.json, provenance.json, spec.json, PDF, Word)
    publish(conn, job, approval, files, try_key)       a `publications` row (live) + encrypted copies in storage
    rollback(conn, pub_id, reason, ...)       unpublish (failed_probe / withdrawn) and alert the job owner and admins
    served(conn, job_code)                    what the API serves a signed-in reader (live publication only)

What "published" means here (default, owner can change): the job's approved data.json, provenance.json and dashboard
spec are copied, encrypted with the client's key, to `published/<client>/<job code>/<publication>/<name>`, and a
`publications` row says which copy is live. The API (`/v1/dashboards/<job code>`) serves only a live publication,
only after sign-in. The static dashboard shell holds no numbers (S7); deploying the shell to a real host is not done
here (no hosting from this code; 04 §18.1 item 2's site is the API's page gate in local development).
"""

from __future__ import annotations

import hashlib
import json
import os

from pg.audit import append

PUBLISHED = {"dashboard_json": "data.json", "provenance_json": "provenance.json", "dashboard_spec": "spec.json"}
REQUIRED = ("dashboard_json", "provenance_json", "playbook_pdf", "playbook_docx")
OPTIONAL = ("dashboard_spec", "screenshots")


def _hex(v) -> str | None:
    return None if v is None else bytes(v).hex()


def approval(conn, job_id: str) -> tuple[dict | None, str]:
    """The newest sign-off decision of the job must be an approval of the job's CURRENT locked version (04 step 14:
    password + one-time code, a person who is not the job owner; the table's CHECKs and trigger hold that)."""
    cur = conn.execute("""SELECT e.id::text, e.sha256 FROM jobs j JOIN efm_versions e ON e.id = j.current_efm_id
                          WHERE j.id = %s""", (job_id,)).fetchone()
    if cur is None:
        return None, "The job has no locked numbers, so there is nothing approved to publish."
    row = conn.execute("""SELECT id::text, decision, efm_sha256, reviewer_id::text, created_at FROM approvals
                          WHERE job_id = %s ORDER BY created_at DESC, id DESC LIMIT 1""", (job_id,)).fetchone()
    if row is None:
        return None, "Waiting for sign-off: no one has approved this job on the web sign-off page yet."
    if row[1] != "approved":
        return None, "The last sign-off decision sent the job back; publishing waits for a new approval."
    if bytes(row[2]) != bytes(cur[1]):
        return None, "The approval is for an older version of the locked numbers; it needs a new sign-off."
    return {"id": row[0], "efm_id": cur[0], "efm_sha256": bytes(cur[1]).hex(), "reviewer_id": row[3],
            "created_at": row[4]}, ""


def approved_files(conn, job_id: str, appr: dict) -> tuple[dict[str, dict], list[str]]:
    """The newest render of each kind made for the approved locked version before the approval. Returns
    (kind -> {id, r2_key, sha256}, problems)."""
    rows = conn.execute(
        """SELECT DISTINCT ON (kind) kind, id::text, r2_key, sha256 FROM renders
           WHERE job_id = %s AND efm_id = %s AND created_at <= %s ORDER BY kind, created_at DESC""",
        (job_id, appr["efm_id"], appr["created_at"])).fetchall()
    found = {k: {"id": i, "r2_key": key, "sha256": _hex(sha)} for k, i, key, sha in rows}
    missing = [k for k in REQUIRED if k not in found]
    return found, [f"no approved {k.replace('_', ' ')} for this version (step 13 makes it)" for k in missing]


def read_render(conn, client_id: str, render: dict) -> bytes:
    """The render's bytes, checked against its recorded fingerprint. Stored encrypted (bind = its storage key) or,
    where step 13 stored it plain, as is (default, owner can change)."""
    from pg.crypto.envelope import decrypt_object, is_encrypted_object
    from pg.crypto.keys import client_dek
    from pg.storage import get_bytes

    blob = get_bytes(render["r2_key"])
    if is_encrypted_object(blob):
        blob = decrypt_object(client_dek(conn, client_id, create=False)[0], blob, bind=render["r2_key"])
    if hashlib.sha256(blob).hexdigest() != render["sha256"]:
        raise ValueError(f"the stored {render['r2_key'].rsplit('/', 1)[-1]} does not match its approved fingerprint")
    return blob


def _key(client_id: str, job_code: str, pub_id: str, name: str) -> str:
    return f"published/{client_id}/{job_code}/{pub_id}/{name}"


def publish(conn, job: dict, appr: dict, files: dict[str, dict], try_key: str, *, live: bool = True) -> str:
    """Make the approved files live for the client's area. Any earlier live publication of the job is withdrawn in
    the same transaction, so exactly one version is served (no stale deploy). `live=False` (the sign-in protection
    was not in place before publishing): the row is recorded `pending`, never served, for the caller to roll back."""
    from pg.crypto.envelope import encrypt_object
    from pg.crypto.keys import client_dek
    from pg.storage import put_bytes

    pub_id = conn.execute("SELECT gen_random_uuid()::text").fetchone()[0]
    dek, version = client_dek(conn, job["client_id"])
    stored = {}
    for kind, name in PUBLISHED.items():
        if kind not in files:
            continue
        data = read_render(conn, job["client_id"], files[kind])
        key = _key(job["client_id"], job["code"], pub_id, name)
        put_bytes(key, encrypt_object(dek, data, key_version=version, bind=key))
        stored[name] = {"key": key, "sha256": files[kind]["sha256"]}
    old = [r[0] for r in conn.execute("""UPDATE publications SET status = 'withdrawn', withdrawn_at = now()
                                         WHERE job_id = %s AND status = 'live' RETURNING id::text""",
                                      (job["id"],)).fetchall()] if live else []
    results = {"try": try_key, "approval_id": appr["id"], "files": stored, "replaced": old}
    conn.execute(
        """INSERT INTO publications (id, job_id, client_id, approval_id, render_id, efm_sha256, status, probe_results,
                                     published_at)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, CASE WHEN %s THEN now() END)""",
        (pub_id, job["id"], job["client_id"], appr["id"], files["dashboard_json"]["id"],
         bytes.fromhex(appr["efm_sha256"]), "live" if live else "pending", json.dumps(results), live))
    append(conn, actor_kind="code", channel="code", action="publish.live" if live else "publish.held", outcome="ok",
           job_id=job["id"],
           client_id=job["client_id"], output_sha256=bytes.fromhex(files["dashboard_json"]["sha256"]),
           reason=f"publication {pub_id}: {', '.join(sorted(stored))}" + (f"; replaced {len(old)}" if old else ""))
    return pub_id


def publication(conn, pub_id: str) -> dict | None:
    row = conn.execute("""SELECT id::text, job_id::text, client_id::text, approval_id::text, status, probe_results,
                                 efm_sha256, published_at, withdrawn_at FROM publications WHERE id = %s""",
                       (pub_id,)).fetchone()
    if row is None:
        return None
    keys = ("id", "job_id", "client_id", "approval_id", "status", "results", "efm_sha256", "published_at",
            "withdrawn_at")
    out = dict(zip(keys, row))
    out["results"], out["efm_sha256"] = out["results"] or {}, _hex(out["efm_sha256"])
    return out


def for_try(conn, job_id: str, try_key: str) -> dict | None:
    row = conn.execute("""SELECT id::text FROM publications WHERE job_id = %s AND probe_results ->> 'try' = %s
                          ORDER BY published_at DESC NULLS LAST LIMIT 1""", (job_id, try_key)).fetchone()
    return publication(conn, row[0]) if row else None


def record(conn, pub_id: str, part: str, checks: list[dict]) -> bool:
    """Store one probe round (`probes`, `final`, `after_rollback`) on the publication; True when every check passed."""
    passed = bool(checks) and all(c.get("pass") is True for c in checks)
    conn.execute("""UPDATE publications SET probe_results = coalesce(probe_results, '{}'::jsonb) || jsonb_build_object(
                        %s::text, jsonb_build_object('passed', %s::boolean, 'checks', %s::jsonb)) WHERE id = %s""",
                 (part, passed, json.dumps(checks), pub_id))
    return passed


def _alert(conn, job_id: str, text: str) -> int:
    """The existing in-app notice (notifications, kind `escalated`): the job owner and every active admin. No client
    figures, job code only."""
    users = {r[0] for r in conn.execute(
        """SELECT owner_id::text FROM jobs WHERE id = %s
           UNION SELECT id::text FROM users WHERE status = 'active' AND 'admin' = ANY(roles)""", (job_id,)).fetchall()}
    for uid in sorted(users):
        conn.execute("INSERT INTO notifications (user_id, job_id, kind, text) VALUES (%s, %s, 'escalated', %s)",
                     (uid, job_id, text))
    return len(users)


def rollback(conn, pub_id: str, reason: str, *, probe_failed: bool, alert: bool = True) -> dict:
    """Take the publication offline (04 §18.1 item 6): it is no longer served (status failed_probe after a failed
    outside check, withdrawn otherwise). The copies stay in storage as evidence (nothing is deleted, CLAUDE.md §0
    item 21); the runner re-checks from outside that nothing is served (`after_rollback`)."""
    pub = publication(conn, pub_id)
    if pub is None or pub["status"] not in ("live", "pending"):
        return {"rolled_back": False}
    status = "failed_probe" if probe_failed else "withdrawn"
    conn.execute("""UPDATE publications SET status = %s, withdrawn_at = now(),
                           probe_results = coalesce(probe_results, '{}'::jsonb) || jsonb_build_object('rollback', %s::text)
                    WHERE id = %s""", (status, reason[:500], pub_id))
    code, client_id = conn.execute("SELECT code, client_id::text FROM jobs WHERE id = %s", (pub["job_id"],)).fetchone()
    told = _alert(conn, pub["job_id"], f"Publishing job {code} was rolled back: {reason[:300]} The dashboard is "
                                       "offline. Open the job to decide what happens next.") if alert else 0
    append(conn, actor_kind="code", channel="code", action="publish.rollback", outcome="ok", job_id=pub["job_id"],
           client_id=client_id, reason=f"publication {pub_id} {status}: {reason[:300]}")
    return {"rolled_back": True, "status": status, "alerted": told}


def probe_user(conn) -> str | None:
    """The authorised probe account (default, owner can change): SHIP_PROBE_USER_ID, else the oldest active admin
    (admins can see every client, so the probe reads the job exactly as a signed-in reader would)."""
    uid = os.environ.get("SHIP_PROBE_USER_ID")
    if uid:
        return uid
    row = conn.execute("""SELECT id::text FROM users WHERE status = 'active' AND 'admin' = ANY(roles)
                          ORDER BY created_at, id LIMIT 1""").fetchone()
    return row[0] if row else None


# --- what the API serves -----------------------------------------------------------------------------------------

def served(conn, job_code: str) -> dict | None:
    """The live publication of a job (by code) as the reader's connection sees it (row-level security decides)."""
    row = conn.execute(
        """SELECT p.id::text, p.client_id::text, p.job_id::text, p.efm_sha256, p.probe_results, p.published_at,
                  p.approval_id::text
           FROM publications p JOIN jobs j ON j.id = p.job_id
           WHERE j.code = %s AND p.status = 'live' ORDER BY p.published_at DESC LIMIT 1""", (job_code,)).fetchone()
    if row is None:
        return None
    latest = conn.execute("""SELECT id::text FROM approvals WHERE job_id = %s ORDER BY created_at DESC, id DESC
                             LIMIT 1""", (row[2],)).fetchone()
    files = (row[4] or {}).get("files") or {}
    return {"publication_id": row[0], "client_id": row[1], "job_id": row[2], "efm_sha256": _hex(row[3]),
            "published_at": row[5].isoformat() if row[5] else None, "files": files,
            "current": latest is not None and latest[0] == row[6]}


def served_file(conn, pub: dict, name: str) -> bytes | None:
    from pg.crypto.envelope import decrypt_object
    from pg.crypto.keys import client_dek
    from pg.storage import get_bytes

    entry = pub["files"].get(name)
    if entry is None:
        return None
    return decrypt_object(client_dek(conn, pub["client_id"], create=False)[0], get_bytes(entry["key"]),
                          bind=entry["key"])
