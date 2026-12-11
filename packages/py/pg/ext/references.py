"""Public figures from a downloaded file, for one client (change request 2026-11-22 B-4; add-on 03 C-10 IRS SOI,
C-11 RBI; action ext.register, tools #175 pg_external_register_prepare -> pg_external_register).

Some publishers have no API Tivor may use (IRS Statistics of Income tables, RBI's Database on Indian Economy). A
person downloads the table, uploads it to the client's job like any other file (S2: through the upload door, never
through chat), and says where the figure is: the sheet and cell (or the line and field of a CSV). Code reads the
value there with both reading engines; they must agree exactly, else nothing is recorded (N1, N10). The person never
types the number. The reference is kept for this client only (licence scope this_client_only), with the publisher,
the licence note and the download date from the registry source, and is "Public data, one source" (N14).

    info = register_check(conn, roles, client_id, args)          # refuses, or {"summary", "client_id", "reading"}
    out = register_apply(conn, user_id, roles, client_id, args)  # records it; {"reference_id", ...}
    lines = reference_lines(conn, job_id, reg)                    # used by pg.ext.compare.compare_job

args: file_id, source_id (a registry source that comes as a file: adapter manual_file), client_metric (the client
figure it gives context to, from registry/metrics.yaml), label, period ("2021", "2021-Q3", "2021-09"), unit (closed
list UNITS), downloaded_on (YYYY-MM-DD), and the place: sheet + cell, or line + field for a CSV.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from pg.core.errors import TivorError, not_found
from pg.ext import registry as REG

UNITS = {"percent": "pct", "US dollars": "money", "rupees": "money", "count": "count", "ratio": "ratio"}
CURRENCY = {"US dollars": "USD", "rupees": "INR"}
SHEET_FORMATS = ("xlsx", "xlsm", "xls")
TEXT_FORMATS = ("csv", "tsv")
PERIOD = re.compile(r"^(?P<y>[12][0-9]{3})(?:-Q(?P<q>[1-4])|-(?P<m>0[1-9]|1[0-2]))?$")
CELL = re.compile(r"^[A-Z]{1,3}[1-9][0-9]{0,6}$")
LABEL = re.compile(r"^[^\x00-\x1f<>{}]{3,120}$")
ROLES = ("admin", "analyst")


def _bad(message: str, fix: str) -> TivorError:
    return TivorError("invalid", "SCHEMA", message, fix)


def _file_source(source_id: str, reg: REG.Registry) -> dict:
    s = reg.sources.get(source_id or "")
    if s is None:
        raise not_found("outside source")
    if s.get("adapter") != "manual_file":
        raise _bad("This source is fetched by Tivor, not uploaded as a file.",
                   "Use a source listed as 'A person downloads and uploads it'.")
    return s


def _months(period: str) -> list[str]:
    m = PERIOD.match(period)
    y = int(m["y"])
    if m["m"]:
        return [f"{y}-{m['m']}"]
    if m["q"]:
        q = int(m["q"])
        return [f"{y}-{k:02d}" for k in range(3 * q - 2, 3 * q + 1)]
    return [f"{y}-{k:02d}" for k in range(1, 13)]


def _client_months(period: str, *, country: str, fy_start_month: int) -> list[str]:
    """The calendar months a client period id covers (a whole fiscal year, a quarter or a month); [] for others."""
    from pg.analysis.input_gate.contract import parse_period
    p = parse_period(period, country=country, fy_start_month=fy_start_month)
    if p is None or p.kind not in ("year", "quarter", "month"):
        return []
    out, y, m = [], p.start.year, p.start.month
    while (y, m) <= (p.end.year, p.end.month):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def _read_cell(data: bytes, fmt: str, place: dict) -> tuple[str, Decimal]:
    """The printed text and exact value at `place`, read by engine A and engine B; they must agree."""
    from pg.parsers import inventory_a
    from pg.parsers_b import inventory_b

    sha = hashlib.sha256(data).hexdigest()
    found = []
    for name, reader in (("A", inventory_a), ("B", inventory_b)):
        inv = reader(data, fmt, sha)
        if inv is None:
            raise _bad(f"Tivor cannot read this kind of file ({fmt}) twice yet.", "Download the table as Excel or CSV.")
        hit = [c for c in inv["cells"].values() if _at(c["locator"], fmt, place)]
        if len(hit) != 1:
            raise _bad(f"There is no value at {_where(fmt, place)} in this file.",
                       "Open the file and give the sheet and cell of the figure exactly.")
        cell = hit[0]
        try:
            value = Decimal(str(cell.get("value"))) if cell.get("value") is not None else None
        except InvalidOperation:
            value = None
        if cell.get("kind") != "money" or value is None or not value.is_finite() or cell.get("flags"):
            raise _bad(f"The cell at {_where(fmt, place)} is not a plain number "
                       f"({cell.get('printed_text', '')!r}).", "Point to the cell that holds the figure itself.")
        found.append((name, cell["printed_text"], value))
    (_, printed_a, a), (_, _, b) = found
    if a != b:
        raise TivorError("refused", "REFUSED_STAGE_LOCKED", f"The two readings of {_where(fmt, place)} disagree.",
                         "Nothing was recorded. Download the file again, or ask the team to look at it.")
    return printed_a, a


def _at(loc: dict, fmt: str, place: dict) -> bool:
    if fmt in SHEET_FORMATS:
        return loc.get("sheet") == place["sheet"] and loc.get("cell") == place["cell"]
    return int(loc.get("line") or 0) == place["line"] and int(loc.get("field") or 0) == place["field"]


def _where(fmt: str, place: dict) -> str:
    return f"sheet {place['sheet']}, cell {place['cell']}" if fmt in SHEET_FORMATS else \
        f"line {place['line']}, field {place['field']}"


def _place(fmt: str, args: dict) -> dict:
    if fmt in SHEET_FORMATS:
        sheet, cell = str(args.get("sheet") or "").strip(), str(args.get("cell") or "").strip().upper()
        if not sheet or not CELL.match(cell):
            raise _bad("Give the sheet name and the cell (for example B12).", "Both are on the downloaded table.")
        return {"sheet": sheet, "cell": cell}
    try:
        line, field = int(str(args.get("line"))), int(str(args.get("field")))
    except (TypeError, ValueError):
        line = field = 0
    if line < 1 or field < 1:
        raise _bad("Give the line and the field (column) of the figure, counting from 1.", "Both count from 1.")
    return {"line": line, "field": field}


def register_check(conn, roles, client_id: str, args: dict, reg: REG.Registry | None = None) -> dict[str, Any]:
    from pg.crypto.files import read_file
    from pg.rediagnosis.run import _registry

    if not set(roles or []) & set(ROLES):
        raise TivorError("refused", "REFUSED_ROLE", "Only an analyst or an admin can add a public figure.",
                         "Ask the job owner or an admin.")
    reg = reg or REG.load()
    s = _file_source(str(args.get("source_id") or ""), reg)
    row = conn.execute("SELECT status FROM ext_source WHERE source_id = %s", (s["source_id"],)).fetchone()
    if row is None or row[0] != "approved":
        raise TivorError("refused", "REFUSED_STAGE_LOCKED", "This source is not approved yet.",
                         "The owner approves each outside source first.")
    metric = str(args.get("client_metric") or "")
    metrics = _registry()[1]
    if metric not in metrics:
        raise _bad("That client figure is not one Tivor knows.", "Pick the figure from the list.")
    label, period, unit = str(args.get("label") or "").strip(), str(args.get("period") or ""), str(args.get("unit") or "")
    if not LABEL.match(label):
        raise _bad("Give the figure's name as the publisher prints it (3 to 120 characters).", "Copy it from the table.")
    if not PERIOD.match(period):
        raise _bad("Give the period as a year (2021), a quarter (2021-Q3) or a month (2021-09).", "As the table says.")
    if unit not in UNITS:
        raise _bad("Pick the unit from the list.", f"One of: {', '.join(UNITS)}.")
    try:
        downloaded = date.fromisoformat(str(args.get("downloaded_on") or ""))
    except ValueError as e:
        raise _bad("Give the date you downloaded the file (YYYY-MM-DD).", "It is shown with the figure.") from e
    if downloaded > date.today():
        raise _bad("The download date is in the future.", "Give the date you downloaded the file.")
    f = conn.execute("SELECT client_id::text, format::text FROM files WHERE id = %s", (str(args.get("file_id") or ""),)) \
        .fetchone() if re.fullmatch(r"[0-9a-f-]{36}", str(args.get("file_id") or "")) else None
    if f is None or f[0] != client_id:
        raise not_found("file")
    fmt = f[1]
    if fmt not in SHEET_FORMATS + TEXT_FORMATS:
        raise _bad("Use the table as Excel or CSV.", "Publishers offer both; PDF tables are not read for this.")
    place = _place(fmt, args)
    data = read_file(conn, str(args["file_id"]))
    printed, value = _read_cell(data, fmt, place)
    if conn.execute("SELECT 1 FROM ext_client_reference WHERE client_id = %s AND label = %s AND period = %s",
                    (client_id, label, period)).fetchone():
        raise TivorError("changed", "VERSION_MOVED", "This figure is already recorded for this client.",
                         "Nothing to do: it is in the list.")
    return {"client_id": client_id,
            "summary": f"Record {label} for {period} from {s['publisher']}: {printed} {unit}, read twice at "
                       f"{_where(fmt, place)}. For this client only.",
            "reading": {"printed": printed, "value": value, "place": place, "fmt": fmt, "sha256": hashlib.sha256(
                data).digest(), "source": s, "label": label, "period": period, "unit": unit,
                "downloaded_on": downloaded, "metric": metric}}


def register_apply(conn, user_id: str, roles, client_id: str, args: dict, reg: REG.Registry | None = None) -> dict:
    import json

    from pg.crypto.envelope import encrypt_value
    from pg.crypto.keys import client_dek

    r = register_check(conn, roles, client_id, args, reg)["reading"]
    s = r["source"]
    rid = conn.execute("SELECT gen_random_uuid()::text").fetchone()[0]
    dek, _ = client_dek(conn, client_id, create=False)
    note = f"{s['licence']}. Used for this client only, with {s['publisher']} named as the source."
    conn.execute(
        """INSERT INTO ext_client_reference (id, client_id, file_id, label, publisher, licence_note_enc, period,
               value_printed, value_dec, unit, raw_sha256, downloaded_on, recorded_by, source_id, client_metric,
               locator)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (rid, client_id, str(args["file_id"]), r["label"], s["publisher"],
         encrypt_value(dek, note.encode(), table="ext_client_reference", column="licence_note_enc", row_id=rid),
         r["period"], r["printed"], r["value"], r["unit"], r["sha256"], r["downloaded_on"], user_id, s["source_id"],
         r["metric"], json.dumps({"format": r["fmt"], **r["place"]})))
    return {"reference_id": rid, "client_id": client_id, "label": r["label"], "period": r["period"],
            "printed": r["printed"], "unit": r["unit"], "publisher": s["publisher"],
            "note": "Recorded for this client only. It shows next to the client's figure when both cover the same "
                    "period and unit."}


def reference_lines(conn, job_id: str, reg: REG.Registry) -> list[dict]:
    """One line per reference of the job's client that names a client figure this job compares (a re-check job's
    year-on-year row). Same terms = the same months and the same kind of unit (and currency); otherwise the line
    says why there is no comparison. The client's own figure is not restated: it is already in the view."""
    from pg.rediagnosis.run import _registry

    client_id, country, fy, currency = conn.execute(
        """SELECT c.id::text, c.country::text, c.fy_start_month, c.currency::text FROM jobs j
             JOIN clients c ON c.id = j.client_id WHERE j.id = %s""", (job_id,)).fetchone()
    metrics = _registry()[1]
    out = []
    for rid, label, publisher, period, printed, unit, downloaded, metric, source_id in conn.execute(
            """SELECT id::text, label, publisher, period, value_printed, unit, downloaded_on, client_metric, source_id
                 FROM ext_client_reference WHERE client_id = %s AND client_metric IS NOT NULL ORDER BY label, period""",
            (client_id,)).fetchall():
        diff = conn.execute("""SELECT period_after FROM rediag_diffs WHERE job_id = %s AND metric_id = %s
                                AND view = 'year_on_year' LIMIT 1""", (job_id, metric)).fetchone()
        if diff is None:
            continue
        name = ((metrics.get(metric) or {}).get("display_name") or metric.replace("_", " ")).lower()
        client_months = _client_months(diff[0], country=country, fy_start_month=int(fy))
        kind = (metrics.get(metric) or {}).get("type")
        reason = None
        if sorted(client_months) != _months(period):
            reason = f"the {publisher} figure covers {period}, not the same months as {diff[0]}"
        elif UNITS.get(unit) != kind or (kind == "money" and CURRENCY.get(unit) != currency):
            reason = f"the {publisher} figure is in {unit}, not the same kind of figure"
        when = f"{downloaded.day} {downloaded.strftime('%b')} {downloaded.year}"
        if reason:
            text = reg.lines["not_comparable"].format(metric=name, reason=reason)
        else:
            text = reg.lines["reference"].format(label=label, printed=printed, unit=unit, period=period,
                                                 publisher=publisher, downloaded=when, metric=name)
        out.append({"reference_id": rid, "pairing_id": f"ref:{rid}", "client_metric": metric,
                    "period_after": diff[0], "months": client_months if not reason else [], "text": text,
                    "comparable": reason is None, "reason": reason, "vintage": f"downloaded {when}",
                    "template": "reference" if reason is None else "not_comparable", "source_id": source_id})
    return out
