"""The external-data store (add-on C-00; change request B1): every outside number with its source, vintage, licence,
when it was fetched and a checksum. Append-only: a revision is a new fetch, never an update.

    sync_sources(conn, user_id)                    # registry sources -> ext_source (approved ones keep their approver)
    fetch_id = fetch(conn, "bls.cpi_u...", 2024, 2026)          # the read-only adapter; raw bytes kept with their sha256
    refresh(conn, source_id)                       # ask again; a new fetch only when the publisher's bytes changed
    verify_fetch(conn, fetch_id)                   # the stored bytes still match their checksum
    revised = recheck(conn, fetch_id)              # H-11 at sign-off: fetch again; None if unchanged, else the new id
"""

from __future__ import annotations

import hashlib
from datetime import date
from typing import Callable

from pg.ext import registry as REG
from pg.ext.adapters import bls, census

ADAPTERS = {"bls": bls, "census": census}        # adapter name in the registry -> read-only adapter module


def sync_sources(conn, reg: REG.Registry | None = None) -> int:
    """Insert registry sources not yet in ext_source (status pending), then record the owner's approval of each source
    the registry marks approved (C7 #31: approval is made in the registry, with the owner's sign-in email and date;
    no screen or tool approves). A registry approval naming no Tivor account stays pending, and the list says why."""
    reg = reg or REG.load()
    n = 0
    for s in reg.sources.values():
        n += conn.execute(
            """INSERT INTO ext_source (source_id, publisher, series_title, series_code, licence, attribution,
                   endorsement_notice, terms_url, unit, scale, country, frequency, seasonal_adjustment, route, status)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'pending') ON CONFLICT (source_id) DO NOTHING""",
            (s["source_id"], s["publisher"], s["series_title"], str(s["series_code"]), s["licence"], s["attribution"],
             s.get("endorsement_notice"), s["terms_url"], s["unit"], int(s.get("scale") or 0), s["country"],
             s["frequency"], s["seasonal_adjustment"], "file_upload" if s["adapter"] == "manual_file" else "api")
        ).rowcount
    for s in reg.sources.values():
        if s.get("status") == "approved" and s.get("approved_by") and s.get("approved_on"):   # who and when, or nothing
            conn.execute("""UPDATE ext_source e SET status = 'approved', approved_by = u.id, approved_at = %s::date
                              FROM users u
                             WHERE e.source_id = %s AND e.status = 'pending' AND lower(u.email) = lower(%s)""",
                         (str(s["approved_on"]), s["source_id"], str(s["approved_by"])))
    return n


def approve(conn, source_id: str, user_id: str) -> None:
    conn.execute("""UPDATE ext_source SET status = 'approved', approved_by = %s, approved_at = now()
                    WHERE source_id = %s""", (user_id, source_id))


def adapter_for(source_id: str, reg: REG.Registry | None = None):
    """The read-only adapter module of a registry source (bls, census). A source whose adapter is
    not a fetching one (manual_file) or is unknown is refused, never guessed."""
    reg = reg or REG.load()
    kind = (reg.sources.get(source_id) or {}).get("adapter")
    if kind not in ADAPTERS:
        raise bls.AdapterRefused(f"source {source_id} has no fetching adapter ({kind})")
    return ADAPTERS[kind]


def _download(conn, source_id: str, start_year: int, end_year: int, opener: Callable | None):
    src = conn.execute("SELECT series_code, route, status FROM ext_source WHERE source_id = %s",
                       (source_id,)).fetchone()
    if src is None:
        raise bls.AdapterRefused(f"unknown source {source_id}")
    if src[2] != "approved":
        raise bls.AdapterRefused(f"source {source_id} is not approved by the owner")
    if src[1] != "api":
        raise bls.AdapterRefused(f"source {source_id} comes by file upload, not by fetch")
    adapter = adapter_for(source_id)
    raw, url = adapter.fetch_raw(src[0], start_year, end_year, **({"opener": opener} if opener else {}))
    return adapter, src[0], raw, url


def _store(conn, source_id: str, adapter, code: str, raw: bytes, url: str, today: date | None) -> int:
    from pg.storage import put_bytes

    obs, vintage = adapter.parse(raw, code)
    sha = hashlib.sha256(raw).digest()
    key = f"ext/{source_id}/{sha.hex()}.json"
    put_bytes(key, raw)
    fid = conn.execute(
        """INSERT INTO ext_fetch (source_id, url, retrieved_on, route, raw_sha256, raw_r2_key, vintage)
           VALUES (%s, %s, %s, 'api', %s, %s, %s) RETURNING fetch_id""",
        (source_id, url, today or date.today(), sha, key, vintage)).fetchone()[0]
    for period, printed, dec, flag in obs:
        conn.execute("""INSERT INTO ext_obs (source_id, period, value_printed, value_dec, flag, fetch_id)
                        VALUES (%s, %s, %s, %s, %s, %s)""", (source_id, period, printed, dec, flag, fid))
    return int(fid)


def fetch(conn, source_id: str, start_year: int, end_year: int, *, opener: Callable | None = None,
          today: date | None = None) -> int:
    adapter, code, raw, url = _download(conn, source_id, start_year, end_year, opener)
    return _store(conn, source_id, adapter, code, raw, url, today)


def refresh(conn, source_id: str, *, years: int = 3, opener: Callable | None = None,
            today: date | None = None) -> dict:
    """Ask the publisher again for the last `years` calendar years. A new fetch is stored only when the bytes differ
    from the newest fetch of the source (a revision or a new month); otherwise nothing is written. Append-only."""
    today = today or date.today()
    years = getattr(adapter_for(source_id), "YEARS", years)      # an annual publisher that lags asks further back
    adapter, code, raw, url = _download(conn, source_id, today.year - years + 1, today.year, opener)
    last = conn.execute("""SELECT fetch_id, raw_sha256 FROM ext_fetch WHERE source_id = %s AND route = 'api'
                           ORDER BY fetch_id DESC LIMIT 1""", (source_id,)).fetchone()
    if last is not None and bytes(last[1]) == hashlib.sha256(raw).digest():
        return {"source_id": source_id, "fetch_id": int(last[0]), "changed": False}
    return {"source_id": source_id, "fetch_id": _store(conn, source_id, adapter, code, raw, url, today),
            "changed": True}


def verify_fetch(conn, fetch_id: int) -> bool:
    from pg.storage import get_bytes
    key, sha = conn.execute("SELECT raw_r2_key, raw_sha256 FROM ext_fetch WHERE fetch_id = %s", (fetch_id,)).fetchone()
    return hashlib.sha256(get_bytes(key)).digest() == bytes(sha)


def recheck(conn, fetch_id: int, *, opener: Callable | None = None) -> int | None:
    """H-11 at sign-off: the stored bytes must match their checksum (else raise), and the source is asked again for the
    same years; when it now says something else, the new values are stored as a new fetch and its id returned."""
    if not verify_fetch(conn, fetch_id):
        raise ValueError(f"stored outside data {fetch_id} no longer matches its checksum")
    source_id, sha = conn.execute("SELECT source_id, raw_sha256 FROM ext_fetch WHERE fetch_id = %s",
                                  (fetch_id,)).fetchone()
    years = conn.execute("SELECT min(left(period, 4))::int, max(left(period, 4))::int FROM ext_obs WHERE fetch_id = %s",
                         (fetch_id,)).fetchone()
    code = conn.execute("SELECT series_code FROM ext_source WHERE source_id = %s", (source_id,)).fetchone()[0]
    raw, _ = adapter_for(source_id).fetch_raw(code, years[0], years[1], **({"opener": opener} if opener else {}))
    if hashlib.sha256(raw).digest() == bytes(sha):
        return None
    return fetch(conn, source_id, years[0], years[1], opener=lambda *a, **k: _Bytes(raw))


class _Bytes:
    def __init__(self, raw: bytes):
        self.raw = raw

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self) -> bytes:
        return self.raw
