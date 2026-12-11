"""`pg_verify`: typed, read-only queries on the SQL path (04-PIPELINE.md §13.3; 03 tool #44).

The mode is set by the server from the task kind, never by the caller: a `compute_test` task gets `blind`
mode, where `recompute` returns the SQL engine's value only, never the locked model's value.
Every query and its result is logged (02 §5.5 `verify_queries`) so code can re-run any cited query id.

`recompute` runs the SQL path live over the locked records (`sql_live`, called once per task), never the stored
engine output the model was built from (audit fix A6, owner decision 2026-10-13). Honest limit: it is still engine 2's
code, so it catches a model or stored result that drifted from the locked data, not a definition error both engines
share; that is what the tester's `matches_definition` check is for.

The six functions of 04 §13.3: `recompute`, `explain`, `records`, `controls` (each file's printed controls and whether
code's sum of the locked lines ties to each, exactly), `open_locator` (the printed cell or line of the stored original
at a locator, re-read by code) and `sources_uses` (the sources-and-uses rows of a period, built by the shared code from
the SQL path's live result, so it shows no locked-model value in blind mode either). At most 20 rows per call; a longer
answer gives `next_cursor`, passed back as `args.cursor` for the next 20 (the cursor is bound to its query).
Money in rows is `{amount, display}`: the exact string and code's display string (pg.core.format). `recompute` keeps
its plain `sql_value` string: it is a metric value of any type (ratio, days, money) that gate G8 compares exactly.
"""

from __future__ import annotations

import base64
import json
from datetime import date
from decimal import Decimal
from typing import Any, Callable

from pg.core import canonical
from pg.core.format import SYMBOLS, fmt

BLIND_KINDS = {"compute_test"}
MAX_ROWS = 20
MAX_CALLS = 200


class VerifyError(ValueError):
    pass


OTHER_SYMBOLS = {"EUR": "€", "GBP": "£"}   # display only in lookups; job currencies stay INR/USD (pg.core.format)
RECORD_FILTERS = {"category", "party_key", "period_id", "file_id", "direction"}
MONEY_CONTROLS = ("opening_balance", "closing_balance", "printed_grand_total", "total_debit", "total_credit")


def money(value: str | Decimal | None, currency: str | None) -> dict[str, str] | None:
    """Money in a row (04 §13.3): the exact string and code's display string; None stays None (not measurable)."""
    if value is None:
        return None
    if currency in OTHER_SYMBOLS:   # a printed foreign-currency total (EUR): Western grouping, its own sign
        text = fmt(Decimal(str(value)), "money_full", currency="USD").replace("$", OTHER_SYMBOLS[currency], 1)
        return {"amount": str(value), "display": text}
    return {"amount": str(value), "display": fmt(Decimal(str(value)), "money_full", currency=currency)}


def _sum(values) -> Decimal:
    return sum((Decimal(str(v)) for v in values if v is not None), Decimal(0))


def control_rows(f: dict, recs: list[dict]) -> list[dict[str, Any]]:
    """One file's printed money controls (04 §6.3) and whether the locked lines tie to each, exactly. `f` is the fact
    store's manifest entry, `recs` its frozen records. `tied` is None when code does not re-check that control here
    (said so in `note`). Never a plug: a difference is shown as it is (N6)."""
    c, dt = f.get("controls") or {}, f["doc_type"]
    rows: list[dict[str, Any]] = []

    def add(control: str, printed: Any, computed: Decimal | None, note: str) -> None:
        rows.append({"file_id": f["file_id"], "doc_type": dt, "control": control, "printed": str(printed),
                     "from_lines": None if computed is None else str(computed),
                     "difference": None if computed is None else str(computed - Decimal(str(printed))),
                     "tied": None if computed is None else Decimal(str(printed)) == computed, "note": note})

    lines = [r for r in recs if not r.get("parent_record_id")]
    if dt in ("bank_statement", "lender_statement"):
        if "opening_balance" in c:
            add("opening_balance", c["opening_balance"], None, "the starting point of the closing check")
        if "closing_balance" in c and "opening_balance" in c:
            add("closing_balance", c["closing_balance"],
                Decimal(str(c["opening_balance"])) + _sum(r.get("amount") for r in lines), "opening balance plus every line")
    elif dt in ("sales_register", "purchase_register"):
        if isinstance(c.get("printed_grand_total"), dict):   # D115: one printed total per currency, never added up
            for cur, total in c["printed_grand_total"].items():
                add(f"printed_grand_total:{cur}", total,
                    _sum(r.get("amount") for r in lines if r.get("currency") == cur), f"every invoice in {cur}")
        elif "printed_grand_total" in c:
            add("printed_grand_total", c["printed_grand_total"], _sum(r.get("amount") for r in lines), "every invoice")
        for month, total in sorted((c.get("period_totals") or {}).items()):
            add(f"period_total:{month}", total,
                _sum(r.get("amount") for r in lines if str(r.get("date", ""))[:7] == month), "the invoices of that month")
    elif dt in ("account_ledger", "trial_balance"):
        dr, cr = _sum(r.get("debit") for r in lines), _sum(r.get("credit") for r in lines)
        if "total_debit" in c:
            add("total_debit", c["total_debit"], dr, "every debit line")
        if "total_credit" in c:
            add("total_credit", c["total_credit"], cr, "every credit line")
        if dt == "account_ledger" and "opening_balance" in c:
            add("opening_balance", c["opening_balance"], None, "the starting point of the closing check")
        if dt == "account_ledger" and "closing_balance" in c and "opening_balance" in c:
            sign = Decimal(1) if c.get("balance_side_positive") == "Dr" else Decimal(-1)
            add("closing_balance", c["closing_balance"], Decimal(str(c["opening_balance"])) + sign * (dr - cr),
                "opening balance plus the lines on the printed side")
    for key in MONEY_CONTROLS:            # any other printed money control: listed, honestly not re-checked here
        if key in c and not isinstance(c[key], dict) and key not in {r["control"] for r in rows}:
            add(key, c[key], None, "not re-checked by this lookup")
    return rows


def _digest(fn: str, args: dict) -> str:
    return canonical.digest({"fn": fn, "args": {k: v for k, v in args.items() if k != "cursor"}})[:16]


def _cursor(fn: str, args: dict, offset: int) -> str:
    raw = json.dumps({"o": offset, "q": _digest(fn, args)}, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _offset(fn: str, args: dict) -> int:
    token = args.get("cursor")
    if token in (None, ""):
        return 0
    try:
        data = json.loads(base64.urlsafe_b64decode(str(token) + "=" * (-len(str(token)) % 4)))
        offset = int(data["o"])
    except Exception as e:
        raise VerifyError("that cursor is not one this tool gave") from e
    if data.get("q") != _digest(fn, args) or offset < 0:
        raise VerifyError("that cursor belongs to a different query")
    return offset


class Verify:
    def __init__(self, *, sql_live: Callable[[], dict], efm: dict, records: list[dict], definitions: dict[str, dict],
                 task_id: str, task_kind: str, currency: str | None = None,
                 controls: Callable[[], list[dict]] | None = None,
                 open_locator: Callable[[str, dict], dict] | None = None,
                 period_range: Callable[[str], tuple[date, date]] | None = None) -> None:
        self._sql_live = sql_live
        self._sql: dict | None = None
        self._sql_payload: dict | None = None
        self.currency = currency or efm.get("currency")
        self._controls, self._open_locator, self._period_range = controls, open_locator, period_range
        self.efm = {(m["id"], m["period"]): m for m in efm["metrics"]}
        self.efm_sha = efm["efm_sha256"]
        self.fact_store = efm["built_from"]["fact_store"]
        self.records = records
        self.defs = definitions
        self.task_id = task_id
        self.mode = "blind" if task_kind in BLIND_KINDS else "normal"
        self.log: list[dict[str, Any]] = []

    @property
    def sql(self) -> dict:
        """The SQL path's values, computed live over the locked records on the first recompute of this task."""
        if self._sql is None:
            try:
                payload = self._sql_live()
                self._sql_payload = payload
                self._sql = {(m["id"], m["period"]): m for m in payload["metrics"]}
            except Exception as e:   # never fall back to stored output: the query fails and code records why
                raise VerifyError(f"the SQL path could not recompute: {type(e).__name__}: {e}") from e
        return self._sql

    def _record(self, r: dict) -> dict:
        return dict(r, amount=money(r.get("amount"), self.currency))

    def _range(self, period_id: str) -> tuple[date, date]:
        if self._period_range is None:
            raise VerifyError("period filters are not available for this model")
        try:
            return self._period_range(period_id)
        except Exception as e:
            raise VerifyError(f"unknown period {period_id!r}") from e

    def _all_rows(self, fn: str, args: dict) -> list[dict[str, Any]]:
        if fn == "recompute":
            key = (args["metric_id"], args["period_id"])
            sql = self.sql
            if key not in sql:
                raise VerifyError(f"unknown metric or period {key}")
            row = {"sql_value": sql[key]["value"], "status": sql[key]["status"]}
            if self.mode == "normal":
                row.update(efm_value=self.efm[key]["value"], equal=self.efm[key]["value"] == sql[key]["value"])
            return [row]
        if fn == "explain":
            d = self.defs[args["metric_id"]]
            sample = [self._record(r) for r in self.records if r["record_id"] in set(self.efm.get(
                (args["metric_id"], args["period_id"]), {}).get("provenance", {}).get("record_ids", []))][:MAX_ROWS]
            return [{"definition": d["definition"], "includes": d["includes"], "excludes": d["excludes"],
                     "formula": d["formula"], "sample_records": sample}]
        if fn == "records":
            f = dict(args.get("filter") or {})
            unknown = set(f) - RECORD_FILTERS
            if unknown:
                raise VerifyError(f"records cannot be filtered by {', '.join(sorted(unknown))}; "
                                  f"use {', '.join(sorted(RECORD_FILTERS))}")
            period = f.pop("period_id", None)
            rows = [r for r in self.records if all(r.get(k) == v for k, v in f.items())]
            if period is not None:
                first, last = self._range(period)
                rows = [r for r in rows if first.isoformat() <= r["date"] <= last.isoformat()]
            order = args.get("order", "date_asc")
            if order not in ("date_asc", "amount_desc"):
                raise VerifyError("order is amount_desc or date_asc")
            rows.sort(key=(lambda r: (r["date"], r["record_id"])) if order == "date_asc"
                      else (lambda r: (-abs(Decimal(r["amount"])), r["record_id"])))
            return [self._record(r) for r in rows]
        if fn == "controls":
            if self._controls is None:
                raise VerifyError("the printed controls are not available for this model")
            every = self._controls()
            rows = [r for r in every if r["file_id"] == args["file_id"]]
            if not rows:
                raise VerifyError(f"unknown file {args['file_id']!r}, or it prints no money control")
            if args.get("period_id"):
                first, last = self._range(args["period_id"])
                rows = [r for r in rows if not r["control"].startswith("period_total:")
                        or first.isoformat()[:7] <= r["control"].split(":", 1)[1] <= last.isoformat()[:7]]
            def cur(r):   # a per-currency total (printed_grand_total:EUR) shows in its own currency, never with ₹
                c = r["control"].split(":", 1)[1] if r["control"].startswith("printed_grand_total:") else None
                return c if c in SYMBOLS or c in OTHER_SYMBOLS else self.currency
            return [dict(r, printed=money(r["printed"], cur(r)), from_lines=money(r["from_lines"], cur(r)),
                         difference=money(r["difference"], cur(r)),
                         **({"currency": cur(r)} if r["control"].startswith("printed_grand_total:") else {}))
                    for r in rows]
        if fn == "open_locator":
            if self._open_locator is None:
                raise VerifyError("the originals are not available for this model")
            if not isinstance(args.get("locator"), dict):
                raise VerifyError("locator is an object, as the records give it")
            return [self._open_locator(args["file_id"], args["locator"])]
        if fn == "sources_uses":
            from pg.compute import sources_uses
            self.sql                                       # the SQL path, live: never the locked model's values
            table = sources_uses.build(self._sql_payload or {})
            if args["period_id"] not in table:
                raise VerifyError(f"unknown period {args['period_id']!r}")
            return [dict(r, amount=money(r["amount"], self.currency)) for r in table[args["period_id"]]]
        if fn == "change_breakdown":
            from pg.compute import change_breakdown
            self.sql                                       # the SQL path, live: never the locked model's values
            table = change_breakdown.build(self._sql_payload or {})
            if args["period_id"] not in table:
                raise VerifyError(f"no change breakdown for {args['period_id']!r} (only a fiscal year after another)")
            return [dict(r, **{k: money(r[k], self.currency) if r["kind"] != "figure" else r[k]
                               for k in ("from", "to", "change")}) for r in table[args["period_id"]]]
        raise VerifyError(f"unknown function {fn!r}")

    def page(self, fn: str, args: dict) -> tuple[list[dict[str, Any]], str | None]:
        """At most 20 rows from where `args.cursor` points, and the cursor of the next ones (None at the end)."""
        offset = _offset(fn, args)
        rows = self._all_rows(fn, args)
        limit = MAX_ROWS if fn != "records" else max(1, min(int(args.get("limit", MAX_ROWS)), MAX_ROWS))
        more = offset + limit < len(rows)
        return rows[offset: offset + limit], (_cursor(fn, args, offset + limit) if more else None)

    def _rows(self, fn: str, args: dict) -> list[dict[str, Any]]:
        return self.page(fn, args)[0]

    def query(self, fn: str, args: dict) -> dict[str, Any]:
        if len(self.log) >= MAX_CALLS:
            raise VerifyError("this task has used its 200 queries")
        rows, next_cursor = self.page(fn, args)
        qid = f"VQ-{len(self.log) + 1:04d}"
        result = {"query_id": qid, "fn": fn, "args": args, "mode": self.mode, "rows": rows,
                  "truncated": next_cursor is not None, "next_cursor": next_cursor, "efm_sha256": self.efm_sha if self.mode == "normal" else None,
                  "fact_store_sha256": self.fact_store}
        self.log.append({"query_id": qid, "task_id": self.task_id, "fn": fn, "args": args, "mode": self.mode,
                         "result_sha256": canonical.digest(rows), "rows": rows})
        return result

    def rerun(self, query_id: str) -> dict[str, Any]:
        """Re-run a logged query and confirm it gives the same result (code checks the tester's citations)."""
        entry = next((q for q in self.log if q["query_id"] == query_id), None)
        if entry is None:
            raise VerifyError(f"{query_id} was not asked by this task")
        rows = self._rows(entry["fn"], entry["args"])
        if canonical.digest(rows) != entry["result_sha256"]:
            raise VerifyError(f"{query_id} gives a different result on re-run")
        return entry
