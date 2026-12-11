"""The SECOND engine's cell inventory (04 §5.3, §5.5 "Reader A / B engines"): reader B's recipe runs on this, never
on reader A's inventory, so the two readings are independent code paths over the same bytes.

- Delimited text: the stdlib csv module with its own dialect sniffing, and its own number and date parsing below
  (not reader A's scorer or parser).
- Excel: python-calamine values. Calamine returns floats for numbers; each is turned into its 15-significant-digit
  decimal string at once (the same recovery rule 04 §5.5 gives for legacy .xls) and never used as a float again.

    inv_b = read_inventory_b(data, "csv", {"country": "US"})
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import re
from decimal import Decimal, InvalidOperation

from pg.standins.inventory import Cell, Inventory, cell_id, sha256

MONEY = re.compile(r"^\(?[-−]?[$₹£€]?\s*(\d{1,3}(,\d{3})+|\d+)(\.\d+)?\s*\)?-?(\s*(Dr|Cr))?$", re.I)
INDIAN = re.compile(r"^\(?[-−]?[₹]?\s*\d{1,2}(,\d{2})*,\d{3}(\.\d+)?\s*\)?-?$")
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                      "dec"], 1)}


def parse_number(text: str) -> tuple[Decimal | None, str]:
    """(value, kind) from printed text: money | number | None. Brackets, leading or trailing minus are negative."""
    t = text.strip()
    if not t or not (MONEY.match(t) or INDIAN.match(t)):
        return None, ""
    negative = t.startswith("(") and t.endswith(")") or t.startswith("-") or t.startswith("−") or t.endswith("-")
    digits = re.sub(r"(?i)\b(dr|cr)\b|[^\d.]", "", t)
    try:
        value = Decimal(digits)
    except InvalidOperation:
        return None, ""
    kind = "money" if ("." in digits or "," in t) else "number"
    return (-value if negative else value), kind


def parse_date(text: str, order: str) -> str | None:
    t = text.strip()
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", t)
    if m:
        y, mo, d = map(int, m.groups())
    else:
        m = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})", t)
        if m:
            a, b, y = map(int, m.groups())
            d, mo = (a, b) if order == "DMY" else (b, a)
        else:
            m = re.fullmatch(r"(\d{1,2})[- ]([A-Za-z]{3})[- ](\d{2,4})", t)
            if not m or m.group(2).lower() not in MONTHS:
                return None
            d, mo, y = int(m.group(1)), MONTHS[m.group(2).lower()], int(m.group(3))
        if y < 100:
            y += 2000
    try:
        return dt.date(y, mo, d).isoformat()
    except ValueError:
        return None


def _column_orders(fields: list[tuple[int, str]], default: str) -> dict[int, str]:
    """One date order per column (04 §5.2 rule 8): a part above 12 proves it; otherwise the locale decides."""
    proof: dict[int, set[str]] = {}
    for col, text in fields:
        m = re.fullmatch(r"\s*(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})\s*", text)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            proof.setdefault(col, set())
            if a > 12:
                proof[col].add("DMY")
            if b > 12:
                proof[col].add("MDY")
    return {col: (next(iter(found)) if len(found) == 1 else default) for col, found in proof.items()}


def _date_order(locale: dict) -> str:
    return locale.get("date_order") or ("MDY" if locale.get("country", "US") == "US" else "DMY")


def _text_cell(si: int, sheet: str | None, r: int, c: int, text: str, order: str, loc: dict) -> Cell:
    date = parse_date(text, order)
    if date:
        return Cell(cell_id(si, r, c), loc, sheet, r, c, text, "date", date=date)
    value, kind = parse_number(text)
    if value is not None:
        return Cell(cell_id(si, r, c), loc, sheet, r, c, text, kind, value)
    return Cell(cell_id(si, r, c), loc, sheet, r, c, text, "text")


def _csv(data: bytes, locale: dict) -> Inventory:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252")
    try:
        dialect = csv.Sniffer().sniff(text[:20000], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = []
    reader = csv.reader(io.StringIO(text), dialect)
    for row in reader:
        rows.append((reader.line_num, row))
    orders = _column_orders([(c, f) for _, row in rows for c, f in enumerate(row, 1)], _date_order(locale))
    cells = []
    for r, row in rows:
        for c, field in enumerate(row, 1):
            if field.strip():
                cells.append(_text_cell(0, None, r, c, field, orders.get(c, _date_order(locale)),
                                        {"kind": "csv", "line": r, "field": c}))
    return Inventory("tsv" if dialect.delimiter == "\t" else "csv", sha256(data), [], cells, [],
                     {"engine": "B:stdlib-csv", "delimiter": dialect.delimiter})


def _col(n: int) -> str:
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _xlsx(data: bytes, locale: dict) -> Inventory:
    from python_calamine import CalamineWorkbook

    wb = CalamineWorkbook.from_filelike(io.BytesIO(data))
    order = _date_order(locale)
    cells = []
    for si, name in enumerate(wb.sheet_names):
        for r, row in enumerate(wb.get_sheet_by_name(name).to_python(skip_empty_area=False), 1):
            for c, v in enumerate(row, 1):
                if v is None or v == "":
                    continue
                loc = {"kind": "xlsx", "sheet": name, "cell": f"{_col(c)}{r}", "row": r}
                cid = cell_id(si, r, c)
                if isinstance(v, bool):
                    cells.append(Cell(cid, loc, name, r, c, str(v).upper(), "text"))
                elif isinstance(v, (dt.datetime, dt.date)):
                    day = v.date() if isinstance(v, dt.datetime) else v
                    cells.append(Cell(cid, loc, name, r, c, day.isoformat(), "date", date=day.isoformat()))
                elif isinstance(v, int):
                    cells.append(Cell(cid, loc, name, r, c, str(v), "number", Decimal(v)))
                elif isinstance(v, float):
                    printed = format(v, ".15g")                      # 15 significant digits, then Decimal only
                    value = Decimal(printed)
                    kind = "number" if value == value.to_integral_value() else "money"
                    cells.append(Cell(cid, loc, name, r, c, printed, kind, value))
                else:
                    cells.append(_text_cell(si, name, r, c, str(v), order, loc))
    return Inventory("xlsx", sha256(data), list(wb.sheet_names), cells, [], {"engine": "B:calamine"})


def read_inventory_b(data: bytes, fmt: str, locale: dict | None = None) -> Inventory:
    if fmt in ("csv", "tsv", "txt"):
        return _csv(data, locale or {})
    if fmt in ("xlsx", "xlsm"):
        return _xlsx(data, locale or {})
    raise NotImplementedError(f"no second engine for {fmt} yet")


def load_inventory_b(conn, file_id: str) -> Inventory:
    from pg.crypto.files import read_file

    row = conn.execute(
        """SELECT f.r2_key, f.format::text, c.country::text, c.locale FROM files f JOIN jobs j ON j.id = f.job_id
           JOIN clients c ON c.id = j.client_id WHERE f.id = %s""", (file_id,)).fetchone()
    if row is None or row[0] is None:
        raise NotImplementedError("the file's bytes are not stored")
    return read_inventory_b(read_file(conn, file_id), row[1], {"country": row[2], **(row[3] or {})})
