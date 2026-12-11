"""recipe.interpret: run a declarative recipe (recipe.v1, 04 §6.5) on a file's cell inventory, then the layer-(a)
code checks of 04 §4.2 that need no answer key. Exact Decimal throughout; zero tolerance (CLAUDE.md N7).

    reading = interpret(recipe, inventory)          # records, totals, controls, row classes, coverage
    checks = layer_a(recipe, inventory, reading)    # [{check_id, pass, note, evidence?}]
    tie_out(conn, file_id, recipe)                  # the hook step 3 calls: {"passed", "checks", "records"}

Formats run here today: csv / tsv / txt (delimited) and xlsx / xlsm (the readers of pg.parsers). Others raise
NotImplementedError, and the step waits rather than pass.

Checks implemented (04 §4.2): A-01 control totals and A-03 line footing (one per total row, from the recipe's
foots), A-02 balance chains (running balance and opening + movements = closing), A-04 voucher sequence,
A-05 dates inside the printed period, A-06 date range, A-08 scale sanity (a printed scale note the recipe ignores
fails), A-09 no-record lines, A-10 coverage (no unassigned money-shaped cell), A-11 controls found and flag codes in
the closed list, A-12 provenance (every value is its inventory cell's value x scale), A-13 records using a
blocking-flagged cell. A-07 (statement links across files), A-14 (composites) and A-15 (cross-source) need more
than one file or composite parsing; they run in the step-5 gate.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from pg.standins.inventory import Cell, Inventory

SCALE = {"units": Decimal(1), "thousands": Decimal(1000), "millions": Decimal(10) ** 6,
         "lakhs": Decimal(10) ** 5, "crores": Decimal(10) ** 7}
MONEY_FIELDS = {"amount", "debit", "credit", "balance", "total", "value", "amount_in", "amount_out", "gross", "net",
                "rate"}
DATE_FIELDS = {"date", "transaction_date", "period_start", "period_end"}
BLOCKING_FLAGS = {"decimal_style_ambiguous", "grouping_ambiguous", "date_order_ambiguous", "date_impossible",
                  "date_out_of_range", "stale_formula", "unsupported_formula", "stored_vs_printed_mismatch",
                  "pre_upload_damage", "ocr_only_value", "render_mismatch", "text_layer_lie", "parser_disagreement",
                  "row_line_mismatch", "scale_uncertain"}
FLAG_CODES = {
    "encoding_uncertain", "delimiter_uncertain", "decimal_style_ambiguous", "grouping_ambiguous", "number_as_text",
    "year_inferred", "date_order_ambiguous", "date_impossible", "date_out_of_range", "date_outside_block",
    "scale_uncertain", "scale_mixed", "grouping_invalid", "unknown_with_money", "digit_spill_suspect",
    "number_outside_table", "row_line_mismatch", "stale_formula", "unsupported_formula", "stored_vs_printed_mismatch",
    "possible_truncated_id", "pre_upload_damage", "hidden_cell", "merged_cell", "hidden_text", "tracked_change",
    "field_result_stale", "text_box_duplicate", "subtotal_as_record_suspect", "stray_value_in_total",
    "double_count_suspect", "sum_range_short", "content_outside_table", "voucher_gap", "voucher_duplicate",
    "composite_sublines", "not_a_record_line", "cancelled_voucher", "ocr_only_value", "parser_disagreement",
    "render_mismatch", "text_layer_lie", "sign_mismatch", "total_mismatch", "footing_mismatch", "footing_rounded",
    "no_printed_total", "cannot_extract_no_text_layer", "ocr_layer_only", "char_accounting_failed", "embedded_object",
    "field_code", "excluded_row", "possibly_copied"}   # 04 §6.4, the only list
# A-09's examples (04 §4.2): detail echoes, brought-forward / carried-over lines, total lines, tested per printed
# field. Opening and closing balances are controls (A-02 catches one read as a record); an account may be named
# "Opening Balance Equity".
NO_RECORD = re.compile(r"\(as per details\)|\bbrought\s+forward\b|\bb/f\b|\bcarried\s+(over|forward)\b|\bc/f\b|"
                       r"^\s*(grand\s+|sub\s*)?total\b", re.I)
SCALE_NOTE = [("thousands", re.compile(r"in\s+thousands|\(\s*'?000s?\s*\)|\$\s*000|₹\s*000", re.I)),
              ("millions", re.compile(r"in\s+millions", re.I)),
              ("lakhs", re.compile(r"in\s+lakhs?|₹\s*lakhs?", re.I)),
              ("crores", re.compile(r"in\s+crores?", re.I))]


def col_number(col: str) -> int:
    n = 0
    for ch in col:
        n = n * 26 + ord(ch) - 64
    return n


@dataclass
class Row:
    sheet: str | None
    row: int
    cells: list[Cell]
    region: str
    cls: str = "unassigned"

    def by_col(self) -> dict[int, Cell]:
        return {c.col: c for c in self.cells}


@dataclass
class Reading:
    rows: list[Row] = field(default_factory=list)
    columns: dict[str, dict[str, int]] = field(default_factory=dict)     # region -> field -> column
    records: list[dict] = field(default_factory=list)
    totals: list[dict] = field(default_factory=list)
    controls: dict[str, dict] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)                    # recipe could not be applied as written


# --- regions -----------------------------------------------------------------------------------------------

def _row_text(inv: Inventory, cells: list[Cell]) -> str:
    sep = inv.meta.get("delimiter", ",") if inv.format in ("csv", "tsv", "txt") else " "
    return sep.join(c.printed for c in cells)


def _in_range(cell: Cell, rng: str) -> bool:
    if rng == "used":
        return True
    m = re.fullmatch(r"([A-Z]{1,3})(\d+):([A-Z]{1,3})(\d+)", rng)
    if m is None:
        raise ValueError(f"range {rng!r} is not 'used' or a cell range like A1:F40")
    c1, r1, c2, r2 = col_number(m.group(1)), int(m.group(2)), col_number(m.group(3)), int(m.group(4))
    return r1 <= cell.row <= r2 and c1 <= cell.col <= c2


def _region_rows(inv: Inventory, region: dict) -> list[Row]:
    where = region["where"]
    out: list[Row] = []
    for (sheet, rownum), cells in inv.rows().items():
        if "sheet" in where:
            if inv.sheets and sheet != where["sheet"]:
                continue
            cells = [c for c in cells if _in_range(c, where["range"])]
        elif "pages" not in where:
            raise NotImplementedError(f"region selector {sorted(where)} is not used by {inv.format} files")
        if cells:
            out.append(Row(sheet, rownum, cells, region["id"]))
    start, end = 0, len(out)
    if where.get("after_regex"):
        hit = next((i for i, r in enumerate(out) if re.search(where["after_regex"], _row_text(inv, r.cells))), None)
        start = (hit + 1) if hit is not None else len(out)
    if where.get("before_regex"):
        hit = next((i for i, r in enumerate(out) if i >= start and re.search(where["before_regex"],
                                                                                _row_text(inv, r.cells))), None)
        end = hit if hit is not None else len(out)
    return out[start:end]


def _columns(inv: Inventory, recipe: dict, header: Row | None) -> tuple[dict[str, int], list[str]]:
    cols, problems = {}, []
    for name, spec in recipe["columns"].items():
        col = spec["col"]
        if isinstance(col, int):
            cols[name] = col
        elif isinstance(col, str):
            cols[name] = col_number(col)
        elif "header_regex" in col:
            hit = next((c.col for c in (header.cells if header else []) if re.search(col["header_regex"], c.printed)), None)
            if hit is None:
                problems.append(f"column {name}: no header cell matches {col['header_regex']!r}")
            else:
                cols[name] = hit
        else:
            raise NotImplementedError("chars positions (fixed-width text) are not run here yet")
    return cols, problems


# --- row classes (the expression language of 04 §6.5.1) -----------------------------------------------------

def _field_text(row: Row, cols: dict[str, int], name: str, inv: Inventory) -> str:
    if name == "row_text":
        return _row_text(inv, row.cells)
    if name in cols:
        cell = row.by_col().get(cols[name])
        return cell.printed if cell else ""
    if name in ("description", "label"):        # unmapped: the row's text
        return _row_text(inv, [c for c in row.cells if c.kind == "text"])
    return ""


def _eval(expr: Any, row: Row, cols: dict[str, int], inv: Inventory) -> bool:
    if expr == "default":
        return True
    if "all" in expr:
        return all(_eval(e, row, cols, inv) for e in expr["all"])
    if "any" in expr:
        return any(_eval(e, row, cols, inv) for e in expr["any"])
    if "not" in expr:
        return not _eval(expr["not"], row, cols, inv)
    if "region" in expr:
        return row.region == expr["region"]
    if "date_in_block" in expr:
        return False                                  # date blocks are not read for these formats yet
    if "row_kind" in expr:
        kinds = {c.kind for c in row.cells}
        money = bool(kinds & {"money", "number"})
        text = bool(kinds & {"text", "date"})
        return {"money_only": money and not text, "text_only": text and not money, "mixed": money and text}[expr["row_kind"]]
    if "field" in expr:
        text = _field_text(row, cols, expr["field"], inv)
        cell = row.by_col().get(cols.get(expr["field"], -1))
        op, value = expr["op"], expr.get("value")
        return {"eq": lambda: text == ("" if value is None else str(value)),
                "ne": lambda: text != ("" if value is None else str(value)),
                "empty": lambda: text.strip() == "", "nonempty": lambda: text.strip() != "",
                "is_money": lambda: bool(cell) and cell.kind == "money",
                "is_date": lambda: bool(cell) and cell.kind == "date"}[op]()
    (key, pattern), = expr.items()                    # "<field>_regex"
    return re.search(pattern, _field_text(row, cols, key[: -len("_regex")], inv)) is not None


# --- interpret -------------------------------------------------------------------------------------------------

def _scale_for(recipe: dict, region: dict, row_text: str) -> Decimal:
    scale = recipe["scale"]
    for exc in scale.get("per_line_exceptions", []):
        if re.search(exc["label_regex"], row_text):
            return SCALE[exc["scale"]]
    name = region.get("scale_override") or scale.get("per_region", {}).get(region["id"]) or scale["default"]
    return SCALE[name]


def _value(cell: Cell | None, scale: Decimal, inv: Inventory | None = None) -> Decimal | None:
    """The cell's exact value x scale. A number stored as text is read too (flagged number_as_text, 04 §5.5)."""
    if cell is None:
        return None
    value = cell.value
    if value is None and inv is not None:
        text_number = inv.meta.get("text_numbers", {}).get(cell.inventory_id)
        value = Decimal(str(text_number)) if text_number is not None else None
    return None if value is None else value * scale


def interpret(recipe: dict, inv: Inventory) -> Reading:
    reading = Reading()
    row_classes = recipe.get("row_classes") or [{"class": "record", "when": "default"}]
    seq = 0
    for region in recipe["regions"]:
        rows = _region_rows(inv, region)
        header = None
        if region.get("header_row_regex"):
            header = next((r for r in rows if re.search(region["header_row_regex"], _row_text(inv, r.cells))), None)
            if header is None:
                reading.problems.append(f"region {region['id']}: no row matches the header pattern")
        cols, problems = _columns(inv, recipe, header)
        reading.problems += problems
        reading.columns[region["id"]] = cols
        started = header is None
        for row in rows:
            text = _row_text(inv, row.cells)
            if not started:
                if row is header:
                    row.cls, started = "header", True
                reading.rows.append(row)            # preamble rows stay unassigned (coverage decides)
                continue
            if region.get("repeat_header") and region.get("header_row_regex") and re.search(region["header_row_regex"], text):
                row.cls = "header"
                reading.rows.append(row)
                continue
            row.cls = next(rc["class"] for rc in row_classes if _eval(rc["when"], row, cols, inv))
            reading.rows.append(row)
            scale = _scale_for(recipe, region, text)
            by_col = row.by_col()
            fields: dict[str, Any] = {}
            printed: dict[str, str] = {}
            ids: dict[str, str] = {}
            for name, col in cols.items():
                cell = by_col.get(col)
                if cell is None:
                    fields[name] = None
                    continue
                printed[name], ids[name] = cell.printed, cell.inventory_id
                if name in DATE_FIELDS:
                    fields[name] = cell.date
                elif name in MONEY_FIELDS:
                    fields[name] = _value(cell, scale, inv)
                else:
                    fields[name] = cell.printed
            item = {"region": region["id"], "sheet": row.sheet, "row": row.row, "class": row.cls, "fields": fields,
                    "printed": printed, "inventory_ids": ids, "scale": scale,
                    "flags": sorted({f for c in row.cells for f in c.flags})}
            if row.cls == "record":
                seq += 1
                item["record_id"] = f"R-{seq:04d}"
                item["seq"] = seq
                item["signed"] = _signed(recipe, inv, fields, by_col, cols)
                reading.records.append(item)
            elif row.cls in ("total", "subtotal"):
                reading.totals.append(item)
    _controls(recipe, inv, reading)
    return reading


def _signed(recipe: dict, inv: Inventory, fields: dict, by_col: dict, cols: dict) -> Decimal | None:
    conv = recipe["sign"]["convention"]
    z = lambda v: v or Decimal(0)
    if conv == "in_out_columns":
        if fields.get("amount_in") is None and fields.get("amount_out") is None:
            return None
        return z(fields.get("amount_in")) - z(fields.get("amount_out"))
    if conv == "dr_cr_columns":
        if fields.get("debit") is None and fields.get("credit") is None:
            return None
        return z(fields.get("debit")) - z(fields.get("credit"))
    amount = fields.get("amount")
    if conv == "dr_cr_suffix" and amount is not None and "amount" in cols:
        cell = by_col.get(cols["amount"])
        marker = inv.meta.get("drcr_cells", {}).get(cell.inventory_id) if cell else None
        return -abs(amount) if marker == "Cr" else abs(amount)
    return amount


def _control_cell(name: str, row: Row, cols: dict[str, int], inv: Inventory) -> Cell | None:
    """The control's figure in its row: the mapped column the control names (total_debit -> debit, closing_balance
    -> balance), else the last number in the row."""
    for field_name, col in cols.items():
        if field_name in name:
            cell = row.by_col().get(col)
            if cell is not None and _value(cell, Decimal(1), inv) is not None:
                return cell
    numbers = [c for c in row.cells if _value(c, Decimal(1), inv) is not None and c.kind in ("money", "number", "text")]
    return numbers[-1] if numbers else None


def _controls(recipe: dict, inv: Inventory, reading: Reading) -> None:
    for name, spec in (recipe.get("controls") or {}).items():
        for row in reading.rows:
            if spec.get("region") and row.region != spec["region"]:
                continue
            label_hit = any(re.search(spec["label_regex"], c.printed) for c in row.cells if c.kind == "text") \
                or re.search(spec["label_regex"], _row_text(inv, row.cells))
            if label_hit:
                cell = _control_cell(name, row, reading.columns.get(row.region, {}), inv)
                if cell is not None:
                    region = next(r for r in recipe["regions"] if r["id"] == row.region)
                    reading.controls[name] = {"value": _value(cell, _scale_for(recipe, region, _row_text(inv, row.cells)), inv),
                                              "printed": cell.printed, "inventory_id": cell.inventory_id,
                                              "row": row.row, "sheet": row.sheet}
                    break


# --- layer (a) ---------------------------------------------------------------------------------------------------

def _check(check_id: str, ok: bool, note: str, evidence: list | None = None) -> dict:
    out = {"check_id": check_id, "pass": bool(ok), "note": note}
    if evidence:
        out["evidence"] = evidence[:20]
    return out


def _foots(recipe: dict, reading: Reading) -> list[dict]:
    checks = []
    order = sorted(reading.records + reading.totals, key=lambda r: (r["region"], r["sheet"] or "", r["row"]))
    for i, rule in enumerate(recipe.get("foots") or []):
        totals = [t for t in reading.totals if t["class"] == rule["total_row_class"]
                  and (not rule.get("label_regex") or any(re.search(rule["label_regex"], p) for p in t["printed"].values())
                       or re.search(rule["label_regex"], " ".join(t["printed"].values())))]
        if not totals:
            checks.append(_check(f"A-03:rule{i + 1}", False, "no total row matches this footing rule (unfooted)"))
            continue
        for total in totals:
            covered = _covered(rule["sums"], total, order)
            for f in rule["fields"]:
                printed_total = total["fields"].get(f)
                if printed_total is None:
                    checks.append(_check(f"A-03:{total['row']}:{f}", False,
                                         f"row {total['row']} has no printed {f} to foot (no_printed_total)"))
                    continue
                summed = sum((r["fields"].get(f) or Decimal(0) for r in covered), Decimal(0))
                diff = printed_total - summed
                checks.append(_check(f"A-03:{total['row']}:{f}", diff == 0,
                                     f"row {total['row']} {f}: printed {total['printed'].get(f)} vs sum of "
                                     f"{len(covered)} lines {summed}" + ("" if diff == 0 else f" (difference {diff})"),
                                     [total["inventory_ids"].get(f)]))
    return checks


def _covered(sums: Any, total: dict, order: list[dict]) -> list[dict]:
    same_region = [r for r in order if r["region"] == total["region"]]
    idx = same_region.index(total)
    if sums == "records_in_region":
        return [r for r in same_region if r["class"] == "record"]
    if sums in ("records_since_previous_total", "subtotals_since_previous_total"):
        want = "record" if sums == "records_since_previous_total" else "subtotal"
        out = []
        for r in reversed(same_region[:idx]):
            if r["class"] == total["class"]:
                break
            if r["class"] == want:
                out.append(r)
        return out
    if isinstance(sums, dict) and "class" in sums:
        return [r for r in same_region if r["class"] == sums["class"]]
    if isinstance(sums, dict) and "rows_between" in sums:
        a, b = sums["rows_between"]
        inside, out = False, []
        for r in same_region:
            text = " ".join(r["printed"].values())
            if re.search(a, text):
                inside = True
                continue
            if inside and re.search(b, text):
                break
            if inside and r["class"] == "record":
                out.append(r)
        return out
    return []


def _parse_period(text: str) -> dt.date | None:
    for fmt in ("%d-%b-%Y", "%d-%b-%y", "%d/%m/%Y", "%Y-%m-%d", "%m/%d/%Y", "%d %b %Y", "%d.%m.%Y"):
        try:
            return dt.datetime.strptime(text.strip(), fmt).date()
        except ValueError:
            continue
    return None


def layer_a(recipe: dict, inv: Inventory, reading: Reading, today: dt.date | None = None) -> list[dict]:
    today = today or dt.date.today()
    checks: list[dict] = []
    if reading.problems:
        checks.append(_check("recipe_applies", False, "; ".join(reading.problems)))
    checks.append(_check("records_found", bool(reading.records), f"{len(reading.records)} records read"))

    # A-01 / A-03 footing, zero tolerance
    checks += _foots(recipe, reading)

    # A-02 balance chains
    signed = [r["signed"] for r in reading.records]
    opening, closing = reading.controls.get("opening_balance"), reading.controls.get("closing_balance")
    if opening and closing and all(s is not None for s in signed):
        moved = opening["value"] + sum(signed, Decimal(0))
        checks.append(_check("A-02:opening_to_closing", moved == closing["value"],
                             f"opening {opening['printed']} + movements = {moved}; printed closing {closing['printed']}",
                             [opening["inventory_id"], closing["inventory_id"]]))
    bal_records = [r for r in reading.records if r["fields"].get("balance") is not None]
    if bal_records and all(r["signed"] is not None for r in bal_records):
        broken = []
        prev = opening["value"] if opening else None
        for r in reading.records:
            if r["fields"].get("balance") is None or r["signed"] is None:
                prev = None
                continue
            if prev is not None and prev + r["signed"] != r["fields"]["balance"]:
                broken.append(r["inventory_ids"].get("balance"))
            prev = r["fields"]["balance"]
        checks.append(_check("A-02:running_balance", not broken,
                             "every printed balance = previous balance + this line" if not broken else
                             f"{len(broken)} printed balance(s) do not follow from the line before", broken))

    # A-04 voucher series
    for series in recipe.get("voucher_series") or []:
        nums = [int(re.sub(r"\D", "", r["fields"].get("voucher_no") or "") or -1) for r in reading.records
                if (r["fields"].get("voucher_type") or "").strip().lower() == series["type"].lower()]
        nums = [n for n in nums if n >= 0]
        dups = sorted({n for n in nums if nums.count(n) > 1})
        gaps = sorted(set(range(min(nums), max(nums) + 1)) - set(nums)) if nums and series["expect_contiguous"] else []
        checks.append(_check(f"A-04:{series['type']}", not dups,
                             (f"duplicate numbers {dups} (voucher_duplicate)" if dups else "no duplicates")
                             + (f"; gaps {gaps[:10]} become a question (voucher_gap)" if gaps else "")))

    # A-05 / A-06 dates
    blocks = recipe.get("date_blocks") or {"pattern": "none"}
    dates = [(r, r["fields"].get(f)) for r in reading.records for f in DATE_FIELDS if f in r["fields"]]
    if not any(d for _, d in dates):
        checks.append(_check("A-05", True, "no record dates to check against a printed period"))
    elif blocks["pattern"] == "statement_period_header" and blocks.get("regex"):
        period = None
        for (sheet, rownum), cells in inv.rows().items():          # the period header may sit above the table
            m = re.search(blocks["regex"], _row_text(inv, cells))
            if m and m.lastindex and m.lastindex >= 2:
                period = (_parse_period(m.group(1)), _parse_period(m.group(2)))
                break
        if period and period[0] and period[1]:
            outside = [r["record_id"] for r, d in dates if d and not period[0] <= dt.date.fromisoformat(d) <= period[1]]
            checks.append(_check("A-05", not outside, f"dates inside {period[0]} to {period[1]}" if not outside else
                                 f"{len(outside)} date(s) outside the printed period (date_outside_block)", outside))
        else:
            checks.append(_check("A-05", False, "the statement period header was not found or not read"))
    late = today.replace(year=today.year + 2)
    bad = [r["record_id"] for r, d in dates if d and not dt.date(1950, 1, 1) <= dt.date.fromisoformat(d) <= late]
    unread = [r["record_id"] for r in reading.records for f in DATE_FIELDS
              if f in r["printed"] and r["printed"][f].strip() and r["fields"].get(f) is None and not r["flags"]]
    checks.append(_check("A-06", not bad and not unread,
                         "every date between 1950 and two years from today" if not (bad or unread) else
                         f"{len(bad)} out of range, {len(unread)} not read and not flagged", bad + unread))

    # A-08 scale sanity
    text = " ".join(c.printed for c in inv.cells if c.kind == "text")
    noted = next((name for name, pat in SCALE_NOTE if pat.search(text)), None)
    scale = recipe["scale"]
    if scale.get("note_regex"):
        checks.append(_check("A-08:note", re.search(scale["note_regex"], text) is not None,
                             "the recipe's scale note is printed in the file" if re.search(scale["note_regex"], text)
                             else "the scale note the recipe quotes is not in the file"))
    if noted and noted != scale["default"] and not scale.get("per_region"):
        checks.append(_check("A-08", False, f"the file prints its figures in {noted}; the recipe reads them as "
                                            f"{scale['default']} (scale_uncertain)"))
    else:
        checks.append(_check("A-08", True, f"scale {scale['default']}" + (f", printed note: {noted}" if noted else "")))

    # A-09 no-record lines
    fake = [r["record_id"] for r in reading.records if any(NO_RECORD.search(v) for v in r["printed"].values())]
    checks.append(_check("A-09", not fake, "no total, brought-forward or detail-echo line read as a record" if not fake
                         else f"{len(fake)} line(s) read as records look like totals or echo lines (not_a_record_line)",
                         fake))

    # A-10 coverage: no unassigned money-shaped cell anywhere in the file
    assigned: set[str] = set()
    skipped = {s.get("region") for s in recipe.get("skip") or [] if s.get("region")}
    used_cols = {col for cols in reading.columns.values() for col in cols.values()}
    for row in reading.rows:
        if row.cls == "unassigned" and row.region not in skipped:
            continue
        for c in row.cells:
            if row.cls in ("record", "total", "subtotal") and c.kind == "money" and c.col not in used_cols:
                continue                              # a money cell outside every mapped column: content_outside_table
            assigned.add(c.inventory_id)
    stray = [c.inventory_id for c in inv.cells if c.kind == "money" and c.inventory_id not in assigned]
    checks.append(_check("A-10", not stray, "every money-shaped cell is a record, total, header or skipped"
                         if not stray else f"{len(stray)} money cell(s) belong to nothing (unknown_with_money / "
                                           "content_outside_table)", stray))

    # A-11 controls found, flag codes closed
    missing = [n for n in (recipe.get("controls") or {}) if n not in reading.controls]
    codes = {f for c in inv.cells for f in c.flags} | {f["code"] for f in inv.flags}
    unknown = sorted(codes - FLAG_CODES)
    checks.append(_check("A-11", not missing and not unknown,
                         "controls found and flag codes from the closed list" if not (missing or unknown) else
                         (f"controls not found: {missing}. " if missing else "") +
                         (f"flag codes not in the closed list: {unknown}" if unknown else "")))

    # A-12 provenance: every value is its inventory cell's value x scale
    cells = inv.by_id()
    off = [r["record_id"] for r in reading.records for f, cid in r["inventory_ids"].items()
           if f in MONEY_FIELDS and r["fields"].get(f) is not None
           and _value(cells[cid], r["scale"], inv) != r["fields"][f]]
    checks.append(_check("A-12", not off, "every value equals its source cell" if not off else
                         f"{len(off)} value(s) do not equal their source cell", off))

    # A-13 records using a blocking-flagged cell
    blocked = [r["record_id"] for r in reading.records for cid in r["inventory_ids"].values()
               if set(cells[cid].flags) & BLOCKING_FLAGS]
    checks.append(_check("A-13", not blocked, "no record uses an unresolved flagged cell" if not blocked else
                         f"{len(set(blocked))} record(s) use a cell with an unresolved flag", sorted(set(blocked))))
    return checks


# --- the hook step 3 calls ----------------------------------------------------------------------------------

def load_inventory(conn, file_id: str) -> Inventory:
    from pg.crypto.files import read_file
    from pg.standins.inventory import read_inventory

    row = conn.execute(
        """SELECT f.r2_key, f.format::text, c.country::text, c.locale FROM files f JOIN jobs j ON j.id = f.job_id
           JOIN clients c ON c.id = j.client_id WHERE f.id = %s""", (file_id,)).fetchone()
    if row is None or row[0] is None:
        raise NotImplementedError("the file's bytes are not stored")
    key, fmt, country, locale = row
    return read_inventory(read_file(conn, file_id), fmt, {"country": country, **(locale or {})})


def tie_out(conn, file_id: str, recipe: dict) -> dict:
    inv = load_inventory(conn, file_id)
    reading = interpret(recipe, inv)
    checks = layer_a(recipe, inv, reading)
    return {"passed": all(c["pass"] for c in checks), "checks": checks, "records": len(reading.records),
            "totals": len(reading.totals), "controls": sorted(reading.controls)}
