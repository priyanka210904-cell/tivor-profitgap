"""The interpreter: applies a recipe to an inventory to understand it, and writes the extraction (04 §6.1).

It works out which rows are records, totals, balances, headings or lines to skip; reads each value exactly and
notes which cell (and, for a value cut out of a longer text, which characters) it came from; and counts whether
every money cell was used (coverage). It does not decide whether the numbers are right: totals, balances and
A = B are checked in step 5.

What a recipe can describe (layout only, never a number):
- regions: the tables of a file, each with its own title, header, columns, group or sign, across pages;
- context: heading rows that set a field for the rows under them (an account, a section);
- continuation: rows that belong to the record above (a wrapped description, the lines of one invoice);
- line columns ("line": true): the fields of one invoice line (description, qty, unit, rate, value); each record
  row and each continuation row adds one entry to the record's `lines` (04 §6.2 sales and purchase registers);
- derived columns ("from": "<field>" + "extract_regex"): a field cut out of another column's text, e.g. a check
  number printed inside the description (CSV and Excel only);
- PDF columns by place: a printed run whose characters fall into several of the plan's x ranges ("1-Apr-23 By",
  an invoice number printed against its date) gives each of those columns its own characters, by where each
  character sits on the page; the value keeps its span of the cell, so A-12 re-reads exactly those characters;
- line_patterns: a record printed as one line of text, cut into fields by a pattern;
- wide: one value per period column (a monthly P&L);
- controls and control_rows: printed balances and totals, kept per group, account, section or month;
- year: where the statement period is printed, for dates printed without a year;
- currency columns ("as": "<field>", "currency": "<ISO code>"): a register that prints each invoice in one of
  several currency columns. The record's field (amount) is taken from the one column that holds a value, exactly as
  printed there, and the record gets that column's `currency`. Nothing is ever converted here. A printed total of
  such a field is kept per currency ({"EUR": ..., "USD": ...}) and footed against that currency's records only;
- printed rates ("rates" on a control row, kept in the control named by "into"): rates cut out of a label such as
  "VALUE IN INR (EUR @ 89.35, USD @ 82.65)", each with its cell and the span of its characters. Step 5 checks the
  printed arithmetic with them (layer_a A-07); no rate ever comes from outside the file.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from decimal import Decimal

from pg.core import date_reading as dates, money
from pg.core.flags import CODES, flag
from pg.recipes import placed_columns

MONEY_FIELDS = {"amount", "amount_in", "amount_out", "balance", "debit", "credit", "total", "value", "daily_balance",
                "period", "gross", "net", "overtime"}        # payroll_register (04 §6.3; overtime: Q2 2026-11-14)
# a payroll's period is a month as printed (text) and its gross, net and deductions are money (batch 4b): the
# money fields of a doc type, where they differ from the default
MONEY_FIELDS_OF = {"payroll_register": (MONEY_FIELDS - {"period"}) | {"gross", "net", "deductions", "overtime"}}
LINE_NUMBER_FIELDS = {"qty", "rate"}  # numbers on an invoice line that are not money totals
DATE_FIELDS = {"date", "transaction_date", "pay_date", "period_start", "period_end"}  # as interpret.py
# an amount printed inside a longer text ("Total 1,250.00"): a shared PDF cell is never cut inside one. A date
# ("27.04.2024") is not one: the amount may not run on into more digits or dots
# D115: a conversion cell written as one cell times one number ("=E51*90", "=90*$E$51"), nothing else
FORMULA_RATE = re.compile(r"^=\s*(?:(?P<ref1>\$?[A-Z]{1,3}\$?\d+)\s*\*\s*(?P<rate1>\d+(?:\.\d+)?)"
                          r"|(?P<rate2>\d+(?:\.\d+)?)\s*\*\s*(?P<ref2>\$?[A-Z]{1,3}\$?\d+))\s*$")
AMOUNT_IN_CELL = re.compile(r"(?<![\d.,])\(?[-−]?\d[\d,]*\.\d+\)?(?![\d.])")
# Statements whose records carry one signed amount (04 §6.3): which printed column raises the balance, which lowers it.
# A bank's Credit is money in; on a card statement a Debit (a charge) raises the balance owed.
STATEMENT_SIDES = {"bank_statement": ("credit", "debit"), "credit_card_statement": ("debit", "credit")}
SKIP_REASONS = {"header": "header", "bf_echo": "bf_echo", "informational": "informational_table",
                "not_a_record": "not_a_record_line", "title": "title"}
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                      "dec"], 1)}


def row_text(inv: dict, row: dict) -> str:
    """A row's cells joined with commas (what the recipe's row patterns are matched against)."""
    return ",".join(_norm(inv["cells"][c]["printed_text"]) if c else "" for c in row["cells"])


def interpret(recipe: dict, inv: dict, ctx: dict, role: str) -> dict:
    if recipe["format"] != _family(inv["format"]):
        return cannot_extract(ctx, role, f"this recipe is for {recipe['format']} files", inv["engine"], recipe)
    unread = [f for f in inv["flags"] if f["code"] in ("cannot_extract_no_text_layer", "ocr_layer_only")]
    if not inv["rows"] and unread:
        return cannot_extract(ctx, role, "the file has no printed text layer (a scan); it is never guessed",
                              inv["engine"], recipe, unread[0]["code"])
    reader = _Reader(recipe, inv, ctx, role)
    plan = reader.plan()
    if not any(item[1] for item in plan):
        return cannot_extract(ctx, role, _no_header_reason(recipe, inv), inv["engine"], recipe)
    reader.prepare(plan)
    for row, region, reason in plan:
        if region is not None:
            reader.handle(row, region)
            continue
        reader.row_scale = None                    # outside the tables: the plan's default scale
        if reason == "header" or not reader.single_control(row, None, {}, _norm(row_text(inv, row))):
            reader.skip(row, reason, silent=True)  # rows outside the tables may still print a balance
    return reader.finish()



def _no_header_reason(recipe: dict, inv: dict) -> str:
    """Why no row became a record, with what the next try needs: the patterns that matched nothing and the rows
    that look like headers, as the patterns see them (row_text). Layout words only: rows with digits are left out,
    so no amount or date from the file is quoted. (Restored 2026-11-27: merge 42b2a8e had dropped it.)"""
    tried = [f"{k} {r[k]!r}" for r in _regions(recipe) for k in ("start_regex", "header_row_regex") if r.get(k)]
    seen, candidates = set(), []
    for n, row in enumerate(inv["rows"][:80]):
        text = row_text(inv, row)
        cells = sum(1 for c in row["cells"] if c and _norm(inv["cells"][c]["printed_text"]))
        if cells >= 3 and not re.search(r"\d", text) and text not in seen:     # a table header: several word cells
            seen.add(text)
            candidates.append((-cells, n, text if len(text) <= 160 else text[:157] + "..."))
    looks = [t for _, _, t in sorted(sorted(candidates)[:3], key=lambda c: c[1])]   # the widest 3, in file order
    found = "; ".join(f'"{t}"' for t in looks) if looks else "none in the first 80 rows"
    return (f"the recipe's header row is not in this file: {', '.join(tried) or 'no header_row_regex'} matched no "
            f"row. Rows are matched as their cells joined by commas. Rows that look like headers: {found}")


class _Reader:
    def __init__(self, recipe: dict, inv: dict, ctx: dict, role: str):
        recipe = placed_columns(recipe)             # a PDF's pdf.column_x places, with each column's own settings
        self.recipe, self.inv, self.ctx, self.role = recipe, inv, ctx, role
        self.cells = inv["cells"]
        self.cuts: dict[tuple[str, str], tuple[int, int]] = {}  # (cell, column) -> its characters of a shared PDF cell
        self.flags = list(inv["flags"])
        self.records, self.controls, self.control_cells, self.skipped, self.totals = [], {}, {}, [], []
        self.used, self.context, self.last = set(), {}, None
        self.scale = recipe.get("scale", {}).get("default", "units")
        self.row_scale = None                       # this row's scale (region or line exception), set in handle
        self.block, self.blocks = None, {}          # date_blocks month_heading: the current month, its records
        self.money_fields = MONEY_FIELDS_OF.get(recipe.get("doc_type"), MONEY_FIELDS)
        self.years = _years(recipe, inv, ctx.get("locale", {}).get("date_order"))
        self.regions = _regions(recipe)
        self.record_constants = _record_constants(recipe)

    # ---- pass 1: which region each row belongs to, and each region's header and columns ----
    def plan(self) -> list[tuple]:
        plan, region, rows, i = [], None, self.inv["rows"], 0
        placed = [r for r in self.regions if r.get("where")]
        if not placed:   # the first region without a title begins at the top (batch 4a: with any titled region,
            region = next((r for r in self.regions if not r.get("start_regex")), None)   # it never began)
        skipped = {s["region"]: s["reason"] for s in self.recipe.get("skip", []) if s.get("region")}
        skipped_at = [s for s in self.recipe.get("skip", []) if s.get("where")]
        last_header: dict = {}     # sheet -> (the last heading rows seen on it, their text)
        while i < len(rows):
            row, text = rows[i], row_text(self.inv, rows[i])
            not_read = _word_source_excluded(self.recipe, self.inv, row, text) or \
                next((s["reason"] for s in skipped_at if _in_where(s["where"], self.inv, row)), None)
            here = region if region is not None and (not placed or _in_where(region.get("where"), self.inv, row)) \
                else next((r for r in placed if not r.get("start_regex") and _in_where(r["where"], self.inv, row)), None)
            if not_read == "header" and here is not None and here.get("header_row_regex") \
                    and "columns_at" not in here and _header_hit(here["header_row_regex"], self.inv, row, text):
                # a skip[] "header" by place names the very row the region's header pattern finds: it is still the
                # header the columns are learnt from (J-2026-93FC53: skip A1:H1 as header left no columns, so the
                # whole file was "header row is not in this file")
                not_read = None
            started = next((r for r in self.regions if r.get("start_regex") and re.search(r["start_regex"], text)
                            and _in_where(r.get("where"), self.inv, row)), None)
            if not_read:       # skip[] by place, or a Word part the plan does not read (word.paragraph_sources)
                if any(r.get("header_row_regex") and re.search(r["header_row_regex"], text) for r in self.regions):
                    last_header[row.get("sheet")] = ([row], text)   # a heading row the plan skips is still the heading
                if started is not None:   # a section may start on a row the plan also skips (its heading row)
                    region = started
                    self.begin(region, rows[i:i + 1], text, last_header)
                plan.append((row, None, not_read))
                i += 1
                continue
            if placed and (region is None or not _in_where(region.get("where"), self.inv, row)):
                # a region keeps to the sheet, rows or table its `where` names (batch 3: rows of another sheet or
                # table were read as its records); a region with no start_regex begins where its place begins
                region = next((r for r in placed if not r.get("start_regex")
                               and _in_where(r["where"], self.inv, row)), None)
            if started is not None:  # a region's title ("CHECKS PAID", or "CHECKS PAID (continued)" on the next page)
                region = started
                header = rows[i:i + int(region.get("header_lines", 1))]
                if self.begin(region, header, text, last_header):   # the title row is the section's heading row
                    plan += [(r, None, "header") for r in header]
                    i += len(header)
                    continue
                plan.append((row, None, "header"))
            elif region is not None and region.get("header_row_regex") and _header_hit(region["header_row_regex"], self.inv, rows[i], text):
                lines = int(region.get("header_lines", 1))
                header = rows[i:i + lines]
                if "columns_at" not in region:
                    self.set_columns(region, header)
                last_header[row.get("sheet")] = (header, text)
                plan += [(r, None, "header") for r in header]
                i += lines
                continue
            elif region is None and (owner := next((r for r in self.regions if r.get("header_row_regex")
                                                    and re.search(r["header_row_regex"], text)
                                                    and _in_where(r.get("where"), self.inv, row)), None)):
                header = rows[i:i + int(owner.get("header_lines", 1))]   # headings above the titled sections
                last_header[row.get("sheet")] = (header, text)
                plan += [(r, None, "header") for r in header]
                i += len(header)
                continue
            elif region is None or "columns_at" not in region:
                plan.append((row, None, "title" if not self.records else "informational"))
            elif region.get("id") in skipped:   # skip[] by region: its rows are skipped with the plan's reason
                plan.append((row, None, skipped[region["id"]]))
                if region.get("end_regex") and re.search(region["end_regex"], text):
                    region = None
            else:
                plan.append((row, region, None))
                if region.get("end_regex") and re.search(region["end_regex"], text):
                    region = None
            i += 1
        return plan

    def begin(self, region: dict, header: list[dict], text: str, last_header: dict) -> bool:
        """A section starts. When its start row is also its heading row (the plan's start and heading patterns both
        match the period dates; J-2026-C3A915 try 6, 2026-11-17), the columns come from that row and True is
        returned. Otherwise a section with no heading row of its own uses the last heading row on its sheet:
        headings printed once above several titled sections (a statement's period dates; 2026-11-14)."""
        sheet = header[0].get("sheet")
        own = region.get("header_row_regex")
        if own and re.search(own, text):
            if "columns_at" not in region:
                self.set_columns(region, header)
            last_header[sheet] = (header, text)
            return True
        above = last_header.get(sheet)
        if "columns_at" not in region and above and own and re.search(own, above[1]):
            self.set_columns(region, above[0])
        return False

    def set_columns(self, region: dict, header: list[dict]) -> None:
        """field -> position: by number, by header name, or by place on the page (PDF)."""
        cells = [c for r in header for c in r["cells"] if c]
        names = [_norm(self.cells[c]["printed_text"]) if c else "" for c in header[0]["cells"]]
        region["columns_at"], region["header_cells"] = {}, cells
        absent = {f for f, spec in region["columns"].items()      # set aside only, and not in this file (batch 3)
                  if spec.get("output") is False and isinstance(spec.get("col"), dict) and "header_regex" in spec["col"]
                  and not any(re.search(spec["col"]["header_regex"], n, re.I) for n in names)}
        if absent:
            region["columns"] = {f: spec for f, spec in region["columns"].items() if f not in absent}
        for field, spec in region["columns"].items():
            col = spec.get("col")
            if spec.get("from"):
                continue  # placed below, at its source column
            if self.inv["format"] == "pdf":
                region["columns_at"][field] = list(region["columns"]).index(field) + 1
            elif isinstance(col, dict) and "chars" in col:   # fixed-width: characters a-b of the line (1-based)
                a, b = (int(x) for x in col["chars"].split("-"))
                region["columns_at"][field] = 1
                region.setdefault("chars", {})[field] = (a, b)
            elif isinstance(col, dict):
                hits = [k + 1 for k, n in enumerate(names) if re.search(col["header_regex"], n, re.I)]
                nth = int(col.get("nth", 1))                  # a string in a plan ("2"; item 97)
                if len(hits) < nth or (len(hits) > 1 and "nth" not in col):
                    raise ValueError(f"column {field!r}: header pattern matched {len(hits)} columns")
                region["columns_at"][field] = hits[nth - 1]
            elif isinstance(col, str):   # a column letter ("B" = 2, "AA" = 27)
                region["columns_at"][field] = _col_number(col)
            else:
                region["columns_at"][field] = column_number(col)
        for field, spec in region["columns"].items():
            if spec.get("from"):
                region["columns_at"][field] = region["columns_at"][spec["from"]]
        wide = region.get("wide") or self.recipe.get("wide")
        if wide:  # one value per period column
            region["wide_at"] = [k + 1 for k, n in enumerate(names) if re.search(wide["header_regex"], n)]
            region["wide_field"] = wide["field"]
            region["wide_names"] = [names[k - 1] for k in region["wide_at"]]
            region["wide_mode"] = "keyed" if wide.get("keyed") else "explode" if wide.get("explode") else "list"
            if region["wide_mode"] == "list":
                self.controls["periods"] = region["wide_names"]

    # ---- pass 2: one decimal style and one date reading per column, decided from the whole column ----
    def prepare(self, plan: list) -> None:
        by_region: dict = {}
        for row, region, _ in plan:
            if region is not None:
                region["_slots"] = region.get("_slots", {})
                region["_slots"][id(row)] = self.slots(row, region)
                by_region.setdefault(id(region), (region, []))[1].append(row)
        locale = {".": "dot", ",": "comma"}.get(self.ctx["locale"].get("decimal"))
        for region, rows in by_region.values():
            region["styles"], region["dates"] = {}, {}
            for field, spec in region["columns"].items():
                texts = [self.text(region, r, field)[0] for r in rows]
                if spec.get("as", field) in self.money_fields | LINE_NUMBER_FIELDS:
                    region["styles"][field] = money.infer_convention(texts) or locale
                elif field in DATE_FIELDS and not spec.get("format"):
                    cells = [self.text(region, r, field)[1] for r in rows]
                    text_dates = [c for c in cells if c and not self.cells[c].get("value")]
                    res = dates.infer_column([self.cells[c]["printed_text"] for c in text_dates], self.ctx["locale"].get("date_order"))
                    region["dates"][field] = {c: (d, res["flag"]) for c, d in zip(text_dates, res["parsed"])}
            if region.get("wide_at"):
                region["styles"][region["wide_field"]] = money.infer_convention(
                    [self.cells[c]["printed_text"] for r in rows for c in self.wide_cells(region, r) if c]) or locale

    def slots(self, row: dict, region: dict) -> list:
        """The row's cell ids, one per column position (a PDF row is first placed into the recipe's columns)."""
        return _pdf_slots(region, self.inv, row, self.flags, self.cuts) if self.inv["format"] == "pdf" else row["cells"]

    def span(self, rec: dict, key: str, cid: str | None, field: str) -> None:
        """A value read from its own characters of a shared PDF cell keeps that span (A-12 re-reads exactly it)."""
        cut = self.cuts.get((cid, field)) if cid else None
        if cut:
            rec.setdefault("spans", {})[key] = list(cut)

    def fixed_width_places(self, rec: dict, region: dict, row: dict) -> None:
        """A fixed-width record: each value's characters in its line (spans, so A-12 re-reads exactly them), and an
        amount on the line that no field covers flagged as unread money (A-10's rule: every money value is used)."""
        cid = next((c for c in row["cells"] if c), None)
        if cid is None:
            return
        raw = self.cells[cid]["printed_text"]
        spans = rec.setdefault("spans", {})
        for key in list(rec["cells"]):
            field = key.split(".")[-1] if key.startswith("lines[") else key
            if rec["cells"][key] == cid and field in region["chars"]:
                text, start = _cut(raw, region["chars"][field])
                if text:
                    spans[key] = [start, start + len(text)]
        for m in re.finditer(r"\(?[-−]?\d[\d,]*\.\d+\)?", raw):
            if not any(a <= m.start() and m.end() <= b for a, b in spans.values()):
                self.flags.append(flag("unknown_with_money", f"{m.group(0)!r} on this line is in no field of the plan",
                                       rec["locator"], rec["record_id"]))

    def scale_for(self, region: dict, label: str) -> str:
        """A row's scale: a line exception by its label (a per-share line printed in units in a statement in
        thousands), else the region's override, else the scale for that region, else the plan's default."""
        rules = self.recipe.get("scale", {})
        for rule in rules.get("per_line_exceptions", []):
            if re.search(rule["label_regex"], label, re.I):
                return rule["scale"]
        return region.get("scale_override") or rules.get("per_region", {}).get(region.get("id")) or self.scale

    def row_kind(self, row: dict) -> str:
        """money_only: every cell holds money; text_only: no cell does; mixed: both."""
        kinds = [self.cells[c]["kind"] for c in row["cells"] if c]
        money_cells = sum(k == "money" for k in kinds)
        return "money_only" if kinds and money_cells == len(kinds) else "text_only" if not money_cells else "mixed"

    def text(self, region: dict, row: dict, field: str) -> tuple[str, str | None]:
        if field in region.get("chars", {}):         # fixed-width: the field's characters of the line's one cell
            cid = next((c for c in row["cells"] if c), None)
            cut = _cut(self.cells[cid]["printed_text"], region["chars"][field])[0] if cid else ""
            return (cut, cid) if cut else ("", None)
        cells = region["_slots"].get(id(row), row["cells"])
        col = region["columns_at"].get(field)
        cid = cells[col - 1] if col and col <= len(cells) else ""
        if not cid:
            return "", None
        cut = self.cuts.get((cid, field))
        return (self.cells[cid]["printed_text"][cut[0]:cut[1]] if cut else self.cells[cid]["printed_text"]), cid

    def wide_cells(self, region: dict, row: dict) -> list:
        cells = region["_slots"].get(id(row), row["cells"])
        return [cells[k - 1] if k <= len(cells) else "" for k in region.get("wide_at", [])]

    # ---- pass 3: each row ----
    def handle(self, row: dict, region: dict) -> None:
        text = row_text(self.inv, row)
        fields = {f: self.text(region, row, f)[0] for f in region["columns"]}
        for target, alts in _currency_columns(region).items():  # conditions may name the field itself ("amount")
            fields.setdefault(target, " ".join(t for t in (fields[c] for c, _ in alts) if t.strip()))
        label = _norm(fields.get("description") or fields.get("label") or fields.get("account") or text)
        self.row_scale = self.scale_for(region, label)
        for f, spec in region["columns"].items():          # a units column printed on each row (`row_scale`)
            if spec.get("row_scale") and (fields.get(f) or "").strip():
                unit = row_unit(fields[f])
                if unit is None:
                    self.flags.append(flag("scale_uncertain", f"unit {fields[f]!r} is not a known scale",
                                           _locator(self.inv, row)))
                else:
                    self.row_scale = unit
        fields[REGION_KEY], fields[ROW_KIND_KEY] = region.get("id"), self.row_kind(row)
        if region.get("kind") == "skip":
            return self.skip(row, "informational", silent=True)
        if region.get("kind") == "controls":
            return self.control_table(row, region)
        if row_text(self.inv, {"cells": region["header_cells"]}) == text:
            return self.skip(row, "header")
        for rule in self.recipe.get("context", []):  # a heading: sets a field for the rows under it
            if _when(rule["when"], fields, text):
                self.context[rule["field"]] = rule.get("value") or label
                return self.skip(row, "header")
        blocks = self.recipe.get("date_blocks") or {}
        if blocks.get("pattern") == "month_heading" and blocks.get("regex"):   # "April 2024": the rows below are
            m = re.search(blocks["regex"], text)                               # that month's (A-05 checks them)
            if m and (month := _month_of(m.group(1) if m.groups() else m.group(0))):
                self.block = month
                return self.skip(row, "header")
        if self.single_control(row, region, fields, label) or self.keyed_control(row, region, fields, text, label):
            return
        wrapped = {f for f, spec in region["columns"].items() if spec.get("join_wrapped")}
        filled = [f for f in region["columns"] if fields.get(f, "").strip()]
        if wrapped and filled and set(filled) <= wrapped and self.last is not None \
                and self.last.get("_region") == region.get("id"):   # a cell's text wrapped onto the next row
            return self.continue_record(row, region, {"join": filled})
        if all("content_outside_table" in self.cells[c]["flags"] for c in row["cells"] if c):
            return self.skip(row, "informational", silent=True)  # a page header or footer printed inside the table
        pattern = next((p for p in self.recipe.get("line_patterns", [])
                        if len([c for c in row["cells"] if c]) == 1 and re.search(p["regex"], text)), None)
        if pattern:
            return self.record(row, region, pattern)
        # a plan with no row_classes reads every row as a record (the grammar's default, grammar.check_recipe);
        # J-2026-93FC53: a second reading submitted without the section crashed the reader with a KeyError
        classes = self.recipe.get("row_classes") or [{"class": "record", "when": "default"}]
        cls = next(rc["class"] for rc in classes if _when(rc["when"], fields, text))
        if cls in SKIP_REASONS:
            return self.skip(row, cls, detail=label)
        if cls in ("total", "subtotal"):
            return self.total(row, region, label, cls)
        cont = self.recipe.get("continuation")
        # the record the row would join: for `children`, the voucher itself (a part's parent); it feeds `same_as_above`
        # and must match `parent_when` (a repeated ordinary voucher is never absorbed as a part: 2026-11-30)
        above = (self.composite_parent() if cont and cont.get("children") else self.last) if self.last else None
        if above is not None:
            fields[ABOVE_KEY] = above.get("printed") or {}
        if self.last is not None and cont and _when(cont["when"], fields, text) \
                and ("parent_when" not in cont or _when(cont["parent_when"], above.get("printed") or {}, "")):
            if cont.get("children"):   # a component of the record above (Tally "(as per details)")
                return self.record(row, region, None, parent=self.composite_parent())
            return self.continue_record(row, region, cont)
        if region.get("wide_mode") == "explode":   # one record per filled bucket column (an ageing)
            for name, cid in zip(region["wide_names"], self.wide_cells(region, row)):
                if cid:
                    self.record(row, region, None, bucket=(name, cid))
            return self.mark_used(region, row, [])
        self.record(row, region, None)

    def composite_parent(self) -> dict:
        """The record a component row belongs to: the last record, or that record's own parent."""
        pid = self.last.get("parent_record_id")
        return next(r for r in self.records if r["record_id"] == pid) if pid else self.last

    def record(self, row: dict, region: dict, pattern: dict | None, bucket: tuple | None = None,
               parent: dict | None = None) -> None:
        rec = {"record_id": f"R-{len(self.records) + 1:04d}", "seq": len(self.records) + 1,
               "locator": _locator(self.inv, row), "printed": {}, "cells": {}, "flags": []}
        values = {}
        if pattern:  # one line of text cut into fields; each value keeps its place in the text
            cid = next(c for c in row["cells"] if c)
            raw = self.cells[cid]["printed_text"]
            rec["spans"] = {}
            for f, v in re.search(pattern["regex"], _norm(raw)).groupdict().items():
                if v is None:
                    continue
                start = raw.find(v)
                rec["printed"][f], rec["cells"][f], rec["spans"][f] = v, cid, [start, start + len(v)]
                values[f], problem = self.value(f, cid, region, v)
                rec["flags"] += [problem] if problem else []
            self.used.add(cid)
        else:
            if _line_fields(region):
                rec["lines"] = []
                self.add_line(rec, row, region)
            for f, spec in region["columns"].items():
                if spec.get("line") or spec.get("as"):
                    continue  # read by add_line / below, from the currency columns
                text, cid = self.text(region, row, f)
                if cid:
                    rec["printed"][f], rec["cells"][f] = text, cid
                    rec["flags"] += self.cells[cid]["flags"]
                    self.span(rec, f, cid, f)
                if spec.get("output") is False:
                    continue
                values[f], problem = self.value(f, cid, region)
                rec["flags"] += [problem] if problem else []
            mode, field = region.get("wide_mode", "list"), region.get("wide_field")
            if region.get("wide_at") and mode == "explode":      # this record's bucket: its header and amount
                name, cid = bucket
                values[field] = name
                money = _explode_money_field(self.recipe.get("doc_type"))
                rec["printed"][money], rec["cells"][money] = self.cells[cid]["printed_text"], cid
                values[money], problem = self.value(money, cid, region)
                rec["flags"] += [problem] if problem else []
            elif region.get("wide_at") and mode == "keyed":      # one amount per column, by its header
                values[field] = {}
                for name, cid in zip(region["wide_names"], self.wide_cells(region, row)):
                    if not cid:
                        continue                                  # a blank column is not a value
                    rec["printed"][f"{field}.{name}"], rec["cells"][f"{field}.{name}"] = self.cells[cid]["printed_text"], cid
                    values[field][name], problem = self.value(field, cid, region)
                    rec["flags"] += [problem] if problem else []
            elif region.get("wide_at"):
                values[field] = []
                for k, cid in enumerate(self.wide_cells(region, row)):
                    if cid:
                        rec["printed"][f"{field}.{k}"], rec["cells"][f"{field}.{k}"] = self.cells[cid]["printed_text"], cid
                    v, problem = self.value(field, cid, region)
                    values[field].append(v if v is not None else "0")  # a blank period is 0
                    rec["flags"] += [problem] if problem else []
            for target in _currency_columns(region):
                values[target], values["currency"] = self.currency_value(rec, row, region, target, target)
            self.mark_used(region, row, rec["cells"].values())
        self.signs(values, rec)
        if self.recipe.get("doc_type") == "account_ledger":
            values.setdefault("is_composite", False)
        if parent is not None:          # a component: its voucher's date, and which composite it belongs to
            if values.get("date") is None:
                values["date"] = parent.get("date")
            values["parent_record_id"], values["is_composite"] = parent["record_id"], False
            parent["is_composite"] = True
        for f, spec in region["columns"].items():  # a derived field keeps only its own characters of the cell
            if spec.get("from") and f in rec["cells"]:
                raw, v = self.cells[rec["cells"][f]]["printed_text"], values.get(f)
                start = raw.find(v) if v else -1
                if start < 0:
                    rec["printed"].pop(f), rec["cells"].pop(f)
                    continue
                rec["printed"][f] = raw[start:start + len(v)]
                rec.setdefault("spans", {})[f] = [start, start + len(v)]
        if region.get("chars"):                      # fixed-width: each value keeps its place in the line
            self.fixed_width_places(rec, region, row)
        for f, v in {**self.record_constants, **region.get("set", {}), **self.context}.items():
            values.setdefault(f, v)
        if self._carries_date(region, rec, values):
            values["date"] = self.last["date"]
            rec["flags"].append("date_carried_down")
        for f, spec in region["columns"].items():  # a column that belongs to the controls (an end-of-day balance)
            if spec.get("control"):
                _, cid = self.text(region, row, f)
                v, _ = self.value(f, cid, region)
                if v is not None:
                    lst = self.controls.setdefault(spec["control"], [])
                    lst.append({"date": values.get("date"), "balance": v})
                    self.control_cells[f"{spec['control']}.{len(lst) - 1}"] = cid
        for f, spec in region["columns"].items():  # a quarter label: the 3 months ending on this row's period_end
            if spec.get("format") == "quarter" and values.get(f) == QUARTER:
                values[f], problem = quarter_start(values.get("period_end"))
                rec["flags"] += [problem] if problem else []
        if self.row_scale and self.row_scale != self.scale:   # this line's own scale (A-12 re-reads with it)
            rec["scale"] = self.row_scale
        rec.update(values)
        rec["inventory_ids"] = sorted(set(rec["cells"].values()))
        rec["flags"] = sorted(set(rec["flags"]))
        self.flags += [flag(code, f"{rec['record_id']}: {code}", rec["locator"], rec["record_id"]) for code in rec["flags"]]
        rec["_region"] = region.get("id")
        self.records.append(rec)
        self.last = rec
        if self.block:
            self.blocks.setdefault(self.block, []).append(rec["record_id"])

    def add_line(self, rec: dict, row: dict, region: dict) -> None:
        """One invoice line from this row: lines[k] = {description, qty, unit, rate, value} as printed and exact."""
        k, line = len(rec["lines"]), {}
        for f in _line_fields(region):
            text, cid = self.text(region, row, f)
            if cid:
                rec["printed"][f"lines[{k}].{f}"], rec["cells"][f"lines[{k}].{f}"] = text, cid
            v, problem = self.value(f, cid, region)
            line[f] = v
            rec["flags"] += [problem] if problem else []
        rec["lines"].append(line)

    def continue_record(self, row: dict, region: dict, cont: dict) -> None:
        """A row that belongs to the record above: its text is joined, its amounts are added."""
        rec = self.last
        if _line_fields(region) and "lines" in rec:
            self.add_line(rec, row, region)
        n = sum(1 for k in rec["cells"] if "#" in k) + 2
        for f in cont.get("join", []):
            text, cid = self.text(region, row, f)
            if cid and text.strip():
                rec["printed"][f"{f}#{n}"], rec["cells"][f"{f}#{n}"] = text, cid
                rec[f] = f"{rec.get(f) or ''} {_norm(text)}".strip()
        for f in cont.get("sum", []):
            if f in _currency_columns(region):
                self.continue_currency(rec, row, region, f, n)
                continue
            text, cid = self.text(region, row, f)
            v, problem = self.value(f, cid, region)
            if cid:
                rec["printed"][f"{f}#{n}"], rec["cells"][f"{f}#{n}"] = text, cid
            if problem:
                rec["flags"] = sorted(set(rec["flags"]) | {problem})
            if v is not None:
                rec[f] = str(Decimal(rec.get(f) or "0") + Decimal(v))
        rec["inventory_ids"] = sorted(set(rec["cells"].values()))
        self.mark_used(region, row, rec["cells"].values())

    def signs(self, values: dict, rec: dict) -> None:
        sign = self.recipe["sign"]
        if sign["convention"] == "in_out_columns":  # money in = +, money out = −
            a_in, a_out = values.pop("amount_in", None), values.pop("amount_out", None)
            # a zero printed on one side beside an amount on the other = nothing on that side (batch 3, 2026-12-01)
            if a_in is not None and a_out is not None and _is_zero(a_out) and not _is_zero(a_in):
                a_out = None
            elif a_in is not None and a_out is not None and _is_zero(a_in) and not _is_zero(a_out):
                a_in = None
            elif a_in is not None and a_out is not None and _is_zero(a_in) and _is_zero(a_out):
                a_out = None                   # 0 on both sides: an amount of 0, as dr_cr_columns reads it
            if a_in is not None and a_out is not None:
                rec["flags"].append("sign_mismatch")
            values["amount"] = None if a_in is not None and a_out is not None else \
                a_in if a_in is not None else str(0 - Decimal(a_out)) if a_out is not None else None
            side = "amount_in" if a_in is not None else "amount_out" if a_out is not None else None
            if side in sign.get("group_from", {}):
                values["group"] = sign["group_from"][side]
        elif sign["convention"] == "dr_cr_columns" and self.recipe["doc_type"] in STATEMENT_SIDES:
            # a statement's Debit/Credit columns are the bank's (or card issuer's) side: one signed amount (04 §6.3)
            up, down = STATEMENT_SIDES[self.recipe["doc_type"]]
            side = {"debit": values.pop("debit", None), "credit": values.pop("credit", None)}
            a_up, a_down = side[up], side[down]
            if a_up is not None and not _is_zero(a_up) and a_down is not None and not _is_zero(a_down):
                rec["flags"].append("sign_mismatch")
                values["amount"] = None
            elif (a_up is not None and not _is_zero(a_up)) or a_down is None:
                values["amount"] = a_up
            else:
                values["amount"] = str(0 - Decimal(a_down))
            for f, renamed in ((up, "amount_in"), (down, "amount_out")):
                if f in rec["cells"]:  # provenance (A-12) compares an amount_in/out cell's digits with the amount
                    rec["cells"][renamed], rec["printed"][renamed] = rec["cells"].pop(f), rec["printed"].pop(f)
        elif sign["convention"] == "dr_cr_columns":  # debit and credit kept apart; a blank side is 0
            if values.get("debit") not in (None, "0") and values.get("credit") not in (None, "0"):
                rec["flags"].append("sign_mismatch")
            for f in ("debit", "credit"):
                if values.get(f) is None:
                    values[f] = "0"

    # ---- values ----
    def _carries_date(self, region: dict, rec: dict, values: dict) -> bool:
        """A day book prints each day's date once: with `carry_down` on the date column, a record with no date cell
        takes the date of the record above in the same region. Never across regions, never for a printed date that
        failed to parse (that keeps its own flag), and never an invented printed value."""
        spec = region["columns"].get("date") or {}
        return (bool(spec.get("carry_down")) and values.get("date") is None and "date" not in rec["printed"]
                and self.last is not None and self.last.get("_region") == region.get("id")
                and self.last.get("date") is not None)

    def value(self, field: str, cid: str | None, region: dict, text: str | None = None):
        """(exact value as text, problem code) for one field. Excel cells keep their stored value."""
        if not cid:
            return None, None
        cell = self.cells[cid]
        if text is None and field in region.get("chars", {}):
            text = _cut(cell["printed_text"], region["chars"][field])[0]
        if text is None and (cid, field) in self.cuts:   # this column's characters of a shared PDF cell
            a, b = self.cuts[(cid, field)]
            text = cell["printed_text"][a:b]
        text = cell["printed_text"] if text is None else text
        spec = region["columns"].get(field, {})
        kind = spec.get("as", field)  # a currency column reads as the field it stands for
        if kind in self.money_fields or kind in LINE_NUMBER_FIELDS:
            drcr = None
            if self.inv["format"] == "xlsx" and cell.get("value") is not None and cell["kind"] == "money" \
                    and text == cell["printed_text"]:
                n = Decimal(cell["value"])
            else:
                parsed = money.parse(text, region.get("styles", {}).get(field))
                if parsed is None:
                    return None, "unknown_with_money"
                if parsed.kind == "null":
                    return None, None
                if parsed.value is None:
                    return None, parsed.problem
                n, drcr = parsed.value, parsed.drcr
            suffix = {k.upper(): v for k, v in self.recipe["sign"].get("suffix", {}).items()}
            if drcr and suffix.get(drcr.upper()) == "-":
                n = -n
            if region.get("sign") == "-" and kind in ("amount", "value"):
                n = -n
            if kind == "qty":                       # a count of goods, never scaled like money (batch 4a)
                return str(n), None
            return str(money.scaled(n, self.row_scale or self.scale)), None
        if field in DATE_FIELDS:
            return self.date(field, cell, region, text)
        out = _norm(text)
        if spec.get("extract_regex"):
            m = re.search(spec["extract_regex"], out)
            out = (m.group(1) if m and m.groups() else m.group(0) if m else "")
        if spec.get("map") and out:            # a value map: printed text -> the code the checks use ("Income
            table = {_norm(str(k)).lower(): v for k, v in spec["map"].items()}   # Statement" -> income_statement)
            if out.lower() not in table:
                return None, "value_unmapped"
            out = table[out.lower()]
        return out or None, None

    def date(self, field: str, cell: dict, region: dict, text: str):
        fmt = region["columns"].get(field, {}).get("format")
        if fmt == "FY":                        # a fiscal-year label ("FY2023-24", "2023-24", "FY24"): start or end day
            span = fiscal_year(text, self.ctx["locale"].get("fy_start", "04-01"))
            if span is None:
                return None, "date_impossible"
            d = span[0] if field == "period_start" else span[1]
            return (d.isoformat(), None) if dates.in_range(d) else (None, "date_out_of_range")
        if fmt == "quarter":                   # a quarter label ("Q1 2023"): the row is the quarter ending on its own
            # period_end, so the start day is worked out with the row (quarter_start); any other text is flagged
            return (QUARTER, None) if QUARTER_LABEL.match(text.strip()) else (None, "date_impossible")
        if cell.get("kind") == "date" and cell.get("value") and text == cell["printed_text"]:
            d = date.fromisoformat(cell["value"])
        elif fmt in ("MM/DD", "M/D", "DD/MM", "D/M"):   # the year comes from the period line (`year`)
            m = re.fullmatch(r"(\d{1,2})[/.\-](\d{1,2})", text.strip())
            month, day = ((int(m.group(2)), int(m.group(1))) if fmt in ("DD/MM", "D/M")
                          else (int(m.group(1)), int(m.group(2)))) if m else (None, None)
            year = self.year_for(month) if m else None
            if m is None or year is None:
                return None, "date_impossible" if m is None else "year_inferred"
            try:
                d = date(year, month, day)
            except ValueError:
                return None, "date_impossible"
        elif fmt:
            # a month-only format ("Mon YYYY") is a period's first day as a start, its last day as an end
            d, problem = dates.read_with_format(text.strip(), fmt, month_end={"period_start": False,
                                                                               "period_end": True}.get(field))
            if d is None:
                return None, problem
        else:
            d, problem = region.get("dates", {}).get(field, {}).get(cell["id"], (None, "date_impossible"))
            if d is None:
                infer = dates.infer_column([text], self.ctx["locale"].get("date_order"))
                d, problem = infer["parsed"][0], infer["flag"] or "date_impossible"
                if d is None:
                    return None, problem
        if not dates.in_range(d):
            return None, "date_out_of_range"
        return d.isoformat(), None

    def year_for(self, month: int) -> int | None:
        """The year of a date printed without one: the statement period's year, split at the year end."""
        if not self.years:
            return None
        (m1, y1), (_, y2) = self.years[0], self.years[-1]
        return y1 if y1 == y2 or month >= m1 else y2

    # ---- controls and totals ----
    def label_hit(self, regex: str, label: str, row: dict) -> bool:
        """label_regex tests the row's label (04 §6.5.1, recipe guide): its description/label/account column, or else
        the row's text. A row with no such column also matches on its text cells alone, so ^GRAND TOTAL$ finds
        "GRAND TOTAL" on a row whose amount sits in a later column (attended run 2026-11-10, reader B)."""
        if re.search(regex, label):
            return True
        cells = [self.cells[c] for c in row["cells"] if c and self.cells[c]["kind"] == "text"]
        return bool(cells) and bool(re.search(regex, " ".join(_norm(c["printed_text"]) for c in cells)))

    def single_control(self, row: dict, region: dict, fields: dict, label: str) -> bool:
        """A printed balance (opening, closing): its balance column, its only amount, or the amount after its label."""
        hit = False
        for name, rule in self.recipe.get("controls", {}).items():
            if rule.get("kind") == "text":   # a printed name (a ledger's name), read in finish(); never an amount
                continue
            in_a_cell = any(c and re.search(rule["label_regex"], _norm(self.cells[c]["printed_text"])) for c in row["cells"])
            if rule.get("take") == "right":  # a summary row with several label/amount pairs: any cell can hold the label
                if not in_a_cell:
                    continue
            elif not self.label_hit(rule["label_regex"], label, row):
                continue
            if region is None and in_a_cell and not (rule.get("value_regex") or rule.get("may_be_in_paragraph")):
                # the label in a cell of its own outside the table, the amount further right ("Opening Balance,,,,
                # 1000.00", a bank CSV's balance line above the table; J-2026-11C2BC): the money printed after the label
                rule = {**rule, "take": "right"}
            if rule.get("region") and (region is None or region.get("id") != rule["region"]):
                named = next((r for r in self.regions if r.get("id") == rule["region"]), None)
                # a balance kept to the region it names (batch 4a: the first one anywhere was taken); a line above the
                # region's heading row, inside the place its `where` names, is still that region's
                if not (region is None and named is not None and named.get("where")
                        and _in_where(named["where"], self.inv, row)):
                    continue
            # a balance printed in a sentence ("Closing Balance as on 31-Mar-2025 is 1,250.00"): the first amount
            in_sentence = rule.get("may_be_in_paragraph") and len([c for c in row["cells"] if c]) == 1
            vrx = rule.get("value_regex") or (AMOUNT_IN_TEXT if in_sentence else None)
            if region is None and not (rule.get("take") == "right" or vrx):
                continue
            if vrx:  # the amount is part of a line of text: "Previous Balance: $12,450.18"
                cid = next((c for c in row["cells"] if c and re.search(vrx, self.cells[c]["printed_text"])), None)
                m = re.search(vrx, self.cells[cid]["printed_text"]) if cid else None
                value, problem = self.value("value", cid, {"columns": {}}, m.group(1)) if m else (None, "no_printed_total")
                if m:
                    self.control_cells[name] = {"cell": cid, "span": [m.start(1), m.end(1)]}
                    cid = None
            elif rule.get("take") == "right":
                cid = _right_of(self.inv, row, rule["label_regex"])
                value, problem = self.value("value", cid, {"columns": {}}) if cid else (None, "no_printed_total")
            else:
                # "value": an invoice-level total column (a register's GRAND TOTAL printed under "Invoice Total")
                order = [rule.get("field"), "balance", "amount", "total", "value", "amount_in", "amount_out", "credit",
                         "debit"]
                pick = next((f for f in order if f and f in region["columns"] and fields.get(f, "").strip()), None)
                cid = self.text(region, row, pick)[1] if pick else None
                value, problem = self.value(pick, cid, {**region, "sign": None}) if pick else (None, "no_printed_total")
                if value is not None and name in BALANCE_CONTROLS and pick in ("debit", "credit") \
                        and self.recipe["sign"]["convention"] == "dr_cr_columns":
                    other_side = pick != _positive_column(self.recipe)
                    if name == "closing_balance" and re.search(r"(?:^|,)\s*(?:To|By)\b", row_text(self.inv, row)):
                        # a Tally ledger's "To/By Closing Balance" is the balancing line, printed on the side opposite
                        # the balance: in the book's own positive column it is a balance of the other side (2023-24
                        # Canara bank book: "To Closing Balance 1,25,252.00" in Debit = an overdraft, -1,25,252.00)
                        other_side = not other_side
                    if other_side:
                        # any other balance is printed on its own side: in the other column it is negative, as
                        # control_value counts it for control_rows (2023-24 Canara bank book CSV: "Opening Balance"
                        # in Credit of a Dr-positive book = an overdraft; read +85,178.50, A-01 failed)
                        value = str(0 - Decimal(value))
            if name in self.controls and value is not None and self.controls[name] != value:
                self.flags.append(flag("total_mismatch", f"{name} is printed twice with different values", _locator(self.inv, row)))
            elif name not in self.controls or self.controls[name] is None:
                self.controls[name] = value
                if cid:
                    self.control_cells[name] = cid
            if problem and self.controls.get(name) is None:
                self.flags.append(flag(problem, f"{name}: not proved", _locator(self.inv, row)))
            hit = True
        if hit:
            self.mark_all(row)
            self.skipped.append({"locator": _locator(self.inv, row), "reason": "header"})
        return hit

    def keyed_control(self, row: dict, region: dict, fields: dict, text: str, label: str) -> bool:
        """A printed total kept per group, account, section or month, and the records it covers (step 5 foots it)."""
        for rule in self.recipe.get("control_rows", []):
            if not _when(rule["when"], fields, text):
                continue
            key = None
            if rule.get("key_regex"):
                m = re.search(rule["key_regex"], label)
                key = (m.group(1) if m else label).strip()
            elif rule.get("key"):
                # a heading's or the region's value; else the row's own (a long-format export prints each total's
                # period_end on its own row: Crown Crafts FY2022-FY2024 statements CSV, 2026-11-26)
                key = (self.context.get(rule["key"]) or region.get("set", {}).get(rule["key"])
                       or self.own(region, row, rule["key"]))
            entry ={out: self.control_value(row, region, rule, out, field, key) for out, field in rule["fields"].items()}
            if rule.get("rates"):
                self.rates(row, region, rule)
            if key is None and rule.get("into"):  # one control built from several printed rows ("conversion")
                self.controls.setdefault(rule["into"], {}).update(entry)
            elif key is None and rule.get("into_name"):  # several printed totals on one row, kept under one name
                self.controls.setdefault(rule["name"], {}).update(entry)
            elif key is None and rule.get("currencies"):  # a row totalling only some currency columns ("VALUE IN
                for out, value in entry.items():         # INR": its INR cell) adds those currencies to the control
                    have = self.controls.get(out)
                    if isinstance(have, dict) and isinstance(value, dict):
                        have.update(value)
                    else:
                        self.controls[out] = value
            elif key is None:                    # never overwrite silently: a second, different value with no key
                for out, value in entry.items():  # (one per year in a multi-year file) is flagged, the first kept
                    have = self.controls.get(out)
                    if have is not None and value is not None and have != value:
                        self.flags.append(flag("total_mismatch", f"{out} is printed more than once with different "
                                               "values and no key to tell them apart", _locator(self.inv, row)))
                    else:
                        self.controls[out] = value
            elif len(entry) == 1 and not rule.get("as_dict"):
                self.controls.setdefault(rule["name"], {})[key] = next(iter(entry.values()))
            else:
                self.controls.setdefault(rule["name"], {}).setdefault(key, {}).update(entry)
            if rule.get("foots"):  # the fields step 5 foots (default: the ones stored)
                footed = {f: self.control_value(row, region, rule, f, f, key, keep=False)
                          for f in rule.get("foot_fields", rule["fields"].values())}
                currencies = [c for v in footed.values() if isinstance(v, dict) for c in v]
                # `within`: the total covers only lines with its own row's values of these fields (one period of a
                # long-format export); `subtracts_label_regex`: the lines it takes away (step 5's footing, A-03)
                group = {f: self.own(region, row, f) for f in rule.get("within") or []}
                shape = {**({"within": group} if group else {}),
                         **({"subtracts": rule["subtracts_label_regex"]} if rule.get("subtracts_label_regex") else {})}
                for cur in dict.fromkeys(currencies):  # a total per currency column foots that currency's records
                    covers = set(self.covers(rule["foots"], rule.get("key"), key, region, group))
                    self.totals.append({"label": f"{label} {cur}", "class": "total", "currency": cur,
                                        "locator": _locator(self.inv, row), "sums": rule["foots"], "key": key,
                                        "records_before": len(self.records),
                                        "fields": {f: v.get(cur) if isinstance(v, dict) else v for f, v in footed.items()},
                                        "covers": [r["record_id"] for r in self.records
                                                   if r["record_id"] in covers and r.get("currency") == cur],
                                        **shape})
                if not currencies:
                    # the printed text of each footed cell, so step 5 can find the total's cell and show its place
                    # (layer_d._value matches a row's cell by it; without it the tester was told no place)
                    printed = {f: t for f in footed if (t := self.text(region, row, f)[0]).strip()}
                    self.totals.append({"label": label, "class": "total", "locator": _locator(self.inv, row),
                                    "sums": rule["foots"], "key": key, "records_before": len(self.records),
                                    "fields": footed, **({"printed": printed} if printed else {}),
                                    "covers": self.covers(rule["foots"], rule.get("key"), key, region, group),
                                    **shape})
            if rule.get("also_a_line"):
                # a printed figure that is a control and a line of the totals below it ("Net sales" is the revenue
                # control and the first line of gross profit; the opening cash is a line of the closing cash)
                self.record(row, region, None)
                return True
            self.mark_all(row)
            self.skipped.append({"locator": _locator(self.inv, row), "reason": "header"})
            return True
        return False

    def control_value(self, row, region, rule, out, field, key, keep=True):
        # the cell id names the control where its value is kept (keyed_control), so step 5 can find both
        name = (f"{rule['name']}.{key}.{out}" if key else f"{rule['into']}.{out}" if rule.get("into")
                else f"{rule['name']}.{out}" if rule.get("into_name") else out)
        alts = _currency_columns(region).get(field)
        if alts and rule.get("currencies"):  # only these columns of the row are totals (the others: a conversion)
            alts = [(col, cur) for col, cur in alts if cur in rule["currencies"]]
        if alts:  # a total printed in each currency column: {currency: value}, never added across currencies
            return {cur: self.control_value(row, region, rule, f"{out}.{cur}", col, key, keep)
                    for col, cur in alts if self.text(region, row, col)[0].strip()}
        if field == region.get("wide_field"):
            values = []
            for k, cid in enumerate(self.wide_cells(region, row)):
                v, _ = self.value(field, cid, region)
                values.append(v if v is not None else "0")
                if cid and keep:
                    self.control_cells[f"{name}.{k}"] = cid
            return values
        _, cid = self.text(region, row, field)
        v, problem = self.value(field, cid, region if rule.get("signed_by_region") else {**region, "sign": None})
        if v is not None and field == "amount_out" and self.recipe["sign"]["convention"] == "in_out_columns":
            v = str(0 - Decimal(v))  # money out is negative, as in the records
        elif v is not None and field in ("debit", "credit") and self.recipe["sign"]["convention"] == "dr_cr_columns" \
                and out.split(".")[-1] in BALANCE_CONTROLS and field != _positive_column(self.recipe):
            # a ledger balance printed on its other side is negative, as A-01 counts movements (an opening balance
            # in the Credit column of a bank book kept Dr-positive is an overdraft: Tally "By Opening Balance")
            v = str(0 - Decimal(v))
        if cid and keep:
            self.control_cells[name] = cid
        if problem and keep:
            self.flags.append(flag(problem, f"{name}: not proved", _locator(self.inv, row)))
        return v

    def currency_value(self, rec: dict, row: dict, region: dict, target: str, key: str):
        """(value, currency) of a field printed in one of several currency columns: the one column that holds a value,
        exactly as printed. None of them: no value and no currency. More than one: no value, flagged (never picked)."""
        hits = [(col, cur, *self.text(region, row, col)) for col, cur in _currency_columns(region)[target]]
        hits = [(col, cur, text, cid) for col, cur, text, cid in hits if cid and text.strip()]
        for col, cur, text, cid in hits:
            where = key if len(hits) == 1 else f"{key}@{cur}"
            rec["printed"][where], rec["cells"][where] = text, cid
            rec["flags"] += self.cells[cid]["flags"]
            self.span(rec, where, cid, col)
        if len(hits) != 1:
            if hits:
                rec["flags"].append("row_line_mismatch")  # amounts in two currency columns: which one is unknowable
            return None, None
        col, cur, _, cid = hits[0]
        value, problem = self.value(col, cid, region)
        rec["flags"] += [problem] if problem else []
        return value, cur

    def continue_currency(self, rec: dict, row: dict, region: dict, target: str, n: int) -> None:
        """A continuation row's amount, in its currency column, adds to the record only in the record's currency."""
        tmp = {"printed": {}, "cells": {}, "flags": []}
        value, cur = self.currency_value(tmp, row, region, target, f"{target}#{n}")
        rec["printed"].update(tmp["printed"])
        rec["cells"].update(tmp["cells"])
        flags = set(tmp["flags"])
        if cur is not None and rec.get("currency") is None and rec.get(target) is None \
                and "row_line_mismatch" not in rec["flags"]:
            rec["currency"] = cur  # the invoice's first amount is on this row
        if cur is not None and cur != rec.get("currency"):
            flags.add("row_line_mismatch")  # one invoice in two currencies: its total is not provable
            rec[target] = None
        elif value is not None and "row_line_mismatch" not in rec["flags"]:
            rec[target] = str(Decimal(rec.get(target) or "0") + Decimal(value))
        if flags - set(rec["flags"]):
            new = sorted(flags - set(rec["flags"]))
            rec["flags"] = sorted(set(rec["flags"]) | flags)
            self.flags += [flag(code, f"{rec['record_id']}: {code}", rec["locator"], rec["record_id"])
                           for code in new if code in CODES]

    def rates(self, row: dict, region: dict, rule: dict) -> None:
        """Rates printed in a label ("VALUE IN INR (EUR @ 89.35, USD @ 82.65)"): each kept exactly as printed, with
        its cell and the span of its characters, in the control the rule names. Never a rate from outside the file."""
        spec, into = rule["rates"], rule.get("into") or rule["name"]
        if spec.get("from") == "formula":
            self.formula_rates(row, region, rule, spec, into)
            return
        text, cid = self.text(region, row, spec["field"])
        if not cid:
            self.flags.append(flag("no_printed_total", f"{into}: no printed rate", _locator(self.inv, row)))
            return
        control = self.controls.setdefault(into, {})
        to = re.search(spec["to_regex"], text) if spec.get("to_regex") else None
        if to:
            control["to"] = to.group("to")
            self.control_cells[f"{into}.to"] = {"cell": cid, "span": [to.start("to"), to.end("to")]}
        for m in re.finditer(spec["regex"], text):
            cur, printed = m.group("currency"), m.group("rate")
            parsed = money.parse(printed, None)
            if parsed is None or parsed.value is None:
                self.flags.append(flag("unknown_with_money", f"{into}: rate {printed!r} for {cur} not read",
                                       _locator(self.inv, row)))
                continue
            control.setdefault("rates", {})[cur] = str(parsed.value)
            control.setdefault("rates_printed", {})[cur] = printed
            self.control_cells[f"{into}.rates.{cur}"] = {"cell": cid, "span": [m.start("rate"), m.end("rate")]}

    def formula_rates(self, row: dict, region: dict, rule: dict, spec: dict, into: str) -> None:
        """D115, owner-approved 2026-11-19: rates the file holds only inside its own formulas. On the conversion row,
        each currency column's cell must be exactly `=<cell above in the same column>*<number>` (or the number
        first); that number is the rate, kept exactly as written, with its cell and the span of its characters in
        the formula. The target currency is read from the label (`to_regex`) when one is printed, else it is the
        currency the recipe gives the column named by `to_field`. Anything else (another shape, another column,
        a function, a cell on another sheet) gives no rate. The rate is never taken as proved here: A-07 checks
        that each currency's printed total x this rate = the printed converted value, to the paisa."""
        control = self.controls.setdefault(into, {})
        if spec.get("to_regex"):
            text, cid = self.text(region, row, spec.get("field", "description"))
            to = re.search(spec["to_regex"], text) if cid else None
            if to:
                control["to"] = to.group("to")
                self.control_cells[f"{into}.to"] = {"cell": cid, "span": [to.start("to"), to.end("to")]}
        if "to" not in control and spec.get("to_field"):
            col = region["columns"].get(spec["to_field"]) or {}
            if col.get("currency"):
                control["to"] = col["currency"]
        alts = _currency_columns(region).get(spec.get("amount_field", "amount"), [])
        for col, cur in alts:
            if cur == control.get("to"):
                continue
            _, cid = self.text(region, row, col)
            formula = self.cells[cid].get("formula") if cid else None
            m = FORMULA_RATE.match(formula or "")
            here = self.cells[cid]["locator"].get("cell") if cid else None
            ref = m and (m.group("ref1") or m.group("ref2")).replace("$", "")
            same_col = bool(m and here and re.match(r"[A-Z]+", ref).group(0) == re.match(r"[A-Z]+", here).group(0)
                            and int(re.search(r"\d+", ref).group(0)) < int(re.search(r"\d+", here).group(0)))
            if not same_col:
                self.flags.append(flag("no_printed_total", f"{into}: no rate for {cur} in a formula of the form "
                                       "=<total above>*<rate>", _locator(self.inv, row)))
                continue
            group = "rate1" if m.group("rate1") else "rate2"
            printed = m.group(group)
            parsed = money.parse(printed, None)
            if parsed is None or parsed.value is None:
                self.flags.append(flag("unknown_with_money", f"{into}: rate {printed!r} for {cur} not read",
                                       _locator(self.inv, row)))
                continue
            control.setdefault("rates", {})[cur] = str(parsed.value)
            control.setdefault("rates_printed", {})[cur] = printed
            control.setdefault("rates_from_formula", {})[cur] = formula
            self.control_cells[f"{into}.rates.{cur}"] = {"cell": cid, "formula_span": [m.start(group), m.end(group)]}

    def covers(self, sums: str, key_field: str | None, key, region: dict, within: dict | None = None) -> list[str]:
        """The records a total covers, by the recipe's rule (rollup totals are worked out in step 5); with `within`,
        only the records whose fields have those values."""
        if sums == "context" and key_field:
            out = [r for r in self.records if r.get(key_field) == key]
        elif sums == "region":
            out = [r for r in self.records if r["_region"] == region.get("id")]
        elif sums == "all":
            out = list(self.records)
        elif sums == "records_since_previous_total":
            before = max((t["records_before"] for t in self.totals if t["sums"] == sums), default=0)
            out = self.records[before:]
        else:
            return []
        return [r["record_id"] for r in out if all(r.get(f) == v for f, v in (within or {}).items())]

    def own(self, region: dict, row: dict, field: str):
        """A field's value on this row, read as a record reads it (a date as ISO, text tidied); None if not mapped."""
        if field not in region["columns"]:
            return None
        _, cid = self.text(region, row, field)
        return self.value(field, cid, region)[0]

    def total(self, row: dict, region: dict, label: str, cls: str) -> None:
        rule = next((f for f in self.recipe.get("foots", []) if f["total_row_class"] == cls
                     and self.label_hit(f.get("label_regex", ""), label, row)), None)
        if rule is None:
            self.flags.append(flag("no_printed_total", f"{label!r}: the recipe does not say what this total covers",
                                   _locator(self.inv, row)))
        out = {"label": label, "class": cls, "locator": _locator(self.inv, row), "fields": {}, "printed": {},
               "sums": SUMS_ALIAS.get(rule["sums"], rule["sums"]) if rule else None,
               "records_before": len(self.records),
               "covers": self.covers(SUMS_ALIAS.get(rule["sums"], rule["sums"]), rule.get("key"),
                                     self.context.get(rule.get("key")), region) if rule else []}
        if rule and (rule.get("includes_opening") or (self.recipe.get("constants") or {}).get("totals_include_opening")
                     in (True, "yes")):  # a Tally ledger's column totals include the opening balance
            out["includes_opening"] = True
        for field in rule["fields"] if rule else []:
            if field == region.get("wide_field"):
                out["fields"][field] = [v if v is not None else "0" for v in
                                        (self.value(field, c, region)[0] for c in self.wide_cells(region, row))]
                continue
            text, cid = self.text(region, row, field)
            if text.strip():
                out["printed"][field] = text
                out["fields"][field], problem = self.value(field, cid, {**region, "sign": None})
                if problem:
                    self.flags.append(flag(problem, f"{label!r} {field}: not proved", _locator(self.inv, row)))
        self.totals.append(out)
        self.mark_all(row)
        self.skipped.append({"locator": _locator(self.inv, row), "reason": "header"})

    def control_table(self, row: dict, region: dict) -> None:
        """A table of controls (daily balances): one entry per date and amount pair on the row."""
        for pair in region.get("pairs", [{"date": "date", "balance": "balance"}]):
            _, d_cid = self.text(region, row, pair["date"])
            _, b_cid = self.text(region, row, pair["balance"])
            d, _ = self.value("date", d_cid, {"columns": {"date": region["columns"][pair["date"]]}, "dates": {}})
            b, _ = self.value("balance", b_cid, {"columns": {}, "styles": region.get("styles", {})})
            if d and b is not None:
                lst = self.controls.setdefault(region["control"], [])
                lst.append({"date": d, "balance": b})
                self.control_cells[f"{region['control']}.{len(lst) - 1}"] = b_cid
        self.skip(row, "informational", silent=True)

    # ---- coverage ----
    def mark_used(self, region: dict, row: dict, assigned) -> None:
        """A record row's money cells count as used only if a field took them (otherwise coverage flags them)."""
        assigned = set(assigned) | {self.text(region, row, f)[1] for f, spec in region["columns"].items()
                                    if spec.get("output") is False}  # read on purpose, not part of the record
        for c in row["cells"]:
            if c and (c in assigned or self.cells[c]["kind"] != "money"):
                self.used.add(c)

    def mark_all(self, row: dict) -> None:
        self.used.update(c for c in row["cells"] if c)

    def skip(self, row: dict, cls: str, detail: str | None = None, silent: bool = False) -> None:
        self.skipped.append({"locator": _locator(self.inv, row), "reason": SKIP_REASONS.get(cls, cls)})
        self.mark_all(row)
        if cls == "not_a_record" and not silent:
            self.flags.append(flag("not_a_record_line", f"not a record: {detail!r}", _locator(self.inv, row)))

    def text_right_of(self, label_regex: str) -> dict | None:
        """The first filled cell right of the first cell matching the label, in that row (a Tally CSV's "Ledger,<name>":
        the plan names the label, never the name itself, so the plan stays free of party names)."""
        for row in self.inv["rows"]:
            cells = [c for c in row["cells"] if c]
            for k, c in enumerate(cells):
                if re.search(label_regex, _norm(self.cells[c]["printed_text"])):
                    right = next((x for x in cells[k + 1:] if self.cells[x]["printed_text"].strip()), None)
                    return self.cells[right] if right else None
        return None

    def balances_from_running_column(self) -> None:
        """A bank export that prints only a running balance on each line, and no opening or closing balance line of its
        own (owner decision 2026-12-01): closing = the last line's printed balance, at its cell; opening = the first
        line's printed balance minus its amount, exact, marked derived (`_derived`) and flagged. Only when every line
        prints a balance and amount and each balance follows from the one before; otherwise nothing is worked out
        and A-11 shows the missing balances (no plug, N6). A balance printed on its own line always wins."""
        recs = self.records
        need = [k for k in ("opening_balance", "closing_balance") if self.controls.get(k) is None]
        if not need or not recs or any(r.get("balance") is None or r.get("amount") is None
                                       or "balance" not in r.get("cells", {}) for r in recs):
            return
        bal = [Decimal(r["balance"]) for r in recs]
        if any(bal[i] != bal[i - 1] + Decimal(recs[i]["amount"]) for i in range(1, len(recs))):
            return
        derived = {}
        if "closing_balance" in need:
            self.controls["closing_balance"] = recs[-1]["balance"]
            self.control_cells["closing_balance"] = recs[-1]["cells"]["balance"]
        if "opening_balance" in need:
            self.controls["opening_balance"] = str(bal[0] - Decimal(recs[0]["amount"]))
            derived["opening_balance"] = (f"not printed: worked out as the balance printed on the first line "
                                          f"({recs[0]['record_id']}) minus its amount")
            self.controls["_derived"] = derived
        what = " and ".join(need).replace("_", " ")
        self.flags.append(flag("balance_from_running_column",
                               f"the file prints no {what} line: taken from the running balance column (closing = the "
                               f"last line's balance; opening = the first line's balance minus its amount)", None))

    def finish(self) -> dict:
        if self.totals:
            self.controls["printed_totals"] = self.totals
        text_rules = dict(self.recipe.get("controls", {}))
        for name, value in self.recipe.get("constants", {}).items():
            if isinstance(value, dict) and value.get("kind") == "text":
                text_rules[name] = value           # a printed name, found below (an AI plan names it in constants)
            elif name != "totals_include_opening":
                self.controls.setdefault(name, value)
        for name, rule in text_rules.items():
            # a printed name the document states once (an account ledger's name, decision 17): the whole cell, as
            # printed, at its own locator, so the freeze can read it again in the original (G6)
            if rule.get("kind") == "text" and name not in self.controls:
                if rule.get("take") == "right":   # "Ledger,<name>": the first filled cell right of the label's cell
                    cell = self.text_right_of(rule["label_regex"])
                else:
                    cell = next((c for c in self.cells.values() if c["kind"] == "text"
                                 and re.search(rule["label_regex"], _norm(c["printed_text"]))), None)
                if cell is not None:
                    self.controls[name] = {"printed": cell["printed_text"], "locator": cell["locator"]}
                else:
                    self.flags.append(flag("no_printed_total", f"{name}: not printed in the file", None))
        # a balance the document type needs that the file itself never prints (a bank download with only a running
        # balance): recorded, never required, never made up (G-US run 3; check A-11 decides the same way from the file)
        from pg.checks.layer_a import not_printed
        for name in not_printed(self.recipe.get("doc_type", ""), self.controls, self.inv):
            self.flags.append(flag("no_printed_total", f"{name}: not printed in the file", None))
        if len(self.years) == 2 and self.years[0] != self.years[1]:
            self.controls["_period_months"] = [f"{y}-{m:02d}" for m, y in self.years]
        order = self.ctx.get("locale", {}).get("date_order")
        if period := _period(self.recipe, self.inv, order) or _header_period(self.recipe, self.inv, order):
            self.controls["_period"] = period
        if self.blocks:                              # date_blocks month_heading: each month's records (A-05)
            self.controls["_date_blocks"] = [{"block": b, "records": ids} for b, ids in self.blocks.items()]
        if self.recipe.get("voucher_series"):        # numbered per voucher type (A-04)
            self.controls["_voucher_series"] = self.recipe["voucher_series"]
        note = self.recipe.get("scale", {}).get("note_regex")
        if note and not any(re.search(note, _norm(row_text(self.inv, r)), re.I) for r in self.inv["rows"]):
            self.flags.append(flag("scale_uncertain", f"the scale note the plan names ({note}) is not printed in the "
                                                      "file: the scale is not proved", None))
        if self.recipe.get("doc_type") == "bank_statement":
            self.balances_from_running_column()
        if self.control_cells:
            self.controls["_cells"] = self.control_cells
        for r in self.records:
            r.pop("_region", None)
        money_cells = [c for c in self.cells.values() if c["kind"] == "money"]
        unused = [c for c in money_cells if c["id"] not in self.used]
        self.flags += [flag("unknown_with_money", f"{c['printed_text']!r} not used", c["locator"]) for c in unused]
        seen = [r for r in self.regions if "columns_at" in r]
        return _envelope(self.ctx, self.role, self.inv["engine"], self.recipe, "extracted", self.records, self.controls,
                         {"tables_found": len(seen), "tables_assigned": len(seen), "money_tokens": len(money_cells),
                          "money_tokens_assigned": len(money_cells) - len(unused), "skipped": self.skipped}, self.flags)


# ---------- helpers ----------

def _is_zero(v: str) -> bool:
    """A read value that is exactly zero ("0", "0.00", "-0.00")."""
    try:
        return Decimal(v) == 0
    except ArithmeticError:
        return False



# balances carry a side (Dr/Cr); a column total (total_debit, total_credit) is always the column's own positive sum
BALANCE_CONTROLS = {"opening_balance", "closing_balance", "previous_balance", "new_balance"}


ROW_UNITS = [("crores", re.compile(r"\bcr(?:ore)?s?\b|\bcr\.", re.I)),
             ("lakhs", re.compile(r"\blakhs?\b|\blacs?\b|\bl\b", re.I)),
             ("millions", re.compile(r"\bmn\b|\bmillions?\b", re.I)),
             ("thousands", re.compile(r"'?000s?\b|\bthousands?\b|\bk\b", re.I)),
             ("units", re.compile(r"^\W*(?:₹|rs\.?|inr|\$|usd|rupees?|units?|absolute)\W*$", re.I))]


def row_unit(text: str) -> str | None:
    """The scale a row's units cell names ("₹ crore" -> crores), or None when it names none we know."""
    for scale, rx in ROW_UNITS:
        if rx.search(text or ""):
            return scale
    return None


FY_LABEL = re.compile(r"^\s*(?:FY\s*)?(\d{2}|\d{4})(?:\s*[-/–]\s*(\d{2}|\d{4}))?\s*$", re.IGNORECASE)
# a quarter label: "Q1 2023", "Q4 FY24", "Q2-2025", "q3"; the quarter's number is not used (a fiscal Q1 may be any
# months), only that the row is a quarter: its span is the 3 months ending on the row's own period_end
QUARTER_LABEL = re.compile(r"^Q\s*[1-4](?![0-9])", re.IGNORECASE)
QUARTER = "<quarter ending at period_end>"     # placeholder until the row's period_end is read


def quarter_start(period_end: str | None) -> tuple[str | None, str | None]:
    """The first day of the quarter that ends on `period_end` (an ISO date, the last day of a month):
    "2023-03-31" -> "2023-01-01". A row with no period_end, or one that does not end a month, is flagged."""
    if not period_end:
        return None, "date_impossible"
    import calendar
    end = date.fromisoformat(period_end)
    if end.day != calendar.monthrange(end.year, end.month)[1]:
        return None, "date_impossible"
    months = end.year * 12 + end.month - 1 - 2                  # two months before the period_end's month
    start = date(months // 12, months % 12 + 1, 1)
    return (start.isoformat(), None) if dates.in_range(start) else (None, "date_out_of_range")


def fiscal_year(text: str, fy_start: str) -> tuple[date, date] | None:
    """(first day, last day) of the fiscal year a label names, for a client whose year starts on `fy_start` ("MM-01").
    "FY2023-24" / "2023-24" / "2023-2024" end in 2024; "FY24" / "FY2024" alone name the year that ends in 2024."""
    m = FY_LABEL.match(text or "")
    if not m:
        return None
    a, b = m.group(1), m.group(2)
    def full(y: str, ref: int | None = None) -> int:
        if len(y) == 4:
            return int(y)
        return (ref // 100) * 100 + int(y) if ref else 2000 + int(y)
    if b:
        first = full(a)
        end_year = full(b, first)
        if end_year != first + 1:
            return None
    else:
        end_year = full(a)
    month = int(fy_start[:2])
    start = date(end_year - 1, month, 1) if month > 1 else date(end_year, 1, 1)
    nxt = date(start.year + 1, start.month, 1)
    from datetime import timedelta
    return start, nxt - timedelta(days=1)


def _positive_column(recipe: dict) -> str:
    """The column a Debit/Credit ledger's balances count as positive: "credit" when the recipe's
    balance_side_positive control says Cr, else "debit" (A-01's default: movements are debit - credit)."""
    side = (recipe.get("constants") or {}).get("balance_side_positive") \
        or (recipe.get("controls") or {}).get("balance_side_positive")
    side = side.get("value") if isinstance(side, dict) else side
    return "credit" if str(side or "").lower() in ("cr", "credit") else "debit"


def _currency_columns(region: dict) -> dict[str, list[tuple[str, str]]]:
    """field -> [(column, currency)] for the columns that print one field in several currencies ("as")."""
    out: dict[str, list[tuple[str, str]]] = {}
    for col, spec in region["columns"].items():
        if spec.get("as"):
            out.setdefault(spec["as"], []).append((col, spec["currency"]))
    return out


def _record_constants(recipe: dict) -> dict[str, str]:
    """`constants` that name a text field of the document type's records (a statement's `statement`): the value of
    that field on every record that has none from its region or a heading. The grammar already counts constants as
    filling a field (grammar.check_recipe), so the reader must give it; otherwise every line read "statement None"
    and reader B's plan was refused twice (J-2026-844864, 2026-12-10). Money fields and printed-name rules
    ({"kind": "text"}) stay controls only."""
    from pg.freeze.store import FIELDS
    text_fields = {n for n, kind in FIELDS.get(recipe.get("doc_type") or "", []) if kind != "M"}
    return {k: v for k, v in (recipe.get("constants") or {}).items() if k in text_fields and isinstance(v, str)}


def _explode_money_field(doc_type: str | None) -> str:
    """The field an exploded wide column's figure is read into: the document type's one money field when that is not
    `amount` (financial_statements and government_tables `value`, profit_and_loss `total`), else `amount` (an
    ageing's buckets). Read as `amount`, a quarterly P&L's lines were locked with no value at step 6
    (J-2026-844864, 2026-12-10)."""
    from pg.freeze.store import FIELDS
    money = [n for n, kind in FIELDS.get(doc_type or "", []) if kind == "M"]
    return money[0] if len(money) == 1 and money[0] != "amount" else "amount"


def _line_fields(region: dict) -> list[str]:
    """The region's invoice-line fields, in recipe order (empty when records have no lines)."""
    return [f for f, spec in region["columns"].items() if spec.get("line")]


def _regions(recipe: dict) -> list[dict]:
    """The recipe's regions; a recipe without its own regions is one region (its header + top-level columns)."""
    regions = [dict(r) for r in recipe.get("regions", [])] or [{}]
    for r in regions:
        r.setdefault("columns", recipe["columns"])
        r.setdefault("header_row_regex", recipe.get("format_fingerprint", {}).get("header_regex"))
    return regions


def _pdf_slots(region: dict, inv: dict, row: dict, flags: list, cuts: dict | None = None) -> list:
    """A PDF row's cells placed into the recipe's columns. Recipe A gives x ranges ("x": ["x0", "x1"]): a cell
    belongs where its centre falls. Recipe B names the headers: a cell belongs to the header it overlaps most.
    A footnote marker is not data; a cell that fits no column is left out (and so counts as unused money).
    A cell whose characters fall into several x ranges, each in one unbroken run, is shared: each of those columns
    takes its own characters (kept in `cuts` as (cell, column) -> (start, end) of the printed text)."""
    box = lambda cid: [Decimal(v) for v in inv["cells"][cid]["locator"]["bbox"]]
    specs = list(region["columns"].items())
    if "spans" not in region:
        region["spans"] = {}
        for f, spec in specs:
            col = spec["col"]
            if "x" in col:
                region["spans"][f] = (Decimal(col["x"][0]), Decimal(col["x"][1]))
            else:
                hits = [c for c in region["header_cells"]
                        if re.search(col["header_regex"], _norm(inv["cells"][c]["printed_text"]), re.I)]
                if len(hits) < int(col.get("nth", 1)):
                    raise ValueError(f"column {f!r}: header pattern matched {len(hits)} cells")
                b = box(hits[int(col.get("nth", 1)) - 1])
                region["spans"][f] = (b[0], b[2])
    spans = region["spans"]
    out = [""] * len(specs)
    for cid in row["cells"]:
        if not cid or inv["cells"][cid]["kind"] == "marker":
            continue
        shared = _shared_cell(inv["cells"][cid], specs, spans) if cuts is not None else None
        if shared:
            for i, (a, b) in shared:
                if out[i]:
                    flags.append(flag("row_line_mismatch", f"two cells in column {specs[i][0]!r}",
                                      inv["cells"][cid]["locator"]))
                    continue
                out[i], cuts[(cid, specs[i][0])] = cid, (a, b)
            continue
        x0, _, x1, _ = box(cid)
        mid = (x0 + x1) / 2
        i = next((k for k, (f, spec) in enumerate(specs) if "x" in spec["col"] and spans[f][0] <= mid < spans[f][1]), None)
        if i is None:  # not inside an x range: the header it overlaps most
            overlap = [min(x1, spans[f][1]) - max(x0, spans[f][0]) if "x" not in spec["col"] else Decimal(-1) for f, spec in specs]
            best = max(overlap)
            i = overlap.index(best) if best > 0 and overlap.count(best) == 1 else None
        if i is None:
            continue
        if out[i]:
            flags.append(flag("row_line_mismatch", f"two cells in column {specs[i][0]!r}", inv["cells"][cid]["locator"]))
            continue
        out[i] = cid
    return out


def _shared_cell(cell: dict, specs: list, spans: dict) -> list[tuple[int, tuple[int, int]]] | None:
    """[(column index, (start, end))] when the cell's printed characters fall into two or more of the plan's x
    ranges, by each character's centre, each column's characters in one unbroken run, left to right; else None.
    Never a guess: a character outside every x range, or a column whose characters are broken by another
    column's, leaves the cell whole (placed by its centre, as before). An amount is never cut: a cell that is an
    amount, or a cut that would fall inside an amount printed in the cell, leaves the cell whole too."""
    glyphs, text = cell.get("glyphs"), cell["printed_text"]
    if not glyphs or len(glyphs) != len(text) or cell.get("kind") == "money":
        return None
    order: list[int] = []
    runs: dict[int, list[int]] = {}
    for k, ch in enumerate(text):
        if ch.isspace():
            continue
        mid = (Decimal(glyphs[k][0]) + Decimal(glyphs[k][1])) / 2
        i = next((n for n, (f, spec) in enumerate(specs) if "x" in spec["col"] and spans[f][0] <= mid < spans[f][1]),
                 None)
        if i is None:
            return None
        if not order or order[-1] != i:
            if i in runs:
                return None
            order.append(i)
            runs[i] = []
        runs[i].append(k)
    if len(order) < 2:
        return None
    cuts = [(i, (runs[i][0], runs[i][-1] + 1)) for i in order]
    for m in AMOUNT_IN_CELL.finditer(text):
        if any(m.start() < a < m.end() for _, (a, _) in cuts):
            return None
    return cuts


def column_number(col) -> int:
    """A column position: a number (1 = first), or a spreadsheet's column letters ("A" = 1, "S" = 19, "AA" = 27),
    as a person (or an AI writing a reading plan) names the columns of a sheet. J-2026-AFE04F's plan said "D" and the
    reader stopped with a TypeError on every engine pass."""
    if isinstance(col, str):
        n = 0
        for ch in col.strip().upper():
            n = n * 26 + ord(ch) - 64
        return n
    return col


def _header_hit(rx: str, inv: dict, row: dict, text: str) -> bool:
    """A header pattern matches the row's cells joined by commas (row_text) or by single spaces, as a person (or an
    AI writing a reading plan) reads a spreadsheet header. J-2026-AFE04F: an exact header written space-separated
    never matched the comma-joined row, so the plan failed twice with "header row is not in this file"."""
    if re.search(rx, text):
        return True
    return re.search(rx, " ".join(_norm(inv["cells"][c]["printed_text"]) for c in row["cells"] if c)) is not None


def _right_of(inv: dict, row: dict, label_regex: str) -> str | None:
    """The amount printed for a label: the last of the numbers between the label and the next label (a summary row
    can hold several label/amount pairs, and a count column before the amount)."""
    cells = [c for c in row["cells"] if c]
    for k, c in enumerate(cells):
        if re.search(label_regex, _norm(inv["cells"][c]["printed_text"])):
            found = None
            for x in cells[k + 1:]:
                if inv["cells"][x]["kind"] != "money":
                    break
                found = x
            return found
    return None


REGION_KEY, ROW_KIND_KEY = "__region__", "__row_kind__"   # set on a row's fields for region / row_kind conditions
ABOVE_KEY = "__above__"   # the printed fields of the record a continuation row would join (same_as_above)
# the spec's names for what a total covers, as the reader and step 5 know them (batch 3: they covered nothing)
SUMS_ALIAS = {"records_in_region": "region", "subtotals_since_previous_total": "rollup"}


def _col_number(letters: str) -> int:
    n = 0
    for ch in letters.upper():
        n = n * 26 + ord(ch) - 64
    return n


def _cell_ref(ref: str) -> tuple[int, int]:
    m = re.fullmatch(r"([A-Z]{1,3})(\d{1,7})", ref)
    return _col_number(m.group(1)), int(m.group(2))


def _cut(line: str, chars: tuple[int, int]) -> tuple[str, int]:
    """Characters a-b (1-based, inclusive) of a fixed-width line, without their padding, and where they start."""
    seg = line[chars[0] - 1:chars[1]]
    text = seg.strip()
    return text, chars[0] - 1 + (seg.find(text) if text else 0)


AMOUNT_IN_TEXT =r"(\(?[-−]?[₹$]?\s?\d[\d,]*\.\d{2}\)?(?:\s?(?:Dr|Cr)\b)?)"   # an amount inside a sentence


def _month_of(text: str) -> str | None:
    """'April 2024', 'Apr-24', "Apr'24", '04/2024' -> '2024-04'; anything else -> None (never guessed)."""
    t = _norm(text)
    m = re.fullmatch(r"([A-Za-z]{3,9})\.?[\s\-']*(\d{4}|\d{2})", t)
    if m and m.group(1)[:3].lower() in MONTHS:
        y = int(m.group(2))
        return f"{y if y > 99 else 2000 + y}-{MONTHS[m.group(1)[:3].lower()]:02d}"
    m = re.fullmatch(r"(\d{1,2})[/\-.](\d{4})", t)
    if m and 1 <= int(m.group(1)) <= 12:
        return f"{m.group(2)}-{int(m.group(1)):02d}"
    return None


def _word_source_excluded(recipe: dict, inv: dict, row: dict, text: str) -> str | None:
    """word.paragraph_sources (docx): table rows are read when `tables` is true; a paragraph only when one of
    `paragraphs_regex` matches it; text boxes are read ("include"), not read ("skip"), or read unless the same text
    is printed elsewhere ("dedupe"). The reason a row is not read, or None."""
    rules = (recipe.get("word") or {}).get("paragraph_sources")
    if not rules or _family(inv["format"]) != "docx":
        return None
    path = next((inv["cells"][c]["locator"].get("path", "") for c in row["cells"] if c), "")
    if path.startswith("txbx"):
        mode = rules.get("text_boxes", "dedupe")
        if mode == "skip":
            return "informational_table"
        if mode == "dedupe" and any(row_text(inv, r) == text for r in inv["rows"] if r is not row):
            return "informational_table"
        return None
    if re.search(r"(?:^|/)tbl\d+", path):
        return None if rules.get("tables", True) else "informational_table"
    return None if any(re.search(rx, _norm(text)) for rx in rules.get("paragraphs_regex", [])) \
        else "informational_table"


def _in_where(where: dict | None, inv: dict, row: dict) -> bool:
    """Whether a row lies in the place a region's `where` names: a sheet (and a range of its rows), a Word table by
    its index, or pages. No `where` = anywhere. Columns of a range are not cut: a region reads its own columns."""
    if not where:
        return True
    if "sheet" in row:               # a sheet and its rows mean something only for a spreadsheet's rows
        if "sheet" in where and (row["sheet"] or "").casefold() != where["sheet"].casefold():
            return False
        if re.fullmatch(r"[A-Z]{1,3}\d{1,7}:[A-Z]{1,3}\d{1,7}", where.get("range") or ""):
            first, last = where["range"].split(":")
            if not _cell_ref(first)[1] <= row["line"] <= _cell_ref(last)[1]:
                return False
    if "table_index" in where:
        path = next((inv["cells"][c]["locator"].get("path", "") for c in row["cells"] if c), "")
        m = re.match(r"tbl(\d+)/", path)
        # a CSV or text file is one table with no table path: table 0 is the whole file (J-2026-EDC79F: a plan
        # naming "the first table" found no header in a CSV and failed with "header row is not in this file")
        if m is None and where["table_index"] == 0 and "tbl" not in path:
            pass
        elif m is None or int(m.group(1)) != where["table_index"]:
            return False
    if "pages" in where and where["pages"] != "all" and "page" in row:
        pages = where["pages"]
        if isinstance(pages, str):
            lo, hi = (int(x) for x in pages.split("-"))
            pages = range(lo, hi + 1)
        if row["page"] not in pages:
            return False
    if "after_regex" in where or "before_regex" in where:
        # recipe.v1 `where`: only the rows after the first row matching after_regex and before the first row (after
        # that) matching before_regex, e.g. a ledger's table up to its "Closing Balance" line
        key = (id(inv), where.get("after_regex"), where.get("before_regex"))
        if key not in _BOUNDS:
            _BOUNDS.clear() if len(_BOUNDS) > 64 else None
            _BOUNDS[key] = _where_bounds(where, inv)
        start, end = _BOUNDS[key]
        i = _row_index(inv).get(id(row), -1)
        if not start < i < end:
            return False
    return True


_ROW_INDEX: dict[int, tuple[object, dict[int, int]]] = {}
_BOUNDS: dict[tuple, tuple[int, int]] = {}    # per inventory being read; cleared with the row index below


def _row_index(inv: dict) -> dict[int, int]:
    """Each row's position in the inventory (kept for the inventory being read)."""
    hit = _ROW_INDEX.get(id(inv))
    if hit is None or hit[0] is not inv:
        hit = (inv, {id(r): i for i, r in enumerate(inv["rows"])})
        _ROW_INDEX.clear()
        _BOUNDS.clear()                 # a new inventory: an old id() may be reused, so its bounds go too
        _ROW_INDEX[id(inv)] = hit
    return hit[1]


def _where_bounds(where: dict, inv: dict) -> tuple[int, int]:
    """(last excluded row before, first excluded row after) for a where's after_regex / before_regex."""
    texts = [_norm(row_text(inv, r)) for r in inv["rows"]]
    start = -1
    if where.get("after_regex"):
        start = next((i for i, t in enumerate(texts) if re.search(where["after_regex"], t)), len(texts))
    end = len(texts)
    if where.get("before_regex"):
        end = next((i for i, t in enumerate(texts) if i > start and re.search(where["before_regex"], t)), len(texts))
    return start, end


def _years(recipe: dict, inv: dict, date_order: str | None = None) -> list[tuple[int, int]]:
    """(month, year) of the statement period's start and end, read from the row the recipe points to."""
    found = _period_row_dates(recipe, inv, date_order)
    return [(found[0].month, found[0].year), (found[-1].month, found[-1].year)] if found else []


_PERIOD_DATES = [   # (pattern, how to build the date from its groups)
    (r"\b([A-Za-z]{3,9})\.? (\d{1,2}),?\s*(\d{4})\b", "mdy_word"),        # April 1, 2024 / Apr. 1 2024
    (r"\b(\d{1,2})[ \-]([A-Za-z]{3,9})\.?[ \-,]+(\d{4})\b", "dmy_word"),  # 1 April 2024 / 01-Apr-2024
    (r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})\b", "numeric"),           # 01/04/2024 (order from the locale)
]


def _period_row_dates(recipe: dict, inv: dict, date_order: str | None) -> list[date]:
    """The dates printed on the plan's period row (`year.from_row_regex`), in the order printed. Numeric dates are
    read in the client's date order (DD/MM/YYYY for India, MM/DD/YYYY for the US: batch 3, an Indian period line
    "01/04/2024 to 31/03/2025" was read as US dates); an impossible date is left out, never guessed."""
    rule = recipe.get("year")
    for row in inv["rows"] if rule else []:
        text = " ".join(_norm(inv["cells"][c]["printed_text"]) for c in row["cells"] if c)
        if not re.search(rule["from_row_regex"], text):
            continue
        hits = []
        for pattern, how in _PERIOD_DATES:
            for m in re.finditer(pattern, text):
                a, b, y = m.groups()
                try:
                    if how == "mdy_word" and a[:3].lower() in MONTHS:
                        d = date(int(y), MONTHS[a[:3].lower()], int(b))
                    elif how == "dmy_word" and b[:3].lower() in MONTHS:
                        d = date(int(y), MONTHS[b[:3].lower()], int(a))
                    elif how == "numeric":
                        d = date(int(y), int(b), int(a)) if date_order == "DMY" else date(int(y), int(a), int(b))
                    else:
                        continue
                except ValueError:
                    continue
                if not any(s <= m.start() < e for s, e, _ in hits):
                    hits.append((m.start(), m.end(), d))
        if hits:
            return [d for _, _, d in sorted(hits)]
    return []


def _header_period(recipe: dict, inv: dict, date_order: str | None) -> list[str]:
    """date_blocks statement_period_header / page_header: the first row whose text matches the plan's regex gives
    the period from its two groups (start, end), read in the client's date order; else none."""
    blocks = recipe.get("date_blocks") or {}
    if blocks.get("pattern") not in ("statement_period_header", "page_header") or not blocks.get("regex"):
        return []
    for row in inv["rows"]:
        m = re.search(blocks["regex"], _norm(row_text(inv, row)))
        if m and len(m.groups()) >= 2:
            got = [dates.infer_column([g.strip(" ,")], date_order)["parsed"][0] for g in m.groups()[:2]]
            if all(got) and got[0] <= got[1]:
                return [got[0].isoformat(), got[1].isoformat()]
    return []


def _period(recipe: dict, inv: dict, date_order: str | None = None) -> list[str]:
    """The statement period [first day, last day] when the period row prints both ("December 15, 2023 through
    January 16, 2024", "April 23 - May 22, 2024", "12/15/2023 - 01/16/2024", "01/04/2024 to 31/03/2025" in DD/MM
    order, "01-Apr-2024 to 31-Mar-2025"); otherwise none."""
    rule = recipe.get("year")
    for row in inv["rows"] if rule else []:
        text = " ".join(_norm(inv["cells"][c]["printed_text"]) for c in row["cells"] if c)
        if not re.search(rule["from_row_regex"], text):
            continue
        m = re.search(r"\b([A-Za-z]{3,9})\.? (\d{1,2}) ?[-–] ?([A-Za-z]{3,9})\.? (\d{1,2}),?\s*(\d{4})\b", text)
        if m and m.group(1)[:3].lower() in MONTHS and m.group(3)[:3].lower() in MONTHS:
            m1, m2, y = MONTHS[m.group(1)[:3].lower()], MONTHS[m.group(3)[:3].lower()], int(m.group(5))
            found = [date(y - (m1 > m2), m1, int(m.group(2))), date(y, m2, int(m.group(4)))]
        else:
            found = _period_row_dates(recipe, inv, date_order)
        return [found[0].isoformat(), found[-1].isoformat()] if len(found) >= 2 and found[0] <= found[-1] else []
    return []


def _family(fmt: str) -> str:
    """The recipe grammar a format uses: a legacy .xls is read into the Excel family, a legacy .doc (read directly,
    never converted) into the Word family; their cells keep their own locator kind."""
    return {"tsv": "csv", "txt": "csv", "xlsm": "xlsx", "xls": "xlsx", "xlsb": "xlsx", "doc": "docx"}.get(fmt, fmt)


def _norm(text: str) -> str:
    """Text as a person reads it: ligatures and full-width forms folded (NFKC), spaces tidied."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text or "")).strip()


def _when(expr, fields: dict[str, str], text: str) -> bool:
    """A row condition: "default", {"<field>_regex"}, {"row_text_regex"}, {"field", "op"}, all/any/not."""
    if expr == "default":
        return True
    if "all" in expr:
        return all(_when(e, fields, text) for e in expr["all"])
    if "any" in expr:
        return any(_when(e, fields, text) for e in expr["any"])
    if "not" in expr:
        return not _when(expr["not"], fields, text)
    if "field" in expr:
        value = _norm(fields.get(expr["field"], ""))
        op = expr["op"]
        if op == "is_money":         # the field's text reads as an amount (batch 3: this raised a KeyError)
            parsed = money.parse(value, None) if value else None
            return parsed is not None and parsed.value is not None
        if op == "is_date":
            return bool(value) and dates.infer_column([value])["parsed"][0] is not None
        if op == "same_as_above":    # continuation only: the same printed value as the record the row would join
            return bool(value) and value == _norm((fields.get(ABOVE_KEY) or {}).get(expr["field"]) or "")
        return {"empty": value == "", "nonempty": value != "", "eq": value == expr.get("value"),
                "ne": value != expr.get("value")}[op]
    if "region" in expr:             # batch 3: these never matched
        return fields.get(REGION_KEY) == expr["region"]
    if "row_kind" in expr:
        return fields.get(ROW_KIND_KEY) == expr["row_kind"]
    key, rx = next(iter(expr.items()))
    source = text if key == "row_text_regex" else fields.get(key.removesuffix("_regex"), "")
    return re.search(rx, _norm(source)) is not None


def _locator(inv: dict, row: dict) -> dict:
    first = next((c for c in row["cells"] if c), None)
    loc = {"kind": _family(inv["format"]), **{k: row[k] for k in ("page", "sheet", "part") if k in row},
           "line": row["line"], "field": next((i + 1 for i, c in enumerate(row["cells"]) if c), 1)}
    if first and "cell" in inv["cells"][first]["locator"]:
        loc["cell"] = inv["cells"][first]["locator"]["cell"]
    if first and "path" in inv["cells"][first]["locator"]:
        loc["path"] = inv["cells"][first]["locator"]["path"]
    return loc


def _envelope(ctx, role, engine, recipe, status, records, controls, coverage, flags) -> dict:
    name, _, version = engine.partition("@")
    return {
        "schema": "pg.extraction.v1", "job_id": ctx["job_id"], "file_id": ctx["file_id"],
        "file_sha256": ctx["file_sha256"], "doc": ctx["doc"], "status": status,
        "doc_type": recipe["doc_type"] if recipe else None, "currency": ctx["currency"], "minor_per_major": 100,
        "scale_printed": recipe.get("scale", {}).get("default", "units") if recipe else "units",
        "locale_used": ctx["locale"],
        "reader": {"role": role, "route": "cells", "engine": name, "engine_version": version or "-",
                   "recipe": f"{recipe['recipe_id']}@{recipe['version']}" if recipe else None,
                   "session_ref": None, "model_self_report": None},
        "records": records, "controls": controls, "coverage": coverage, "flags": flags,
    }


def cannot_extract(ctx: dict, role: str, reason: str, engine: str = "none@-", recipe: dict | None = None,
                   code: str = "excluded_row") -> dict:
    """The honest answer when a file cannot be read reliably: no records, and why (04 §6.1)."""
    coverage = {"tables_found": 0, "tables_assigned": 0, "money_tokens": 0, "money_tokens_assigned": 0, "skipped": []}
    return _envelope(ctx, role, engine, recipe, "cannot_extract", [], {}, coverage,
                     [{"code": code, "detail": reason}])
