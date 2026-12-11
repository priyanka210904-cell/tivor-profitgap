"""Label memory (CLAUDE.md §9.2 item 61; 04 §8; 02 §5.4 `label_memory`).

Two kinds of row, and no name text in either:
  - per-client: key = HMAC(client key, normalised name) -> category      (shredded with the client)
  - cross-client: key = HMAC(platform label key, normalised name) -> category, confirmations,
    contributing client ids. Applies only after confirmation in at least `min_clients` different clients.
  - per-client person answers (part 4.6, owner 2026-10-24: the client's own memory only, never cross-client):
    key = HMAC(client key, normalised name) -> is_person yes | no; rows carry `kind: person`.

Keys come from KMS in production. KMS is not built yet (PROGRESS D4), so `dev_keys` makes a local key file
under data/ for SYNTHETIC clients only and refuses real ones.

A memory entry is written only from a person's confirmation or a unanimous vote that passed the step-7
tester, and only by `learn` at step 15, after sign-off (W-16). Step 7 only reads memory.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass
from pathlib import Path


def party_hash(key: bytes, normalised_name: str) -> str:
    return hmac.new(key, normalised_name.encode("utf-8"), hashlib.sha256).hexdigest()


def dev_keys(path: Path, client_id: str, *, is_synthetic: bool) -> tuple[bytes, bytes]:
    """(client key, platform key) for local runs. Refuses real clients: they need KMS."""
    if not is_synthetic:
        raise PermissionError("label memory keys for a real client must come from KMS (not built yet)")
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"platform": None, "clients": {}}
    changed = False
    if not data["platform"]:
        data["platform"], changed = secrets.token_hex(32), True
    if client_id not in data["clients"]:
        data["clients"][client_id], changed = secrets.token_hex(32), True
    if changed:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=1), encoding="utf-8")
    return bytes.fromhex(data["clients"][client_id]), bytes.fromhex(data["platform"])


@dataclass
class Hit:
    category: str
    scope: str        # "client" | "cross_client"
    confirmations: int


class LabelMemory:
    def __init__(self, client_path: Path, cross_path: Path, client_id: str, client_key: bytes, platform_key: bytes,
                 min_clients: int = 2) -> None:
        self.client_path, self.cross_path = client_path, cross_path
        self.client_id = client_id
        self.client_key, self.platform_key = client_key, platform_key
        self.min_clients = min_clients
        self.client_rows = json.loads(client_path.read_text(encoding="utf-8")) if client_path.exists() else []
        self.cross_rows = json.loads(cross_path.read_text(encoding="utf-8")) if cross_path.exists() else []

    def lookup(self, normalised_name: str) -> Hit | None:
        h = party_hash(self.client_key, normalised_name)
        for row in self.client_rows:
            if row.get("kind") != "person" and row["party_key_hash"] == h and row.get("retired_at") is None:
                return Hit(row["category"], "client", row["confirmations"])
        g = party_hash(self.platform_key, normalised_name)
        for row in self.cross_rows:
            if row["party_key_hash"] == g and len(set(row["contributing_clients"])) >= self.min_clients:
                return Hit(row["category"], "cross_client", row["confirmations"])
        return None

    def learn(self, normalised_name: str, category: str, *, source: str, job_id: str, confirmed_by: str | None) -> None:
        """Record a confirmed label (step 15 only). source: unanimous_vote (tester passed) | person | rule."""
        if source not in ("unanimous_vote", "person", "rule"):
            raise ValueError(f"memory only learns from a person or a tested unanimous vote, not {source!r}")
        h = party_hash(self.client_key, normalised_name)
        row = next((r for r in self.client_rows if r.get("kind") != "person" and r["party_key_hash"] == h
                    and r.get("retired_at") is None), None)
        if row and row["category"] == category:
            row["confirmations"] += 1
        else:
            if row:
                row["retired_at"] = job_id  # a different confirmed label replaces the old one
            self.client_rows.append({"party_key_hash": h, "category": category, "source": source, "confirmations": 1,
                                     "confirmed_by": confirmed_by, "job_id": job_id, "retired_at": None})
        g = party_hash(self.platform_key, normalised_name)
        cross = next((r for r in self.cross_rows if r["party_key_hash"] == g and r["category"] == category), None)
        if cross:
            cross["confirmations"] += 1
            if self.client_id not in cross["contributing_clients"]:
                cross["contributing_clients"].append(self.client_id)
        else:
            self.cross_rows.append({"party_key_hash": g, "category": category, "confirmations": 1,
                                    "contributing_clients": [self.client_id]})

    def lookup_person(self, normalised_name: str) -> str | None:
        """The client's remembered answer to 'is this payee a person?': "yes", "no", or None (not remembered)."""
        h = party_hash(self.client_key, normalised_name)
        row = next((r for r in self.client_rows if r.get("kind") == "person" and r["party_key_hash"] == h
                    and r.get("retired_at") is None), None)
        return row["is_person"] if row else None

    def learn_person(self, normalised_name: str, is_person: str, *, source: str, job_id: str,
                     confirmed_by: str | None) -> None:
        """Record a confirmed person answer in the client's own memory only (step 15, after sign-off)."""
        if is_person not in ("yes", "no"):
            raise ValueError(f"only a confirmed yes or no is remembered, not {is_person!r}")
        if source not in ("unanimous_vote", "person"):
            raise ValueError(f"memory only learns from a person or a tested unanimous vote, not {source!r}")
        h = party_hash(self.client_key, normalised_name)
        row = next((r for r in self.client_rows if r.get("kind") == "person" and r["party_key_hash"] == h
                    and r.get("retired_at") is None), None)
        if row and row["is_person"] == is_person:
            row["confirmations"] += 1
            return
        if row:
            row["retired_at"] = job_id
        self.client_rows.append({"kind": "person", "party_key_hash": h, "is_person": is_person, "source": source,
                                 "confirmations": 1, "confirmed_by": confirmed_by, "job_id": job_id, "retired_at": None})

    def forget_client(self, client_id: str) -> None:
        """Client deletion: remove its id from cross-client rows; delete rows with no client left."""
        for row in self.cross_rows:
            row["contributing_clients"] = [c for c in row["contributing_clients"] if c != client_id]
        self.cross_rows = [r for r in self.cross_rows if r["contributing_clients"]]

    def save(self) -> None:
        for path, rows in ((self.client_path, self.client_rows), (self.cross_path, self.cross_rows)):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(rows, indent=1), encoding="utf-8")


def seed(memory: LabelMemory, seed_file: Path, normalise) -> None:
    """Load the sample's 'earlier jobs' fixture: names are hashed on the way in and never stored."""
    data = json.loads(seed_file.read_text(encoding="utf-8"))
    for row in data["client"]:
        h = party_hash(memory.client_key, normalise(row["name"]))
        if not any(r.get("kind") != "person" and r["party_key_hash"] == h for r in memory.client_rows):
            memory.client_rows.append({"party_key_hash": h, "category": row["category"], "source": "person",
                                       "confirmations": 1, "confirmed_by": "earlier-job", "job_id": "earlier-job",
                                       "retired_at": None})
    for row in data.get("persons", []):   # part 4.6: the client's own remembered person answers
        h = party_hash(memory.client_key, normalise(row["name"]))
        if not any(r.get("kind") == "person" and r["party_key_hash"] == h for r in memory.client_rows):
            memory.client_rows.append({"kind": "person", "party_key_hash": h, "is_person": row["is_person"],
                                       "source": "person", "confirmations": 1, "confirmed_by": "earlier-job",
                                       "job_id": "earlier-job", "retired_at": None})
    for row in data["cross_client"]:
        g = party_hash(memory.platform_key, normalise(row["name"]))
        if not any(r["party_key_hash"] == g for r in memory.cross_rows):
            memory.cross_rows.append({"party_key_hash": g, "category": row["category"],
                                      "confirmations": len(row["contributing_clients"]),
                                      "contributing_clients": list(row["contributing_clients"])})
