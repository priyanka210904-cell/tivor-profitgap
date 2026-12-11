"""Layer (d) of the extraction gate: an independent tester looks at the file the way a person sees it (04 §4.5, §4.5a).

1. Task: the server builds what the tester is served: images of the pages (route `page_image`), reader A's
   reading, the 7-item checklist, and the values the verification pass must check (the coverage set).
2. Route rule: the served routes must include a different view (page image, twin file or method brief) and none of
   the readers' routes. The server decides this from what it served, never from what the tester says.
3. Findings: the tester reports problems, each at a record or a line. Code checks each one at that spot: confirmed
   (the file supports it), rejected (the file contradicts it) or unconfirmed (code cannot check it: a person looks). A rule ("every amount in this column is money out",
   "dates are day-first") is applied by code to every record, not only to the ones the tester listed.
4. Result: pass only if the route is allowed, all 7 checklist items are answered, every value in the coverage set
   was checked, and no blocking finding is confirmed or left unconfirmed ("needs_a_look").

The tester is a fresh AI session (Dev 4, MCP). Until then a person can fill the same submission in the console.
"""

from __future__ import annotations

import base64
import io
import random
import re
from decimal import Decimal

import pypdfium2 as pdfium
from PIL import Image, ImageDraw, ImageFont

from pg.core import date_reading as dates, money, textdecode
from pg.recipes.reader_interpret import DATE_FIELDS, MONEY_FIELDS

CHECKLIST = ["dates", "scale", "direction", "fake_records", "missing_records", "swaps_and_moves", "text"]
DIFFERENT_VIEW = {"page_image", "twin_format", "method"}
READER_ROUTES = {"code_engine_a", "cells", "text_layer"}
META = {"record_id", "seq", "locator", "printed", "cells", "flags", "inventory_ids", "spans"}
FULL_LIMIT, SAMPLE, BATCH = 1000, 919, 400  # item 109 defaults


def make_task(ext_a: dict, ext_b: dict, data: bytes, fmt: str, seed: str) -> dict:
    """What the tester is served. Saved by the server; the route recorded here is the one that counts."""
    records = [{"record_id": r["record_id"], "locator": r["locator"], **{f: v for f, v in r.items() if f not in META}}
               for r in ext_a["records"]]
    values = coverage_set(ext_a, seed)
    return {"served_routes": ["page_image"], "reader_routes": sorted({ext_a["reader"]["route"], ext_b["reader"]["route"]}),
            "images": page_images(data, fmt), "checklist": CHECKLIST,
            "reading": {"records": records, "controls": ext_a["controls"]},
            "verify": [values[i:i + BATCH] for i in range(0, len(values), BATCH)]}


def page_images(data: bytes, fmt: str) -> list[str]:
    """Each page as a PNG (base64). A PDF is rendered by pdfium; a text file is drawn line by line as printed."""
    pages = []
    if fmt == "pdf":
        pdf = pdfium.PdfDocument(data)
        try:
            pages = [pdf[i].render(scale=1.5).to_pil() for i in range(len(pdf))]  # float-ok: render scale, not money
        finally:
            pdf.close()
    elif fmt in ("csv", "tsv", "txt"):
        lines = textdecode.decode(data)[0].splitlines()
        font = ImageFont.load_default(size=15)
        img = Image.new("RGB", (max(400, 9 * max((len(x) for x in lines), default=0) + 40), 22 * len(lines) + 30), "white")
        draw = ImageDraw.Draw(img)
        for i, line in enumerate(lines, 1):
            draw.text((10, 10 + 22 * (i - 1)), f"{i:>3}  {line}", fill="black", font=font)
        pages = [img]
    out = []
    for img in pages:
        buf = io.BytesIO()
        img.save(buf, "PNG")
        out.append(base64.b64encode(buf.getvalue()).decode())
    return out


def control_ids(ext: dict) -> list[str]:
    """Value ids of the file's printed control figures: every printed balance and keyed total (item 109, V1)."""
    controls = ext["controls"]
    # a rate held only inside a formula (D115) is not on the page: code proves it in A-07 (total x rate = the printed
    # converted value), and both printed values it rests on are checked here as usual
    ids = [f"controls.{k}" for k, w in controls.get("_cells", {}).items()
           if not (isinstance(w, dict) and "formula_span" in w)]
    ids += [f"controls.{k}" for k in ("opening_balance", "closing_balance", "previous_balance", "new_balance")
            if controls.get(k) is not None and k not in controls.get("_derived", {})]   # worked out: not on the page
    ids += [f"controls.total{i + 1}.{f}" for i, t in enumerate(controls.get("printed_totals", [])) for f in t["fields"]
            if not isinstance(t["fields"][f], list)]
    return list(dict.fromkeys(ids))


def _control_ids(controls: dict) -> list[str]:
    """V1: every printed balance and keyed total of the file."""
    return control_ids({"controls": controls})


def _cell_of(rec: dict, field: str) -> str | None:
    """The cell a record value is printed in; an amount built from money-in or money-out columns is in that column."""
    cells = rec.get("cells", {})
    return cells.get(field) or (cells.get("amount_in") or cells.get("amount_out") if field == "amount" else None)


def _record_ids(r: dict) -> list[str]:
    """A record's money and dates that are printed somewhere: the same rule as A-12's re-read. A value with no cell
    (a ledger's blank Debit or Credit side filled with 0) has no place to check it at (2026-11-30); a record that
    carries no cell information at all is served as before."""
    printed = (lambda f: _cell_of(r, f) is not None) if "cells" in r else (lambda f: True)
    return [f"{r['record_id']}.{f}" for f in r if f in MONEY_FIELDS | DATE_FIELDS and r[f] is not None
            and not isinstance(r[f], list) and printed(f)]


def every_value(ext: dict) -> list[str]:
    """Every number of the reading the AI pass could check: the controls (V1) and every record's money and dates. The
    "AI checked X of Y numbers" total (item 108), and the set the "Check every number" switch checks (item 110)."""
    return list(dict.fromkeys(_control_ids(ext["controls"]) + [v for r in ext["records"] for v in _record_ids(r)]))


def coverage_set(ext: dict, seed: str) -> list[str]:
    """Value ids the verification pass must check: V1 controls, V2 flagged values, V3 everything up to 1,000
    records; above that V4 the largest amounts covering 95% of the money, V5 page edges, V6 a seeded random sample."""
    recs, controls = ext["records"], ext["controls"]
    ids = list(dict.fromkeys(_control_ids(controls)))
    every = _record_ids
    ids += [v for r in recs if r["flags"] for v in every(r)]
    if len(recs) <= FULL_LIMIT:
        ids += [v for r in recs for v in every(r)]
    else:
        by_size = sorted((r for r in recs if r.get("amount")), key=lambda r: -abs(Decimal(r["amount"])))
        total, running = sum(abs(Decimal(r["amount"])) for r in by_size), Decimal(0)
        for r in by_size:
            if running >= total * Decimal("0.95"):
                break
            ids += every(r)
            running += abs(Decimal(r["amount"]))
        pages: dict = {}
        for r in recs:
            pages.setdefault(r["locator"].get("page"), []).append(r)
        ids += [v for page in pages.values() for r in (page[0], page[-1]) for v in every(r)]
        ids += [v for r in random.Random(seed).sample(recs, min(SAMPLE, len(recs))) for v in every(r)]
    return list(dict.fromkeys(ids))


def route_ok(task: dict) -> bool:
    served = set(task["served_routes"])
    return bool(served & DIFFERENT_VIEW) and not served & (READER_ROUTES | set(task["reader_routes"]))


def run(task: dict | None, submission: dict | None, ext_a: dict, inv_a: dict | None) -> dict:
    """{"result": "pass" | "fail" | "needs_a_look" | "waiting" | "not_run", ...} for one file."""
    if ext_a["status"] != "extracted" or inv_a is None:
        return {"result": "not_run", "reason": "the file could not be read, so a person must decide"}
    if task is None or submission is None:
        return {"result": "waiting", "reason": "waiting for the tester's submission"}
    problems = [] if route_ok(task) else [f"route not allowed: served {task['served_routes']}"]
    answers = submission.get("checklist", {})
    problems += [f"checklist item {i!r} not answered" for i in CHECKLIST if answers.get(i) not in ("pass", "fail")]
    checked = {v["value_id"]: v for v in submission.get("verified", [])}
    unchecked = [v for batch in task["verify"] for v in batch if checked.get(v, {}).get("result") not in ("match", "differs")]
    if unchecked:
        problems.append(f"{len(unchecked)} values in the coverage set not checked, e.g. {unchecked[:3]}")
    findings = list(submission.get("findings", []))
    findings += [{"severity": "blocking", "kind": "wrong_value", "item": "verification", "value_id": v["value_id"],
                  "page_shows": v.get("page_shows", ""), "expected": v.get("expected")}
                 for v in checked.values() if v.get("result") == "differs"]
    for rule in submission.get("rules", []):
        findings += _apply_rule(rule, ext_a, inv_a)
    checked_findings = [f | {"status": st, "why": why} for f in findings for st, why in [_confirm(f, ext_a, inv_a)]]
    open_ = {f["status"] for f in checked_findings if f.get("severity", "blocking") == "blocking"}
    result = "fail" if problems or "confirmed" in open_ else "needs_a_look" if "unconfirmed" in open_ else "pass"
    return {"result": result, "route": task["served_routes"], "problems": problems, "findings": checked_findings,
            "values_checked": len(checked)}


def _value(ext: dict, inv: dict, value_id: str):
    """(value in the reading, cell id, record, span) for "R-0003.amount", "controls.total1.amount_out",
    "controls.closing_balance", "controls.group_totals.fees.total", "controls.daily_balances.4", ..."""
    if value_id.startswith("controls.") and not re.match(r"controls\.total\d+\.", value_id):
        name = value_id.removeprefix("controls.")
        where = ext["controls"].get("_cells", {}).get(name)
        cid, span = (where.get("cell"), where.get("span")) if isinstance(where, dict) else (where, None)
        return _control(ext["controls"], name), cid, None, span
    head, _, field = value_id.rpartition(".")
    if head.startswith("controls.total"):
        t = ext["controls"]["printed_totals"][int(head.removeprefix("controls.total")) - 1]
        row = next((r for r in inv["rows"] if r["line"] == t["locator"]["line"]
                    and all(r.get(k) == t["locator"].get(k) for k in ("page", "sheet", "part") if k in t["locator"])), {})
        cid = next((c for c in row.get("cells", []) if c and inv["cells"][c]["printed_text"] == t["printed"].get(field)),
                   None) if t.get("printed") else None
        return t["fields"].get(field), cid, None, None
    rec = next((r for r in ext["records"] if r["record_id"] == head), None)
    if rec is None:
        return None, None, None, None
    return rec.get(field), _cell_of(rec, field), rec, rec.get("spans", {}).get(field)


def _control(controls: dict, name: str):
    """A control by its dotted name: "closing_balance", "group_totals.fees", "accounts.1000 Checking.total",
    "daily_balances.4" (its balance)."""
    if name in controls:
        return controls[name]
    node = controls
    parts = name.split(".")
    for i, part in enumerate(parts):
        if isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        elif isinstance(node, dict) and part in node:
            node = node[part]
        elif i == len(parts) - 1 and isinstance(node, str):
            # a keyed control with one field is stored as the value itself, under its key: "group_totals.fees.total",
            # "cash_beginning.2023-04-02.cash_beginning" (reader_interpret.control_value names the cell
            # <rule>.<key>.<field>; keyed_control keeps one field as controls[<rule>][<key>] = value)
            return node
        else:
            return None
    return node.get("balance") if isinstance(node, dict) and "balance" in node else node


def _confirm(f: dict, ext: dict, inv: dict) -> tuple[str, str]:
    """Is the finding true at its spot in the file? Code decides; the tester's word alone never counts."""
    kind = f.get("kind")
    if kind == "wrong_value":
        value, cid, _, span = _value(ext, inv, f.get("value_id", ""))
        field = f.get("value_id", "").rpartition(".")[2]
        field = "amount" if field.isdigit() or field in MONEY_FIELDS or field.endswith("balance") else field
        if cid is None:
            return "unconfirmed", "no cell behind this value: a person checks it"
        cell = dict(inv["cells"][cid])
        if span:  # the value is part of a longer text: only its characters count
            cell["printed_text"] = cell["printed_text"][span[0]:span[1]]
            parsed = money.parse(cell["printed_text"], None)
            cell["value"] = str(parsed.value) if parsed is not None and parsed.value is not None else None
        printed = cell["printed_text"]
        if printed.strip() != str(f.get("page_shows", "")).strip():
            return "rejected", f"the file prints {printed!r} here, not {f.get('page_shows')!r}"
        if not _can_mean(cell, ext["scale_printed"], f.get("expected"), field):
            return "rejected", f"{printed!r} cannot mean {f.get('expected')!r}"
        if _same(value, f.get("expected"), field):
            return "rejected", "the reading already says that"
        return "confirmed", f"the file prints {printed!r}; the reading says {value!r}, it should be {f.get('expected')!r}"
    if kind == "missing_record":
        loc = f.get("locator", {})
        row = next((r for r in inv["rows"] if r["line"] == loc.get("line") and r.get("page") == loc.get("page")), None)
        used = {c for r in ext["records"] for c in r.get("cells", {}).values()}
        money_cells = [c for c in (row or {}).get("cells", []) if c and inv["cells"][c]["kind"] == "money"]
        if not money_cells:
            return "rejected", "no money on that line"
        if any(c in used for c in money_cells):
            return "rejected", "a record already uses that line"
        return "confirmed", "the line has money that no record uses"
    if kind == "fake_record":
        rec = next((r for r in ext["records"] if r["record_id"] == f.get("record_id")), None)
        if rec is None:
            return "rejected", "no such record"
        return "unconfirmed", "the record is in the reading; a person decides whether it is a transaction"
    return "unconfirmed", f"unknown finding kind {kind!r}: a person checks it"


def _can_mean(cell: dict, scale: str, expected, field: str) -> bool:
    """Could the printed text mean the expected value? Money: same size (the sign depends on the column)."""
    if expected is None:
        return False
    if field in ("amount", "balance") or field in MONEY_FIELDS:
        return cell["value"] is not None and \
            abs(money.scaled(Decimal(cell["value"]), scale)) == abs(Decimal(str(expected)))
    if field in DATE_FIELDS:
        return str(expected) in {d.isoformat() for d in dates.possible(cell["printed_text"])}
    return _norm(cell["printed_text"]) == _norm(str(expected))


def _same(value, expected, field: str) -> bool:
    if field in ("amount", "balance") or field in MONEY_FIELDS:
        return value is not None and Decimal(str(value)) == Decimal(str(expected))
    return _norm(str(value)) == _norm(str(expected))


def _norm(v: str) -> str:
    return re.sub(r"[\W_]+", " ", v.lower()).strip()


def _apply_rule(rule: dict, ext: dict, inv: dict) -> list[dict]:
    """A rule becomes one finding per record it touches, so nothing is fixed only where the tester happened to look.
    {"rule": "negate", "column": "amount_in"}  every amount read from that column has the wrong sign
    {"rule": "date_order", "order": "DMY"}     every date should be read in that order"""
    out = []
    if rule.get("rule") == "negate":
        for r in ext["records"]:
            cid = r.get("cells", {}).get(rule.get("column"))
            if cid and r.get("amount") is not None:
                out.append({"severity": "blocking", "kind": "wrong_value", "item": "direction", "from_rule": rule,
                            "value_id": f"{r['record_id']}.amount", "page_shows": inv["cells"][cid]["printed_text"],
                            "expected": str(0 - Decimal(r["amount"]))})
    elif rule.get("rule") == "date_order":
        recs = [r for r in ext["records"] if r.get("cells", {}).get("date")]
        printed = [inv["cells"][r["cells"]["date"]]["printed_text"] for r in recs]
        parsed = dates.infer_column(printed, rule.get("order"))["parsed"]
        for r, text, d in zip(recs, printed, parsed):
            if d is not None and d.isoformat() != r.get("date"):
                out.append({"severity": "blocking", "kind": "wrong_value", "item": "dates", "from_rule": rule,
                            "value_id": f"{r['record_id']}.date", "page_shows": text, "expected": d.isoformat()})
    return out
