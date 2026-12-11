"""Exact Excel reader (.xlsx / .xlsm), reader A's primary engine for Excel (04 §5.5): every non-empty cell of
every sheet (visible and hidden) becomes one inventory Cell (04 §6.6, contract pg.standins.inventory).

    inv = read(data, locale={"country": "US"})

Ported from the design prototype development-and-testing/prototypes/exact/excel/xlexact (core, formula, numfmt, dates, audit); nothing is
imported from development-and-testing/prototypes/. Values come from each cell's stored <v> text as Decimal, rounded to 15 significant
digits (the typed value); never a float. Every formula is recomputed in Decimal; dates use our own 1900/1904
serial conversion; printed text is rendered from the cell's own number format.

Kind rule (documented choice):
  date    a serial in a date number format (calendar part present), or a text date whose reading is unique
          (only one day/month order fits, or the column / the client locale decides); blank + flag otherwise
  money   a number with a currency, accounting, grouping (#,##0), scaling (0,) or decimal (0.00) format,
          or any number with a fractional value
  number  an integer-valued number in General / plain "0" / zero-padded ("000") / scientific format (ids, voucher
          numbers, years), and every percent-formatted number (a ratio, never money)
  text    everything else: strings (also numbers stored as text, which keep value=None and get number_as_text;
          their parsed value is in meta["text_numbers"]), booleans (TRUE/FALSE), error values (#REF!), time-only
          serials (h:mm), and formulas whose result cannot be read or recomputed
Value rules: stale formula -> the stored (cached) 15-digit value with stale_formula, the recomputed value only in
the file-level flag detail (never silently replacing it, §5.5); missing cache -> filled from the exact recompute
and flagged stale_formula; impossible / out-of-range dates -> date None + flag.

Prototype findings -> 04 §6.4 codes (cell flags; warn/error findings also go to Inventory.flags with the
prototype finding name, the cell and its detail):
  stale_cached_value, formula_without_cache, volatile_formula -> stale_formula
  circular_reference, external_reference, other unsupported recompute, external links -> unsupported_formula
  hidden row / column / sheet, hidden_cell, hidden_sheet -> hidden_cell     value_hidden_under_merge -> merged_cell
  number_stored_as_text -> number_as_text      text_number_ignored_by_sum, number_outside_sum_range -> sum_range_short
  double_count -> double_count_suspect          lonely_value_row (G50) -> stray_value_in_total
  cell_outside_table (L46) -> content_outside_table
  total_does_not_foot -> footing_mismatch (+ stray_value_in_total on the cells that explain the gap)
  total_bases_disagree -> total_mismatch (+ stray_value_in_total on explaining cells)
  stored_more_precise_than_printed, format_scales_display -> stored_vs_printed_mismatch
  over-15-digit integer -> possible_truncated_id     phantom 1900-02-29, serial 0, invalid text date -> date_impossible
  date_year_outlier, serial outside Excel's range -> date_out_of_range
  ambiguous / conflicting day-month order -> date_order_ambiguous    two-digit year -> year_inferred
  mixed_scale_headers -> scale_mixed
  nearest-code mappings (no exact §6.4 code): strikethrough -> cancelled_voucher; error value -> pre_upload_damage
  (constant) or unsupported_formula (formula); precision_as_displayed -> pre_upload_damage (file level)
"""

from __future__ import annotations

import re
import zipfile
from collections import defaultdict
from decimal import Decimal

from pg.core.decimal_ctx import wide_context

from pg.standins.inventory import Cell, Inventory, cell_id, sha256

from . import numfmt as NF
from .audit import audit
from .core import Workbook, _dstr, num2col
from .dates import render_date

__all__ = ["read"]

FINDING_CODE = {
    "stale_cached_value": "stale_formula",
    "formula_without_cache": "stale_formula",
    "volatile_formula": "stale_formula",
    "circular_reference": "unsupported_formula",
    "external_reference": "unsupported_formula",
    "external_links": "unsupported_formula",
    "phantom_date": "date_impossible",
    "hidden_cell": "hidden_cell",
    "hidden_sheet": "hidden_cell",
    "value_hidden_under_merge": "merged_cell",
    "number_stored_as_text": "number_as_text",
    "text_number_ignored_by_sum": "sum_range_short",
    "number_outside_sum_range": "sum_range_short",
    "double_count": "double_count_suspect",
    "lonely_value_row": "stray_value_in_total",
    "cell_outside_table": "content_outside_table",
    "total_does_not_foot": "footing_mismatch",
    "total_bases_disagree": "total_mismatch",
    "format_scales_display": "stored_vs_printed_mismatch",
    "stored_more_precise_than_printed": "stored_vs_printed_mismatch",
    "possible_truncated_id": "possible_truncated_id",
    "strikethrough_number": "cancelled_voucher",
    "error_value": "pre_upload_damage",              # unsupported_formula when the cell holds a formula
    "precision_as_displayed": "pre_upload_damage",
    "invalid_date": "date_impossible",
    "date_year_outlier": "date_out_of_range",
    "ambiguous_date_order": "date_order_ambiguous",
    "conflicting_date_order": "date_order_ambiguous",
    "mixed_scale_headers": "scale_mixed",
}

# layout detectors: they feed layer (a) through Inventory.meta["structure_findings"]
STRUCTURE_DETECTORS = {
    "lonely_value_row", "double_count", "cell_outside_table", "number_outside_sum_range",
    "text_number_ignored_by_sum", "total_does_not_foot", "total_bases_disagree", "scale_header",
    "mixed_scale_headers", "scale_exception_line", "ambiguous_date_order", "conflicting_date_order",
    "date_year_outlier", "invalid_date", "mixed_date_storage",
}

_CELL_REF = re.compile(r"[A-Z]{1,3}\d+")
_MONEY_FMT = re.compile(r'[$€£₹¥]|\[\$|_\(|\*\s|[#0?],[#0?]')


def read(data: bytes, locale: dict) -> Inventory:
    """Read an .xlsx/.xlsm file exactly into the cell inventory (04 §6.6)."""
    with wide_context():                      # pg.core.decimal_ctx owns decimal contexts (PG002)
        try:
            wb = Workbook(data, locale or {})
        except zipfile.BadZipFile as e:
            raise ValueError(f"not an xlsx/xlsm file: {e}") from e
        findings, status, engine = audit(wb)
        return _inventory(data, wb, findings, status, engine)


def _split_where(where: str):
    sheet, sep, cell = where.rpartition("!")
    return (sheet, cell) if sep else (where, None)


def _fmt(data_names, wb) -> str:
    ct = "[Content_Types].xml"
    if ct in data_names and b"macroEnabled" in wb.z.read(ct):
        return "xlsm"
    return "xlsm" if wb.wb_part.endswith(".xlsm") else "xlsx"


def _num_kind(c: dict, value: Decimal, info: dict | None) -> str:
    flags = c.get("flags", [])
    if "percent_format" in flags or (info or {}).get("percent"):
        return "number"
    if value != value.to_integral_value():
        return "money"
    code = c.get("numfmt") or "General"
    dec = c.get("fmt_decimals") if info is None else info.get("decimals")
    scale = (info or {}).get("scale", 1)
    if code.lower() != "general" and (_MONEY_FMT.search(code) or (dec or 0) > 0 or scale != 1
                                      or any(f.startswith("format_scales_display_by_") for f in flags)):
        return "money"
    return "number"


def _add(flags: list, code: str):
    if code not in flags:
        flags.append(code)


def _inventory(data: bytes, wb: Workbook, findings: list, status, engine) -> Inventory:
    inv = Inventory(format=_fmt(wb.names, wb), sha256=sha256(data), sheets=[s["name"] for s in wb.sheets])
    sheet_index = {s["name"]: i for i, s in enumerate(wb.sheets)}

    # -------- findings -> per-cell codes, file flags, structure findings
    cell_codes: dict[tuple[str, str], list[str]] = defaultdict(list)
    col_codes: dict[tuple[str, str], list[str]] = defaultdict(list)
    structure, file_flags = [], []
    for f in findings:
        kind, where = f["kind"], f["where"]
        sheet, ref = _split_where(where)
        code = FINDING_CODE.get(kind)
        if kind == "error_value" and ref and (wb.get(sheet, ref) or {}).get("formula"):
            code = "unsupported_formula"
        if code and ref and _CELL_REF.fullmatch(ref):
            _add(cell_codes[(sheet, ref)], code)
        elif code and ref and re.fullmatch(r"[A-Z]{1,3}", ref):
            _add(col_codes[(sheet, ref)], code)
        for x in f.get("explained_by") or []:
            if kind in ("total_does_not_foot", "total_bases_disagree") and _CELL_REF.fullmatch(x):
                _add(cell_codes[(sheet, x)], "stray_value_in_total")
        if code and f["severity"] in ("warn", "error"):
            file_flags.append({"code": code, "detail": f"{kind} {where}: {f['detail']}"})
        if kind in STRUCTURE_DETECTORS:
            extra = {k: v for k, v in f.items() if k not in ("kind", "where", "detail")}
            structure.append({"detector": kind, "sheet": sheet, "cell": ref, "detail": f["detail"], **extra})

    text_numbers: dict[str, str] = {}
    unsupported = {}
    for sh in wb.sheets:
        name = sh["name"]
        si = sheet_index[name]
        for c in wb.sheet_cells(name):
            cell = _cell(wb, c, si, name, cell_codes, col_codes, text_numbers, file_flags, unsupported)
            if cell is not None:
                inv.cells.append(cell)

    inv.flags = file_flags
    inv.meta = {
        "date1904": bool(wb.date1904),
        "sheets_hidden": [s["name"] for s in wb.sheets if s["state"] != "visible"],
        "structure_findings": structure,
        "text_numbers": text_numbers,
        "full_precision": bool(wb.full_precision),
        "application": wb.application,
        "formula_status": dict(status),
        "unsupported_formulas": unsupported,
        "findings": [{"kind": f["kind"], "severity": f["severity"], "where": f["where"], "detail": f["detail"]}
                     for f in findings],
    }
    return inv


def _cell(wb, c, si, sheet, cell_codes, col_codes, text_numbers, file_flags, unsupported):
    ref, row, col = c["ref"], c["row"], c["col"]
    iid = cell_id(si, row, col)
    raw_flags = [f for f in c.get("flags", []) if f]
    flags: list[str] = []
    formula = c.get("formula")
    kind, value, date, printed = "text", None, None, ""
    k = c["kind"]

    if k == "number":
        value = Decimal(c["value15"])
        printed = c.get("printed", "")
        kind = _num_kind(c, value, None)
    elif k == "date":
        printed = c.get("printed", "")
        if c.get("date_format") is False:          # time-only format (h:mm): not a calendar date
            kind = "text"
        else:
            kind = "date"
            date = c.get("date")
            if "phantom_1900_02_29" in raw_flags or "serial_zero_date" in raw_flags:
                date = None; _add(flags, "date_impossible")
            if "serial_out_of_range" in raw_flags or c.get("date_outlier"):
                date = None; _add(flags, "date_out_of_range")
    elif k == "formula_no_cache":
        rec = c.get("recomputed")
        if rec is not None:
            v = Decimal(rec)
            value = Decimal(_dstr(NF.sig15(v))) if v != 0 else Decimal(0)
            fid, code = wb.fmt_for(_style_of(wb, c))
            if NF.is_date_format(code, fid):
                printed = render_date(value, code, fid, wb.date1904, wb.locale)
                kind, value = "text", None
            else:
                printed, info = NF.render(value, code, fid)
                kind = _num_kind(c, value, info)
        else:
            _add(flags, "unsupported_formula")
    elif k == "text":
        printed = c.get("value", "")
        if printed == "" and not formula:
            return None                               # an empty string is not a non-empty cell
        if c.get("text_number") is not None:
            text_numbers[iid] = c["text_number"]
            _add(flags, "number_as_text")
        if c.get("date_parsed"):
            ambiguous = "ambiguous_day_month" in raw_flags or c.get("date_conflict")
            if ambiguous:
                _add(flags, "date_order_ambiguous")
            elif c.get("date_outlier"):
                _add(flags, "date_out_of_range")
            else:
                kind, date = "date", c["date_parsed"]
                if "two_digit_year" in (c.get("date_flags") or []):
                    _add(flags, "year_inferred")
    elif k == "bool":
        printed = "TRUE" if c.get("value") else "FALSE"
    elif k == "error":
        printed = str(c.get("value", ""))
        _add(flags, "unsupported_formula" if formula else "pre_upload_damage")
    else:
        printed = str(c.get("raw") or "")

    # per-cell properties found by the reader
    if any(f in raw_flags for f in ("hidden_row", "hidden_col")) or any(f.startswith("sheet_") for f in raw_flags):
        _add(flags, "hidden_cell")
    if "value_hidden_under_merge" in raw_flags:
        _add(flags, "merged_cell")
    if "strikethrough" in raw_flags:
        _add(flags, "cancelled_voucher")
    if "over_15_digits_possible_truncated_id" in raw_flags:
        _add(flags, "possible_truncated_id")
    if "stored_value_has_more_decimals_than_printed" in raw_flags or any(
            f.startswith("format_scales_display_by_") for f in raw_flags):
        _add(flags, "stored_vs_printed_mismatch")
    if formula and c.get("recompute_error"):
        _add(flags, "unsupported_formula")
        unsupported[f"{sheet}!{ref}"] = c["recompute_error"]
        if not any(x in c["recompute_error"] for x in ("circular", "external")) and k != "formula_no_cache":
            file_flags.append({"code": "unsupported_formula",
                               "detail": f"unsupported_formula {sheet}!{ref}: {formula} not recomputed ({c['recompute_error']})"})
    # findings that name this cell or its column
    for code in cell_codes.get((sheet, ref), []):
        _add(flags, code)
    colletters = num2col(col)
    if kind != "money" and kind != "number":
        for code in col_codes.get((sheet, colletters), []):
            if code == "date_order_ambiguous" and (c.get("date_parsed") or "date_order_ambiguous" in flags or c.get("date_conflict")):
                _add(flags, code)
                kind, date = ("text", None) if c["kind"] == "text" else (kind, date)

    return Cell(
        inventory_id=iid,
        locator={"kind": "xlsx", "sheet": sheet, "cell": ref, "row": row},
        sheet=sheet, row=row, col=col,
        printed=printed, kind=kind,
        value=value if kind in ("money", "number") else None,
        date=date if kind == "date" else None,
        flags=tuple(flags),
        formula=formula,
    )


def _style_of(wb, c) -> int:
    return c.get("style_id", 0)
