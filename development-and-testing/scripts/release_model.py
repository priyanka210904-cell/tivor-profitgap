"""Release one locked model version for analysis, as a reviewer, from the command line (local development only).

    python development-and-testing/scripts/release_model.py --job <job id or code> --version <n> --email <reviewer>

A stand-in for the release control the web and chat panel do not have yet (PROGRESS D27: the new action needs the
owner's OK). It shows what would be released and asks for an exact "yes"; only then does it call the existing
pg.analysis.input_gate.release_for_analysis, unchanged, which keeps every rule: an active Reviewer or Admin who is
not the job owner (W3), the stored model still matching its locked fingerprint, a person's decision plus a
'model.release' audit row. It never runs by itself and never answers for the person.

`via` is "web", the value release_for_analysis requires (as the dev pipeline's reviewer step passes).
"""

from __future__ import annotations

import argparse
import sys
from typing import Callable

from pg.analysis.input_gate import release_for_analysis
from pg.analysis.input_gate.checks import evaluate
from pg.analysis.input_gate.evidence import GateRequest, load_evidence
from pg.core.errors import TivorError
from pg.db.connect import connect

MEANING = """What releasing means:
  You, as a Reviewer who is not the job owner, confirm that this exact locked version may be used for analysis
  (step 10 onward). It is recorded as your decision, with your name, and listed in the audit log. The locked
  numbers do not change. A later model version needs its own release. Findings marked "review" above are yours to
  judge before you say yes: releasing means you accept the version with them."""


def describe(conn, job_ref: str, version: int) -> dict:
    """Everything the person sees before deciding; reads only, changes nothing."""
    row = conn.execute(
        """SELECT j.id::text, j.code, c.name, c.fy_start_month FROM jobs j JOIN clients c ON c.id = j.client_id
           WHERE j.id::text = %s OR j.code = %s""", (job_ref, job_ref)).fetchone()
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That job was not found.", "Check the job id or code.")
    job_id, code, client, fy_start = row
    model = conn.execute("SELECT encode(sha256, 'hex') FROM efm_versions WHERE job_id = %s AND version = %s",
                         (job_id, version)).fetchone()
    if model is None:
        raise TivorError("not_found", "VERSION_NOT_FOUND", f"Version {version} does not exist for this job.",
                         "Use the job's current locked version.")
    span = conn.execute("SELECT min(period_from), max(period_to) FROM files WHERE job_id = %s AND period_from IS NOT NULL",
                        (job_id,)).fetchone()
    decision = evaluate(load_evidence(conn, GateRequest(job_id=job_id, efm_version=version)))
    findings = [(c.check_id, c.status, c.explanation) for c in decision.checks if c.status in ("review", "fail")]
    return {"job_id": job_id, "code": code, "client": client, "fy_start_month": fy_start, "version": version,
            "fingerprint": model[0], "files_from": span[0], "files_to": span[1], "findings": findings}


def render(d: dict) -> str:
    lines = [f"Job:          {d['code']} ({d['job_id']})", f"Client:       {d['client']}",
             f"Version:      {d['version']} (locked)", f"Fingerprint:  {d['fingerprint']}",
             f"Fiscal year:  starts in month {d['fy_start_month']}; the files run {d['files_from']} to {d['files_to']}"]
    if d["fy_start_month"] != 1 and d["files_from"] and d["files_from"].month == 1:
        lines.append("              The files follow the calendar year but the client's year does not, so the first "
                     "and last fiscal years in the model are part years (see P06).")
    lines += ["", "Current findings of the step-10 check (read now):"]
    lines += [f"  {cid:4s} {status:6s} {text}" for cid, status, text in d["findings"]] or ["  none"]
    return "\n".join(lines + ["", MEANING])


def run(argv: list[str], *, ask: Callable[[str], str] = input, out: Callable[[str], None] = print) -> int:
    from pg.auth.config import is_local
    p = argparse.ArgumentParser(description="Release one locked model version for analysis, as a reviewer.")
    p.add_argument("--job", required=True)
    p.add_argument("--version", required=True, type=int)
    p.add_argument("--email", required=True, help="the reviewer making the decision")
    a = p.parse_args(argv)
    if not is_local():
        out("Refused: this stand-in runs in local development only. Use the web control once it is built.")
        return 2
    with connect() as conn:
        person = conn.execute("SELECT id::text FROM users WHERE lower(email::text) = lower(%s)", (a.email,)).fetchone()
        if person is None:
            out(f"Refused: no person with the email {a.email}.")
            return 2
        try:
            d = describe(conn, a.job, a.version)
        except TivorError as e:
            out(f"Refused: {e.message} {e.fix}")
            return 2
        conn.rollback()                                      # describing reads only
    out(render(d))
    if ask(f"\nRelease version {d['version']} of {d['code']} for analysis as {a.email}? Type yes to release: ").strip() != "yes":
        out("Nothing was released.")
        return 1
    try:
        with connect() as conn:                              # one transaction: the decision and its audit row together
            done = release_for_analysis(conn, d["job_id"], d["version"], person[0], via="web")
    except TivorError as e:
        out(f"Refused ({e.reason}): {e.message} {e.fix} Nothing was recorded.")
        return 1
    out(f"Released. Decision {done['decision_id']}, audit row {done['audit_seq']}, fingerprint {done['efm_sha256']}.")
    return 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
