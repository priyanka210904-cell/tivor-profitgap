"""Launch gate: production refuses real client jobs until the owner's launch conditions hold (owner decision
2026-11-23, before any registry file is approved).

    open_gates() -> [{"id", "what", "why"}]      # every gate still open; [] when real client jobs may start
    check()                                       # raises REFUSED_PREFLIGHT (check "launch_gate") while any is open

The conditions live in registry/launch_gates.yaml. Only the owner closes a gate there (`closed: true`), with its
evidence (a commit, a CI run). A gate counts as closed only when:
  - it is in the file, `closed` is true and `evidence` is filled in; and
  - where code can see the work, code agrees: `stored_payloads_encrypted` also needs
    services.mcp.submit.STORED_PAYLOADS_ENCRYPTED, which the D4 work sets once submissions (accepted playbook
    sections among them) are stored encrypted with the client's key (PROGRESS D4; step12-gap-audit O-5). So the file
    can never open a gate the code has not built.
A missing or unreadable file, or a gate missing from it, keeps that gate open (fails closed).

Who calls it: jobs.check_paperwork, the production preflight for a real client, which both the web (jobs.create) and
chat (pg_job_create) run. Synthetic clients and non-production environments are not affected.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from pg.core.errors import TivorError

GATES_FILE = Path(__file__).resolve().parents[4] / "registry" / "launch_gates.yaml"

REQUIRED: dict[str, str] = {
    "stored_payloads_encrypted": "Playbook sections and every other stored AI submission are encrypted with the "
                                 "client's key",
    "playbook_docs_ci": "CI's playbook-docs job has passed (Word and PDF made and checked in the server image)",
}


def _load() -> Any:
    try:
        return yaml.safe_load(GATES_FILE.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return None


def _payloads_encrypted() -> bool:
    from services.mcp import submit
    return getattr(submit, "STORED_PAYLOADS_ENCRYPTED", False) is True


def open_gates() -> list[dict[str, str]]:
    doc = _load()
    listed = doc.get("gates") if isinstance(doc, dict) else None
    entries = {g.get("id"): g for g in listed if isinstance(g, dict)} if isinstance(listed, list) else {}
    out = []
    for gid, what in REQUIRED.items():
        g = entries.get(gid)
        if g is None:
            why = "not in registry/launch_gates.yaml" if entries else "registry/launch_gates.yaml is missing or unreadable"
        elif g.get("closed") is not True:
            why = "not closed by the owner yet"
        elif not str(g.get("evidence") or "").strip():
            why = "closed without evidence"
        elif gid == "stored_payloads_encrypted" and not _payloads_encrypted():
            why = "closed in the file, but the code does not encrypt stored submissions yet"
        else:
            continue
        out.append({"id": gid, "what": str((g or {}).get("what") or what), "why": why})
    return out


def check() -> None:
    gates = open_gates()
    if gates:
        raise TivorError("refused", "REFUSED_PREFLIGHT",
                         "Tivor is not ready for real client jobs yet: some launch checks are still open.",
                         "Ask the owner. Still open: " + "; ".join(f"{g['id']} ({g['why']})" for g in gates),
                         details={"check": "launch_gate"})
