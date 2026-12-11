"""The Excel twin of the before-and-after report (add-on D-14 §4: "a PDF of 3-5 pages and an Excel twin (D-05 format)
of the same numbers"; change request A-10). Made with the PDF from the same view, by code only.

    data = build_xlsx(view, exact, client_name=..., job_code=..., generated_on=...)   # bytes, reproducible
    problems = check_xlsx(data, view, exact)                                           # [] when every cell is right

Sheets: "Read me" (what the file is, the caveat, how it was checked, both fingerprints), "Key figures" (the
comparable rows: both displays as printed in the report, both exact locked values, the change and the result, the
tags), "Actions done" (target set last time, always marked as an assumption, next to the measured change),
"Not comparable" (each figure with its reason).

The D-05 rules this file follows (SIM-D1): R1 a number cell holds the locked decimal string exactly as stored, never a
float; R2 a value with more than 15 significant digits is written as text (Excel would round it) and says so; R3 every
label is an inline string, even one starting with = + - @, so nothing is ever read as a formula; R5 parts in a fixed
order with fixed zip dates, so the same view always gives the same bytes. There are no formulas at all: every value
is a copy of the locked numbers (D14-1), and the report checks read the file back with both reading engines.
"""

from __future__ import annotations

import io
import re
import zipfile
from decimal import Decimal, InvalidOperation
from xml.sax.saxutils import escape

FIXED_DATE = (2000, 1, 1, 0, 0, 0)
MAX_DIGITS = 15
SHEETS = ("Read me", "Key figures", "Actions done", "Not comparable")
KEY_HEAD = ("Figure", "Compared", "Period last time", "Last time", "Period now", "Now", "Exact value last time",
            "Exact value now", "Change", "Result", "Tag last time", "Tag now", "Note")
ACT_HEAD = ("Owner", "Marked done on", "Target set last time [assumption]", "Measured last time", "Measured now",
            "Change", "Result")
NC_HEAD = ("Figure", "Compared", "Period", "Why it could not be compared")
VIEW_WORDS = {"quarter": "Quarter on quarter", "month": "Month on month", "year_on_year": "Same quarter last year"}
_NUM = re.compile(r"^-?[0-9]+(\.[0-9]+)?$")


def _col(n: int) -> str:
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _digits(s: str) -> int:
    return len(s.lstrip("-").replace(".", "").lstrip("0").rstrip("0") or "0") if "." in s else \
        len(s.lstrip("-").lstrip("0") or "0")


def _cell(ref: str, v) -> str:
    """R1-R3: a Decimal/number string as a number cell (exact text, never via float), else an inline string."""
    if isinstance(v, Decimal) or (isinstance(v, str) and getattr(v, "_is_number", False)):
        return f'<c r="{ref}"><v>{v}</v></c>'
    text = "" if v is None else str(v)
    return (f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(text)}</t></is></c>' if text else "")


class _Num(str):
    _is_number = True


def _number(s: str | None) -> tuple[object, str | None]:
    """The exact locked value: a number cell when Excel can hold it exactly, else text with a note (R2)."""
    if s is None or s == "":
        return None, None
    try:
        d = Decimal(s)
    except InvalidOperation:
        return str(s), "not a plain number"
    text = format(d.normalize(), "f") if d == d.to_integral() else format(d, "f").rstrip("0").rstrip(".")
    if not _NUM.match(text):
        return text, "not a plain number"
    if _digits(text) > MAX_DIGITS:
        return text, "more than 15 digits: kept as text so no digit is lost"
    return _Num(text), None


def _sheet(rows: list[tuple]) -> bytes:
    out = []
    for i, row in enumerate(rows, start=1):
        cells = "".join(_cell(f"{_col(j)}{i}", v) for j, v in enumerate(row, start=1))
        out.append(f'<row r="{i}">{cells}</row>')
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f'<sheetData>{"".join(out)}</sheetData></worksheet>').encode("utf-8")


def _key(r: dict) -> tuple:
    return (r["metric_id"], r.get("view"), r["period_after"])


def tables(view: dict, exact: dict, *, client_name: str, job_code: str, generated_on: str) -> dict[str, list[tuple]]:
    """The four sheets as rows. `exact` maps (metric_id, view, period_after) to the locked strings
    {"before", "after", "change"} straight from rediag_diffs (the same rows the report prints)."""
    from pg.rediagnosis.report import CAVEAT, HOW_CHECKED, TITLE
    from pg.rediagnosis.view import change_text

    fp = view.get("fingerprints") or {}
    readme = [(TITLE,), (f"{client_name} · {job_code} · {generated_on}",), ("",),
              ("This file is the Excel copy of the before-and-after report. Every value is copied from the locked "
               "numbers; it holds no formulas.",),
              (view.get("what_not_why") or "",), (CAVEAT,), (HOW_CHECKED,), (view.get("projection_line") or "",),
              ("",), ("Last quarter's locked numbers", fp.get("before") or ""),
              ("This quarter's locked numbers", fp.get("after") or "")]
    key, notc = [KEY_HEAD], [NC_HEAD]
    for v in view["views"]:
        for r in v["rows"]:
            r = dict(r, view=r.get("view") or v["view"])
            if not r["comparable"]:
                notc.append((r["name"], VIEW_WORDS.get(r["view"], r["view"]), r["period_after"], r["reason"]))
                continue
            e = exact.get(_key(r)) or {}
            b, nb = _number(e.get("before"))
            a, na = _number(e.get("after"))
            key.append((r["name"], VIEW_WORDS.get(r["view"], r["view"]), r["period_before"], r["display_before"],
                        r["period_after"], r["display_after"], b, a, change_text(r) or "", r["wording"],
                        r.get("tag_before") or "", r.get("tag_after") or "", "; ".join(x for x in (nb, na) if x)))
    acts = [ACT_HEAD]
    for f in view.get("fixes") or []:
        meas, proj = f.get("measured") or {}, f.get("projected") or {}
        acts.append((f.get("owner_role") or "", f.get("done_on") or "",
                     f"{proj['to']} [assumption]" if proj.get("to") else "No target was set last time",
                     meas.get("before") or "", meas.get("after") or (f.get("measured_text") or "Not measured yet"),
                     meas.get("change") or "", meas.get("wording") or ""))
    return {"Read me": readme, "Key figures": key, "Actions done": acts, "Not comparable": notc}


def build_xlsx(view: dict, exact: dict, *, client_name: str, job_code: str, generated_on: str) -> bytes:
    sheets = tables(view, exact, client_name=client_name, job_code=job_code, generated_on=generated_on)
    fp = (view.get("fingerprints") or {}).get("after") or ""
    parts = {
        "[Content_Types].xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
                      'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                      for i in range(1, len(SHEETS) + 1))
            + '<Override PartName="/docProps/custom.xml" '
              'ContentType="application/vnd.openxmlformats-officedocument.custom-properties+xml"/>'
            '</Types>'),
        "_rels/.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            'officeDocument" Target="xl/workbook.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            'custom-properties" Target="docProps/custom.xml"/></Relationships>'),
        "docProps/custom.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties" '
            'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
            '<property fmtid="{D5CDD505-2E9C-101B-9397-08002B2CF9AE}" pid="2" name="efm_sha256">'
            f'<vt:lpwstr>{escape(fp)}</vt:lpwstr></property></Properties>'),
        "xl/workbook.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
            + "".join(f'<sheet name="{escape(n)}" sheetId="{i}" r:id="rId{i}"/>' for i, n in enumerate(SHEETS, 1))
            + '</sheets><calcPr fullCalcOnLoad="0"/></workbook>'),
        "xl/_rels/workbook.xml.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                      f'relationships/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in range(1, len(SHEETS) + 1))
            + '</Relationships>'),
    }
    for i, n in enumerate(SHEETS, 1):
        parts[f"xl/worksheets/sheet{i}.xml"] = _sheet(sheets[n])
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:        # R5: sorted parts, fixed dates
        for name in sorted(parts):
            info = zipfile.ZipInfo(name, FIXED_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            data = parts[name]
            z.writestr(info, data if isinstance(data, bytes) else data.encode("utf-8"))
    return buf.getvalue()


def check_xlsx(data: bytes, view: dict, exact: dict, *, client_name: str, job_code: str, generated_on: str) -> list[str]:
    """Read the file back with both reading engines (an independent route, N9) and compare every cell with what the
    view and the locked rows say it must hold. Returns the problems; [] means the twin is right."""
    import hashlib

    from pg.parsers import inventory_a
    from pg.parsers_b import inventory_b

    want = tables(view, exact, client_name=client_name, job_code=job_code, generated_on=generated_on)
    sha = hashlib.sha256(data).hexdigest()
    problems: list[str] = []
    for engine, reader in (("A", inventory_a), ("B", inventory_b)):
        inv = reader(data, "xlsx", sha)
        got: dict[tuple[str, str], dict] = {}
        for c in (inv or {}).get("cells", {}).values():
            loc = c.get("locator") or {}
            got[(loc.get("sheet"), loc.get("cell"))] = c
        if inv is None:
            problems.append(f"engine {engine} could not read the file")
            continue
        for sheet, rows in want.items():
            for i, row in enumerate(rows, start=1):
                for j, v in enumerate(row, start=1):
                    ref = f"{_col(j)}{i}"
                    c = got.get((sheet, ref))
                    expect = "" if v is None else str(v)
                    if not expect:
                        if c and str(c.get("printed_text") or "").strip():
                            problems.append(f"engine {engine}: {sheet}!{ref} should be empty")
                        continue
                    if c is None:
                        problems.append(f"engine {engine}: {sheet}!{ref} is missing")
                        continue
                    if isinstance(v, _Num):
                        val = c.get("value")
                        if val is None or Decimal(str(val)) != Decimal(v):
                            problems.append(f"engine {engine}: {sheet}!{ref} holds {val!r}, the locked value is {v}")
                    elif str(c.get("printed_text") or "") != expect:
                        problems.append(f"engine {engine}: {sheet}!{ref} reads {c.get('printed_text')!r}, "
                                        f"not {expect!r}")
    if re.search(rb"<f[ >]", _all_xml(data)):
        problems.append("the file holds a formula")
    return problems


def _all_xml(data: bytes) -> bytes:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return b"".join(z.read(n) for n in sorted(z.namelist()) if n.endswith(".xml"))
