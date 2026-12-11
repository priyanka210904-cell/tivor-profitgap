"""Readings of structured files (Tally XML, OFX/QFX/.qbo, XBRL, inline XBRL), in the shapes every other reader uses.

A structured file names its own fields, so no reading plan (recipe) is needed: each engine maps the file's elements
to the record fields of 04 §6.3 itself, and both readers are code (CLAUDE.md §9.2 item 10, "with a saved template both
readers are code"; the step-5 tester is the AI check). This module is only the plumbing both engines share; each engine
reads the file with its own code.

    b = Builder("A:ofx-scan@1.0", "ofx", file_sha256)
    cid = b.cell("-557.89", "OFX/.../STMTTRN[2]/TRNAMT", line=2, kind="money", value="-557.89")
    b.record(line=2, xpath=".../STMTTRN[2]", fields={"amount": (cid, "-557.89")}, values={"date": "2024-01-05"})
    b.control("closing_balance", cid_of_balamt, "-30543.04")
    inv = b.inventory(); ext = b.extraction(ctx, "A", "bank_statement")

Locators are {"kind": "xml", "xpath": <path>, "line": <record row>}: the path names the exact element in the file
(1-based positions, as XPath counts), so a value is re-read at its place (A-12; pg.freeze.locator).
"""

from __future__ import annotations

from pg.core.flags import flag as make_flag
from pg.recipes.reader_interpret import _envelope, cannot_extract

STRUCTURED = {"xml_tally", "ofx", "xbrl", "ixbrl"}


class Builder:
    def __init__(self, engine: str, fmt: str, file_sha256: str):
        self.engine, self.fmt, self.sha = engine, fmt, file_sha256
        self.cells: dict[str, dict] = {}
        self.rows: dict[int, list[str]] = {}
        self.records: list[dict] = []
        self.controls: dict = {}
        self.control_cells: dict[str, str] = {}
        self.flags: list[dict] = []
        self.used: set[str] = set()
        self.skipped: list[dict] = []

    # ---- the inventory: every printed value with its place ----
    def cell(self, text: str, xpath: str, line: int, kind: str = "text", value: str | None = None,
             flags: list[str] | None = None) -> str:
        cid = f"C{len(self.cells) + 1:06d}"
        self.cells[cid] = {"id": cid, "locator": {"kind": "xml", "xpath": xpath, "line": line, "field":
                                                  len(self.rows.get(line, [])) + 1},
                           "printed_text": text, "kind": kind, "value": value, "flags": list(flags or [])}
        self.rows.setdefault(line, []).append(cid)
        return cid

    def inventory(self) -> dict:
        return {"engine": self.engine, "file_sha256": self.sha, "format": self.fmt, "delimiter": "",
                "flags": self.flags, "rows": [{"line": n, "cells": ids} for n, ids in sorted(self.rows.items())],
                "cells": self.cells}

    # ---- the reading ----
    def record(self, line: int, xpath: str, fields: dict[str, tuple[str, str | None]], values: dict | None = None,
               flags: list[str] | None = None) -> dict:
        """fields: name -> (cell id, parsed value) for values printed in the file; values: fields code works out
        from the file's own structure (a sign from the column, a party from the element above), never invented."""
        seq = len(self.records) + 1
        rec = {"record_id": f"R-{seq:04d}", "seq": seq, "locator": {"kind": "xml", "xpath": xpath, "line": line},
               "printed": {}, "cells": {}, "flags": sorted(set(flags or []))}
        for name, (cid, value) in fields.items():
            rec["printed"][name] = self.cells[cid]["printed_text"]
            rec["cells"][name] = cid
            rec[name] = value
            self.used.add(cid)
        rec.update(values or {})
        rec["inventory_ids"] = sorted(set(rec["cells"].values()))
        self.records.append(rec)
        self.flags += [make_flag(code, f"{rec['record_id']}: {code}", rec["locator"], rec["record_id"])
                       for code in rec["flags"]]
        return rec

    def control(self, name: str, cid: str | None, value) -> None:
        self.controls[name] = value
        if cid:
            self.control_cells[name] = cid
            self.used.add(cid)

    def skip(self, cids: list[str], xpath: str, reason: str) -> None:
        """Printed money that is deliberately not a record (a breakdown of an amount already read, a cancelled
        voucher): accounted for with its reason, so coverage stays complete (A-10)."""
        for cid in cids:
            self.used.add(cid)
        self.skipped.append({"locator": {"kind": "xml", "xpath": xpath}, "reason": reason})

    def flag(self, code: str, detail: str, xpath: str | None = None) -> None:
        self.flags.append(make_flag(code, detail, {"kind": "xml", "xpath": xpath, "line": 0} if xpath else None))

    def extraction(self, ctx: dict, role: str, doc_type: str, scale: str = "units") -> dict:
        controls = dict(self.controls)
        if self.control_cells:
            controls["_cells"] = self.control_cells
        money = [c for c in self.cells.values() if c["kind"] == "money"]
        unused = [c for c in money if c["id"] not in self.used]
        flags = self.flags + [make_flag("unknown_with_money", f"{c['printed_text']!r} at {c['locator']['xpath']} "
                                        "not used", c["locator"]) for c in unused]
        recipe = {"doc_type": doc_type, "recipe_id": f"code-{self.engine.split('@')[0]}", "version": 1,
                  "scale": {"default": scale}}
        coverage = {"tables_found": 1 if self.records else 0, "tables_assigned": 1 if self.records else 0,
                    "money_tokens": len(money), "money_tokens_assigned": len(money) - len(unused),
                    "skipped": self.skipped}
        return _envelope(ctx, role, self.engine, recipe, "extracted", self.records, controls, coverage, flags)


def refused(ctx: dict, role: str, engine: str, reason: str) -> tuple[None, dict]:
    """A hostile or broken file: no inventory, no records, and why (04 §6.1; never guessed)."""
    return None, cannot_extract(ctx, role, reason, engine, None, "excluded_row")
