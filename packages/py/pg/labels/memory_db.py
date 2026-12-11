"""Label memory in the database (02 §5.4 `label_memory`; CLAUDE.md §9.2 item 61; step 4d of the MCP work).

The same surface as pg.labels.memory.LabelMemory (`lookup`, `learn`, `forget_client`), on table rows:
  - per-client row: `client_id` set, key = HMAC(client data key, normalised name) (the same key as label_votes and
    pseudonyms), shredded with the client's key;
  - cross-client row: `client_id` NULL, key = HMAC under the platform label key, which never leaves KMS
    (Kms.generate_mac; owner decision 2026-10-21), with the category, the count of confirmations and the ids of the
    clients that confirmed it. No name or pattern text. It applies only once at least `min_clients` different
    clients confirmed it.

Step 7 only reads memory. `learn` is for step 15, after sign-off (W-16): from a person's confirmation or a unanimous
vote that passed the step-7 tester. A different confirmed label for a name retires the old row (`retired_at`); rows
are never rewritten otherwise.
"""

from __future__ import annotations

import hashlib
import hmac

from pg.crypto import get_kms
from pg.crypto.keys import client_dek
from pg.labels.memory import Hit

SOURCES = ("unanimous_vote", "person", "rule")


def client_hash(dek: bytes, normalised_name: str) -> bytes:
    return hmac.new(dek, normalised_name.encode("utf-8"), hashlib.sha256).digest()


def platform_hash(normalised_name: str) -> bytes:
    kms = get_kms()
    return kms.generate_mac(kms.key_id, b"label_memory|" + normalised_name.encode("utf-8"))


class DbLabelMemory:
    def __init__(self, conn, client_id: str, min_clients: int = 2) -> None:
        self.conn, self.client_id, self.min_clients = conn, str(client_id), min_clients
        self._dek = client_dek(conn, self.client_id)[0]

    def lookup(self, normalised_name: str) -> Hit | None:
        row = self.conn.execute(
            """SELECT category, confirmations FROM label_memory WHERE client_id = %s AND party_key_hash = %s
               AND retired_at IS NULL ORDER BY created_at DESC LIMIT 1""",
            (self.client_id, client_hash(self._dek, normalised_name))).fetchone()
        if row:
            return Hit(row[0], "client", row[1])
        row = self.conn.execute(
            """SELECT category, confirmations FROM label_memory WHERE client_id IS NULL AND party_key_hash = %s
               AND retired_at IS NULL AND cardinality(contributing_clients) >= %s
               ORDER BY confirmations DESC, created_at LIMIT 1""",
            (platform_hash(normalised_name), self.min_clients)).fetchone()
        return Hit(row[0], "cross_client", row[1]) if row else None

    def learn(self, normalised_name: str, category: str, *, source: str, job_id: str | None,
              confirmed_by: str | None) -> None:
        """Record a confirmed label (step 15 only)."""
        if source not in SOURCES:
            raise ValueError(f"memory only learns from a person or a tested unanimous vote, not {source!r}")
        h = client_hash(self._dek, normalised_name)
        row = self.conn.execute(
            """SELECT id, category FROM label_memory WHERE client_id = %s AND party_key_hash = %s
               AND retired_at IS NULL""", (self.client_id, h)).fetchone()
        if row and row[1] == category:
            self.conn.execute("UPDATE label_memory SET confirmations = confirmations + 1 WHERE id = %s", (row[0],))
        else:
            if row:     # a different confirmed label replaces the old one
                self.conn.execute("UPDATE label_memory SET retired_at = now() WHERE id = %s", (row[0],))
            self.conn.execute(
                """INSERT INTO label_memory (client_id, party_key_hash, category, source, confirmed_by, job_id)
                   VALUES (%s, %s, %s, %s, %s, %s)""", (self.client_id, h, category, source, confirmed_by, job_id))
        g = platform_hash(normalised_name)
        cross = self.conn.execute(
            """SELECT id FROM label_memory WHERE client_id IS NULL AND party_key_hash = %s AND category = %s
               AND retired_at IS NULL""", (g, category)).fetchone()
        if cross:
            self.conn.execute(
                """UPDATE label_memory SET confirmations = confirmations + 1,
                          contributing_clients = CASE WHEN %s::uuid = ANY(contributing_clients) THEN contributing_clients
                                                      ELSE array_append(contributing_clients, %s::uuid) END
                   WHERE id = %s""", (self.client_id, self.client_id, cross[0]))
        else:
            self.conn.execute(
                """INSERT INTO label_memory (client_id, party_key_hash, category, source, contributing_clients)
                   VALUES (NULL, %s, %s, %s, ARRAY[%s::uuid])""", (g, category, source, self.client_id))

    def forget_client(self, client_id: str) -> None:
        """Client deletion: its id leaves every cross-client row; a row with no client left is deleted (item 61)."""
        self.conn.execute("""UPDATE label_memory SET contributing_clients = array_remove(contributing_clients, %s::uuid)
                             WHERE client_id IS NULL AND %s::uuid = ANY(contributing_clients)""", (client_id, client_id))
        self.conn.execute("DELETE FROM label_memory WHERE client_id IS NULL AND cardinality(contributing_clients) = 0")
