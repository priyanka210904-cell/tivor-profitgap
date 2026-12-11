"""Votes carried from the previous step-7 round for names whose lines did not change (Phase C, owner-approved
2026-11-19).

Before this, every re-run of step 7 (a retry, or a re-freeze after a late file or a send-back) asked three fresh
sessions to vote again on every name, and every payee again whether it is a person: about 25 fresh chats per round
on J-2026-A7D807, for the same names and the same lines. Now a name whose lines are exactly the same as in the
previous round keeps that round's three accepted votes (and its three person votes). Everything after the vote runs
unchanged: unanimity, sensitive classes, the money threshold, the label questions with the person's stored answers,
and the label check, which still samples every name. A carried vote is still a vote: it never counts as a person's
label (STRONG_SOURCES), and it is listed in `carried_votes.json` with the round it came from.

"Exactly the same lines" = the same printed content of every line under that name (date, amount, debit, credit,
description, party, voucher type, composite or not) and the same "has invoices" mark, compared as a fingerprint. Any
difference, or a name a tester found wrongly labelled (send-back) or a person chose to label by hand, gets a fresh
vote. The previous round's lines are read from the frozen data that round used, found by its merkle root.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from pg.core import canonical
from pg.freeze.store import read_records

CONTENT_KEYS = ("date", "amount", "debit", "credit", "description", "party", "voucher_type", "is_composite")


def fingerprint(rows: list[dict], has_invoices: bool) -> str:
    """One name's lines as printed, order-free, plus whether it has invoices: equal only when nothing changed."""
    lines = sorted(json.dumps({k: str(r.get(k)) for k in CONTENT_KEYS}, sort_keys=True) for r in rows)
    return hashlib.sha256(json.dumps({"lines": lines, "has_invoices": bool(has_invoices)}).encode()).hexdigest()


# a name's invoices and bills are not its lines here: step 7 votes on bank and bank-book lines, and invoices only
# set "has invoices" (part of the fingerprint)
NOT_LINES = frozenset({"sales_register", "purchase_register"})


def rows_by_id(store: Path, manifest: dict) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for f in manifest["files"]:
        if f.get("doc_type") in NOT_LINES:
            continue
        path = store / "records" / f"{f['file_id']}.parquet"
        if path.exists():
            out.update((r["record_id"], r) for r in read_records(path))
    return out


def _store_of(job_dir: Path, root: str) -> Path | None:
    for v in (job_dir / "step6" / "fact_store").glob("v*"):
        m = v / "manifest.json"
        if m.exists() and canonical.read(m).get("merkle_root") == root:
            return v
    return None


def _variant(task_id: str) -> int | None:
    tail = task_id.rsplit("-V", 1)
    return int(tail[1]) if len(tail) == 2 and tail[1].isdigit() else None


def _three(rows: list[dict], field: str) -> dict[str, dict[int, str]]:
    out: dict[str, dict[int, str]] = {}
    for r in rows:
        v = _variant(r["task_id"])
        if v in (1, 2, 3):
            out.setdefault(r["party_key"], {})[v] = r[field]
    return {pk: vs for pk, vs in out.items() if set(vs) == {1, 2, 3}}


def previous_votes(job_dir: Path) -> dict[str, dict[str, Any]]:
    """normalised name -> {fp, votes, persons, run} from the latest completed round that holds accepted votes.
    Empty when there is none, or its frozen data is gone (then every name is voted on, as before)."""
    runs = job_dir / "step7" / "runs"
    # the engine keeps rounds as runs/E<step>-A<n>-R<nn>/, the file runner as runs/R<nn>/A<n>/
    done = [d for d in [*runs.glob("*"), *runs.glob("*/*")]
            if d.is_dir() and (d / "gate.json").exists() and (d / "names.json").exists()
            and ((d / "label_votes.json").exists() or (d / "person_votes.json").exists())]
    for run in sorted(done, key=lambda d: (d / "gate.json").stat().st_mtime, reverse=True):
        names = canonical.read(run / "names.json")
        root = canonical.read(run / "gate.json").get("fact_store")
        if not names or not root or not (run / "labels.json").exists():
            continue
        store = _store_of(job_dir, root)
        if store is None:
            return {}
        old = rows_by_id(store, canonical.read(store / "manifest.json"))
        ids: dict[str, list[str]] = {}
        for rid, lab in canonical.read(run / "labels.json").items():
            if lab.get("party_key") and rid in old:
                ids.setdefault(lab["party_key"], []).append(rid)
        votes = _three(canonical.read(run / "label_votes.json"), "category") \
            if (run / "label_votes.json").exists() else {}
        persons = _three(canonical.read(run / "person_votes.json"), "is_person") \
            if (run / "person_votes.json").exists() else {}
        out = {}
        for n in names:
            pk = n["party_key"]
            if pk not in votes and pk not in persons:
                continue
            out[n["normalised"]] = {"fp": fingerprint([old[r] for r in ids.get(pk, [])], n.get("has_invoices")),
                                    "votes": votes.get(pk), "persons": persons.get(pk), "run": run.name}
        return out
    return {}
