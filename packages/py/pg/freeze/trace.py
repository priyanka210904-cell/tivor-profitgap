"""The step-6 tester and gate: 20 random frozen records traced back to the original files (04 step 6, R-035).

The tester is a fresh AI session working from the ORIGINAL file view (page image or cell view), never the
frozen Parquet. It gets each sampled record's date, amount and reference, and reports where it found it.
For a doc type of 04 §6.3 these are its first date field, its first money field with printed characters and
its first text field (bank: date, amount, description; sales: date, amount, invoice_no); a type with no date
(a trial balance) is traced by amount and reference.
Code then reads the original at that locator and checks the printed values, and checks each file's
printed totals against the frozen totals.

No MCP server exists yet, so `standin_tester` plays the AI session by searching the stored originals: CSV lines,
and the printed lines of PDF, Word and Excel files through engine A's cell inventory (`pg.reread`, 2026-10-28).
"""

from __future__ import annotations

import hashlib
import random
from decimal import Decimal
from pathlib import Path

from pg import inventories
from pg import reread as engine_a
from pg.core.decimal_ctx import D, fixed
from pg.freeze.locator import all_parts_printed, csv_cells, csv_lines
from pg.freeze.store import (FIELDS, IN_OUT, _printed_money, inventory_ids_of, load_manifest, locator_of, printed_of,
                             printed_parts, read_records)


RECHECKED = {"bank_statement", "sales_register", "purchase_register", "trial_balance", "account_ledger",
             "lender_statement"}


def sample_ids(store_dir: Path, job_id: str, size: int) -> list[str]:
    """Seeded by the job id, so a re-run picks the same records (04 P6-2)."""
    ids = sorted(r["record_id"] for f in load_manifest(store_dir)["files"]
                 for r in read_records(store_dir / "records" / f"{f['file_id']}.parquet"))
    rng = random.Random(int(hashlib.sha256(job_id.encode()).hexdigest(), 16))
    return sorted(rng.sample(ids, min(size, len(ids))))


def _rows(store_dir: Path) -> dict[str, dict]:
    out = {}
    for f in load_manifest(store_dir)["files"]:
        for r in read_records(store_dir / "records" / f"{f['file_id']}.parquet"):
            out[r["record_id"]] = r
    return out


def _doc_types(store_dir: Path) -> dict[str, str]:
    return {f["file_id"]: f["doc_type"] for f in load_manifest(store_dir)["files"]}


def traced_values(row: dict, doc_type: str) -> dict[str, str | None]:
    """The printed date, amount and reference a record is traced by (see the module note)."""
    p, fields = printed_of(row), FIELDS[doc_type]
    date_f = next((n for n, k in fields if k == "D"), None)
    amount_f = next((n for n, k in fields if k == "M" and _printed_money(p, n)), None)
    ref_f = next((n for n, k in fields if k == "S" and p.get(n)), None)
    return {"date": p.get(date_f) if date_f else None, "amount": _printed_money(p, amount_f) if amount_f else None,
            "reference": p.get(ref_f) if ref_f else None}


def line_parts(row: dict, doc_type: str) -> list[str]:
    """The printed parts of the amount a record is traced by, when they are not simply on the record's own line: an
    amount printed over several lines, or only on a later line. Otherwise empty."""
    p = printed_of(row)
    name = next((n for n, k in FIELDS[doc_type] if k == "M" and _printed_money(p, n)), None)
    parts = printed_parts(p, name) if name else []
    return parts if len(parts) > 1 or not any(p.get(n) in parts for n in (name, *IN_OUT)) else []


def task_inputs(store_dir: Path, ids: list[str], originals: dict[str, Path] | None = None) -> list[dict]:
    """What the tester is served: per record, the printed date, amount and reference (no frozen locator), and for a
    PDF, Word or Excel original the source slice where the record is (freeze_test@v1 [3]: "the source slices for
    each"): the printed line read from the ORIGINAL, never from the frozen Parquet."""
    rows, types = _rows(store_dir), _doc_types(store_dir)
    out = []
    for rid in ids:
        row = rows[rid]
        item = {"record_id": rid, "file_id": row["file_id"], **traced_values(row, types[row["file_id"]])}
        if parts := line_parts(row, types[row["file_id"]]):
            item["amount_lines"] = parts
        loc = locator_of(row)
        if originals is not None and loc.get("kind") != "csv":
            cells = _record_cells(originals.get(row["file_id"]), rows, rid)
            item["slice"] = {"place": {k: v for k, v in loc.items() if k in ("kind", "line", *PLACE)},
                             "cells": cells or []}
        out.append(item)
    return out


def _record_cells(path: Path | None, rows: dict[str, dict], rid: str) -> list[str] | None:
    """Every cell printed on a record's own line and its continuation lines (up to the next record of the same file
    and place, at most 20 lines): a multi-row invoice's amount may be printed only on its last line (2026-11-18)."""
    row, loc = rows[rid], locator_of(rows[rid])
    first = _printed_line(path, loc)
    if loc.get("kind") == "csv" or not isinstance(loc.get("line"), int):
        return first
    place = {k: loc.get(k) for k in PLACE}
    later = [locator_of(r)["line"] for r in rows.values()
             if r["file_id"] == row["file_id"] and isinstance(locator_of(r).get("line"), int)
             and {k: locator_of(r).get(k) for k in PLACE} == place and locator_of(r)["line"] > loc["line"]]
    end = min(min(later, default=loc["line"] + 21), loc["line"] + 21)
    cells = list(first or [])
    for n in range(loc["line"] + 1, end):
        cells += _printed_line(path, {**loc, "line": n}) or []
    return cells or None


def _csv_lines(path: Path) -> list[list[str]]:
    return csv_lines(path.read_bytes(), path.name)


PLACE = ("page", "sheet", "part")     # where a PDF, Word or Excel line sits; with `line` it names one printed line
_INVENTORIES: dict[tuple[str, str], dict | None] = {}


def _inventory(path: Path | None) -> dict | None:
    """Engine A's cell inventory of an original: step 4's stored one beside it (any format, pg.inventories), else
    built again for a PDF, Word or Excel original (None for CSV, another format, or no file)."""
    if path is not None and (stored := inventories.read_sidecar(path)) is not None:
        return stored
    fmt = engine_a.FORMATS.get(path.suffix.lower()) if path is not None else None
    if fmt is None or not path.is_file():
        return None
    data = path.read_bytes()
    key = (str(path), hashlib.sha256(data).hexdigest())
    if key not in _INVENTORIES:
        _INVENTORIES[key] = engine_a.inventory(data, fmt, key[1])
    return _INVENTORIES[key]


def _line_key(locator: dict) -> tuple:
    return (locator.get("kind"),) + tuple(locator.get(k) for k in PLACE) + (locator.get("line"),)


def _printed_line(path: Path | None, locator: dict) -> list[str] | None:
    """Every cell printed on the line a locator names: a CSV line, or a PDF, Word or Excel line of the inventory."""
    inv = _inventory(path)
    if locator.get("kind") == "csv" and inv is None:
        lines = _csv_lines(path)
        return lines[locator["line"] - 1] if 1 <= locator["line"] <= len(lines) else None
    if inv is None:
        return None
    want = _line_key(locator)
    return [c["printed_text"] for c in sorted(inv["cells"].values(), key=lambda c: c["locator"].get("field") or 0)
            if _line_key(c["locator"]) == want] or None


def _own_cells(path: Path, row: dict) -> list[str]:
    """The printed characters of a record's own cells in the original, on every line it spans."""
    inv = _inventory(path)
    texts = csv_cells(_csv_lines(path)) if inv is None else {k: c["printed_text"] for k, c in inv["cells"].items()}
    return [texts[i] for i in inventory_ids_of(row) if i in texts]


def _ledger_rechecks(f: dict, recs: list[dict], original: Path | None) -> list[str]:
    """An account ledger's printed controls (04 §6.3), re-checked from the frozen records: the printed name is in the
    original at its locator (owner rule 2026-10-16); the voucher lines (not the parts of a composite voucher) add up to
    the printed total debit and credit; opening plus the lines on the printed side reaches the printed closing; and a
    composite "(as per details)" voucher equals the sum of its parts (04 A-14)."""
    c, problems = f["controls"], []
    name = c.get("ledger_name") or {}
    seen = _reread(original, name.get("locator"))
    if seen != name.get("printed"):
        problems.append(f"the printed ledger_name {name.get('printed')!r} is not in the original at its locator "
                        f"(found {seen!r})")
    zero = Decimal(0)
    lines = [r for r in recs if not r["parent_record_id"]]
    dr = sum((r["debit"] or zero for r in lines), zero)
    cr = sum((r["credit"] or zero for r in lines), zero)
    footed = {"debit": dr, "credit": cr}
    printed = [t for t in c.get("printed_totals") or [] if isinstance(t, dict)]
    if any(t.get("includes_opening") for t in printed) and "opening_balance" in c:
        # a Tally ledger prints its opening balance in its own column and adds it into that column's total; the
        # reader marks such a total `includes_opening` (recipe constant totals_include_opening) and layer A-03 foots
        # it the same way (pg/checks/layer_a.py): a negative opening (a Cr balance) sits in Credit
        opening = D(c["opening_balance"])
        footed["credit" if opening < 0 else "debit"] += abs(opening)
    for side, total in footed.items():
        if f"total_{side}" in c and fixed(total, 2) != fixed(D(c[f"total_{side}"]), 2):
            problems.append(f"the {side} lines do not add up to the printed total_{side}")
    if "opening_balance" in c and "closing_balance" in c:
        sign = Decimal(1) if c.get("balance_side_positive") == "Dr" else Decimal(-1)
        if fixed(D(c["opening_balance"]) + sign * (dr - cr), 2) != fixed(D(c["closing_balance"]), 2):
            problems.append("opening balance plus the lines does not reach the printed closing balance")
    for parent in (r for r in recs if r["is_composite"]):
        parts = [r for r in recs if r["parent_record_id"] == parent["record_id"]]
        for side in ("debit", "credit"):
            if (parent[side] or zero) != sum((r[side] or zero for r in parts), zero):
                problems.append(f"composite (as per details) voucher {parent['record_id']} does not equal its parts")
                break
    return problems


def _reread(path: Path | None, locator: dict | None) -> str | None:
    """The characters at a locator in an original file (CSV field, or the one PDF, Word or Excel cell there); None
    when it cannot be read."""
    if path is None or not path.is_file() or not isinstance(locator, dict):
        return None
    inv = _inventory(path)
    if locator.get("kind") != "csv" or inv is not None:      # a CSV with step 4's stored inventory reads its cell
        hits = [c["printed_text"] for c in (inv or {"cells": {}})["cells"].values()
                if all(c["locator"].get(k) == v for k, v in locator.items())]
        if len(hits) == 1 or locator.get("kind") != "csv":
            return hits[0] if len(hits) == 1 else None
        if hits:
            return None
        # no printed cell there: an empty CSV field (the inventory lists only non-empty cells) reads as before
    lines = _csv_lines(path)
    line, field = locator.get("line"), locator.get("field")
    if not isinstance(line, int) or not isinstance(field, int) or not (1 <= line <= len(lines)) \
            or not (1 <= field <= len(lines[line - 1])):
        return None
    return lines[line - 1][field - 1]


def standin_tester(inputs: list[dict], originals: dict[str, Path]) -> dict:
    """Stand-in for the AI tester: find each record in the original by date, amount and reference."""
    found = []
    for item in inputs:
        path = originals[item["file_id"]]
        # an amount printed over several lines is on no single line: the gate checks its parts in the original
        wanted = [item[k] for k in ("date", "amount", "reference")
                  if item[k] is not None and not (k == "amount" and item.get("amount_lines"))]
        hit = None
        inv = _inventory(path)
        if "slice" in item:          # the served source slice: the record is confirmed there, or not found
            if wanted and all(w in item["slice"]["cells"] for w in wanted):
                hit = dict(item["slice"]["place"])
        elif inv is None:
            for n, cells in enumerate(_csv_lines(path), start=1):
                if wanted and all(w in cells for w in wanted):
                    hit = {"kind": "csv", "line": n, "field": cells.index(wanted[0] if item.get("amount_lines") else item["amount"]) + 1}
                    break
        else:
            lines: dict[tuple, list[dict]] = {}
            for c in inv["cells"].values():
                lines.setdefault(_line_key(c["locator"]), []).append(c)
            for key in sorted(lines, key=str):
                texts = [c["printed_text"] for c in lines[key]]
                if wanted and all(w in texts for w in wanted):
                    first = min(lines[key], key=lambda c: c["locator"].get("field") or 0)["locator"]
                    hit = {k: v for k, v in first.items() if k in ("kind", "line", *PLACE)}
                    break
        found.append({"record_id": item["record_id"], "locator": hit})
    return {"traced": found, "verdict": "pass" if all(f["locator"] for f in found) else "fail",
            "basis": "Searched the original file for each record's date, amount and reference.",
            "model_self_report": "standin-code", "canaries_seen": []}


def gate(store_dir: Path, submission: dict, originals: dict[str, Path], ids: list[str]) -> dict:
    """Gate G6: every sampled record found in the original at the frozen locator with the same printed
    values, and each file's printed totals equal the frozen totals. Pure function of stored evidence."""
    rows, types = _rows(store_dir), _doc_types(store_dir)
    problems = []
    traced = {t["record_id"]: t["locator"] for t in submission["traced"]}
    if sorted(traced) != sorted(ids):
        problems.append("the tester did not trace exactly the sampled records")
    for rid in ids:
        loc = traced.get(rid)
        row = rows[rid]
        if not loc:
            problems.append(f"{rid}: not found in the original")
            continue
        frozen = locator_of(row)
        if _line_key(loc) != _line_key(frozen):
            problems.append(f"{rid}: found on line {loc.get('line')}, frozen record says line {frozen.get('line')}")
            continue
        cells = _printed_line(originals[row["file_id"]], frozen) or []
        want = traced_values(row, types[row["file_id"]])
        parts = line_parts(row, types[row["file_id"]])
        if parts and not all_parts_printed(parts, _own_cells(originals[row["file_id"]], row)):
            problems.append(f"{rid}: the original does not print every part of {want['amount']!r} in this record's "
                            "cells")
            continue
        on_line = ("date",) if parts else ("date", "amount")
        if want["amount"] is None or any(want[k] not in cells for k in on_line if want[k] is not None):
            problems.append(f"{rid}: the original at line {loc['line']} does not show the frozen printed values")
    more, unchecked = controls_problems(store_dir, originals)
    problems += more
    return {"gate": "G6", "passed": not problems, "problems": problems, "sampled": ids,
            # printed totals step 5 proved but G6 does not re-check yet (their sign and section rules: 04 §6.3)
            **({"controls_not_rechecked": unchecked} if unchecked else {})}


def controls_problems(store_dir: Path, originals: dict[str, Path]) -> tuple[list[str], list[str]]:
    """Each frozen file's printed controls re-checked from the frozen records: the second half of gate G6, unchanged,
    lifted out so the job engine's step 6 (services/orchestrator/freeze_step.py) runs the same code. Returns
    (problems, files whose controls are not re-checked yet)."""
    problems: list[str] = []
    unchecked = []
    for f in load_manifest(store_dir)["files"]:
        recs = read_records(store_dir / "records" / f"{f['file_id']}.parquet")
        if f["doc_type"] == "bank_statement":
            closing = D(f["controls"]["closing_balance"])
            opening = D(f["controls"]["opening_balance"])
            moved = sum((r["amount"] for r in recs), Decimal(0))
            # a line's running balance is compared only where the statement prints one (04 §6.3; N5: never filled)
            if opening + moved != closing or (recs[-1]["balance"] is not None and recs[-1]["balance"] != closing):
                problems.append(f"{f['file_id']}: opening + lines does not equal the printed closing balance")
        if f["doc_type"] == "lender_statement":
            problems += [f"{f['file_id']}: {p}" for p in _lender_rechecks(f, recs)]
        if f["doc_type"] in ("sales_register", "purchase_register"):    # 04 §6.3: purchase "as sales_register"
            printed = f["controls"]["printed_grand_total"]
            if isinstance(printed, dict):   # D115: a total per currency column, each footed by its own invoices only
                for cur, value in printed.items():
                    total = sum((r["amount"] for r in recs if r.get("currency") == cur and r["amount"] is not None),
                                Decimal(0))
                    if fixed(total, 2) != fixed(D(value), 2):
                        problems.append(f"{f['file_id']}: the {cur} invoices do not add up to the printed {cur} total")
                if {r.get("currency") for r in recs} - set(printed):
                    # a currency with no printed total was never footed in step 5 (layer A foots the printed ones
                    # only), so G6 has nothing to re-check: listed as not re-checked, not a failure (2026-11-18: a
                    # register printed EUR and USD totals but no INR one)
                    unchecked.append(f["file_id"])
            else:
                total = sum((r["amount"] for r in recs), Decimal(0))
                if fixed(total, 2) != fixed(D(printed), 2):
                    problems.append(f"{f['file_id']}: invoices do not add up to the printed grand total")
        if f["doc_type"] == "account_ledger":
            problems += [f"{f['file_id']}: {p}" for p in _ledger_rechecks(f, recs, originals.get(f["file_id"]))]
        if f["doc_type"] == "trial_balance" and "as_at" in f["controls"]:
            # owner decision A2 (c): the printed "as at" date must be where the reader said, character for character
            as_at = f["controls"]["as_at"]
            seen = _reread(originals.get(f["file_id"]), as_at.get("locator"))
            if seen != as_at.get("printed"):
                problems.append(f"{f['file_id']}: the printed as_at date {as_at.get('printed')!r} is not in the "
                                f"original at its locator (found {seen!r})")
        if f["doc_type"] == "trial_balance":
            for side in ("debit", "credit"):
                total = sum((r[side] for r in recs if r[side] is not None), Decimal(0))
                if f"total_{side}" not in f["controls"]:
                    problems.append(f"{f['file_id']}: the printed total_{side} is missing")
                elif fixed(total, 2) != fixed(D(f["controls"][f"total_{side}"]), 2):
                    problems.append(f"{f['file_id']}: the {side} lines do not add up to the printed total_{side}")
        if f["doc_type"] not in RECHECKED:
            unchecked.append(f["file_id"])
    return problems, unchecked


def _lender_rechecks(f: dict, recs: list[dict]) -> list[str]:
    """The owner's lender-statement definition (2026-10-23): opening + lines = closing, and each line's balance
    follows from the one before, to the cent (zero tolerance, N7); the facility and the statement date are printed."""
    c = f.get("controls") or {}
    missing = [k for k in ("lender", "facility_ref", "opening_balance", "closing_balance", "statement_date")
               if not c.get(k)]
    if missing:
        return [f"the lender statement's printed {', '.join(missing)} is missing"]
    problems, running = [], D(c["opening_balance"])
    for r in recs:
        running += r["amount"]
        if r["balance"] is None or r["balance"] != running:
            problems.append(f"{r['record_id']}: its balance does not follow from the line before")
            break
    if running != D(c["closing_balance"]):
        problems.append("opening + lines does not equal the printed closing balance")
    return problems
