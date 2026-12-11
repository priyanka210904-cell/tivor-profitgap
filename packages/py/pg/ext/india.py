"""India benchmarks (add-on C-11; change request slice 6): RBI data by file only. A person downloads the table from
RBI's Database on Indian Economy and uploads it; a person types which figure it is. RBI's terms were not found, so a
reference is used for this client only, names RBI and the download date, and says "Public data, one route".
Third-party "RBI APIs" are never used, and listed peers' MCA filings are not bought (they are paid per document, C4).

    ref_id = record_reference(conn, client_id=..., user_id=..., label=..., period=..., value_printed=..., unit=...,
                              raw=file_bytes, downloaded_on=date(...), file_id=None)
    line = reference_line(conn, ref_id, client_period=..., client_unit=..., metric_name=...)
"""

from __future__ import annotations

import hashlib
from datetime import date
from decimal import Decimal, InvalidOperation

PUBLISHER = "Reserve Bank of India"
LICENCE_NOTE = "RBI terms not found: used for this client only, with RBI named as the source."


def record_reference(conn, *, client_id: str, user_id: str, label: str, period: str, value_printed: str, unit: str,
                     raw: bytes, downloaded_on: date, file_id: str | None = None) -> str:
    from pg.crypto.envelope import encrypt_value
    from pg.crypto.keys import client_dek

    try:
        value = Decimal(value_printed.replace(",", "").strip())
    except InvalidOperation as e:
        raise ValueError(f"{value_printed!r} is not a number as printed in the file") from e
    if not value.is_finite():
        raise ValueError("the value must be a finite number")
    rid = conn.execute("SELECT gen_random_uuid()::text").fetchone()[0]
    dek, _ = client_dek(conn, client_id)
    conn.execute(
        """INSERT INTO ext_client_reference (id, client_id, file_id, label, publisher, licence_note_enc, period,
               value_printed, value_dec, unit, raw_sha256, downloaded_on, recorded_by)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (rid, client_id, file_id, label, PUBLISHER,
         encrypt_value(dek, LICENCE_NOTE.encode(), table="ext_client_reference", column="licence_note_enc", row_id=rid),
         period, value_printed, value, unit, hashlib.sha256(raw).digest(), downloaded_on, user_id))
    return rid


def reference_line(conn, ref_id: str, *, client_period: str, client_unit: str, metric_name: str) -> dict:
    """One context line, only when the reference is in the same terms (period and unit) as the client's figure."""
    row = conn.execute("""SELECT label, period, value_printed, unit, downloaded_on FROM ext_client_reference
                          WHERE id = %s""", (ref_id,)).fetchone()
    label, period, printed, unit, downloaded = row
    when = f"{downloaded.day} {downloaded.strftime('%b')} {downloaded.year}"
    if period != client_period or unit != client_unit:
        reason = "a different period" if period != client_period else "a different unit"
        return {"comparable": False, "tag": "E",
                "line": f"No industry comparison for {metric_name}: the RBI figure covers {reason}."}
    return {"comparable": True, "tag": "E", "as_of": when, "source": PUBLISHER,
            "line": f"For context, {label} was {printed} {unit} for {period}. Source: {PUBLISHER}, downloaded {when}. "
                    "Public data, one route. Context, not a target."}
