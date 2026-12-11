"""Compute engine 2: every registry formula evaluated as DuckDB SQL over the frozen Parquet.

Contract: packages/py/pg/compute/CONTRACT.md (version 34). Entry point: `run(inputs) -> dict` (the §7 payload).

How it works
------------
1. The record table `txn` (§2.1) is built in DuckDB from `read_parquet` over the frozen files and the step-7
   labels. Money is held as exact scaled integers: `amount_u`, `signed_u`, `balance_u`, `units_u` are HUGEINT
   counts of millionths (value x 10^6). Nothing in this engine ever touches a binary floating-point number.
2. Invoice <-> receipt matching (§4) runs once, as a sequential loop over DuckDB query results (micro-unit
   integers), and sets `txn.matched`.
3. A metric is evaluated over a *context set*: a DuckDB table of (cid, period id, start, end, group key).
   The scalar metrics use one context per job period; a table uses one context per (table period, key).
   Each formula AST is compiled into one SQL statement: every AST node becomes a CTE with the columns
   (cid, v, r), where `v` is a HUGEINT scaled by 10^scale (the scale is tracked at compile time) and `r` is
   the not_measurable reason (NULL = measurable). Aggregates are GROUP BY joins of the context set with
   `txn`; `metric(x)` reads the materialised result table of x over the same context set (or over the
   previous-period context set for @PREV). The record set of every evaluation is materialised too, so
   `record_count` (§3.1) is a COUNT over a SQL union of base sets.
4. Division (div, ratio, table shares, rounding to the output scale) never uses SQL `/` (which gives a binary
   floating-point result in DuckDB). It goes through the SQL macro `pg_rhe(n, d)`: HUGEINT integer division
   with explicit, sign-symmetric round-half-even.
"""

from __future__ import annotations

import itertools
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb

from pg.compute.inputs import EngineInputs
from pg.core import canonical
from pg.core.periods import fy_id, fy_start_year

CONTRACT_VERSION = "40"   # v40 fraud-check words (new_party, round); v39 §2 month figures; v38 §7 taxes; v37; v36 (§2.3); v35 §2.2; v34 settled point 2
MONEY_SCALE = 6          # money strings and the micro-unit integers in `txn`
DIV_SCALE = 10           # every division is rounded half-even to 10 places (CONTRACT §3, §9 item 6)
MICRO = 10 ** MONEY_SCALE
SUM_GUARD = 10 ** 36     # DuckDB's sum() over HUGEINT wraps silently past 2^127; we refuse inputs that could

# Fields a condition may test (CONTRACT §2.1) -> txn column.
_COND_COLS = {
    "doc_type": "doc_type", "category": "category", "direction": "direction", "party_key": "party_key",
    "facility_type": "facility_type", "matched": "matched", "month": "month", "account_class": "account_class",
    "label_flag:operating": "lf_operating", "label_flag:variable": "lf_variable",
    "label_flag:sensitive": "lf_sensitive", "payee_kind": "payee_kind", "facility_id": "facility_id",
    "segment": "segment",   # v23 §2.1
    "section": "section",   # v30 §2.1 / §3 (P&L and balance-sheet rows; "" on every other row)
    "age_band": "age_band",  # v34 §2.1 (ageing rows; "" on every other row)
    "past_terms": "past_terms",  # v35 §2.2 point 4 (ageing rows: yes / no / ""; "" on every other row)
}
# Fields an aggregate may group or count by, and table group_by fields -> txn column (all non-money strings).
_KEY_COLS = {**_COND_COLS, "invoice_no": "invoice_no", "record_id": "record_id", "file_id": "file_id"}
# sum_of(field) -> micro-unit column.
_SUM_OF_COLS = {"units": "units_u", "overtime": "overtime_u"}   # v35 §2.2 point 1: overtime (exact micro-units)

_NUM = re.compile(r"(\d+)(?:\.(\d+))?")
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_FY_QUARTER = re.compile(r"^(FY(?:\d{4}|\d{2}-\d{2}))Q([1-4])$")
_FY = re.compile(r"^FY(?:\d{4}|\d{2}-\d{2})$")
_MONTH = re.compile(r"^M(\d{4})-(\d{2})$")
_DEC_TYPE = re.compile(r"^DECIMAL\((\d+),\s*(\d+)\)$")
_INT_TYPES = {"TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT"}

# n / d as a HUGEINT, rounded half-even, symmetric for negatives (round the magnitude, keep the sign).
# `//` and `%` on integers are exact in DuckDB; d = 0 gives NULL (callers test for zero first anyway).
_RHE_MACRO = """
CREATE MACRO pg_rhe(n, d) AS (
  CASE WHEN n IS NULL OR d IS NULL OR d = 0 THEN NULL
  ELSE (CASE WHEN (n < 0) <> (d < 0) THEN -1 ELSE 1 END)
       * ((abs(n) // abs(d))
          + (CASE WHEN 2 * (abs(n) % abs(d)) > abs(d) THEN 1
                  WHEN 2 * (abs(n) % abs(d)) = abs(d) AND (abs(n) // abs(d)) % 2 = 1 THEN 1
                  ELSE 0 END))
  END
)
"""


class EngineError(RuntimeError):
    """The inputs break an assumption of the contract; the engine refuses rather than guess."""


# ---------------------------------------------------------------------------------------------- helpers

def _s(text: str) -> str:
    """SQL string literal."""
    return "'" + str(text).replace("'", "''") + "'"


def _h(n: int) -> str:
    """Exact HUGEINT literal from a Python int (via text, never a numeric literal parse)."""
    if not isinstance(n, int) or isinstance(n, bool):
        raise TypeError("HUGEINT literal needs an int")
    return f"CAST('{n}' AS HUGEINT)"


def _scale_up(expr: str, k: int) -> str:
    """expr x 10^k (k >= 0), exact."""
    if k < 0:
        raise ValueError("negative scale-up")
    return expr if k == 0 else f"({expr} * {_h(10 ** k)})"


def _rescale(expr: str, frm: int, to: int) -> str:
    """Change the scale of a scaled HUGEINT; going down rounds half-even."""
    if to >= frm:
        return _scale_up(expr, to - frm)
    return f"pg_rhe({expr}, {_h(10 ** (frm - to))})"


def _fmt(v: int, scale: int) -> str:
    """A scaled integer as a fixed decimal string with exactly `scale` places (never "-0.000")."""
    if not isinstance(v, int) or isinstance(v, bool):
        raise EngineError(f"expected an exact integer from DuckDB, got {type(v).__name__}")
    sign = "-" if v < 0 else ""
    a = -v if v < 0 else v
    if scale == 0:
        return f"{sign}{a}"
    p = 10 ** scale
    return f"{sign}{a // p}.{a % p:0{scale}d}"


def _ratio_parts(share: Any) -> tuple[int, int]:
    """Exact numerator/denominator of the tolerance share (a Decimal or a decimal string)."""
    if isinstance(share, Decimal):
        return share.as_integer_ratio()
    if isinstance(share, str):
        m = _NUM.fullmatch(share.strip())
        if m:
            frac = m.group(2) or ""
            return int(m.group(1) + frac), 10 ** len(frac)
    raise EngineError(f"tolerance_share must be a Decimal or decimal string, got {share!r}")


def _money_type_ok(type_name: str) -> bool:
    if type_name in _INT_TYPES:
        return True
    m = _DEC_TYPE.match(type_name)
    return bool(m) and int(m.group(2)) <= MONEY_SCALE


@dataclass(frozen=True)
class _Ctx:
    table: str            # DuckDB table: cid BIGINT, pid VARCHAR, ps DATE, pe DATE, gkey VARCHAR
    gcol: str | None      # txn column the group filter compares with gkey (None = no group filter)


@dataclass
class _Node:
    cte: str              # CTE with columns (cid, v HUGEINT scaled by 10^scale, r VARCHAR)
    scale: int
    rs: list[str]         # SQL selects of (cid, record_id): the base sets behind this node


@dataclass
class _Eval:
    vt: str               # table (cid, v, r), v at `scale` (already rounded to the output scale)
    rt: str               # table (cid, record_id), distinct, only for contexts where r IS NULL
    scale: int


class _Stmt:
    """The CTE list of one compiled statement."""

    def __init__(self) -> None:
        self.ctes: list[str] = []
        self._n = 0

    def new(self) -> str:
        self._n += 1
        return f"n{self._n}"

    def add(self, name: str, sql: str) -> None:
        self.ctes.append(f"{name} AS (\n{sql}\n)")

    def with_sql(self) -> str:
        return "WITH " + ",\n".join(self.ctes)


# ---------------------------------------------------------------------------------------------- engine

class SqlEngine:
    def __init__(self, inputs: EngineInputs) -> None:
        self.inputs = inputs
        self.reg = inputs.registry
        self.con = duckdb.connect(":memory:")
        self.sql_log: list[str] = []
        self._seq = 0
        self._evals: dict[tuple[str, str], _Eval] = {}
        self._busy: set[tuple[str, str]] = set()
        self._prev: dict[str, tuple[_Ctx, str]] = {}
        self._al_class: dict[str, str] = {}     # account-ledger file -> its label rows' account_class
        # v13 days_to_pay: receipt -> [(invoice, micro-units the match settled on it = open before - open after)]
        self._settled: dict[str, list[tuple[str, int]]] = {}

    # -- plumbing --
    def _x(self, sql: str, params: list | None = None):
        self.sql_log.append(sql)
        return self.con.execute(sql, params) if params is not None else self.con.execute(sql)

    def _many(self, sql: str, rows: list) -> None:
        self.sql_log.append(sql)
        if rows:
            self.con.executemany(sql, rows)

    def _name(self, prefix: str) -> str:
        self._seq += 1
        return f"{prefix}_{self._seq}"

    def close(self) -> None:
        self.con.close()

    # -- §2: inputs into DuckDB --
    def _setup(self) -> None:
        self._x(_RHE_MACRO)
        # `cover` = the source kind the file counts as for sources_required (v6 §3); set in _load_txn, NULL = covers
        # nothing (every one of its rows says feeds = no).
        self._x("CREATE TABLE mf (file_id VARCHAR, doc_type VARCHAR, ps DATE, pe DATE, cover VARCHAR)")
        self._many("INSERT INTO mf VALUES (?, ?, CAST(? AS DATE), CAST(? AS DATE), ?)",
                   [(f["file_id"], f["doc_type"], f["period_start"], f["period_end"], f["doc_type"])
                    for f in self.inputs.manifest["files"]])
        self._x("CREATE TABLE flags (category VARCHAR, operating VARCHAR, variable VARCHAR, sensitive VARCHAR)")
        self._many("INSERT INTO flags VALUES (?, ?, ?, ?)",
                   [(cat, f["operating"], f["variable"], f["sensitive"])
                    for cat, f in sorted(self.inputs.label_flags.items())])
        # v20 §2: the packing-credit lenders' party keys, from shared code (pg.compute.facilities), used as given.
        fac = getattr(self.inputs, "facilities", None) or {"packing_credit": []}
        pc = fac.get("packing_credit") or []
        if not isinstance(pc, list) or any(not isinstance(k, str) for k in pc):
            raise EngineError("inputs.facilities.packing_credit must be a list of party keys (v20 §2)")
        self._x("CREATE TABLE pcf (party_key VARCHAR)")
        self._many("INSERT INTO pcf VALUES (?)", [(k,) for k in sorted(set(pc))])
        self._load_facility_inputs()
        self._load_schedules()
        self._load_segments()
        self._load_fs_totals()
        self._load_txn()
        self._load_loan_links()
        self._load_instalments()
        self._load_facility_drawn()
        self._load_material_lines()

    # -- v25 §2/§3: the main material lines and the sales lines with a quantity --
    def _line_fields(self, src: str) -> set[str]:
        return {r[0] for r in self._x(
            f"DESCRIBE SELECT unnest(l) FROM (SELECT unnest(lines) AS l FROM {src})").fetchall()}

    def _load_material_lines(self) -> None:
        """`mm_sup` = the material suppliers; `mm_lines` = the purchase-register lines (record id, qty and value as
        micro-unit HUGEINT) with qty and value not null, whose unit maps to the material unit and whose description
        holds line_text (case ignored) when line_text is not empty. `sl_lines` = the sales-register lines with a qty
        (record id, qty micro-units, unit id or NULL). The unit maps come from `inputs.units.unit_names` as given."""
        units = self.inputs.units or {}
        unit_names = units.get("unit_names") or {}
        self._x("CREATE TABLE mm_map (unit VARCHAR, uid VARCHAR)")
        self._many("INSERT INTO mm_map VALUES (?, ?)",
                   [(k, v) for k, v in sorted(unit_names.items()) if k is not None])
        mm = self.inputs.main_material
        sup: list[str] = []
        if mm is not None:
            sup = mm.get("suppliers") or []
            if (not isinstance(sup, list) or any(not isinstance(k, str) for k in sup)
                    or not isinstance(mm.get("unit"), str) or not isinstance(mm.get("line_text") or "", str)):
                raise EngineError("inputs.main_material must hold a unit id, a supplier list and line_text (v25 §2)")
        self._x("CREATE TABLE mm_sup (party_key VARCHAR)")
        self._many("INSERT INTO mm_sup VALUES (?)", [(k,) for k in sorted(set(sup))])
        files = self.inputs.manifest["files"]
        purchases = [f["file_id"] for f in files if f["doc_type"] == "purchase_register"]
        sales = [f["file_id"] for f in files if f["doc_type"] == "sales_register"]
        self._x("CREATE TABLE mm_lines (record_id VARCHAR, qty_u HUGEINT, value_u HUGEINT)")
        self._x("CREATE TABLE sl_lines (record_id VARCHAR, qty_u HUGEINT, uid VARCHAR)")
        if mm is not None and purchases:
            src = self._parquet(purchases)
            flds = self._line_fields(src)
            if {"qty", "value", "unit"} <= flds:
                self._check_money_cols(f"(SELECT unnest(lines) AS l FROM {src})",
                                       ["struct_extract(l, 'qty') AS qty", "struct_extract(l, 'value') AS value"])
                text = mm.get("line_text") or ""
                desc = ("CAST(struct_extract(l, 'description') AS VARCHAR)" if "description" in flds
                        else "CAST(NULL AS VARCHAR)")
                cond = "" if text == "" else "AND contains(lower(x.d), lower(?))"
                self._x(f"""INSERT INTO mm_lines
SELECT x.record_id, x.qty_u, x.value_u
FROM (SELECT CAST(record_id AS VARCHAR) AS record_id,
             CAST(CAST(struct_extract(l, 'qty') AS DECIMAL(38,6)) * 1000000 AS HUGEINT) AS qty_u,
             CAST(CAST(struct_extract(l, 'value') AS DECIMAL(38,6)) * 1000000 AS HUGEINT) AS value_u,
             CAST(struct_extract(l, 'unit') AS VARCHAR) AS unit, {desc} AS d
      FROM (SELECT record_id, unnest(lines) AS l FROM {src})) x
JOIN mm_map m ON m.unit = x.unit
WHERE x.qty_u IS NOT NULL AND x.value_u IS NOT NULL AND m.uid = ? {cond}""",
                        [mm["unit"]] + ([text] if text else []))
        if sales:
            src = self._parquet(sales)
            flds = self._line_fields(src)
            if "qty" in flds:
                self._check_money_cols(f"(SELECT unnest(lines) AS l FROM {src})", ["struct_extract(l, 'qty') AS qty"])
                unit = "CAST(struct_extract(l, 'unit') AS VARCHAR)" if "unit" in flds else "CAST(NULL AS VARCHAR)"
                self._x(f"""INSERT INTO sl_lines
SELECT x.record_id, x.qty_u, m.uid
FROM (SELECT CAST(record_id AS VARCHAR) AS record_id,
             CAST(CAST(struct_extract(l, 'qty') AS DECIMAL(38,6)) * 1000000 AS HUGEINT) AS qty_u,
             {unit} AS unit
      FROM (SELECT record_id, unnest(lines) AS l FROM {src})) x
LEFT JOIN mm_map m ON m.unit = x.unit
WHERE x.qty_u IS NOT NULL""")
        n1, m1 = self._x("SELECT count(*), coalesce(max(greatest(abs(qty_u), abs(value_u))), 0) FROM mm_lines"
                         ).fetchone()
        n2, m2 = self._x("SELECT count(*), coalesce(max(abs(qty_u)), 0) FROM sl_lines").fetchone()
        if (n1 + 1) * m1 >= SUM_GUARD or (n2 + 1) * m2 >= SUM_GUARD:
            raise EngineError("line quantities or values too large for exact HUGEINT sums")

    # -- v23 §2: each party segment and the receivable age bands (shared code), used as given --
    def _load_segments(self) -> None:
        segs = getattr(self.inputs, "segments", None) or {}
        if not isinstance(segs, dict) or any(not isinstance(k, str) or not isinstance(v, str) or v == ""
                                             for k, v in segs.items()):
            raise EngineError("inputs.segments must map party keys to segment names (v23 §2)")
        self._x("CREATE TABLE seg (party_key VARCHAR, segment VARCHAR)")
        self._many("INSERT INTO seg VALUES (?, ?)", sorted(segs.items()))
        bands = getattr(self.inputs, "receivable_age_bands", None)
        if bands is None:
            bands = [30, 60, 90]
        if (not isinstance(bands, list) or not bands
                or any(not isinstance(b, int) or isinstance(b, bool) or b < 0 for b in bands)
                or any(bands[i] >= bands[i + 1] for i in range(len(bands) - 1))):
            raise EngineError("inputs.receivable_age_bands must be a rising list of whole days (v23 §2)")
        self._age_bands = list(bands)

    # -- v36 §2.3: printed totals of audited statements (shared code, pg.compute.fs_totals), used as given --
    _FS_TOTALS = ("total_assets", "total_liabilities", "total_equity", "revenue", "net_income", "cash_beginning",
                  "cash_ending", "net_cash_operating", "net_cash_investing", "net_cash_financing")

    def _load_fs_totals(self) -> None:
        ft = getattr(self.inputs, "fs_totals", None)
        if ft is None:
            ft = {}
        bad = 'inputs.fs_totals must be {total: {ISO date: {file_id: exact decimal string}}} (v36 §2.3)'
        if not isinstance(ft, dict):
            raise EngineError(bad)
        rows = []
        for total, by_date in sorted(ft.items()):
            if total not in self._FS_TOTALS or not isinstance(by_date, dict):
                raise EngineError(f"{bad}: bad total {total!r}")
            for d, by_file in sorted(by_date.items()):
                if not isinstance(d, str) or not _ISO_DATE.fullmatch(d) or not isinstance(by_file, dict):
                    raise EngineError(f"{bad}: bad date {d!r} under {total!r}")
                try:
                    date.fromisoformat(d)
                except ValueError:
                    raise EngineError(f"{bad}: bad date {d!r} under {total!r}") from None
                for fid, text in sorted(by_file.items()):
                    if not isinstance(fid, str):
                        raise EngineError(f"{bad}: bad file id {fid!r}")
                    rows.append((total, d, fid, str(self._printed_u(text, total, d, fid))))
        self._x("CREATE TABLE fst (total VARCHAR, d DATE, file_id VARCHAR, v_u HUGEINT)")
        self._many("INSERT INTO fst VALUES (?, CAST(? AS DATE), ?, CAST(? AS HUGEINT))", rows)

    @staticmethod
    def _printed_u(text: Any, total: str, d: str, fid: str) -> int:
        """A printed total (an exact decimal string, signed as printed) as exact micro-units; never through a float."""
        where = f"inputs.fs_totals[{total!r}][{d!r}][{fid!r}]"
        if not isinstance(text, str):
            raise EngineError(f"{where} is not a decimal string (v36 §2.3)")
        try:
            v = Decimal(text)
        except Exception:
            raise EngineError(f"{where} = {text!r} is not a decimal string (v36 §2.3)") from None
        if not v.is_finite():
            raise EngineError(f"{where} = {text!r} is not a decimal string (v36 §2.3)")
        u = v.scaleb(MONEY_SCALE)
        if u != u.to_integral_value():
            raise EngineError(f"{where} = {text!r} has more than 6 decimal places (v36 §2.3)")
        return int(u)

    @staticmethod
    def _pt_reason(control: str) -> str:
        """v36 §2.3 point 3: the not_measurable reason of printed_total(control) for the context row `c` (NULL when
        exactly one file prints it at P's last day of a fiscal-year period)."""
        n = f"(SELECT count(DISTINCT f.file_id) FROM fst f WHERE f.total = {_s(control)} AND f.d = c.pe)"
        return (f"(CASE WHEN NOT regexp_full_match(c.pid, '{_FY.pattern[1:-1]}') THEN 'annual_figure_only' "
                f"WHEN {n} = 0 THEN 'source_missing' WHEN {n} > 1 THEN 'more_than_one_statement' "
                f"ELSE CAST(NULL AS VARCHAR) END)")

    def _printed_total(self, n: dict[str, Any], ctx: _Ctx, st: _Stmt) -> _Node:
        """printed_total(<total>) (v36 §2.3): the one printed value at P's last day, exact, signed as printed (scale
        6). It reads no record-table rows (§3.1: adds none to record_count)."""
        control = n.get("control")
        if n.get("args") or control not in self._FS_TOTALS:
            raise EngineError(f"printed_total: bad control {control!r} (v36 §2.3)")
        name = st.new()
        r = self._pt_reason(control)
        st.add(name, f"""SELECT c.cid,
       CASE WHEN {r} IS NULL THEN (SELECT max(f.v_u) FROM fst f WHERE f.total = {_s(control)} AND f.d = c.pe) END AS v,
       {r} AS r
FROM {ctx.table} c""")
        return _Node(name, MONEY_SCALE, [])

    @staticmethod
    def _pt_controls(n: Any, out: list[str]) -> list[str]:
        """The printed_total controls of a formula AST in left-to-right order (not through metric() references)."""
        if isinstance(n, dict):
            if n.get("op") == "func" and n.get("fn") == "printed_total":
                out.append(n.get("control"))
            for k in ("args", "arg", "where"):
                v = n.get(k)
                if isinstance(v, (dict, list)):
                    SqlEngine._pt_controls(v, out)
        elif isinstance(n, list):
            for v in n:
                SqlEngine._pt_controls(v, out)
        return out

    def _pts_reason(self, ast: dict[str, Any]) -> str:
        """v36 §2.3 point 3, whose reason it is: the first printed_total of the metric's own formula (left to right)
        that is not measurable in P gives the metric its reason, never depends_not_measurable."""
        ctrls = self._pt_controls(ast, [])
        if not ctrls:
            return "CAST(NULL AS VARCHAR)"
        return "coalesce(" + ", ".join(self._pt_reason(c) for c in ctrls) + ", CAST(NULL AS VARCHAR))"

    # -- v35 §2.2 point 4: past_terms of each ageing record (shared code, pg.compute.past_terms), used as given --
    def _load_past_terms(self) -> None:
        pt = getattr(self.inputs, "ageing_past_terms", None)
        if pt is None:
            pt = {}
        if not isinstance(pt, dict) or any(not isinstance(k, str) or v not in ("yes", "no", "")
                                           for k, v in pt.items()):
            raise EngineError('inputs.ageing_past_terms must map record ids to "yes", "no" or "" (v35 §2.2)')
        self._x("CREATE TABLE apt (record_id VARCHAR, past_terms VARCHAR)")
        self._many("INSERT INTO apt VALUES (?, ?)", sorted(pt.items()))

    # -- v21 §2: facility facts and the bank lines split off to a facility (shared code), used as given --
    @staticmethod
    def _limit_u(text: Any, fact_id: Any) -> int:
        """A facility fact's `limit` (an exact decimal string) as exact micro-units; never through a float."""
        if not isinstance(text, str):
            raise EngineError(f"facility fact {fact_id!r}: limit is not a decimal string (v21 §2)")
        try:
            d = Decimal(text)
        except Exception:
            raise EngineError(f"facility fact {fact_id!r}: limit {text!r} is not a decimal string (v21 §2)") from None
        if not d.is_finite():
            raise EngineError(f"facility fact {fact_id!r}: limit {text!r} is not a decimal string (v21 §2)")
        u = d.scaleb(MONEY_SCALE)
        if u != u.to_integral_value():
            raise EngineError(f"facility fact {fact_id!r}: limit {text!r} has more than 6 decimal places (v21 §2)")
        return int(u)

    def _load_facility_inputs(self) -> None:
        facts = getattr(self.inputs, "facility_facts", None) or []
        if not isinstance(facts, list):
            raise EngineError("inputs.facility_facts must be a list (v21 §2)")
        rows = []
        for f in facts:
            if not isinstance(f, dict):
                raise EngineError("inputs.facility_facts holds an entry that is not an object (v21 §2)")
            for k in ("fact_id", "party_key", "facility_id", "currency", "as_at"):
                if not isinstance(f.get(k), str):
                    raise EngineError(f"facility fact {f.get('fact_id')!r}: {k} is not a string (v21 §2)")
            try:
                if date.fromisoformat(f["as_at"]).isoformat() != f["as_at"]:
                    raise ValueError
            except ValueError:
                raise EngineError(f"facility fact {f['fact_id']!r}: as_at {f['as_at']!r} is not an ISO date "
                                  "(v21 §2)") from None
            rows.append((f["fact_id"], f["party_key"], f["facility_id"],
                         str(self._limit_u(f.get("limit"), f["fact_id"])), f["currency"], f["as_at"]))
        if len({r[0] for r in rows}) != len(rows):
            raise EngineError("inputs.facility_facts has two entries with one fact_id (v21 §2)")
        self._x("CREATE TABLE ffact (fact_id VARCHAR, party_key VARCHAR, facility_id VARCHAR, limit_u HUGEINT, "
                "currency VARCHAR, as_at DATE)")
        self._many("INSERT INTO ffact VALUES (?, ?, ?, CAST(? AS HUGEINT), ?, CAST(? AS DATE))", rows)
        fl = getattr(self.inputs, "facility_lines", None) or {}
        by_rec = (fl.get("by_record") or {}) if isinstance(fl, dict) else None
        if not isinstance(by_rec, dict) or any(not isinstance(k, str) or not isinstance(v, str)
                                               for k, v in by_rec.items()):
            raise EngineError("inputs.facility_lines.by_record must map record ids to facility strings (v21 §2)")
        self._x("CREATE TABLE flines (record_id VARCHAR, fid VARCHAR)")
        self._many("INSERT INTO flines VALUES (?, ?)", sorted(by_rec.items()))

    # -- v22 §2: repayment schedules (shared code), used as given --
    @staticmethod
    def _sched_u(text: Any, fact_id: Any, what: str) -> int:
        """A schedule row's principal or interest (an exact decimal string) as exact micro-units; never a float."""
        if not isinstance(text, str):
            raise EngineError(f"schedule {fact_id!r}: {what} is not a decimal string (v22 §2)")
        try:
            d = Decimal(text)
        except Exception:
            raise EngineError(f"schedule {fact_id!r}: {what} {text!r} is not a decimal string (v22 §2)") from None
        if not d.is_finite():
            raise EngineError(f"schedule {fact_id!r}: {what} {text!r} is not a decimal string (v22 §2)")
        u = d.scaleb(MONEY_SCALE)
        if u != u.to_integral_value():
            raise EngineError(f"schedule {fact_id!r}: {what} {text!r} has more than 6 decimal places (v22 §2)")
        return int(u)

    def _load_schedules(self) -> None:
        """`sfact` (fact_id, party_key, fkey) and `srow` (fact_id, fkey, ridx, due, principal_u, interest_u,
        currency): the facility key is party_key, or party_key/facility_id; ridx is the row order as given;
        an empty interest is 0."""
        scheds = getattr(self.inputs, "schedules", None) or []
        if not isinstance(scheds, list):
            raise EngineError("inputs.schedules must be a list (v22 §2)")
        facts, rows = [], []
        for s in scheds:
            if not isinstance(s, dict):
                raise EngineError("inputs.schedules holds an entry that is not an object (v22 §2)")
            fid, pk, fac = s.get("fact_id"), s.get("party_key"), s.get("facility_id")
            if not isinstance(fid, str) or not isinstance(pk, str):
                raise EngineError(f"schedule {fid!r}: fact_id and party_key must be strings (v22 §2)")
            if fac is not None and not isinstance(fac, str):
                raise EngineError(f"schedule {fid!r}: facility_id must be a string or null (v22 §2)")
            fkey = pk if fac is None else f"{pk}/{fac}"
            facts.append((fid, pk, fkey))
            srows = s.get("rows")
            if not isinstance(srows, list):
                raise EngineError(f"schedule {fid!r}: rows must be a list (v22 §2)")
            for i, r in enumerate(srows):
                if not isinstance(r, dict):
                    raise EngineError(f"schedule {fid!r}: a row is not an object (v22 §2)")
                due, cur = r.get("due_date"), r.get("currency")
                try:
                    if not isinstance(due, str) or date.fromisoformat(due).isoformat() != due:
                        raise ValueError
                except ValueError:
                    raise EngineError(f"schedule {fid!r}: due_date {due!r} is not an ISO date (v22 §2)") from None
                if not isinstance(cur, str):
                    raise EngineError(f"schedule {fid!r}: currency is not a string (v22 §2)")
                intr = r.get("interest")
                iu = 0 if intr == "" else self._sched_u(intr, fid, "interest")
                rows.append((fid, fkey, i, due, str(self._sched_u(r.get("principal"), fid, "principal")), str(iu),
                             cur))
        if len({f[0] for f in facts}) != len(facts):
            raise EngineError("inputs.schedules has two entries with one fact_id (v22 §2)")
        self._x("CREATE TABLE sfact (fact_id VARCHAR, party_key VARCHAR, fkey VARCHAR)")
        self._many("INSERT INTO sfact VALUES (?, ?, ?)", facts)
        self._x("CREATE TABLE srow (fact_id VARCHAR, fkey VARCHAR, ridx BIGINT, due DATE, principal_u HUGEINT, "
                "interest_u HUGEINT, currency VARCHAR)")
        self._many("INSERT INTO srow VALUES (?, ?, ?, CAST(? AS DATE), CAST(? AS HUGEINT), CAST(? AS HUGEINT), ?)",
                   rows)

    # -- v26 §2/§3: loan ledgers a person linked to a facility, and whether each ties to its lender statements --
    @staticmethod
    def _eod(st: "_Stmt", rows: str, q: str) -> str:
        """End-of-day balance (v26 §3) of row sets keyed by k: `rows` gives (k, record_id, date, seq, balance_u,
        signed_u), `q` gives (k, d). Per (k, d): the last row with date <= d in (date, seq, record_id) order gives its
        balance; with none, the first row gives balance minus signed. Returns a CTE (k, d, bv, record_id); a key with
        no rows gives bv and record_id null."""
        r, pk, out = st.new(), st.new(), st.new()
        st.add(r, f"""SELECT x.*, row_number() OVER (PARTITION BY x.k ORDER BY x.date, x.seq, x.record_id) AS rn
FROM ({rows}) x""")
        st.add(pk, f"""SELECT q.k, q.d, max(r.rn) AS rn
FROM (SELECT DISTINCT k, d FROM ({q})) q LEFT JOIN {r} r ON r.k = q.k AND r.date <= q.d
GROUP BY q.k, q.d""")
        st.add(out, f"""SELECT p.k, p.d,
       CASE WHEN p.rn IS NOT NULL THEN r.balance_u ELSE r.balance_u - r.signed_u END AS bv, r.record_id
FROM {pk} p LEFT JOIN {r} r ON r.k = p.k AND r.rn = coalesce(p.rn, 1)""")
        return out

    _LS_ROWS = ("SELECT lc.facility AS k, t.record_id, t.date, t.seq, t.balance_u, t.signed_u "
                "FROM txn t JOIN lctl lc ON lc.file_id = t.file_id WHERE t.doc_type = 'lender'")
    _LL_ROWS = ("SELECT x.facility AS k, t.record_id, t.date, t.seq, t.balance_u, t.signed_u "
                "FROM txn t JOIN llink x ON x.file_id = t.file_id WHERE t.doc_type = 'ledger'")

    @staticmethod
    def _stmt_cov(fac: str, end: str) -> str:
        """v9 §3: a lender-statement file of facility `fac` covers the period ending `end`."""
        return ("EXISTS (SELECT 1 FROM mf JOIN lctl lc ON lc.file_id = mf.file_id "
                "WHERE mf.cover = 'lender_statement' AND mf.ps IS NOT NULL "
                f"AND mf.ps <= {end} AND {end} <= lc.stmt AND lc.facility = {fac})")

    @staticmethod
    def _ledger_cov(fac: str, end: str) -> str:
        """v26 §3: the linked ledger of facility `fac` ties and one linked file (not all feeds = no) covers `end`."""
        return (f"({fac} IN (SELECT facility FROM ltie WHERE tied) AND EXISTS (SELECT 1 FROM llink x "
                f"JOIN mf ON mf.file_id = x.file_id WHERE x.facility = {fac} AND mf.cover IS NOT NULL "
                f"AND mf.ps IS NOT NULL AND mf.pe IS NOT NULL AND mf.ps <= {end} AND {end} <= mf.pe))")

    def _load_instalments(self) -> None:
        """v27 §2: `inst` (party_key, ds, de) from inputs.instalments.by_party, used as given; each span inclusive."""
        ins = getattr(self.inputs, "instalments", None) or {}
        by = ins.get("by_party") or {}
        if not isinstance(by, dict):
            raise EngineError("inputs.instalments.by_party must be a mapping (v27 §2)")
        rows = []
        for pk, spans in sorted(by.items()):
            if not isinstance(pk, str) or not isinstance(spans, list):
                raise EngineError("inputs.instalments.by_party must map a party key to date spans (v27 §2)")
            for sp in spans:
                if (not isinstance(sp, (list, tuple)) or len(sp) != 2
                        or any(not isinstance(x, str) for x in sp)):
                    raise EngineError("inputs.instalments spans must be [start, end] ISO dates (v27 §2)")
                try:
                    a, b = date.fromisoformat(sp[0]), date.fromisoformat(sp[1])
                except ValueError as e:
                    raise EngineError(f"inputs.instalments span {sp!r} is not ISO dates (v27 §2)") from e
                rows.append((pk, a, b))
        self._x("CREATE TABLE inst (party_key VARCHAR, ds DATE, de DATE)")
        self._many("INSERT INTO inst VALUES (?, ?, ?)", sorted(set(rows)))

    def _load_loan_links(self) -> None:
        """v26: `llink` (facility, file_id) from inputs.loan_links.by_facility, used as given; `ltie` one row per
        linked facility that a lender statement prints: D = the distinct statement dates inside the period of at
        least one linked file; tied when D is not empty and at every d the end-of-day balances are equal exactly.
        A linked facility with no ledger row in the record table has no balance: every d is a difference."""
        ll = getattr(self.inputs, "loan_links", None) or {}
        by = ll.get("by_facility") or {}
        if not isinstance(by, dict):
            raise EngineError("inputs.loan_links.by_facility must be a mapping (v26 §2)")
        rows = []
        for ref, fids in sorted(by.items()):
            if not isinstance(ref, str) or not isinstance(fids, list) or any(not isinstance(f, str) for f in fids):
                raise EngineError("inputs.loan_links.by_facility must map a facility_ref to file ids (v26 §2)")
            rows += [(ref, f) for f in sorted(set(fids))]
        self._x("CREATE TABLE llink (facility VARCHAR, file_id VARCHAR)")
        self._many("INSERT INTO llink VALUES (?, ?)", rows)
        st = _Stmt()
        dq = st.new()
        st.add(dq, f"""SELECT DISTINCT s.k, s.date AS d
FROM ({self._LS_ROWS}) s
WHERE s.k IN (SELECT facility FROM llink)
  AND EXISTS (SELECT 1 FROM llink x JOIN mf ON mf.file_id = x.file_id
              WHERE x.facility = s.k AND s.date BETWEEN mf.ps AND mf.pe)""")
        es = self._eod(st, self._LS_ROWS, f"SELECT k, d FROM {dq}")
        el = self._eod(st, self._LL_ROWS, f"SELECT k, d FROM {dq}")
        cmp_ = st.new()
        st.add(cmp_, f"""SELECT q.k, q.d, a.bv AS sb, b.bv AS lb,
       (a.bv IS NULL OR b.bv IS NULL OR a.bv <> b.bv) AS diff
FROM {dq} q JOIN {es} a ON a.k = q.k AND a.d = q.d JOIN {el} b ON b.k = q.k AND b.d = q.d""")
        self._x(f"""CREATE TABLE ltie AS
{st.with_sql()}
SELECT f.facility, CAST(count(c.d) AS BIGINT) AS n,
       count(c.d) > 0 AND NOT coalesce(bool_or(c.diff), FALSE) AS tied,
       min(c.d) FILTER (WHERE c.diff) AS fd
FROM (SELECT DISTINCT facility FROM llink WHERE facility IN (SELECT facility FROM lctl)) f
LEFT JOIN {cmp_} c ON c.k = f.facility
GROUP BY f.facility""")
        self._x(f"""CREATE TABLE ltie_fd AS
{st.with_sql()}
SELECT t.facility, c.sb, c.lb FROM ltie t JOIN {cmp_} c ON c.k = t.facility AND c.d = t.fd""")

    def _balance_owed(self, ctx: _Ctx, st: _Stmt) -> _Node:
        """balance_owed() (v26 §3): per facility (each lctl facility), the statement balance at the end of the
        period last day when a statement covers the period, else the linked ledger balance when it stands in; the
        sum over facilities. A facility covered by neither (or no facility) gives source_missing (the sources check
        says the same first). Not allowed under a group filter. Base set: the rows whose balance was used."""
        if ctx.gcol:
            raise EngineError("balance_owed is not allowed under a group filter (CONTRACT §3)")
        fc = st.new()
        st.add(fc, f"""SELECT c.cid, c.pe AS d, f.facility AS k,
       {self._stmt_cov('f.facility', 'c.pe')} AS sc,
       {self._ledger_cov('f.facility', 'c.pe')} AS lg
FROM {ctx.table} c CROSS JOIN (SELECT DISTINCT facility FROM lctl) f""")
        es = self._eod(st, self._LS_ROWS, f"SELECT k, d FROM {fc} WHERE sc")
        el = self._eod(st, self._LL_ROWS, f"SELECT k, d FROM {fc} WHERE lg AND NOT sc")
        used, name = st.new(), st.new()
        st.add(used, f"""SELECT f.cid, f.k, f.sc OR f.lg AS ok,
       CASE WHEN f.sc THEN a.bv WHEN f.lg THEN b.bv END AS bv,
       CASE WHEN f.sc THEN a.record_id WHEN f.lg THEN b.record_id END AS record_id
FROM {fc} f
LEFT JOIN {es} a ON f.sc AND a.k = f.k AND a.d = f.d
LEFT JOIN {el} b ON f.lg AND NOT f.sc AND b.k = f.k AND b.d = f.d""")
        st.add(name, f"""SELECT c.cid,
       CASE WHEN x.cid IS NULL OR x.bad > 0 OR x.nulls > 0 THEN NULL ELSE x.v END AS v,
       CASE WHEN x.cid IS NULL OR x.bad > 0 THEN 'source_missing' END AS r
FROM {ctx.table} c
LEFT JOIN (SELECT cid, CAST(sum(bv) AS HUGEINT) AS v, count(*) FILTER (WHERE NOT ok) AS bad,
                  count(*) FILTER (WHERE ok AND bv IS NULL) AS nulls
           FROM {used} GROUP BY cid) x ON x.cid = c.cid""")
        return _Node(name, MONEY_SCALE, [f"SELECT cid, record_id FROM {used} WHERE ok AND record_id IS NOT NULL"])

    def _load_facility_drawn(self) -> None:
        """v21 §3 `unused_limits()`: per facility fact, the balance owed on its as_at, read from the lender rows of the
        files whose facility_ref equals the fact facility_id exactly and that cover as_at (period_start <= as_at <=
        statement_date): the balance of the last such row dated on or before as_at in (date, seq, record_id) order,
        else the first row balance minus its signed amount. A fact with no such row is not in `fdrawn`. The row read
        is kept for record_count (§3.1)."""
        self._x("""CREATE TABLE fdrawn AS
WITH fr AS (
  SELECT f.fact_id, f.as_at, t.record_id, t.date, t.seq, t.balance_u, t.signed_u
  FROM ffact f
  JOIN lctl lc ON lc.facility = f.facility_id
  JOIN mf ON mf.file_id = lc.file_id
  JOIN txn t ON t.file_id = lc.file_id AND t.doc_type = 'lender'
  WHERE mf.ps IS NOT NULL AND mf.ps <= f.as_at AND f.as_at <= lc.stmt),
bf AS (
  SELECT fact_id, record_id, balance_u AS bv,
         row_number() OVER (PARTITION BY fact_id ORDER BY date DESC, seq DESC, record_id DESC) AS rn
  FROM fr WHERE date <= as_at),
fi AS (
  SELECT fact_id, record_id, balance_u - signed_u AS bv,
         row_number() OVER (PARTITION BY fact_id ORDER BY date, seq, record_id) AS rn
  FROM fr)
SELECT a.fact_id,
       CASE WHEN b.fact_id IS NOT NULL THEN b.bv ELSE a.bv END AS drawn_u,
       CASE WHEN b.fact_id IS NOT NULL THEN b.record_id ELSE a.record_id END AS record_id
FROM fi a LEFT JOIN bf b ON b.fact_id = a.fact_id AND b.rn = 1
WHERE a.rn = 1""")
        nulls = self._x("SELECT count(*) FROM fdrawn WHERE drawn_u IS NULL").fetchone()[0]
        if nulls:
            raise EngineError(f"{nulls} facility facts read a lender row with no balance (v21 §3)")

    def _parquet(self, file_ids: list[str]) -> str:
        rec = Path(self.inputs.fact_store_dir) / "records"
        paths = ", ".join(_s((rec / f"{fid}.parquet").as_posix()) for fid in file_ids)
        return f"read_parquet([{paths}], union_by_name = true)"

    def _check_money_cols(self, src: str, cols: list[str]) -> None:
        for name, typ, *_ in self._x(f"DESCRIBE SELECT {', '.join(cols)} FROM {src}").fetchall():
            if not _money_type_ok(typ):
                raise EngineError(f"column {name} is {typ}; money needs DECIMAL with scale <= 6")

    _RATE = re.compile(r"(\d+)(?:\.(\d+))?")

    def _load_sales_rates(self, sales_files: list[dict]) -> None:
        """v32 §2.1: table `srate(file_id, cur, rate, rnum, rden)`, one row per printed rate of a sales-register file
        whose manifest `controls.conversion.to` is the job's currency. `rate` is the printed string as given;
        rate = rnum / rden exactly (integer digits over a power of ten; never a float)."""
        rows = []
        for f in sales_files:
            conv = (f.get("controls") or {}).get("conversion")
            if not isinstance(conv, dict) or conv.get("to") != self.inputs.currency:
                continue
            rates = conv.get("rates") or {}
            if not isinstance(rates, dict):
                raise EngineError(f"sales register {f['file_id']}: controls.conversion.rates is not a map (v32 §2.1)")
            for cur, text in sorted(rates.items()):
                m = self._RATE.fullmatch(text) if isinstance(text, str) else None
                if not m:
                    raise EngineError(f"sales register {f['file_id']}: rate {cur} = {text!r} is not an exact decimal "
                                      "string (v32 §2.1)")
                frac = m.group(2) or ""
                rows.append((f["file_id"], cur, text, str(int(m.group(1) + frac)), str(10 ** len(frac))))
        self._x("CREATE TABLE srate (file_id VARCHAR, cur VARCHAR, rate VARCHAR, rnum HUGEINT, rden HUGEINT)")
        self._many("INSERT INTO srate VALUES (?, ?, ?, CAST(? AS HUGEINT), CAST(? AS HUGEINT))", rows)

    def _load_txn(self) -> None:
        files = self.inputs.manifest["files"]
        known = {"bank_statement", "sales_register", "trial_balance", "general_ledger", "account_ledger",
                 "lender_statement", "purchase_register", "credit_card_statement",
                 "profit_and_loss", "balance_sheet",   # profit_and_loss: v30; balance_sheet: v31
                 *self._V34_TYPES}                     # v34 §2.1: the six remaining types
        other = sorted({f["doc_type"] for f in files} - known)
        if other:
            raise EngineError(f"no record-table rule for doc_type(s) {other} (CONTRACT §2.1 covers {sorted(known)})")
        bank = [f["file_id"] for f in files if f["doc_type"] == "bank_statement"]
        sales = [f["file_id"] for f in files if f["doc_type"] == "sales_register"]
        purchases = [f["file_id"] for f in files if f["doc_type"] == "purchase_register"]
        tbs = [f["file_id"] for f in files if f["doc_type"] == "trial_balance"]
        gls = [f["file_id"] for f in files if f["doc_type"] == "general_ledger"]
        als = [f for f in files if f["doc_type"] == "account_ledger"]
        lenders = [f for f in files if f["doc_type"] == "lender_statement"]
        cards = [f["file_id"] for f in files if f["doc_type"] == "credit_card_statement"]
        pls = [f["file_id"] for f in files if f["doc_type"] == "profit_and_loss"]     # v30
        bss = [f["file_id"] for f in files if f["doc_type"] == "balance_sheet"]       # v31
        # v9 §2.1: every lender-statement file names its facility and its statement date, or the engine refuses.
        # `lctl` keeps them per file for the record table (bank_account = "facility:" + ref) and for §3 coverage.
        lctl_rows = []
        for f in lenders:
            ctl = f.get("controls") or {}
            ref, sd = ctl.get("facility_ref"), ctl.get("statement_date")
            if not isinstance(ref, str) or ref == "":
                raise EngineError(f"lender statement {f['file_id']} has no controls.facility_ref (v9 §2.1); refusing")
            if not isinstance(sd, str) or not _ISO_DATE.fullmatch(sd):
                raise EngineError(f"lender statement {f['file_id']} has no ISO controls.statement_date (v9 §2.1); "
                                  "refusing")
            try:
                date.fromisoformat(sd)
            except ValueError:
                raise EngineError(f"lender statement {f['file_id']} has statement_date {sd!r}, not a real date "
                                  "(v9 §2.1); refusing") from None
            lctl_rows.append((f["file_id"], ref, sd))
        self._x("CREATE TABLE lctl (file_id VARCHAR, facility VARCHAR, stmt DATE)")
        self._many("INSERT INTO lctl VALUES (?, ?, CAST(? AS DATE))", lctl_rows)
        # Labels first: trial-balance and ledger rows take their date, class and use from them (v5/v6 §2.1). Bank and
        # sales rows never read account_class / as_at (their account_class is `n/a` by the contract), so a labels
        # file without them is accepted only when no trial balance or ledger is frozen. Likewise `feeds` (v6): a
        # labels file without it is read as "every row feeds" only when no ledger is frozen (no bank-source choice
        # can exist without a bank book).
        lab_src = f"read_parquet({_s(Path(self.inputs.labels_path).as_posix())})"
        lab_cols = {r[0] for r in self._x(f"DESCRIBE SELECT * FROM {lab_src}").fetchall()}
        if {"account_class", "as_at"} <= lab_cols:
            v5_cols = "CAST(account_class AS VARCHAR) AS account_class, coalesce(CAST(as_at AS VARCHAR), '') AS as_at"
        elif tbs or gls or als or lenders or bss or any(f["doc_type"] == "ageing" for f in files):
            raise EngineError("labels have no account_class / as_at columns, needed for trial-balance, ledger, "
                              "lender-statement, balance-sheet and ageing rows (v5/v6/v9/v31/v34 §2)")
        else:
            v5_cols = "CAST(NULL AS VARCHAR) AS account_class, '' AS as_at"
        if "feeds" in lab_cols:
            feeds_col = "CAST(feeds AS VARCHAR) AS feeds"
        elif gls or als:
            raise EngineError("labels have no feeds column, needed when a ledger is frozen (v6 §2)")
        else:
            feeds_col = "'yes' AS feeds"
        # v7 §2: `bank_account` (`main` / `book:<file_id>` on bank rows, `""` elsewhere). Without the column every
        # bank row reads as `main`; here a missing or empty value is stored as "" and read as `main` on bank rows
        # (txn.bank_account, and §3 "a row with no bank account counts as main").
        if "bank_account" in lab_cols:
            acct_col = "coalesce(CAST(bank_account AS VARCHAR), '') AS bank_account"
        else:
            acct_col = "'' AS bank_account"
        # v19 §2: `payee_kind` (step 7's person vote) on bank rows; a missing column or a null reads as `unconfirmed`
        # on bank rows (applied in txn) and `n/a` on every other row.
        if "payee_kind" in lab_cols:
            pk_col = "CAST(payee_kind AS VARCHAR) AS payee_kind"
        else:
            pk_col = "CAST(NULL AS VARCHAR) AS payee_kind"
        self._x(f"""CREATE TABLE lab AS
SELECT CAST(record_id AS VARCHAR) AS record_id, CAST(file_id AS VARCHAR) AS file_id,
       CAST(party_key AS VARCHAR) AS party_key,
       CAST(category AS VARCHAR) AS category, CAST(hold AS VARCHAR) AS hold,
       {v5_cols}, {feeds_col}, {acct_col}, {pk_col}
FROM {lab_src}""")
        dup = self._x("SELECT record_id FROM lab GROUP BY record_id HAVING count(*) > 1 ORDER BY 1 LIMIT 5").fetchall()
        if dup:
            raise EngineError(f"labels have more than one row for {[d[0] for d in dup]}")
        bad_feeds = self._x("SELECT count(*) FROM lab WHERE feeds IS NULL OR feeds NOT IN ('yes', 'no')").fetchone()[0]
        if bad_feeds:
            raise EngineError(f"{bad_feeds} label rows have a feeds value that is not yes/no (v6 §2)")

        # v6 §3 sources_required: a bank-class account ledger counts as a bank_statement source; a file whose label
        # rows all say feeds = no covers nothing.
        al_class: dict[str, str] = {}
        for f in als:
            classes = [r[0] for r in self._x("SELECT DISTINCT account_class FROM lab WHERE file_id = ? ORDER BY 1",
                                               [f["file_id"]]).fetchall()]
            if len(classes) > 1:
                raise EngineError(f"account ledger {f['file_id']} has rows of more than one account_class {classes}")
            al_class[f["file_id"]] = classes[0] if classes else ""
            self._al_class[f["file_id"]] = al_class[f["file_id"]]
            if al_class[f["file_id"]] == "bank":
                self._x("UPDATE mf SET cover = 'bank_statement' WHERE file_id = ?", [f["file_id"]])
        self._x("""UPDATE mf SET cover = NULL
WHERE EXISTS (SELECT 1 FROM lab WHERE lab.file_id = mf.file_id)
  AND NOT EXISTS (SELECT 1 FROM lab WHERE lab.file_id = mf.file_id AND lab.feeds = 'yes')""")

        self._x("CREATE TABLE tbcov (file_id VARCHAR, as_at DATE)")   # v5 §3: a trial balance covers its as-at date
        parts = []
        if bank:
            src = self._parquet(bank)
            self._check_money_cols(src, ["amount", "balance"])
            # v19 §7: the frozen check_number feeds `biggest_payments_rows` voucher (a string, never a number).
            bank_cols = {r[0] for r in self._x(f"DESCRIBE SELECT * FROM {src}").fetchall()}
            chk = "CAST(check_number AS VARCHAR)" if "check_number" in bank_cols else "CAST(NULL AS VARCHAR)"
            self._x(f"""CREATE TABLE raw_bank AS
SELECT record_id, file_id, CAST(seq AS BIGINT) AS seq, CAST(date AS DATE) AS date,
       CAST(amount AS DECIMAL(38,6)) AS amount, CAST(balance AS DECIMAL(38,6)) AS balance,
       {chk} AS check_number
FROM {src}""")
            parts.append("""SELECT b.record_id, b.file_id, b.seq, 'bank' AS doc_type, b.date,
       CASE WHEN b.amount >= 0 THEN 'in' ELSE 'out' END AS direction,
       CAST(abs(b.amount) * 1000000 AS HUGEINT) AS amount_u,
       CAST(b.amount * 1000000 AS HUGEINT) AS signed_u,
       CAST(b.balance * 1000000 AS HUGEINT) AS balance_u,
       '' AS invoice_no,
       CAST('0' AS HUGEINT) AS units_u,
       CAST(NULL AS VARCHAR) AS tb_class
FROM raw_bank b""")
        if sales:
            src = self._parquet(sales)
            self._check_money_cols(src, ["amount"])
            self._check_money_cols(f"(SELECT unnest(lines) AS l FROM {src})", ["struct_extract(l, 'qty') AS qty"])
            # v32 §2.1: a record's own currency is its Parquet `currency` when the column exists and is not null,
            # else the job's currency.
            sales_cols = {r[0] for r in self._x(f"DESCRIBE SELECT * FROM {src}").fetchall()}
            job_cur = _s(self.inputs.currency)
            cur = (f"coalesce(CAST(currency AS VARCHAR), {job_cur})" if "currency" in sales_cols else job_cur)
            self._x(f"""CREATE TABLE raw_sales AS
SELECT CAST(record_id AS VARCHAR) AS record_id, CAST(file_id AS VARCHAR) AS file_id, CAST(seq AS BIGINT) AS seq,
       CAST(date AS DATE) AS date,
       CAST(amount AS DECIMAL(38,6)) AS amount, CAST(invoice_no AS VARCHAR) AS invoice_no, {cur} AS cur
FROM {src}""")
            self._load_sales_rates([f for f in files if f["doc_type"] == "sales_register"])
            # v32 §2.1: the sales records of another currency (held ones too; `held` per the label), each with the
            # file's printed rate as an exact fraction rnum / rden, or NULL rate when the file prints none.
            self._x("""CREATE TABLE sales_fx AS
SELECT s.record_id, s.file_id, s.date, s.cur,
       CAST(abs(s.amount) * 1000000 AS HUGEINT) AS orig_u, CAST(s.amount * 1000000 AS HUGEINT) AS osigned_u,
       coalesce(l.hold, '') = 'yes' AS held, coalesce(l.feeds, 'yes') = 'no' AS unused,
       r.rate, r.rnum, r.rden
FROM raw_sales s
LEFT JOIN lab l ON l.record_id = s.record_id
LEFT JOIN srate r ON r.file_id = s.file_id AND r.cur = s.cur
WHERE s.cur <> ?""", [self.inputs.currency])
            # Exact product (no rounding): the micro-unit amount x rnum must divide by rden; a product with more than
            # 6 decimal places cannot be held exactly at the payload's money scale, so the engine refuses it.
            inexact = self._x("""SELECT count(*) FROM sales_fx
WHERE rate IS NOT NULL AND NOT held AND (osigned_u * rnum) % rden <> 0""").fetchone()[0]
            if inexact:
                raise EngineError(f"{inexact} sales records convert to more than 6 decimal places at the printed rate "
                                  "(v32 §2.1: exact, never rounded)")
            self._x("""CREATE TABLE sales_cur AS
SELECT record_id, cur AS currency, orig_u AS original_u, CAST((osigned_u * rnum) // rden AS HUGEINT) AS conv_u
FROM sales_fx WHERE rate IS NOT NULL""")
            self._x(f"""CREATE TABLE sales_units AS
SELECT CAST(record_id AS VARCHAR) AS record_id,
       sum(CAST(struct_extract(l, 'qty') AS DECIMAL(38,6))) AS q  -- v18: sum() skips null-qty lines
FROM (SELECT record_id, unnest(lines) AS l FROM {src})
GROUP BY record_id""")
            # v32: a record of another currency without a printed rate builds no row; one with a rate takes
            # signed = Parquet amount x rate, amount = abs(signed), direction from the Parquet amount's sign.
            parts.append("""SELECT s.record_id, s.file_id, s.seq, 'sales' AS doc_type, s.date,
       CASE WHEN s.amount >= 0 THEN 'in' ELSE 'out' END AS direction,
       CASE WHEN c.record_id IS NULL THEN CAST(abs(s.amount) * 1000000 AS HUGEINT) ELSE abs(c.conv_u) END AS amount_u,
       CASE WHEN c.record_id IS NULL THEN CAST(s.amount * 1000000 AS HUGEINT) ELSE c.conv_u END AS signed_u,
       CAST(NULL AS HUGEINT) AS balance_u,
       s.invoice_no,
       CAST(abs(coalesce(u.q, CAST('0' AS DECIMAL(38,6)))) * 1000000 AS HUGEINT) AS units_u,
       CAST(NULL AS VARCHAR) AS tb_class
FROM raw_sales s LEFT JOIN sales_units u ON u.record_id = s.record_id
LEFT JOIN sales_cur c ON c.record_id = s.record_id
WHERE NOT EXISTS (SELECT 1 FROM sales_fx x WHERE x.record_id = s.record_id AND x.rate IS NULL)""")
        else:
            self._x("CREATE TABLE sales_fx (record_id VARCHAR, file_id VARCHAR, date DATE, cur VARCHAR, "
                    "orig_u HUGEINT, osigned_u HUGEINT, held BOOLEAN, unused BOOLEAN, rate VARCHAR, "
                    "rnum HUGEINT, rden HUGEINT)")
            self._x("CREATE TABLE sales_cur (record_id VARCHAR, currency VARCHAR, original_u HUGEINT, "
                    "conv_u HUGEINT)")
        if purchases:
            # v10 §2.1: built exactly as a sales row (vendor in place of customer), doc_type `purchase`.
            src = self._parquet(purchases)
            self._check_money_cols(src, ["amount"])
            self._check_money_cols(f"(SELECT unnest(lines) AS l FROM {src})", ["struct_extract(l, 'qty') AS qty"])
            self._x(f"""CREATE TABLE raw_purchase AS
SELECT record_id, file_id, CAST(seq AS BIGINT) AS seq, CAST(date AS DATE) AS date,
       CAST(amount AS DECIMAL(38,6)) AS amount, CAST(invoice_no AS VARCHAR) AS invoice_no
FROM {src}""")
            nolab = self._x("""SELECT count(*) FROM raw_purchase p
WHERE NOT EXISTS (SELECT 1 FROM lab l WHERE l.record_id = CAST(p.record_id AS VARCHAR))""").fetchone()[0]
            if nolab:
                raise EngineError(f"{nolab} purchase-register records have no label row (v10 §2.1)")
            self._x(f"""CREATE TABLE purchase_units AS
SELECT record_id, sum(CAST(struct_extract(l, 'qty') AS DECIMAL(38,6))) AS q  -- v18: sum() skips null-qty lines
FROM (SELECT record_id, unnest(lines) AS l FROM {src})
GROUP BY record_id""")
            parts.append("""SELECT p.record_id, p.file_id, p.seq, 'purchase' AS doc_type, p.date,
       CASE WHEN p.amount >= 0 THEN 'in' ELSE 'out' END AS direction,
       CAST(abs(p.amount) * 1000000 AS HUGEINT) AS amount_u,
       CAST(p.amount * 1000000 AS HUGEINT) AS signed_u,
       CAST(NULL AS HUGEINT) AS balance_u,
       p.invoice_no,
       CAST(abs(coalesce(u.q, CAST('0' AS DECIMAL(38,6)))) * 1000000 AS HUGEINT) AS units_u,
       CAST(NULL AS VARCHAR) AS tb_class
FROM raw_purchase p LEFT JOIN purchase_units u ON u.record_id = p.record_id""")
        if tbs:
            src = self._parquet(tbs)
            self._check_money_cols(src, ["debit", "credit"])
            self._x(f"""CREATE TABLE raw_tb AS
SELECT CAST(t.record_id AS VARCHAR) AS record_id, CAST(t.file_id AS VARCHAR) AS file_id,
       CAST(t.seq AS BIGINT) AS seq,
       coalesce(CAST(t.credit AS DECIMAL(38,6)), CAST('0' AS DECIMAL(38,6)))
         - coalesce(CAST(t.debit AS DECIMAL(38,6)), CAST('0' AS DECIMAL(38,6))) AS signed,
       l.as_at, TRY_CAST(l.as_at AS DATE) AS as_at_d, l.account_class, l.feeds
FROM {src} t LEFT JOIN lab l ON l.record_id = CAST(t.record_id AS VARCHAR)""")
            bad_tb = self._x("""SELECT
  (SELECT count(*) FROM raw_tb WHERE as_at IS NULL),
  (SELECT count(*) FROM raw_tb WHERE as_at <> '' AND (as_at_d IS NULL OR strftime(as_at_d, '%Y-%m-%d') <> as_at)),
  (SELECT count(*) FROM raw_tb WHERE as_at <> '' AND account_class IS NULL)""").fetchone()
            if bad_tb[0]:
                raise EngineError(f"{bad_tb[0]} trial-balance records have no label row")
            if bad_tb[1]:
                raise EngineError(f"{bad_tb[1]} trial-balance labels have an as_at that is not an ISO date")
            if bad_tb[2]:
                raise EngineError(f"{bad_tb[2]} dated trial-balance labels have a null account_class")
            # v6: a trial balance whose rows all say feeds = no covers nothing.
            self._x("""INSERT INTO tbcov SELECT DISTINCT file_id, as_at_d FROM raw_tb
WHERE as_at <> '' AND file_id IN (SELECT file_id FROM mf WHERE cover IS NOT NULL)""")
            # v5 §2.1: only rows whose label as_at is not empty enter the table; signed = credit - debit.
            parts.append("""SELECT t.record_id, t.file_id, t.seq, 'tb' AS doc_type, t.as_at_d AS date,
       CASE WHEN t.signed >= 0 THEN 'in' ELSE 'out' END AS direction,
       CAST(abs(t.signed) * 1000000 AS HUGEINT) AS amount_u,
       CAST(t.signed * 1000000 AS HUGEINT) AS signed_u,
       CAST(NULL AS HUGEINT) AS balance_u,
       '' AS invoice_no,
       CAST('0' AS HUGEINT) AS units_u,
       t.account_class AS tb_class
FROM raw_tb t WHERE t.as_at <> ''""")
        if gls:
            src = self._parquet(gls)
            self._check_money_cols(src, ["amount", "balance"])
            # v6 §2.1: sign as printed, balance from Parquet; class from the label.
            self._x(f"""CREATE TABLE raw_gl AS
SELECT CAST(g.record_id AS VARCHAR) AS record_id, CAST(g.file_id AS VARCHAR) AS file_id,
       CAST(g.seq AS BIGINT) AS seq, CAST(g.date AS DATE) AS date,
       CAST(g.amount AS DECIMAL(38,6)) AS amount, CAST(g.balance AS DECIMAL(38,6)) AS balance,
       l.record_id AS lab_id, l.account_class, l.feeds
FROM {src} g LEFT JOIN lab l ON l.record_id = CAST(g.record_id AS VARCHAR)""")
            bad_gl = self._x("""SELECT (SELECT count(*) FROM raw_gl WHERE lab_id IS NULL),
  (SELECT count(*) FROM raw_gl WHERE feeds = 'yes' AND account_class IS NULL)""").fetchone()
            if bad_gl[0]:
                raise EngineError(f"{bad_gl[0]} general-ledger records have no label row")
            if bad_gl[1]:
                raise EngineError(f"{bad_gl[1]} general-ledger labels have a null account_class")
            parts.append("""SELECT g.record_id, g.file_id, g.seq, 'gl' AS doc_type, g.date,
       CASE WHEN g.amount >= 0 THEN 'in' ELSE 'out' END AS direction,
       CAST(abs(g.amount) * 1000000 AS HUGEINT) AS amount_u,
       CAST(g.amount * 1000000 AS HUGEINT) AS signed_u,
       CAST(g.balance * 1000000 AS HUGEINT) AS balance_u,
       '' AS invoice_no,
       CAST('0' AS HUGEINT) AS units_u,
       g.account_class AS tb_class
FROM raw_gl g WHERE g.feeds = 'yes'""")
        if als:
            parts.append(self._load_account_ledgers(als, al_class))
        if lenders:
            src = self._parquet([f["file_id"] for f in lenders])
            self._check_money_cols(src, ["amount", "balance"])
            # v9 §2.1: signed = Parquet amount (its effect on the balance owed), balance = Parquet balance owed,
            # account_class from the label.
            self._x(f"""CREATE TABLE raw_lender AS
SELECT CAST(d.record_id AS VARCHAR) AS record_id, CAST(d.file_id AS VARCHAR) AS file_id,
       CAST(d.seq AS BIGINT) AS seq, CAST(d.date AS DATE) AS date,
       CAST(d.amount AS DECIMAL(38,6)) AS amount, CAST(d.balance AS DECIMAL(38,6)) AS balance,
       l.record_id AS lab_id, l.account_class, l.feeds
FROM {src} d LEFT JOIN lab l ON l.record_id = CAST(d.record_id AS VARCHAR)""")
            bad_ls = self._x("""SELECT (SELECT count(*) FROM raw_lender WHERE lab_id IS NULL),
  (SELECT count(*) FROM raw_lender WHERE feeds = 'yes' AND account_class IS NULL)""").fetchone()
            if bad_ls[0]:
                raise EngineError(f"{bad_ls[0]} lender-statement records have no label row")
            if bad_ls[1]:
                raise EngineError(f"{bad_ls[1]} lender-statement labels have a null account_class")
            parts.append("""SELECT d.record_id, d.file_id, d.seq, 'lender' AS doc_type, d.date,
       CASE WHEN d.amount >= 0 THEN 'in' ELSE 'out' END AS direction,
       CAST(abs(d.amount) * 1000000 AS HUGEINT) AS amount_u,
       CAST(d.amount * 1000000 AS HUGEINT) AS signed_u,
       CAST(d.balance * 1000000 AS HUGEINT) AS balance_u,
       '' AS invoice_no,
       CAST('0' AS HUGEINT) AS units_u,
       d.account_class AS tb_class
FROM raw_lender d""")
        if cards:
            # v29 §2.1: a card amount is the change in the balance owed, so signed = minus Parquet amount (a purchase
            # is money out, a payment or credit money in); balance_u is filled by _derive_card_balances.
            src = self._parquet(cards)
            self._check_money_cols(src, ["amount"])
            self._x(f"""CREATE TABLE raw_card AS
SELECT CAST(record_id AS VARCHAR) AS record_id, CAST(file_id AS VARCHAR) AS file_id, CAST(seq AS BIGINT) AS seq,
       CAST(date AS DATE) AS date, CAST(amount AS DECIMAL(38,6)) AS amount
FROM {src}""")
            parts.append("""SELECT c.record_id, c.file_id, c.seq, 'card' AS doc_type, c.date,
       CASE WHEN -c.amount >= 0 THEN 'in' ELSE 'out' END AS direction,
       CAST(abs(c.amount) * 1000000 AS HUGEINT) AS amount_u,
       CAST(-c.amount * 1000000 AS HUGEINT) AS signed_u,
       CAST(NULL AS HUGEINT) AS balance_u,
       '' AS invoice_no,
       CAST('0' AS HUGEINT) AS units_u,
       CAST(NULL AS VARCHAR) AS tb_class
FROM raw_card c""")
        if not parts:
            parts.append("""SELECT CAST(NULL AS VARCHAR) AS record_id, CAST(NULL AS VARCHAR) AS file_id,
       CAST(NULL AS BIGINT) AS seq, CAST(NULL AS VARCHAR) AS doc_type, CAST(NULL AS DATE) AS date,
       CAST(NULL AS VARCHAR) AS direction, CAST(NULL AS HUGEINT) AS amount_u, CAST(NULL AS HUGEINT) AS signed_u,
       CAST(NULL AS HUGEINT) AS balance_u, CAST(NULL AS VARCHAR) AS invoice_no, CAST(NULL AS HUGEINT) AS units_u,
       CAST(NULL AS VARCHAR) AS tb_class
WHERE FALSE""")
        # v30: every row that is not a pl or bs row has section = ""; the P&L and balance-sheet rows follow.
        # v34: span_start, net, overtime, employee_ref, age_band ("" / 0 on every row not named; the v34 rows set
        # them in _load_v34; rows inserted with an explicit column list leave them NULL, read as the defaults in txn).
        self._x("CREATE TABLE rec AS\nSELECT u.*, CAST('' AS VARCHAR) AS section, CAST(NULL AS DATE) AS span_start, "
                "CAST(NULL AS HUGEINT) AS net_u, CAST(NULL AS HUGEINT) AS overtime_u, "
                "CAST(NULL AS VARCHAR) AS employee_ref, CAST(NULL AS VARCHAR) AS age_band FROM (\n"
                + "\nUNION ALL\n".join(parts) + "\n) u")
        self._load_pl(pls)
        self._load_bs(bss)
        self._load_v34(files)
        self._load_past_terms()
        # Rows of doc types tb / ledger / gl carry no party, category or hold (v5/v6 §2.1); a bank row (statement or
        # bank book) takes them from its label. account_class: the label's on tb / ledger / gl, `bank` on a bank-book
        # row (tb_class set by _load_account_ledgers), `n/a` on statement and sales rows.
        # Filters: v3 §2.1 an excluded invoice is not in the table; v6 §2 a row whose label says feeds = no is not.
        self._x(f"""CREATE TABLE txn AS
SELECT x.record_id, x.file_id, x.seq, x.doc_type, x.date,
       'M' || strftime(x.date, '%Y-%m') AS month,
       x.direction, x.amount_u, x.signed_u, x.balance_u, x.invoice_no, x.units_u,
       -- v34: fs, payroll, gov and sefa rows carry no party, category or hold; payment and ageing rows take them
       -- from the label (a payment row as a bank row: label flags and payee_kind too).
       CASE WHEN x.doc_type IN ('tb', 'ledger', 'gl', 'lender', 'pl', 'bs', 'fs', 'payroll', 'gov', 'sefa') THEN ''
            WHEN x.doc_type = 'purchase' THEN coalesce(l.party_key, '')
            ELSE l.party_key END AS party_key,
       CASE WHEN x.doc_type IN ('tb', 'ledger', 'gl', 'lender', 'pl', 'bs', 'fs', 'payroll', 'gov', 'sefa') THEN 'n/a'
            ELSE l.category END AS category,
       CASE WHEN x.doc_type IN ('tb', 'ledger', 'gl', 'lender', 'pl', 'bs', 'fs', 'payroll', 'gov', 'sefa') THEN 'no'
            ELSE l.hold END AS hold,
       CASE WHEN x.doc_type IN ('bank', 'card', 'payment') THEN coalesce(f.operating, 'no') ELSE 'no' END AS lf_operating,
       CASE WHEN x.doc_type IN ('bank', 'card', 'payment') THEN coalesce(f.variable, 'no') ELSE 'no' END AS lf_variable,
       CASE WHEN x.doc_type IN ('bank', 'card', 'payment') THEN coalesce(f.sensitive, 'no') ELSE 'no' END AS lf_sensitive,
       'none' AS matched,
       -- v20 §2.1: a bank row (statement or bank book) whose party is a packing-credit lender; every other row `none`.
       CASE WHEN x.doc_type = 'bank' AND l.party_key IN (SELECT party_key FROM pcf) THEN 'packing_credit'
            ELSE 'none' END AS facility_type,
       -- v30: a P&L row takes the not-applicable value whatever the label holds (the ELSE); v31: a balance-sheet row takes the label value.
       CASE WHEN x.doc_type IN ('tb', 'ledger', 'gl', 'lender', 'bs', 'ageing') THEN x.tb_class
            WHEN x.doc_type = 'bank' THEN coalesce(x.tb_class, 'n/a')
            ELSE 'n/a' END AS account_class,
       CASE WHEN x.doc_type = 'bank' THEN coalesce(nullif(l.bank_account, ''), 'main')
            WHEN x.doc_type = 'lender' THEN 'facility:' || lc.facility
            WHEN x.doc_type IN ('purchase', 'pl', 'bs', 'fs', 'payment', 'payroll', 'ageing', 'gov', 'sefa') THEN ''
            ELSE coalesce(l.bank_account, '') END AS bank_account,
       -- v29 §2.1: a card row takes payee_kind (and bank_account, the ELSE above: card:<last4>) from labels as a bank row.
       CASE WHEN x.doc_type IN ('bank', 'card', 'payment') THEN coalesce(l.payee_kind, 'unconfirmed') ELSE 'n/a' END
         AS payee_kind,
       -- v21 §2.1: a bank row takes its facility from the shared-code split, else its party key; other rows empty.
       CASE WHEN x.doc_type = 'bank' THEN coalesce(fl.fid, l.party_key, '') ELSE '' END AS facility_id,
       -- v23 §2.1: bank rows (statement and bank book) and sales rows take their party segment, else no_segment.
       CASE WHEN x.doc_type IN ('bank', 'sales', 'card', 'ageing') THEN coalesce(sg.segment, 'no_segment') ELSE ''
            END AS segment,
       x.section,
       x.span_start, coalesce(x.net_u, CAST('0' AS HUGEINT)) AS net_u,
       coalesce(x.overtime_u, CAST('0' AS HUGEINT)) AS overtime_u,
       coalesce(x.employee_ref, '') AS employee_ref, coalesce(x.age_band, '') AS age_band,
       -- v35 §2.2 point 4: an ageing row takes inputs.ageing_past_terms[record_id] (shared code); every other row "".
       CASE WHEN x.doc_type = 'ageing' THEN apt.past_terms ELSE '' END AS past_terms,
       -- v32 §2.1: every row has currency (the job's unless a converted sales row) and original_amount (= amount
       -- unless a converted sales row: abs(Parquet amount) in the record's currency).
       CASE WHEN x.doc_type = 'sales' AND sc.record_id IS NOT NULL THEN sc.currency
            ELSE {_s(self.inputs.currency)} END AS currency,
       CASE WHEN x.doc_type = 'sales' AND sc.record_id IS NOT NULL THEN sc.original_u
            ELSE x.amount_u END AS original_u
FROM rec x
LEFT JOIN sales_cur sc ON sc.record_id = x.record_id
LEFT JOIN flines fl ON fl.record_id = x.record_id
LEFT JOIN lctl lc ON lc.file_id = x.file_id
LEFT JOIN lab l ON l.record_id = x.record_id
LEFT JOIN flags f ON f.category = l.category
LEFT JOIN seg sg ON sg.party_key = l.party_key
LEFT JOIN apt ON apt.record_id = x.record_id
WHERE NOT (x.doc_type IN ('sales', 'purchase') AND coalesce(l.hold, '') = 'yes')
  AND coalesce(l.feeds, 'yes') <> 'no'""")
        bad = self._x("""SELECT
  (SELECT count(*) FROM (SELECT record_id FROM txn GROUP BY record_id HAVING count(*) > 1
     -- v30: the rows of one P&L record (one per printed month) share its record_id; nothing else may repeat one.
     AND NOT (min(doc_type) = 'pl' AND max(doc_type) = 'pl' AND count(DISTINCT file_id) = 1
              AND count(DISTINCT date) = count(*)))),
  (SELECT count(*) FROM txn WHERE party_key IS NULL OR category IS NULL OR hold IS NULL OR account_class IS NULL),
  (SELECT count(*) FROM txn WHERE record_id IS NULL OR amount_u IS NULL OR seq IS NULL
     -- v34: gov and sefa rows are records only (no date; never in a formula's row set)
     OR (date IS NULL AND doc_type NOT IN ('gov', 'sefa')))
""").fetchone()
        if bad[0]:
            raise EngineError(f"{bad[0]} record ids appear more than once in the frozen files")
        if bad[1]:
            first = self._x("""SELECT record_id FROM txn
WHERE party_key IS NULL OR category IS NULL OR hold IS NULL OR account_class IS NULL
ORDER BY record_id LIMIT 1""").fetchone()[0]
            raise EngineError(f"record {first}: no label row (or a null party_key/category/hold); {bad[1]} such "
                              "frozen records in all")
        if bad[2]:
            raise EngineError(f"{bad[2]} frozen records have a null record_id, date, amount or seq")
        # v35 §2.2 point 4: one inputs.ageing_past_terms entry per ageing record (shared code); an ageing row with
        # none is refused, never read as "" by the engine.
        no_pt = self._x("SELECT min(record_id), count(*) FROM txn WHERE doc_type = 'ageing' AND past_terms IS NULL"
                        ).fetchone()
        if no_pt[1]:
            raise EngineError(f"ageing record {no_pt[0]}: no inputs.ageing_past_terms entry (v35 §2.2); {no_pt[1]} "
                              "such records in all")
        bad_pk = self._x("""SELECT count(*) FROM txn
WHERE doc_type IN ('bank', 'card', 'payment') AND payee_kind NOT IN ('person', 'not_person', 'unconfirmed')""").fetchone()[0]
        if bad_pk:
            raise EngineError(f"{bad_pk} bank, card or payment rows have a payee_kind that is not person / not_person / unconfirmed "
                              "(v19 §2)")
        n, a, u, o = self._x("SELECT count(*), coalesce(max(amount_u), 0), coalesce(max(units_u), 0), "
                             "coalesce(max(abs(overtime_u)), 0) FROM txn").fetchone()
        if n * max(a, u, o) >= SUM_GUARD:
            raise EngineError("amounts too large for exact HUGEINT sums")
        self._derive_bank_balances([f for f in files if f["doc_type"] == "bank_statement"])
        self._derive_card_balances([f for f in files if f["doc_type"] == "credit_card_statement"])

    _REC_COLS = ("record_id, file_id, seq, doc_type, date, direction, amount_u, signed_u, balance_u, invoice_no, "
                 "units_u, tb_class, section")
    _PL_SECTIONS = ("income", "cogs", "expenses", "other_income", "other_expenses")
    _BS_SECTIONS = ("assets", "liabilities", "equity")

    def _load_pl(self, pls: list[str]) -> None:
        """v30 §2.1: each frozen `profit_and_loss` record whose label says feeds = yes builds one `pl` row per printed
        month column whose value is not null, dated by `inputs.pl_months[file_id][i]` (used as given). Also the §3
        coverage views: `plme` (used files' month-ends), `plcov` (used by-month files' span), `plnull` (used files
        that are not by month)."""
        self._x("CREATE TABLE plfile (file_id VARCHAR, by_month BOOLEAN, n BIGINT)")
        self._x("CREATE TABLE plm (file_id VARCHAR, i BIGINT, d DATE)")
        self._x("""CREATE VIEW plme AS
SELECT m.file_id, m.d FROM plm m JOIN mf ON mf.file_id = m.file_id WHERE mf.cover IS NOT NULL""")
        self._x("""CREATE VIEW plcov AS
SELECT file_id, CAST(date_trunc('month', min(d)) AS DATE) AS lo, max(d) AS hi FROM plme GROUP BY file_id""")
        self._x("""CREATE VIEW plnull AS
SELECT f.file_id FROM plfile f JOIN mf ON mf.file_id = f.file_id WHERE mf.cover IS NOT NULL AND NOT f.by_month""")
        if not pls:
            return
        pm = getattr(self.inputs, "pl_months", None)
        if not isinstance(pm, dict):
            raise EngineError("inputs.pl_months must be a {file_id: [ISO date, ...] or null} map (v30 §2)")
        frows, mrows = [], []
        for fid in pls:
            if fid not in pm:
                raise EngineError(f"P&L file {fid} has no inputs.pl_months entry (v30 §2); refusing")
            lst = pm[fid]
            if lst is None:
                frows.append((fid, False, 0))
                continue
            if not isinstance(lst, list):
                raise EngineError(f"inputs.pl_months[{fid!r}] is not a list or null (v30 §2)")
            for i, d in enumerate(lst, start=1):
                if not isinstance(d, str) or not _ISO_DATE.fullmatch(d):
                    raise EngineError(f"inputs.pl_months[{fid!r}] entry {i} is not an ISO date (v30 §2)")
                try:
                    date.fromisoformat(d)
                except ValueError:
                    raise EngineError(f"inputs.pl_months[{fid!r}] entry {i} {d!r} is not a real date (v30 §2)") \
                        from None
                mrows.append((fid, i, d))
            frows.append((fid, True, len(lst)))
        self._many("INSERT INTO plfile VALUES (?, ?, ?)", frows)
        self._many("INSERT INTO plm VALUES (?, ?, CAST(? AS DATE))", mrows)
        src = self._parquet(pls)
        self._check_money_cols(f"(SELECT unnest(period) AS v FROM {src})", ["v"])
        # Only records whose label says feeds = yes (a record with no label row says nothing: it builds no row).
        self._x(f"""CREATE TABLE raw_pl AS
SELECT CAST(p.record_id AS VARCHAR) AS record_id, CAST(p.file_id AS VARCHAR) AS file_id,
       CAST(p.seq AS BIGINT) AS seq, CAST(p.section AS VARCHAR) AS section,
       CAST(p.period AS DECIMAL(38,6)[]) AS period
FROM {src} p JOIN lab l ON l.record_id = CAST(p.record_id AS VARCHAR)
WHERE l.feeds = 'yes'""")
        secs = ", ".join(_s(x) for x in self._PL_SECTIONS)
        bad = self._x(f"""SELECT record_id FROM raw_pl WHERE section IS NULL OR section NOT IN ({secs})
ORDER BY record_id LIMIT 1""").fetchone()
        if bad:
            raise EngineError(f"P&L record {bad[0]} has a section that is not one of {list(self._PL_SECTIONS)} "
                              "(v30 §2.1); refusing")
        bad = self._x("""SELECT r.record_id FROM raw_pl r JOIN plfile f ON f.file_id = r.file_id AND f.by_month
WHERE r.period IS NULL OR len(r.period) <> f.n ORDER BY r.record_id LIMIT 1""").fetchone()
        if bad:
            raise EngineError(f"P&L record {bad[0]} has a period list whose length is not the number of its file's "
                              "inputs.pl_months entries (v30 §2.1); refusing")
        inc = ", ".join(_s(x) for x in ("income", "other_income"))
        self._x(f"""INSERT INTO rec ({self._REC_COLS})
WITH u AS (
  SELECT r.record_id, r.file_id, r.seq, r.section, unnest(r.period) AS v, generate_subscripts(r.period, 1) AS i
  FROM raw_pl r JOIN plfile f ON f.file_id = r.file_id AND f.by_month),
w AS (
  SELECT u.record_id, u.file_id, u.seq, u.section, m.d,
         CASE WHEN u.section IN ({inc}) THEN u.v ELSE -u.v END AS sv
  FROM u JOIN plm m ON m.file_id = u.file_id AND m.i = u.i
  WHERE u.v IS NOT NULL)
SELECT w.record_id, w.file_id, w.seq, 'pl', w.d,
       CASE WHEN w.sv >= 0 THEN 'in' ELSE 'out' END,
       CAST(abs(w.sv) * 1000000 AS HUGEINT), CAST(w.sv * 1000000 AS HUGEINT), CAST(NULL AS HUGEINT),
       '', CAST('0' AS HUGEINT), CAST(NULL AS VARCHAR), w.section
FROM w""")

    def _load_bs(self, bss: list[str]) -> None:
        """v31 §2.1: each frozen `balance_sheet` record whose label says feeds = yes: section and amount checked
        (refused when wrong); one `bs` row dated by the label's as_at when it is not empty (an undated one builds
        no row, as a trial balance, v5)."""
        if not bss:
            return
        src = self._parquet(bss)
        self._check_money_cols(src, ["amount"])
        self._x(f"""CREATE TABLE raw_bs AS
SELECT CAST(b.record_id AS VARCHAR) AS record_id, CAST(b.file_id AS VARCHAR) AS file_id,
       CAST(b.seq AS BIGINT) AS seq, CAST(b.section AS VARCHAR) AS section,
       CAST(b.amount AS DECIMAL(38,6)) AS amount,
       l.as_at, TRY_CAST(l.as_at AS DATE) AS as_at_d, l.account_class
FROM {src} b JOIN lab l ON l.record_id = CAST(b.record_id AS VARCHAR)
WHERE l.feeds = 'yes'""")
        secs = ", ".join(_s(x) for x in self._BS_SECTIONS)
        bad = self._x(f"""SELECT record_id FROM raw_bs
WHERE section IS NULL OR section NOT IN ({secs}) OR amount IS NULL ORDER BY record_id LIMIT 1""").fetchone()
        if bad:
            raise EngineError(f"balance-sheet record {bad[0]} has a section that is not one of "
                              f"{list(self._BS_SECTIONS)} or a null amount (v31 §2.1); refusing")
        bad = self._x("""SELECT record_id FROM raw_bs
WHERE as_at <> '' AND (as_at_d IS NULL OR strftime(as_at_d, '%Y-%m-%d') <> as_at) ORDER BY record_id LIMIT 1""").fetchone()
        if bad:
            raise EngineError(f"balance-sheet record {bad[0]} has a label as_at that is not an ISO date (v31 §2.1)")
        bad = self._x("""SELECT record_id FROM raw_bs WHERE as_at <> '' AND account_class IS NULL
ORDER BY record_id LIMIT 1""").fetchone()
        if bad:
            raise EngineError(f"balance-sheet record {bad[0]} is dated but its label has a null account_class "
                              "(v31 §2.1)")
        self._x(f"""INSERT INTO rec ({self._REC_COLS})
SELECT b.record_id, b.file_id, b.seq, 'bs', b.as_at_d,
       CASE WHEN b.sv >= 0 THEN 'in' ELSE 'out' END,
       CAST(abs(b.sv) * 1000000 AS HUGEINT), CAST(b.sv * 1000000 AS HUGEINT), CAST(NULL AS HUGEINT),
       '', CAST('0' AS HUGEINT), b.account_class, b.section
FROM (SELECT *, CASE WHEN section = 'assets' THEN amount ELSE -amount END AS sv FROM raw_bs WHERE as_at <> '') b""")

    # -- v34 §2.1: the six remaining record types --
    _V34_TYPES = ("financial_statements", "payment_register", "payroll_register", "ageing", "government_tables",
                  "sefa")
    _FS_STATEMENTS = ("balance_sheet", "income_statement", "cash_flow")
    _V34_COLS = _REC_COLS + ", span_start, net_u, overtime_u, employee_ref, age_band"

    def _v34_raw(self, table: str, fids: list[str], cols: str, money: list[str], what: str) -> None:
        """`table` = the frozen records of `fids` joined to their label (lab_id NULL = no label row, refused here,
        naming the record; v34 common rules)."""
        src = self._parquet(fids)
        self._check_money_cols(src, money)
        self._x(f"""CREATE TABLE {table} AS
SELECT CAST(r.record_id AS VARCHAR) AS record_id, CAST(r.file_id AS VARCHAR) AS file_id, CAST(r.seq AS BIGINT) AS seq,
       {cols}, l.record_id AS lab_id, l.feeds, l.as_at, l.account_class
FROM {src} r LEFT JOIN lab l ON l.record_id = CAST(r.record_id AS VARCHAR)""")
        bad = self._x(f"SELECT record_id FROM {table} WHERE lab_id IS NULL ORDER BY record_id LIMIT 1").fetchone()
        if bad:
            raise EngineError(f"{what} record {bad[0]} has no label row (v34 §2.1); refusing")

    def _v34_refuse(self, table: str, cond: str, why: str) -> None:
        """Refuse the first used (feeds = yes) record of `table` for which `cond` holds, naming it."""
        bad = self._x(f"SELECT record_id FROM {table} WHERE feeds = 'yes' AND ({cond}) ORDER BY record_id LIMIT 1"
                      ).fetchone()
        if bad:
            raise EngineError(f"record {bad[0]}: {why} (v34 §2.1); refusing")

    def _load_v34(self, files: list[dict]) -> None:
        """v34 §2.1: rows for financial_statements (`fs`), payment_register (`payment`), payroll_register (`payroll`),
        ageing (`ageing`), government_tables (`gov`) and sefa (`sefa`). A record whose label says feeds = no builds
        no row and is not checked further (as P&L and balance-sheet records); a record with no label row is refused.
        Also `paynd(file_id)`: used payroll files with a used record that has no pay_date (§3 `no_pay_date`)."""
        by = {t: [f["file_id"] for f in files if f["doc_type"] == t] for t in self._V34_TYPES}
        self._x("CREATE TABLE paynd (file_id VARCHAR)")
        cols = self._V34_COLS
        if by["financial_statements"]:
            self._v34_raw("raw_fs", by["financial_statements"],
                          "CAST(r.statement AS VARCHAR) AS statement, CAST(r.period_start AS DATE) AS ps, "
                          "CAST(r.period_end AS DATE) AS pe, CAST(r.value AS DECIMAL(38,6)) AS v",
                          ["value"], "financial-statements")
            sts = ", ".join(_s(x) for x in self._FS_STATEMENTS)
            self._v34_refuse("raw_fs", f"statement IS NULL OR statement NOT IN ({sts})",
                             f"statement is not one of {list(self._FS_STATEMENTS)}")
            self._v34_refuse("raw_fs", "v IS NULL", "financial-statement value is null")
            self._v34_refuse("raw_fs", "ps IS NULL OR pe IS NULL",
                             "financial-statement period_start or period_end is empty (v34 settled point 5)")
            self._x(f"""INSERT INTO rec ({cols})
SELECT record_id, file_id, seq, 'fs', pe, CASE WHEN v >= 0 THEN 'in' ELSE 'out' END,
       CAST(abs(v) * 1000000 AS HUGEINT), CAST(v * 1000000 AS HUGEINT), CAST(NULL AS HUGEINT), '',
       CAST('0' AS HUGEINT), CAST(NULL AS VARCHAR), statement,
       ps, CAST('0' AS HUGEINT), CAST('0' AS HUGEINT), '', ''
FROM raw_fs WHERE feeds = 'yes'""")
        if by["payment_register"]:
            self._v34_raw("raw_payment", by["payment_register"],
                          "CAST(r.date AS DATE) AS date, CAST(r.amount AS DECIMAL(38,6)) AS amt, "
                          "CAST(r.reference AS VARCHAR) AS reference",
                          ["amount"], "payment-register")
            self._v34_refuse("raw_payment", "date IS NULL", "payment-register record has no date")
            self._v34_refuse("raw_payment", "amt IS NULL", "payment-register amount is null")
            self._v34_refuse("raw_payment", "amt < 0", "payment-register amount is negative (choice A2)")
            self._x(f"""INSERT INTO rec ({cols})
SELECT record_id, file_id, seq, 'payment', date, 'out',
       CAST(amt * 1000000 AS HUGEINT), CAST(-amt * 1000000 AS HUGEINT), CAST(NULL AS HUGEINT),
       coalesce(reference, ''), CAST('0' AS HUGEINT), CAST(NULL AS VARCHAR), '',
       CAST(NULL AS DATE), CAST('0' AS HUGEINT), CAST('0' AS HUGEINT), '', ''
FROM raw_payment WHERE feeds = 'yes'""")
        if by["payroll_register"]:
            src = self._parquet(by["payroll_register"])
            have = {r[0] for r in self._x(f"DESCRIBE SELECT * FROM {src}").fetchall()}
            missing = sorted({"pay_date", "overtime"} - have)
            if missing:
                raise EngineError(f"payroll-register files {by['payroll_register']} have no field(s) {missing} "
                                  "(v34 §2.1, 04 §6.3 change Q2); refusing")
            self._v34_raw("raw_payroll", by["payroll_register"],
                          "CAST(r.pay_date AS DATE) AS pay_date, CAST(r.gross AS DECIMAL(38,6)) AS gross, "
                          "CAST(r.net AS DECIMAL(38,6)) AS net, CAST(r.overtime AS DECIMAL(38,6)) AS overtime, "
                          "CAST(r.employee_ref AS VARCHAR) AS employee_ref",
                          ["gross", "net", "overtime"], "payroll-register")
            # v34 settled point 1: a null gross is refused whether or not the record has a pay_date.
            self._v34_refuse("raw_payroll", "gross IS NULL", "payroll gross is null (v34 settled point 1)")
            # Owner decision 2026-11-14 (payroll validation): every used record (feeds = yes, with or without a
            # pay_date) with a negative gross or a missing net is refused; a net of zero is valid and kept as 0.
            self._v34_refuse("raw_payroll", "gross < 0", "payroll gross is negative (owner decision 2026-11-14)")
            self._v34_refuse("raw_payroll", "net IS NULL", "payroll net is missing (owner decision 2026-11-14)")
            self._x("""INSERT INTO paynd SELECT DISTINCT r.file_id FROM raw_payroll r
JOIN mf ON mf.file_id = r.file_id WHERE r.feeds = 'yes' AND r.pay_date IS NULL AND mf.cover IS NOT NULL""")
            self._x(f"""INSERT INTO rec ({cols})
SELECT record_id, file_id, seq, 'payroll', pay_date, 'out',
       CAST(gross * 1000000 AS HUGEINT), CAST(-gross * 1000000 AS HUGEINT), CAST(NULL AS HUGEINT), '',
       CAST('0' AS HUGEINT), CAST(NULL AS VARCHAR), '',
       CAST(NULL AS DATE), CAST(net * 1000000 AS HUGEINT),
       CAST(coalesce(overtime, CAST('0' AS DECIMAL(38,6))) * 1000000 AS HUGEINT), coalesce(employee_ref, ''), ''
FROM raw_payroll WHERE feeds = 'yes' AND pay_date IS NOT NULL""")
        if by["ageing"]:
            # inputs.age_bands (shared code, choice A4b): {file_id: {printed bucket: band or ""}}, used as given.
            ab = getattr(self.inputs, "age_bands", None)
            if not isinstance(ab, dict):
                raise EngineError("inputs.age_bands must be a {file_id: {bucket: band}} map (v34 §2)")
            rows = []
            for fid in by["ageing"]:
                m = ab.get(fid)
                if not isinstance(m, dict):
                    raise EngineError(f"ageing file {fid} has no inputs.age_bands entry (v34 §2); refusing")
                for bucket, band in sorted(m.items(), key=lambda kv: (kv[0] is None, kv[0] or "")):
                    if not isinstance(band, str) or not (bucket is None or isinstance(bucket, str)):
                        raise EngineError(f"inputs.age_bands[{fid!r}] has a bad entry {bucket!r}: {band!r}")
                    rows.append((fid, bucket, band))
            self._x("CREATE TABLE abands (file_id VARCHAR, bucket VARCHAR, band VARCHAR)")
            self._many("INSERT INTO abands VALUES (?, ?, ?)", rows)
            self._v34_raw("raw_ageing", by["ageing"],
                          "CAST(r.bucket AS VARCHAR) AS bucket, CAST(r.amount AS DECIMAL(38,6)) AS amt",
                          ["amount"], "ageing")
            # v34 settled point 5: a null amount of any used ageing record is refused (dated and marked or not).
            self._v34_refuse("raw_ageing", "amt IS NULL", "ageing amount is null (v34 settled point 5)")
            self._x("""CREATE TABLE ageing_use AS
SELECT a.*, TRY_CAST(a.as_at AS DATE) AS as_at_d, b.band, b.file_id IS NOT NULL AS mapped
FROM raw_ageing a LEFT JOIN abands b ON b.file_id = a.file_id AND b.bucket IS NOT DISTINCT FROM a.bucket
WHERE a.feeds = 'yes' AND coalesce(a.as_at, '') <> '' AND a.account_class IN ('receivables', 'payables')""")
            self._v34_refuse("ageing_use", "as_at_d IS NULL OR strftime(as_at_d, '%Y-%m-%d') <> as_at",
                             "ageing label as_at is not an ISO date")
            self._v34_refuse("ageing_use", "NOT mapped", "ageing bucket has no inputs.age_bands entry")
            self._x(f"""INSERT INTO rec ({cols})
SELECT record_id, file_id, seq, 'ageing', as_at_d, CASE WHEN amt >= 0 THEN 'in' ELSE 'out' END,
       CAST(abs(amt) * 1000000 AS HUGEINT), CAST(amt * 1000000 AS HUGEINT), CAST(NULL AS HUGEINT), '',
       CAST('0' AS HUGEINT), account_class, '',
       CAST(NULL AS DATE), CAST('0' AS HUGEINT), CAST('0' AS HUGEINT), '', band
FROM ageing_use""")
        for t, dt, col in (("government_tables", "gov", "value"), ("sefa", "sefa", "amount")):
            if not by[t]:
                continue
            raw = f"raw_{dt}"
            self._v34_raw(raw, by[t], f"CAST(r.{col} AS DECIMAL(38,6)) AS v", [col], t)
            self._v34_refuse(raw, "v IS NULL", f"{t} {col} is null")
            # Records only: no date (never in a formula's row set, §3).
            self._x(f"""INSERT INTO rec ({cols})
SELECT record_id, file_id, seq, {_s(dt)}, CAST(NULL AS DATE), CASE WHEN v >= 0 THEN 'in' ELSE 'out' END,
       CAST(abs(v) * 1000000 AS HUGEINT), CAST(v * 1000000 AS HUGEINT), CAST(NULL AS HUGEINT), '',
       CAST('0' AS HUGEINT), CAST(NULL AS VARCHAR), '',
       CAST(NULL AS DATE), CAST('0' AS HUGEINT), CAST('0' AS HUGEINT), '', ''
FROM {raw} WHERE feeds = 'yes'""")

    def _derive_card_balances(self, card_files: list[dict]) -> None:
        """v29 §2.1: every row of a card statement gets balance = the printed `controls.previous_balance` plus the
        Parquet `amount` (= minus signed_amount) of every row of that file up to and including this one, in seq order
        (the balance owed). A file that builds no rows (all feeds = no) is left alone; one that builds rows but has
        no printed previous_balance is refused."""
        for f in card_files:
            fid = f["file_id"]
            n_rows = self._x("SELECT count(*) FROM txn WHERE file_id = ?", [fid]).fetchone()[0]
            if not n_rows:
                continue
            prev_u = self._opening_u((f.get("controls") or {}).get("previous_balance"))
            if prev_u is None:
                raise EngineError(f"card statement {fid} has no printed controls.previous_balance (v29 §2.1); "
                                  "refusing")
            self._x("""CREATE OR REPLACE TEMP TABLE v29_bal AS
SELECT record_id, CAST(? AS HUGEINT) - sum(signed_u) OVER (ORDER BY seq, record_id
                                   ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS bal_u
FROM txn WHERE file_id = ?""", [str(prev_u), fid])
            self._x("""UPDATE txn SET balance_u = CAST(v29_bal.bal_u AS HUGEINT)
FROM v29_bal WHERE txn.record_id = v29_bal.record_id AND txn.file_id = ?""", [fid])
            self._x("DROP TABLE v29_bal")

    def _derive_bank_balances(self, bank_files: list[dict]) -> None:
        """v28 §2.1: a bank statement with a null `balance` on any frozen record gets, on every row it builds, the
        printed `controls.opening_balance` plus the running `signed_amount` of that file's rows in (date, seq, record_id) order (v29 correction) (the
        Parquet `balance` of that file is not read). A file that builds no rows (all feeds = no) is left alone; one
        that builds rows but has no printed opening is refused. Sets `self._derived_balance_files` (sorted)."""
        derived = []
        for f in bank_files:
            fid = f["file_id"]
            n_null = self._x("SELECT count(*) FROM raw_bank WHERE file_id = ? AND balance IS NULL",
                             [fid]).fetchone()[0]
            if not n_null:
                continue
            n_rows = self._x("SELECT count(*) FROM txn WHERE file_id = ?", [fid]).fetchone()[0]
            if not n_rows:
                continue
            opening_u = self._opening_u((f.get("controls") or {}).get("opening_balance"))
            if opening_u is None:
                raise EngineError(f"bank statement {fid} prints no running balance and has no printed "
                                  "controls.opening_balance (v28 §2.1); refusing")
            self._x("""CREATE OR REPLACE TEMP TABLE v28_bal AS
SELECT record_id, CAST(? AS HUGEINT) + sum(signed_u) OVER (ORDER BY date, seq, record_id
                                   ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS bal_u
FROM txn WHERE file_id = ?""", [str(opening_u), fid])
            self._x("""UPDATE txn SET balance_u = CAST(v28_bal.bal_u AS HUGEINT)
FROM v28_bal WHERE txn.record_id = v28_bal.record_id AND txn.file_id = ?""", [fid])
            self._x("DROP TABLE v28_bal")
            derived.append(fid)
        self._derived_balance_files = sorted(derived)

    _OPENING = re.compile(r"-?\d+(?:\.\d{1,6})?")

    @classmethod
    def _opening_u(cls, opening: Any) -> int | None:
        """A printed opening_balance string as exact micro-units (integer parsing, never a float); None if absent."""
        if not isinstance(opening, str) or not cls._OPENING.fullmatch(opening.strip()):
            return None
        whole, _, frac = opening.strip().partition(".")
        mag = int(whole.lstrip("-")) * MICRO + int((frac + "000000")[:MONEY_SCALE])
        return -mag if whole.startswith("-") else mag

    def _load_account_ledgers(self, als: list[dict], al_class: dict[str, str]) -> str:
        """v6 §2.1: account-ledger rows. Returns the SELECT for the `rec` union.

        Composite "(as per details)" vouchers are skipped; their parts carry the money; a null side counts as 0.
        A bank-class ledger (a bank book) gives `bank` rows: signed = debit - credit, balance = the printed opening
        (negated when the printed side is Cr) plus the running signed amount in seq order. Any other ledger gives
        `ledger` rows: s = +1 (Dr) / -1 (Cr), signed = s x (debit - credit), balance = printed opening + running signed.
        All money is micro-unit HUGEINT; the opening string is parsed by integer arithmetic (never a float).
        """
        src = self._parquet([f["file_id"] for f in als])
        self._check_money_cols(src, ["debit", "credit"])
        self._x(f"""CREATE TABLE raw_al AS
SELECT CAST(a.record_id AS VARCHAR) AS record_id, CAST(a.file_id AS VARCHAR) AS file_id,
       CAST(a.seq AS BIGINT) AS seq, CAST(a.date AS DATE) AS date,
       CAST((coalesce(CAST(a.debit AS DECIMAL(38,6)), CAST('0' AS DECIMAL(38,6)))
             - coalesce(CAST(a.credit AS DECIMAL(38,6)), CAST('0' AS DECIMAL(38,6)))) * 1000000 AS HUGEINT) AS delta_u,
       CAST(coalesce(CAST(a.debit AS DECIMAL(38,6)), CAST('0' AS DECIMAL(38,6))) * 1000000 AS HUGEINT) AS debit_u,
       CAST(coalesce(CAST(a.credit AS DECIMAL(38,6)), CAST('0' AS DECIMAL(38,6))) * 1000000 AS HUGEINT) AS credit_u,
       coalesce(CAST(a.is_composite AS BOOLEAN), FALSE) AS is_composite,
       l.record_id AS lab_id, l.account_class, l.feeds
FROM {src} a LEFT JOIN lab l ON l.record_id = CAST(a.record_id AS VARCHAR)""")
        bad = self._x("""SELECT (SELECT count(*) FROM raw_al WHERE lab_id IS NULL),
  (SELECT count(*) FROM raw_al WHERE feeds = 'yes' AND NOT is_composite AND account_class IS NULL)""").fetchone()
        if bad[0]:
            raise EngineError(f"{bad[0]} account-ledger records have no label row")
        if bad[1]:
            raise EngineError(f"{bad[1]} account-ledger labels have a null account_class")
        used = {r[0] for r in self._x(
            "SELECT DISTINCT file_id FROM raw_al WHERE feeds = 'yes' AND NOT is_composite").fetchall()}
        ctl_rows = []
        for f in als:
            fid = f["file_id"]
            if fid not in used:          # no rows in the record table: nothing to sign, nothing to refuse
                continue
            ctl = f.get("controls") or {}
            opening, side = ctl.get("opening_balance"), ctl.get("balance_side_positive")
            if not isinstance(opening, str) or not self._OPENING.fullmatch(opening.strip()):
                raise EngineError(f"account ledger {fid} has no printed opening_balance (v6 §2.1); refusing")
            if side not in ("Dr", "Cr"):
                raise EngineError(f"account ledger {fid} has balance_side_positive {side!r}, not Dr or Cr (v6 §2.1)")
            opening_u = self._opening_u(opening)
            bank_book = al_class.get(fid) == "bank"
            # s: the sign applied to (debit - credit); start: the balance before the first row.
            if bank_book:
                s, start = 1, (opening_u if side == "Dr" else -opening_u)
            else:
                s, start = (1 if side == "Dr" else -1), opening_u
            # §7 `ledgers` works on the printed side: printed opening O and s_p = +1 (Dr) / -1 (Cr).
            ctl_rows.append((fid, "bank" if bank_book else "ledger", str(s), str(start), side,
                             str(opening_u), "1" if side == "Dr" else "-1"))
        self._x("CREATE TABLE al_ctl (file_id VARCHAR, doc_type VARCHAR, s HUGEINT, start_u HUGEINT, side VARCHAR, "
                "open_p HUGEINT, s_p HUGEINT)")
        self._many("INSERT INTO al_ctl VALUES (?, ?, CAST(? AS HUGEINT), CAST(? AS HUGEINT), ?, CAST(? AS HUGEINT), "
                   "CAST(? AS HUGEINT))", ctl_rows)
        self._x("""CREATE TABLE al_rows AS
SELECT a.record_id, a.file_id, a.seq, c.doc_type, a.date, c.s * a.delta_u AS signed_u,
       a.delta_u, a.debit_u, a.credit_u,
       c.start_u + sum(c.s * a.delta_u) OVER (PARTITION BY a.file_id ORDER BY a.seq, a.record_id
                                              ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS balance_u,
       a.account_class
FROM raw_al a JOIN al_ctl c ON c.file_id = a.file_id
WHERE a.feeds = 'yes' AND NOT a.is_composite""")
        types = {r[0]: r[1] for r in self._x("DESCRIBE al_rows").fetchall()}
        if types.get("signed_u") != "HUGEINT" or types.get("balance_u") != "HUGEINT":
            raise EngineError(f"internal: ledger money columns are {types}, not HUGEINT")
        return """SELECT r.record_id, r.file_id, r.seq, r.doc_type, r.date,
       CASE WHEN r.signed_u >= 0 THEN 'in' ELSE 'out' END AS direction,
       abs(r.signed_u) AS amount_u,
       r.signed_u,
       r.balance_u,
       '' AS invoice_no,
       CAST('0' AS HUGEINT) AS units_u,
       CASE WHEN r.doc_type = 'bank' THEN 'bank' ELSE r.account_class END AS tb_class
FROM al_rows r"""

    # -- §4: invoice <-> receipt matching (v8: §4.1 ambiguity, pinned choices, pass 4 "accepted") --
    def _match(self) -> dict[str, Any]:
        ms = self.inputs.matching
        lo, hi = self.inputs.all_range        # v3 §4: only rows dated inside the job's periods take part
        tol_num, tol_den = _ratio_parts(ms.tolerance_share)
        receipts = self._x("""SELECT record_id, date, party_key, amount_u FROM txn
WHERE doc_type = 'bank' AND direction = 'in' AND amount_u > 0 AND hold = 'no'
  AND date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)
  AND (category = 'customer_receipts'
       OR (category IN ('unknown', 'unsorted_assumed')
           AND party_key IN (SELECT party_key FROM txn WHERE doc_type = 'sales' AND direction = 'in')))
ORDER BY date, seq, record_id""", [lo.isoformat(), hi.isoformat()]).fetchall()
        invoices = self._x("""SELECT record_id, date, party_key, amount_u FROM txn
WHERE doc_type = 'sales' AND direction = 'in'
  AND date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)
ORDER BY date, invoice_no NULLS FIRST, record_id""", [lo.isoformat(), hi.isoformat()]).fetchall()

        open_amt: dict[str, int] = {}
        inv_info: dict[str, tuple[date, str]] = {}   # invoice -> (date, party_key)
        inv_pos: dict[str, int] = {}                 # invoice -> position in candidate order
        by_party: dict[str, list[tuple[str, date]]] = defaultdict(list)
        for i, (rid, d, pk, amt) in enumerate(invoices):    # candidate order (date, invoice_no, record_id)
            open_amt[rid] = amt
            inv_info[rid] = (d, pk)
            inv_pos[rid] = i
            by_party[pk].append((rid, d))
        rec_info = {rid: (d, pk, amt) for rid, d, pk, amt in receipts}
        rec_pos = {r[0]: i for i, r in enumerate(receipts)}

        # receipt -> (pass, invoice ids, difference in micro-units, deduction ids, source)
        matches: dict[str, tuple[str, list[str], int, list[str], Any]] = {}
        capped: set[str] = set()      # v4: pass 1 or 2 cut the candidate list and did not match the receipt
        ambiguous: dict[str, dict[str, Any]] = {}    # v8 §4.1 item 1

        # §4.1 item 2: a person's choices. Shape checked up front; the full check runs at the receipt's turn.
        pins: dict[str, dict[str, Any]] = {}
        for e in self.inputs.pinned_matches:
            rid = e.get("receipt_id")
            if rid not in rec_info:
                raise EngineError(f"pinned match for {rid!r}: not a receipt (CONTRACT §4 set R)")
            if rid in pins:
                raise EngineError(f"pinned match for {rid}: the receipt is pinned twice")
            if e.get("pass") not in ("exact", "tolerance"):
                raise EngineError(f"pinned match for {rid}: pass {e.get('pass')!r} is not exact or tolerance")
            pins[rid] = e

        def bounds(d: date, kind: str) -> tuple[date, date]:
            if kind == "tolerance":   # v4: the payment may come up to tolerance_days_before_invoice days early
                return (d - timedelta(days=ms.tolerance_days_after_invoice),
                        d + timedelta(days=ms.tolerance_days_before_invoice))
            return (d - timedelta(days=ms.exact_days_after_invoice), d + timedelta(days=ms.exact_days_before_invoice))

        def window(pk: str, w: tuple[date, date]) -> list[str]:
            return [rid for rid, d in by_party.get(pk, []) if open_amt[rid] > 0 and w[0] <= d <= w[1]]

        def qualifies(kind: str, amt: int, s: int) -> bool:
            if kind == "exact":
                return s == amt
            return abs(amt - s) * tol_den <= s * tol_num   # |r - s| <= s * share, tested exactly

        def qualifying(cands: list[str], kind: str, amt: int) -> list[list[str]]:
            """§4.1 item 1: the qualifying combinations in search order (k = 1.., combinations order). Only the
            count (one, or two or more) and the first three are ever used, so the search stops at three."""
            found: list[list[str]] = []
            for k in range(1, ms.max_invoices_per_receipt + 1):
                if k > len(cands):
                    break
                for combo in itertools.combinations(cands, k):
                    if qualifies(kind, amt, sum(open_amt[c] for c in combo)):
                        found.append(list(combo))
                        if len(found) == 3:
                            return found
            return found

        def apply_pin(rid: str) -> None:
            e = pins[rid]
            kind = e["pass"]
            d, pk, amt = rec_info[rid]
            ids = e.get("invoice_ids")
            if not isinstance(ids, list) or not 1 <= len(ids) <= ms.max_invoices_per_receipt:
                raise EngineError(f"pinned match for {rid}: needs 1 to {ms.max_invoices_per_receipt} invoice ids")
            if len(set(ids)) != len(ids):
                raise EngineError(f"pinned match for {rid}: an invoice id is listed twice")
            w = bounds(d, kind)
            for i in ids:
                if i not in inv_info:
                    raise EngineError(f"pinned match for {rid}: {i!r} is not an invoice dated inside the job's periods")
                idate, ipk = inv_info[i]
                if ipk != pk:
                    raise EngineError(f"pinned match for {rid}: invoice {i} has a different party")
                if open_amt[i] <= 0:
                    raise EngineError(f"pinned match for {rid}: invoice {i} has nothing open")
                if not w[0] <= idate <= w[1]:
                    raise EngineError(f"pinned match for {rid}: invoice {i} is outside the {kind} pass window")
            s = sum(open_amt[i] for i in ids)
            if not qualifies(kind, amt, s):
                raise EngineError(f"pinned match for {rid}: the invoices do not tie under the {kind} rule")
            self._settled[rid] = [(i, open_amt[i]) for i in ids]
            for i in ids:
                open_amt[i] = 0
            matches[rid] = (kind, sorted(ids, key=inv_pos.__getitem__), amt - s if kind == "tolerance" else 0,
                            [], "answer")

        def search_pass(kind: str) -> None:
            for rid, d, pk, amt in receipts:
                if rid in matches or rid in ambiguous:
                    continue
                if rid in pins:
                    if pins[rid]["pass"] == kind:
                        apply_pin(rid)
                    continue                  # a pinned receipt takes no part in the normal search
                full = window(pk, bounds(d, kind))
                q = qualifying(full[:ms.max_candidates], kind, amt)
                if len(q) == 1:
                    s = sum(open_amt[c] for c in q[0])
                    self._settled[rid] = [(c, open_amt[c]) for c in q[0]]
                    for c in q[0]:
                        open_amt[c] = 0
                    matches[rid] = (kind, q[0], amt - s if kind == "tolerance" else 0, [], "code")
                    continue
                if len(q) >= 2:
                    ambiguous[rid] = {"receipt_id": rid, "pass": kind, "combinations": q[:3]}
                if len(full) > ms.max_candidates:
                    capped.add(rid)

        search_pass("exact")          # pass 1
        search_pass("tolerance")      # pass 2
        # Pass 3, part payment: the first candidate (pass-1 window, no truncation) with open >= receipt.
        for rid, d, pk, amt in receipts:
            if rid in matches or rid in ambiguous or rid in pins:
                continue
            cands = [c for c in window(pk, bounds(d, "exact")) if open_amt[c] >= amt]
            if cands:
                open_amt[cands[0]] -= amt
                self._settled[rid] = [(cands[0], amt)]
                matches[rid] = ("partial", [cands[0]], 0, [], "code")

        self._accepted_pass(matches, ambiguous, open_amt, inv_info, rec_info, rec_pos)   # pass 4

        self._x("CREATE TABLE matched_ids (record_id VARCHAR)")
        self._many("INSERT INTO matched_ids VALUES (?)", [(rid,) for rid in sorted(matches)])
        self._x("UPDATE txn SET matched = 'invoice' WHERE record_id IN (SELECT record_id FROM matched_ids)")
        # v13 days_to_pay: one row per (receipt, invoice it settled), the weight in micro-units
        self._x("CREATE TABLE settled (receipt_id VARCHAR, invoice_id VARCHAR, w_u HUGEINT)")
        self._many("INSERT INTO settled VALUES (?, ?, CAST(? AS HUGEINT))",
                   [(rid, inv, str(w)) for rid in sorted(self._settled) for inv, w in self._settled[rid]])

        return {
            "matches": [{"receipt_id": rid, "pass": m[0], "invoice_ids": list(m[1]),
                         "difference": _fmt(m[2], MONEY_SCALE), "deduction_ids": list(m[3]), "source": m[4]}
                        for rid, m in sorted(matches.items())],
            "unmatched_receipts": sorted(r[0] for r in receipts if r[0] not in matches),
            "open_invoices": [{"invoice_id": rid, "open_amount": _fmt(open_amt[rid], MONEY_SCALE)}
                              for rid in sorted(open_amt) if open_amt[rid] > 0],
            "capped_receipts": sorted(capped),
            "ambiguous_receipts": [ambiguous[rid] for rid in sorted(ambiguous)],
            "accepted_list_sha256": canonical.digest(self.inputs.accepted_matches),
            "pinned_list_sha256": canonical.digest(self.inputs.pinned_matches),
        }

    def _accepted_pass(self, matches: dict, ambiguous: dict, open_amt: dict[str, int],
                       inv_info: dict, rec_info: dict, rec_pos: dict[str, int]) -> None:
        """§4.1 item 3: pass 4 applies sub-step 8a's accepted list after pass 3; any failed check stops the engine."""
        ms = self.inputs.matching
        entries = list(self.inputs.accepted_matches)
        if not entries:
            return

        def fail(rid: Any, check: str, why: str) -> None:
            raise EngineError(f"accepted match for {rid!r}: check {check} failed: {why}")

        for e in entries:                       # an entry must name a receipt before it can be put in receipt order
            if e.get("receipt_id") not in rec_info:
                fail(e.get("receipt_id"), "3.1", "not a receipt (CONTRACT §4 set R)")
        entries.sort(key=lambda e: rec_pos[e["receipt_id"]])   # stable: list order among entries of one receipt

        # Amounts of every record-table row a deduction may name (any doc_type), read from txn.
        ded_ids = sorted({x for e in entries for x in (e.get("deduction_ids") or [])
                          if isinstance(e.get("deduction_ids"), list) and isinstance(x, str)})
        ded_amt: dict[str, int] = {}
        if ded_ids:
            self._x("CREATE TEMP TABLE ded_ids (record_id VARCHAR)")
            self._many("INSERT INTO ded_ids VALUES (?)", [(x,) for x in ded_ids])
            for rid, amt in self._x("SELECT t.record_id, t.amount_u FROM txn t "
                                    "JOIN ded_ids d ON d.record_id = t.record_id").fetchall():
                if rid in ded_amt:
                    raise EngineError(f"record {rid} appears twice in the record table")
                ded_amt[rid] = amt

        seen: set[str] = set()
        used_deductions: set[str] = set()

        def in_some_match(x: str) -> bool:
            return x in matches or any(x in m[1] for m in matches.values())

        for e in entries:
            rid = e["receipt_id"]
            _d, pk, amt = rec_info[rid]
            # 1. a receipt, not matched by passes 1-3 (pinned included), not ambiguous, no earlier entry
            if rid in seen:
                fail(rid, "3.1", "the receipt has an earlier entry in the list")
            if rid in matches:
                fail(rid, "3.1", "the receipt was already matched")
            if rid in ambiguous:
                fail(rid, "3.1", "the receipt is ambiguous")
            seen.add(rid)
            # 2. the invoices
            ids = e.get("invoice_ids")
            if not isinstance(ids, list) or not 1 <= len(ids) <= ms.max_invoices_per_receipt:
                fail(rid, "3.2", f"needs 1 to {ms.max_invoices_per_receipt} invoice ids")
            if len(set(ids)) != len(ids):
                fail(rid, "3.2", "an invoice id is listed twice")
            link = e.get("party_link_fact_id")
            for i in ids:
                if i not in inv_info:
                    fail(rid, "3.2", f"{i!r} is not an invoice (sales, direction in) dated inside the job's periods")
                if open_amt[i] <= 0:
                    fail(rid, "3.2", f"invoice {i} has nothing open")
                if inv_info[i][1] != pk and not (isinstance(link, str) and link != ""):
                    fail(rid, "3.2", f"invoice {i} has a different party and no party link fact")
            # 3. the deductions
            deds = e.get("deduction_ids", [])
            if not isinstance(deds, list):
                fail(rid, "3.3", "deduction_ids is not a list")
            total_d = 0
            for x in deds:
                if not isinstance(x, str) or x not in ded_amt:
                    fail(rid, "3.3", f"{x!r} is not a record-table row")
                if x == rid:
                    fail(rid, "3.3", "a deduction is the receipt itself")
                if x in ids:
                    fail(rid, "3.3", f"deduction {x} is one of the entry's invoices")
                if in_some_match(x):
                    fail(rid, "3.3", f"deduction {x} is a receipt or invoice of a match")
                if x in used_deductions:
                    fail(rid, "3.3", f"deduction {x} is a deduction of an earlier entry (or listed twice)")
                used_deductions.add(x)
                total_d += ded_amt[x]
            # 4. the entry ties, exactly
            alloc = e.get("allocation")
            o = [open_amt[i] for i in ids]
            rest = 0
            if alloc == "all_full":
                if amt + total_d != sum(o):
                    fail(rid, "3.4", "all_full does not tie exactly")
            elif alloc == "last_partial":
                rest = amt + total_d - sum(o[:-1])
                if not 0 < rest < o[-1]:
                    fail(rid, "3.4", "last_partial: the rest is not more than 0 and less than the last invoice's open")
            else:
                fail(rid, "3.4", f"allocation {alloc!r} is not all_full or last_partial")
            # apply (v13: the weight of each invoice is the change in its open amount)
            for i in ids[:-1]:
                open_amt[i] = 0
            open_amt[ids[-1]] = 0 if alloc == "all_full" else o[-1] - rest
            self._settled[rid] = [(i, o[k] - open_amt[i]) for k, i in enumerate(ids)]
            matches[rid] = ("accepted", list(ids), 0, list(deds), e.get("source"))

        # Check 3 says "not a receipt or invoice of any match (passes 1-4)": entries later in the order count too.
        for e in entries:
            for x in e.get("deduction_ids", []):
                if in_some_match(x):
                    fail(e["receipt_id"], "3.3", f"deduction {x} is a receipt or invoice of a match")

    # -- periods and context sets --
    def _prev_period(self, pid: str) -> str | None:
        """The previous period of the same kind, or None (CONTRACT §3, metric(id@PREV))."""
        if pid == "ALL":
            return None
        cal = self.inputs.calendar
        m = _FY_QUARTER.match(pid)
        if m:
            base, q = m.group(1), int(m.group(2))
            if q > 1:
                prev = f"{base}Q{q - 1}"
            else:
                start, _ = self.inputs.period_range(base)
                prev = f"{fy_id(cal, fy_start_year(cal, start) - 1)}Q4"
        elif _FY.match(pid):
            start, _ = self.inputs.period_range(pid)
            prev = fy_id(cal, fy_start_year(cal, start) - 1)
        else:
            m = _MONTH.match(pid)
            if not m:
                raise EngineError(f"no previous-period rule for period id {pid!r}")
            total = int(m.group(1)) * 12 + int(m.group(2)) - 2
            prev = f"M{total // 12:04d}-{total % 12 + 1:02d}"
        if self.inputs.period_range(prev)[0] < self.inputs.all_range[0]:
            return None
        return prev

    def _ctx_periods(self, pids: list[str]) -> _Ctx:
        t = self._name("cx")
        self._x(f"CREATE TABLE {t} (cid BIGINT, pid VARCHAR, ps DATE, pe DATE, gkey VARCHAR)")
        rows = []
        for i, pid in enumerate(pids, start=1):
            ps, pe = self.inputs.period_range(pid)
            rows.append((i, pid, ps.isoformat(), pe.isoformat()))
        self._many(f"INSERT INTO {t} VALUES (?, ?, CAST(? AS DATE), CAST(? AS DATE), NULL)", rows)
        return _Ctx(t, None)

    def _ctx_table(self, rows_where: str, gcol: str, pids: list[str]) -> _Ctx:
        base = self._ctx_periods(pids)
        t = self._name("cx")
        self._x(f"""CREATE TABLE {t} AS
SELECT CAST(row_number() OVER (ORDER BY k.pcid, k.gkey) AS BIGINT) AS cid, k.pid, k.ps, k.pe, k.gkey
FROM (SELECT DISTINCT p.cid AS pcid, p.pid, p.ps, p.pe, t.{gcol} AS gkey
      FROM {base.table} p JOIN txn t ON {self._in_p('t', 'p')} AND ({rows_where})) k""")
        return _Ctx(t, gcol)

    def _prev_ctx(self, ctx: _Ctx) -> tuple[_Ctx, str]:
        """Context set of the previous periods, and a map table (cid, cid_prev) with NULL = no previous."""
        if ctx.table in self._prev:
            return self._prev[ctx.table]
        pids = [r[0] for r in self._x(f"SELECT DISTINCT pid FROM {ctx.table} ORDER BY pid").fetchall()]
        pm = self._name("pm")
        self._x(f"CREATE TABLE {pm} (pid VARCHAR, prev_pid VARCHAR, ps DATE, pe DATE)")
        rows = []
        for pid in pids:
            prev = self._prev_period(pid)
            if prev is None:
                rows.append((pid, None, None, None))
            else:
                ps, pe = self.inputs.period_range(prev)
                rows.append((pid, prev, ps.isoformat(), pe.isoformat()))
        self._many(f"INSERT INTO {pm} VALUES (?, ?, CAST(? AS DATE), CAST(? AS DATE))", rows)
        t = self._name("cx")
        self._x(f"""CREATE TABLE {t} AS
SELECT CAST(row_number() OVER (ORDER BY c.cid) AS BIGINT) AS cid, m.prev_pid AS pid, m.ps, m.pe, c.gkey,
       c.cid AS src_cid
FROM {ctx.table} c JOIN {pm} m ON m.pid = c.pid
WHERE m.prev_pid IS NOT NULL""")
        mp = self._name("mp")
        self._x(f"""CREATE TABLE {mp} AS
SELECT c.cid, n.cid AS cid_prev FROM {ctx.table} c LEFT JOIN {t} n ON n.src_cid = c.cid""")
        res = (_Ctx(t, ctx.gcol), mp)
        self._prev[ctx.table] = res
        return res

    # -- §3: formulas into SQL --
    @staticmethod
    def _in_p(t: str, c: str) -> str:
        """A txn row (alias t) is in the row set of a formula for the context period (alias c, columns pid/ps/pe).
        v34: `gov` and `sefa` rows are in no formula's row set; an `fs` row counts only in a fiscal-year period that
        is exactly its span [span_start, date] (a balance_sheet line, a point in time: the fiscal year whose last
        day is its date), and in no other period. v35 §2.2 point 3: an `ageing` row counts only in a period whose
        last day is its date (as at the period's last day)."""
        return (f"({t}.doc_type NOT IN ('gov', 'sefa') AND {t}.date BETWEEN {c}.ps AND {c}.pe "
                f"AND ({t}.doc_type <> 'ageing' OR {t}.date = {c}.pe) "
                f"AND ({t}.doc_type <> 'fs' OR (regexp_full_match({c}.pid, '{_FY.pattern[1:-1]}') "
                f"AND {t}.date = {c}.pe AND ({t}.section = 'balance_sheet' OR {t}.span_start = {c}.ps))))")

    def _cond(self, c: dict[str, Any], alias: str, band: str | None = None, pt: str | None = None) -> str:
        """A condition as SQL. With `band` set, every `age_band` test reads that literal instead of the row's value
        (v34 `bucket_unmapped`: would the row be read if its band were `band`); with `pt` set, every `past_terms`
        test reads that literal (v35 `terms_unclear`: would the row be read if its past_terms were `pt`)."""
        op = c["op"]
        if op in ("and", "or"):
            return "(" + f" {op.upper()} ".join(self._cond(a, alias, band, pt) for a in c["args"]) + ")"
        if op == "not":
            return f"(NOT {self._cond(c['arg'], alias, band, pt)})"
        col = _COND_COLS.get(c["field"])
        if col is None:
            raise EngineError(f"field {c['field']!r} cannot be used in a condition")
        if band is not None and c["field"] == "age_band":
            ref = _s(band)
        elif pt is not None and c["field"] == "past_terms":
            ref = _s(pt)
        else:
            ref = f"{alias}.{col}"
        if op == "eq":
            return f"({ref} = {_s(c['value'])})"
        if op == "ne":
            return f"({ref} <> {_s(c['value'])})"
        if op == "in":
            return f"({ref} IN ({', '.join(_s(v) for v in c['values'])}))"
        raise EngineError(f"unknown condition op {op!r}")

    def _node(self, n: dict[str, Any], ctx: _Ctx, st: _Stmt) -> _Node:
        op = n["op"]
        if op == "num":
            m = _NUM.fullmatch(n["value"])
            if not m:
                raise EngineError(f"bad number {n['value']!r}")
            frac = m.group(2) or ""
            name = st.new()
            st.add(name, f"SELECT c.cid, {_h(int(m.group(1) + frac))} AS v, CAST(NULL AS VARCHAR) AS r "
                         f"FROM {ctx.table} c")
            return _Node(name, len(frac), [])
        if op == "agg":
            return self._agg(n, ctx, st)
        if op == "metric":
            return self._ref(n, ctx, st)
        if op in ("add", "sub", "mul", "div"):
            return self._binary(op, n["args"][0], n["args"][1], ctx, st)
        if op == "func":
            fn, args = n["fn"], n["args"]
            if fn in ("ratio", "cover_ratio", "min", "max"):
                return self._binary(fn, args[0], args[1], ctx, st)
            if fn == "abs":
                a = self._node(args[0], ctx, st)
                name = st.new()
                st.add(name, f"""SELECT a.cid, CASE WHEN a.r IS NULL THEN abs(a.v) END AS v,
       CASE WHEN a.r IS NOT NULL THEN 'depends_not_measurable' END AS r
FROM {a.cte} a""")
                return _Node(name, a.scale, a.rs)
            if fn == "if_present":
                return self._if_present(args[0], args[1], ctx, st)
            if fn == "sum_full_years":
                return self._sum_full_years(args[0], ctx, st)
            if fn == "owner_formula":
                if args:
                    raise EngineError("owner_formula() takes no arguments (CONTRACT §3)")
                return self._owner_formula(ctx, st)
            if fn == "printed_total":
                return self._printed_total(n, ctx, st)
            if fn == "days_in_period":
                if args:
                    raise EngineError("days_in_period() takes no arguments (CONTRACT §3)")
                return self._days_in_period(ctx, st)
            if fn == "whole_period_days":
                return self._whole_period_days(n["kind"], ctx, st)
            if fn == "unused_limits":
                if args:
                    raise EngineError("unused_limits() takes no arguments (CONTRACT §3)")
                return self._unused_limits(ctx, st)
            if fn == "balance_owed":
                if args:
                    raise EngineError("balance_owed() takes no arguments (CONTRACT §3)")
                return self._balance_owed(ctx, st)
            if fn == "fixed_monthly":
                if args:
                    raise EngineError("fixed_monthly() takes no arguments (CONTRACT §3)")
                return self._fixed_monthly(ctx, st)
            if fn in ("material_value", "material_quantity", "shipped_units"):
                if args:
                    raise EngineError(f"{fn}() takes no arguments (CONTRACT §3)")
                return self._material_fn(fn, ctx, st)
            raise EngineError(f"unknown function {fn!r}")
        raise EngineError(f"unknown formula node {op!r}")

    def _agg(self, n: dict[str, Any], ctx: _Ctx, st: _Stmt) -> _Node:
        fn = n["fn"]
        where = self._cond(n["where"], "t")
        group = f" AND t.{ctx.gcol} = c.gkey" if ctx.gcol else ""
        scope = f"{self._in_p('t', 'c')} AND {where}{group}"
        name = st.new()
        if fn in ("round_sum", "round_count"):
            # v38: rows of the base set whose amount is an exact multiple of the step (whole major units) and at least
            # one step; none -> 0.
            step = n.get("n")
            if step == "currency":
                from pg.compute.formula import ROUND_STEP
                if self.inputs.currency not in ROUND_STEP:
                    st.add(name, f"""SELECT c.cid, CAST(NULL AS HUGEINT) AS v, 'no_round_step' AS r FROM {ctx.table} c""")
                    return _Node(name, MONEY_SCALE if fn == "round_sum" else 0, [])
                step = ROUND_STEP[self.inputs.currency]
            if not isinstance(step, int) or isinstance(step, bool) or step <= 0:
                raise EngineError(f"{fn} needs a whole positive step, got {step!r} (CONTRACT §3)")
            su = step * 10 ** MONEY_SCALE
            hit = f"t.amount_u >= {su} AND t.amount_u % {su} = 0"
            expr, scale = ((f"sum(CASE WHEN {hit} THEN t.amount_u END)", MONEY_SCALE) if fn == "round_sum"
                           else (f"count(CASE WHEN {hit} THEN t.record_id END)", 0))
            st.add(name, f"""SELECT c.cid, CAST(coalesce({expr}, 0) AS HUGEINT) AS v, CAST(NULL AS VARCHAR) AS r
FROM {ctx.table} c LEFT JOIN txn t ON {scope}
GROUP BY c.cid""")
            rs = f"SELECT c.cid AS cid, t.record_id AS record_id FROM {ctx.table} c JOIN txn t ON {scope} AND {hit}"
            return _Node(name, scale, [rs])
        if fn in ("sum", "count", "count_distinct", "sum_of"):
            if fn == "sum":
                expr, scale = "sum(t.amount_u)", MONEY_SCALE
            elif fn == "count":
                expr, scale = "count(t.record_id)", 0
            elif fn == "count_distinct":
                # v35 §2.2 point 2: count_distinct(date) counts the distinct dates of the base set
                col = "date" if n["field"] == "date" else _KEY_COLS.get(n["field"])
                if col is None:
                    raise EngineError(f"count_distinct cannot use field {n['field']!r}")
                expr, scale = f"count(DISTINCT t.{col})", 0
            else:
                col = _SUM_OF_COLS.get(n["field"])
                if col is None:
                    raise EngineError(f"sum_of cannot use field {n['field']!r}")
                expr, scale = f"sum(t.{col})", MONEY_SCALE
            st.add(name, f"""SELECT c.cid, CAST(coalesce({expr}, 0) AS HUGEINT) AS v, CAST(NULL AS VARCHAR) AS r
FROM {ctx.table} c LEFT JOIN txn t ON {scope}
GROUP BY c.cid""")
            rs = f"SELECT c.cid AS cid, t.record_id AS record_id FROM {ctx.table} c JOIN txn t ON {scope}"
            return _Node(name, scale, [rs])
        if fn in ("net_sum_present", "net_sum_at_end"):
            # v37. present: Σ signed amount, no row -> no_records (never 0).
            # at_end: only rows dated on the period's last day; a balance-sheet line of that day with no class ->
            # unclassified_lines first.
            blocked = "FALSE"
            if fn == "net_sum_at_end":
                scope += " AND t.date = c.pe"
                blocked = ("EXISTS (SELECT 1 FROM txn u WHERE u.doc_type = 'bs' AND u.date = c.pe "
                           "AND u.account_class IN ('unclassified', 'n/a'))")
            st.add(name, f"""SELECT q.cid, CASE WHEN q.blocked OR x.cid IS NULL THEN NULL ELSE x.v END AS v,
       CASE WHEN q.blocked THEN 'unclassified_lines' WHEN x.cid IS NULL THEN 'no_records' END AS r
FROM (SELECT c.cid, {blocked} AS blocked FROM {ctx.table} c) q
LEFT JOIN (SELECT c.cid, CAST(sum(t.signed_u) AS HUGEINT) AS v
           FROM {ctx.table} c JOIN txn t ON {scope} GROUP BY c.cid) x ON x.cid = q.cid""")
            rs = f"SELECT c.cid AS cid, t.record_id AS record_id FROM {ctx.table} c JOIN txn t ON {scope}"
            return _Node(name, MONEY_SCALE, [rs])
        if fn in ("top_sum", "top_net_sum"):
            col = _KEY_COLS.get(n["field"])
            if col is None:
                raise EngineError(f"{fn} cannot use field {n['field']!r}")
            top_n = int(n["n"])
            # top_sum adds unsigned amounts; top_net_sum (v4) signed ones, so a credit note reduces its group and
            # a negative group can still be among the n largest
            summed = "t.amount_u" if fn == "top_sum" else "t.signed_u"
            g, k = st.new(), st.new()
            st.add(g, f"""SELECT c.cid, t.{col} AS g, sum({summed}) AS s
FROM {ctx.table} c JOIN txn t ON {scope}
GROUP BY c.cid, t.{col}""")
            st.add(k, f"""SELECT cid, s, row_number() OVER (PARTITION BY cid ORDER BY s DESC, g ASC) AS rn FROM {g}""")
            st.add(name, f"""SELECT c.cid, CAST(coalesce(x.v, 0) AS HUGEINT) AS v, CAST(NULL AS VARCHAR) AS r
FROM {ctx.table} c
LEFT JOIN (SELECT cid, sum(s) AS v FROM {k} WHERE rn <= {top_n} GROUP BY cid) x ON x.cid = c.cid""")
            rs = f"SELECT c.cid AS cid, t.record_id AS record_id FROM {ctx.table} c JOIN txn t ON {scope}"
            return _Node(name, MONEY_SCALE, [rs])
        if fn in ("opening_balance", "closing_balance"):
            return self._balance(fn, where, name, ctx, st)
        if fn == "days_to_pay":
            return self._days_to_pay(scope, name, ctx, st)
        if fn in ("repeat_sum", "repeat_count"):
            return self._repeat(fn, n, where, name, ctx, st)
        if fn in ("new_party_sum", "new_party_count"):
            return self._new_party(fn, n, where, name, ctx, st)
        raise EngineError(f"unknown aggregate {fn!r}")

    def _new_party(self, fn: str, n: dict[str, Any], where: str, name: str, ctx: _Ctx, st: _Stmt) -> _Node:
        """new_party_sum(w) / new_party_count(w) (v38).

        C = txn rows with c true, any date, government tables and SEFA left out. Within each non-empty party key,
        ordered by (date, seq, record_id), a row is new when the row just before it is absent or more than `w` days
        older, and C's earliest row is at least `w` days before it. The new rows dated in [start, end] are summed
        (`amount`) or counted; none -> 0. Not allowed under a group filter. Its record_count base set is those rows.
        """
        if ctx.gcol:
            raise EngineError(f"{fn} is not allowed under a group filter (CONTRACT §3)")
        w = n.get("n")
        if not isinstance(w, int) or isinstance(w, bool) or w < 0:
            raise EngineError(f"{fn} needs a whole number of days, got {w!r} (CONTRACT §3)")
        np_ = st.new()
        st.add(np_, f"""SELECT q.record_id, q.date, q.amount_u
FROM (SELECT t.record_id, t.date, t.amount_u, t.party_key,
             lag(t.date) OVER (PARTITION BY t.party_key ORDER BY t.date, t.seq, t.record_id) AS prev_date,
             min(t.date) OVER () AS first_date
      FROM txn t WHERE t.doc_type NOT IN ('gov', 'sefa') AND {where}) q
WHERE q.party_key <> '' AND date_diff('day', q.first_date, q.date) >= {w}
  AND (q.prev_date IS NULL OR date_diff('day', q.prev_date, q.date) > {w})""")
        expr, scale = ("sum(r.amount_u)", MONEY_SCALE) if fn == "new_party_sum" else ("count(r.record_id)", 0)
        st.add(name, f"""SELECT c.cid, CAST(coalesce({expr}, 0) AS HUGEINT) AS v, CAST(NULL AS VARCHAR) AS r
FROM {ctx.table} c LEFT JOIN {np_} r ON r.date BETWEEN c.ps AND c.pe
GROUP BY c.cid""")
        rs = (f"SELECT c.cid AS cid, r.record_id AS record_id FROM {ctx.table} c "
              f"JOIN {np_} r ON r.date BETWEEN c.ps AND c.pe")
        return _Node(name, scale, [rs])

    @staticmethod
    def _repeats_sql(where: str, w: int) -> str:
        """The possible repeats (v15 §3) among the txn rows (alias t) with `where` true, of any date.

        Rows of the same non-empty party_key and the same signed amount form a partition, ordered by (date, seq,
        record_id). A row is a repeat when the row just before it in its partition is at most `w` days older: that
        row is the latest earlier match, so if any earlier match lies inside the window, it does. Each repeat is one
        row (three in a row give two). v27: pairs are found first over every row (an instalment row still serves as
        the earlier row), then a repeat dated inside a span of its party in `inst` is left out. Columns: record_id, date, seq, amount_u, party_key, earlier_id, earlier_date.
        """
        return f"""SELECT q.record_id, q.date, q.seq, q.amount_u, q.party_key, q.earlier_id, q.earlier_date
FROM (SELECT t.record_id, t.date, t.seq, t.amount_u, t.party_key,
             lag(t.record_id) OVER (PARTITION BY t.party_key, t.signed_u ORDER BY t.date, t.seq, t.record_id)
               AS earlier_id,
             lag(t.date) OVER (PARTITION BY t.party_key, t.signed_u ORDER BY t.date, t.seq, t.record_id)
               AS earlier_date
      FROM txn t WHERE t.doc_type NOT IN ('gov', 'sefa') AND {where}) q
WHERE q.party_key <> '' AND q.earlier_id IS NOT NULL AND date_diff('day', q.earlier_date, q.date) <= {w}
  AND NOT EXISTS (SELECT 1 FROM inst i WHERE i.party_key = q.party_key AND q.date BETWEEN i.ds AND i.de)"""

    def _repeat(self, fn: str, n: dict[str, Any], where: str, name: str, ctx: _Ctx, st: _Stmt) -> _Node:
        """repeat_sum(w) / repeat_count(w) (v15 §3).

        C = rows with c true, any date. The repeats of C (see _repeats_sql) dated in [start, end] are summed
        (`amount`) or counted; none -> 0 (a measured value). Not allowed under a group filter. Its record_count base
        set is those repeats.
        """
        if ctx.gcol:
            raise EngineError(f"{fn} is not allowed under a group filter (CONTRACT §3)")
        w = n.get("n")
        if not isinstance(w, int) or isinstance(w, bool) or w < 0:
            raise EngineError(f"{fn} needs a whole number of days, got {w!r} (CONTRACT §3)")
        rp = st.new()
        st.add(rp, self._repeats_sql(where, w))
        expr, scale = ("sum(r.amount_u)", MONEY_SCALE) if fn == "repeat_sum" else ("count(r.record_id)", 0)
        st.add(name, f"""SELECT c.cid, CAST(coalesce({expr}, 0) AS HUGEINT) AS v, CAST(NULL AS VARCHAR) AS r
FROM {ctx.table} c LEFT JOIN {rp} r ON r.date BETWEEN c.ps AND c.pe
GROUP BY c.cid""")
        rs = (f"SELECT c.cid AS cid, r.record_id AS record_id FROM {ctx.table} c "
              f"JOIN {rp} r ON r.date BETWEEN c.ps AND c.pe")
        return _Node(name, scale, [rs])

    def _days_to_pay(self, scope: str, name: str, ctx: _Ctx, st: _Stmt) -> _Node:
        """days_to_pay(records where c) (v13 §3; allowed under a group filter from v16).

        S = the base set (rows with c true, dated in [start, end], and under a group filter only the rows whose
        group field equals the key, as for sum: `scope` carries both). Each receipt of S that a match (passes 1-4,
        pinned and accepted alike) settled invoices with gives one item per invoice: days = receipt date - invoice
        date in whole days (negative counted as is), weight = the amount the match settled on that invoice (the
        change in its open amount, recorded by _match). Value = sum(days x w) / sum(w), exact, half-even at 10
        places (integer arithmetic through pg_rhe, never SQL `/`). No item -> no_records. Its record_count base set
        is the receipts that gave at least one item.
        """
        it = st.new()
        st.add(it, f"""SELECT c.cid, t.record_id,
       CAST(date_diff('day', i.date, t.date) AS HUGEINT) AS d, m.w_u
FROM {ctx.table} c JOIN txn t ON {scope}
JOIN settled m ON m.receipt_id = t.record_id
JOIN txn i ON i.record_id = m.invoice_id""")
        st.add(name, f"""SELECT c.cid,
       CASE WHEN x.cid IS NULL THEN NULL ELSE pg_rhe(x.dw * {_h(10 ** DIV_SCALE)}, x.w) END AS v,
       CASE WHEN x.cid IS NULL THEN 'no_records' END AS r
FROM {ctx.table} c
LEFT JOIN (SELECT cid, CAST(sum(d * w_u) AS HUGEINT) AS dw, CAST(sum(w_u) AS HUGEINT) AS w
           FROM {it} GROUP BY cid) x ON x.cid = c.cid""")
        rs = f"SELECT DISTINCT cid, record_id FROM {it}"
        return _Node(name, DIV_SCALE, [rs])

    def _days_in_period(self, ctx: _Ctx, st: _Stmt) -> _Node:
        """days_in_period() (v16 §3): the days from start to end, both included, a whole number (scale 0); the same
        under a group filter. Its record_count base set is empty."""
        name = st.new()
        st.add(name, f"""SELECT c.cid, CAST(date_diff('day', c.ps, c.pe) + 1 AS HUGEINT) AS v,
       CAST(NULL AS VARCHAR) AS r
FROM {ctx.table} c""")
        return _Node(name, 0, [])

    def _whole_period_days(self, kind: str, ctx: _Ctx, st: _Stmt) -> _Node:
        """whole_period_days(kind) (v37; owner 2026-11-24): the days of the period when every calendar month
        of it is covered by `kind` (a P&L: the month is listed; else a covering file's dates reach into the month);
        otherwise part_period."""
        if kind == "profit_and_loss":
            hit = "EXISTS (SELECT 1 FROM plme p WHERE p.d = last_day(m.m))" if self._has_pl() else "FALSE"
        else:
            hit = (f"EXISTS (SELECT 1 FROM mf WHERE mf.cover = {_s(kind)} AND mf.ps IS NOT NULL AND mf.pe IS NOT NULL "
                   "AND mf.ps <= last_day(m.m) AND mf.pe >= m.m)")
        months, gaps, name = st.new(), st.new(), st.new()
        st.add(months, f"""SELECT c.cid, CAST(unnest(generate_series(CAST(date_trunc('month', c.ps) AS TIMESTAMP),
       CAST(c.pe AS TIMESTAMP), INTERVAL 1 MONTH)) AS DATE) AS m FROM {ctx.table} c""")
        st.add(gaps, f"SELECT DISTINCT m.cid FROM {months} m WHERE NOT {hit}")
        st.add(name, f"""SELECT c.cid,
       CASE WHEN g.cid IS NULL THEN CAST(date_diff('day', c.ps, c.pe) + 1 AS HUGEINT) END AS v,
       CASE WHEN g.cid IS NOT NULL THEN 'part_period' END AS r
FROM {ctx.table} c LEFT JOIN {gaps} g ON g.cid = c.cid""")
        return _Node(name, 0, [])

    def _has_pl(self) -> bool:
        return bool(self._x("SELECT count(*) FROM information_schema.tables WHERE table_name = 'plme'").fetchone()[0])

    def _unused_limits(self, ctx: _Ctx, st: _Stmt) -> _Node:
        """unused_limits() (v21 §3): over the facility facts dated in [start, end] in the job currency that have a
        covering lender statement (`fdrawn`), the sum of limit minus drawn; none -> 0. Not allowed under a group
        filter. Its record_count base set is the lender rows read (one per fact used)."""
        if ctx.gcol:
            raise EngineError("unused_limits is not allowed under a group filter (CONTRACT §3)")
        fu, name = st.new(), st.new()
        st.add(fu, f"""SELECT c.cid, f.limit_u - d.drawn_u AS u, d.record_id
FROM {ctx.table} c
JOIN ffact f ON f.as_at BETWEEN c.ps AND c.pe AND f.currency = {_s(self.inputs.currency)}
JOIN fdrawn d ON d.fact_id = f.fact_id""")
        st.add(name, f"""SELECT c.cid, CAST(coalesce(x.v, 0) AS HUGEINT) AS v, CAST(NULL AS VARCHAR) AS r
FROM {ctx.table} c
LEFT JOIN (SELECT cid, CAST(sum(u) AS HUGEINT) AS v FROM {fu} GROUP BY cid) x ON x.cid = c.cid""")
        return _Node(name, MONEY_SCALE, [f"SELECT cid, record_id FROM {fu}"])

    def _fixed_monthly(self, ctx: _Ctx, st: _Stmt) -> _Node:
        """fixed_monthly() (v22 §3): M1..M6 = the six calendar months ending with the month of end; start after the
        first day of M1 -> period_too_short. Rows: bank, out, a party, category not a financing or own-transfer one,
        party not the party of any schedule, dated in M1..M6. Per payee and month T (empty month 0); s = the 3rd +
        4th smallest of the six totals (so the median is s halved); recurring when s > 0 and at least 5 months have
        T > 0 and |2T - s| x 20 <= s (the same as |T - median| x 20 <= median, in integers). Value = the recurring
        payees six-month totals summed, divided by 6 half-even at 6 places (none -> 0). Not allowed under a group
        filter. Its record_count base set is the recurring payees rows."""
        if ctx.gcol:
            raise EngineError("fixed_monthly is not allowed under a group filter (CONTRACT §3)")
        fc, fr, ft, fk, fs, fq, name = (st.new() for _ in range(7))
        st.add(fc, f"""SELECT c.cid, c.ps,
       CAST(CAST(date_trunc('month', c.pe) AS DATE) - INTERVAL 5 MONTH AS DATE) AS m1,
       CAST(CAST(date_trunc('month', c.pe) AS DATE) + INTERVAL 1 MONTH AS DATE) AS mend
FROM {ctx.table} c""")
        st.add(fr, f"""SELECT f.cid, t.record_id, t.party_key, date_diff('month', f.m1, t.date) AS mi, t.amount_u
FROM {fc} f JOIN txn t ON t.date >= f.m1 AND t.date < f.mend
WHERE t.doc_type = 'bank' AND t.direction = 'out' AND t.party_key <> ''
  AND t.category NOT IN ('own_transfer_out', 'loan_principal_repaid', 'interest_paid', 'financing_in')
  AND NOT EXISTS (SELECT 1 FROM sfact s WHERE s.party_key = t.party_key)""")
        st.add(ft, f"""SELECT p.cid, p.party_key, g.mi, CAST(coalesce(sum(r.amount_u), 0) AS HUGEINT) AS tot
FROM (SELECT DISTINCT cid, party_key FROM {fr}) p
CROSS JOIN (SELECT range AS mi FROM range(0, 6)) g
LEFT JOIN {fr} r ON r.cid = p.cid AND r.party_key = p.party_key AND r.mi = g.mi
GROUP BY p.cid, p.party_key, g.mi""")
        st.add(fk, f"""SELECT cid, party_key, tot,
       row_number() OVER (PARTITION BY cid, party_key ORDER BY tot, mi) AS k
FROM {ft}""")
        st.add(fs, f"""SELECT cid, party_key,
       CAST(coalesce(sum(tot) FILTER (WHERE k IN (3, 4)), 0) AS HUGEINT) AS s,
       CAST(sum(tot) AS HUGEINT) AS six
FROM {fk} GROUP BY cid, party_key""")
        st.add(fq, f"""SELECT s.cid, s.party_key, s.six
FROM {fs} s JOIN {ft} t ON t.cid = s.cid AND t.party_key = s.party_key
WHERE s.s > 0
GROUP BY s.cid, s.party_key, s.six, s.s
HAVING count(*) FILTER (WHERE t.tot > 0 AND abs(2 * t.tot - s.s) * 20 <= s.s) >= 5""")
        st.add(name, f"""SELECT f.cid,
       CASE WHEN f.ps > f.m1 THEN NULL ELSE pg_rhe(CAST(coalesce(x.v, 0) AS HUGEINT), {_h(6)}) END AS v,
       CASE WHEN f.ps > f.m1 THEN 'period_too_short' END AS r
FROM {fc} f
LEFT JOIN (SELECT cid, CAST(sum(six) AS HUGEINT) AS v FROM {fq} GROUP BY cid) x ON x.cid = f.cid""")
        rs = (f"SELECT r.cid AS cid, r.record_id AS record_id FROM {fr} r "
              f"JOIN {fq} q ON q.cid = r.cid AND q.party_key = r.party_key")
        return _Node(name, MONEY_SCALE, [rs])

    def _material_fn(self, fn: str, ctx: _Ctx, st: _Stmt) -> _Node:
        """material_value() / material_quantity() / shipped_units() (v25 §3). Material lines (`mm_lines`, built in
        _load_material_lines) of record-table purchase rows going in, dated in [start, end], from a material supplier:
        the sum of value or qty; no line -> no_records; no main material -> no_main_material. Sales lines
        (`sl_lines`) of record-table sales rows going in, dated in [start, end], with a qty: none -> no_records; not
        every line mapped to one and the same unit id -> sales_units_mixed; else the sum of qty. Not allowed under a
        group filter. Base set = the rows whose lines were used. Values are micro-unit HUGEINT sums (scale 6)."""
        if ctx.gcol:
            raise EngineError(f"{fn} is not allowed under a group filter (CONTRACT §3)")
        lt, name = st.new(), st.new()
        if fn == "shipped_units":
            st.add(lt, f"""SELECT c.cid, t.record_id, l.qty_u AS u, l.uid
FROM {ctx.table} c JOIN txn t ON t.date BETWEEN c.ps AND c.pe AND t.doc_type = 'sales' AND t.direction = 'in'
JOIN sl_lines l ON l.record_id = CAST(t.record_id AS VARCHAR)""")
            st.add(name, f"""SELECT c.cid,
       CASE WHEN x.cid IS NULL OR x.nnull > 0 OR x.nuid <> 1 THEN NULL ELSE x.v END AS v,
       CASE WHEN x.cid IS NULL THEN 'no_records'
            WHEN x.nnull > 0 OR x.nuid <> 1 THEN 'sales_units_mixed' END AS r
FROM {ctx.table} c
LEFT JOIN (SELECT cid, CAST(sum(u) AS HUGEINT) AS v, count(*) FILTER (WHERE uid IS NULL) AS nnull,
                  count(DISTINCT uid) AS nuid
           FROM {lt} GROUP BY cid) x ON x.cid = c.cid""")
            return _Node(name, MONEY_SCALE, [f"SELECT DISTINCT cid, record_id FROM {lt}"])
        if self.inputs.main_material is None:
            st.add(name, f"""SELECT c.cid, CAST(NULL AS HUGEINT) AS v, 'no_main_material' AS r
FROM {ctx.table} c""")
            return _Node(name, MONEY_SCALE, [])
        col = "value_u" if fn == "material_value" else "qty_u"
        st.add(lt, f"""SELECT c.cid, t.record_id, l.{col} AS u
FROM {ctx.table} c JOIN txn t ON t.date BETWEEN c.ps AND c.pe AND t.doc_type = 'purchase' AND t.direction = 'in'
JOIN mm_sup s ON s.party_key = t.party_key
JOIN mm_lines l ON l.record_id = CAST(t.record_id AS VARCHAR)""")
        st.add(name, f"""SELECT c.cid, x.v, CASE WHEN x.cid IS NULL THEN 'no_records' END AS r
FROM {ctx.table} c
LEFT JOIN (SELECT cid, CAST(sum(u) AS HUGEINT) AS v FROM {lt} GROUP BY cid) x ON x.cid = c.cid""")
        return _Node(name, MONEY_SCALE, [f"SELECT DISTINCT cid, record_id FROM {lt}"])

    def _balance(self, fn: str, where: str, name: str, ctx: _Ctx, st: _Stmt) -> _Node:
        """opening_balance / closing_balance (v7 §3).

        S = rows with `where` true, any date (and the group filter, for closing_balance under a table). S is split by
        the rows' bank account (a row with none counts as `main`); each account group is ordered by (date, seq,
        record_id) and gives its own figure; the result is the sum over the groups (one group = the v6 rule).
        opening (v7 amendment): per group, the first row dated in [start, end] gives balance - signed; else the last
        row dated before start gives its balance; else (all rows after end) the first row gives balance - signed.
        closing: per group, the balance of the last row dated on or before end, else (the group starts after end)
        its first row's balance - signed; no row of S dated on or before end -> no_records.
        S empty -> no_records. A picked row with a null balance gives a null value (refused in _materialize).
        Each group's picked row counts once in record_count (§3.1).
        """
        if fn == "opening_balance" and ctx.gcol:
            raise EngineError("opening_balance is not allowed under a group filter (CONTRACT §3)")
        gsel = f"t.{ctx.gcol}" if ctx.gcol else "CAST(NULL AS VARCHAR)"
        gjoin = " AND s.g IS NOT DISTINCT FROM c.gkey" if ctx.gcol else ""
        s, grp, pick, pv = st.new(), st.new(), st.new(), st.new()
        st.add(s, f"""SELECT t.record_id, t.date, t.balance_u, t.signed_u, {gsel} AS g,
       coalesce(nullif(t.bank_account, ''), 'main') AS acct,
       row_number() OVER (PARTITION BY coalesce(nullif(t.bank_account, ''), 'main'), {gsel}
                          ORDER BY t.date, t.seq, t.record_id) AS rn
FROM txn t WHERE t.doc_type NOT IN ('gov', 'sefa') AND {where}""")
        # one row per (context, account group present in S for that context)
        st.add(grp, f"SELECT DISTINCT c.cid, s.acct, s.g FROM {ctx.table} c JOIN {s} s ON TRUE{gjoin}")
        # has_cut = the picked row's own `balance` is the answer; otherwise its `balance - signed_amount`.
        if fn == "opening_balance":
            # v7 amendment: the group's first row dated in [start, end] (balance - signed); else its last row dated
            # before start (balance); else its first row (balance - signed).
            st.add(pick, f"""SELECT q.cid, q.acct, q.g, coalesce(i.rn, b.rn, 1) AS rn,
       i.rn IS NULL AND b.rn IS NOT NULL AS has_cut
FROM {grp} q
LEFT JOIN (SELECT c.cid, s.acct, s.g, min(s.rn) AS rn FROM {ctx.table} c JOIN {s} s ON s.date BETWEEN c.ps AND c.pe
           GROUP BY c.cid, s.acct, s.g) i
  ON i.cid = q.cid AND i.acct = q.acct AND i.g IS NOT DISTINCT FROM q.g
LEFT JOIN (SELECT c.cid, s.acct, s.g, max(s.rn) AS rn FROM {ctx.table} c JOIN {s} s ON s.date < c.ps
           GROUP BY c.cid, s.acct, s.g) b
  ON b.cid = q.cid AND b.acct = q.acct AND b.g IS NOT DISTINCT FROM q.g""")
        else:
            st.add(pick, f"""SELECT q.cid, q.acct, q.g, coalesce(x.rn, 1) AS rn, x.rn IS NOT NULL AS has_cut
FROM {grp} q
LEFT JOIN (SELECT c.cid, s.acct, s.g, max(s.rn) AS rn FROM {ctx.table} c JOIN {s} s ON s.date <= c.pe{gjoin}
           GROUP BY c.cid, s.acct, s.g) x
  ON x.cid = q.cid AND x.acct = q.acct AND x.g IS NOT DISTINCT FROM q.g""")
        st.add(pv, f"""SELECT p.cid, p.has_cut, s.record_id,
       CASE WHEN p.has_cut THEN s.balance_u ELSE s.balance_u - s.signed_u END AS bv
FROM {pick} p JOIN {s} s ON s.acct = p.acct AND s.g IS NOT DISTINCT FROM p.g AND s.rn = p.rn""")
        if fn == "opening_balance":
            empty = "x.cid IS NULL"                         # S empty
        else:
            empty = "x.cid IS NULL OR NOT x.any_cut"         # no row of S dated on or before end
        st.add(name, f"""SELECT c.cid,
       CASE WHEN {empty} OR x.nulls > 0 THEN NULL ELSE x.v END AS v,
       CASE WHEN {empty} THEN 'no_records' END AS r
FROM {ctx.table} c
LEFT JOIN (SELECT cid, CAST(sum(bv) AS HUGEINT) AS v, count(*) FILTER (WHERE bv IS NULL) AS nulls,
                  bool_or(has_cut) AS any_cut
           FROM {pv} GROUP BY cid) x ON x.cid = c.cid""")
        rs = f"SELECT v.cid AS cid, v.record_id AS record_id FROM {pv} v"
        return _Node(name, MONEY_SCALE, [rs])

    def _ref(self, n: dict[str, Any], ctx: _Ctx, st: _Stmt) -> _Node:
        if n.get("key") is not None:
            raise EngineError(f"metric({n['id']}[{n['key']}]) has no meaning in CONTRACT v1")
        name = st.new()
        period = n.get("period")
        if period is None:
            ev = self._metric(n["id"], ctx)
            st.add(name, f"""SELECT c.cid, m.v, CASE WHEN m.r IS NOT NULL THEN 'depends_not_measurable' END AS r
FROM {ctx.table} c JOIN {ev.vt} m ON m.cid = c.cid""")
            return _Node(name, ev.scale, [f"SELECT cid, record_id FROM {ev.rt}"])
        if period == "PREV":
            pctx, mp = self._prev_ctx(ctx)
            ev = self._metric(n["id"], pctx)
            st.add(name, f"""SELECT mp.cid, m.v,
       CASE WHEN mp.cid_prev IS NULL THEN 'no_previous_period'
            WHEN m.r IS NOT NULL THEN 'depends_not_measurable' END AS r
FROM {mp} mp LEFT JOIN {ev.vt} m ON m.cid = mp.cid_prev""")
            rs = f"SELECT mp.cid AS cid, x.record_id AS record_id FROM {mp} mp JOIN {ev.rt} x ON x.cid = mp.cid_prev"
            return _Node(name, ev.scale, [rs])
        raise EngineError(f"metric period @{period} is not supported (only @PREV)")

    def _binary(self, op: str, an: dict, bn: dict, ctx: _Ctx, st: _Stmt) -> _Node:
        a = self._node(an, ctx, st)
        b = self._node(bn, ctx, st)
        bad = "(a.r IS NOT NULL OR b.r IS NOT NULL)"
        dep = f"CASE WHEN {bad} THEN 'depends_not_measurable' END"
        if op in ("add", "sub", "min", "max"):
            scale = max(a.scale, b.scale)
            ea, eb = _scale_up("a.v", scale - a.scale), _scale_up("b.v", scale - b.scale)
            v = {"add": f"{ea} + {eb}", "sub": f"{ea} - {eb}",
                 "min": f"least({ea}, {eb})", "max": f"greatest({ea}, {eb})"}[op]
            r = dep
        elif op == "mul":
            scale = a.scale + b.scale
            v, r = "a.v * b.v", dep
        elif op in ("div", "ratio", "cover_ratio"):
            scale = DIV_SCALE
            # (a / 10^sa) / (b / 10^sb) at scale 10 = a * 10^(10 + sb - sa) / b
            e = DIV_SCALE + b.scale - a.scale
            num = _scale_up("a.v", e) if e >= 0 else "a.v"
            den = _scale_up("b.v", -e) if e < 0 else "b.v"
            if op == "div":
                zero, why = "b.v = 0", "division_by_zero"
            else:
                zero, why = "b.v <= 0", "base_not_positive"
            if op == "cover_ratio":
                # v11: the base is checked first; then a negative numerator over a positive base is not measurable
                # (a cover ratio is never negative); a zero numerator gives 0
                v = f"CASE WHEN {zero} OR a.v < 0 THEN NULL ELSE pg_rhe({num}, {den}) END"
                r = (f"CASE WHEN {bad} THEN 'depends_not_measurable' WHEN {zero} THEN '{why}' "
                     f"WHEN a.v < 0 THEN 'numerator_negative' END")
            else:
                v = f"CASE WHEN {zero} THEN NULL ELSE pg_rhe({num}, {den}) END"
                r = f"CASE WHEN {bad} THEN 'depends_not_measurable' WHEN {zero} THEN '{why}' END"
        else:
            raise EngineError(f"unknown operator {op!r}")
        name = st.new()
        st.add(name, f"""SELECT a.cid, CASE WHEN {bad} THEN NULL ELSE {v} END AS v, {r} AS r
FROM {a.cte} a JOIN {b.cte} b ON b.cid = a.cid""")
        return _Node(name, scale, a.rs + b.rs)

    def _if_present(self, mn: dict, en: dict, ctx: _Ctx, st: _Stmt) -> _Node:
        m = self._node(mn, ctx, st)
        e = self._node(en, ctx, st)
        scale = max(m.scale, e.scale)
        name = st.new()
        st.add(name, f"""SELECT m.cid,
       CASE WHEN m.r IS NULL THEN {_scale_up('m.v', scale - m.scale)} ELSE {_scale_up('e.v', scale - e.scale)} END AS v,
       CASE WHEN m.r IS NULL THEN NULL ELSE e.r END AS r
FROM {m.cte} m JOIN {e.cte} e ON e.cid = m.cid""")
        rs = [f"SELECT x.cid, x.record_id FROM ({q}) x WHERE x.cid IN (SELECT cid FROM {m.cte} WHERE r IS NULL)"
              for q in m.rs]
        rs += [f"SELECT x.cid, x.record_id FROM ({q}) x WHERE x.cid IN (SELECT cid FROM {m.cte} WHERE r IS NOT NULL)"
               for q in e.rs]
        return _Node(name, scale, rs)

    def _sum_full_years(self, mn: dict, ctx: _Ctx, st: _Stmt) -> _Node:
        """sum_full_years(metric(m)) (v12 §3).

        At period ALL: the exact sum of metric(m)'s output value (already at its own scale, §6) at each fiscal year in
        inputs.full_years[m], as given (coverage is never worked out here); an empty list -> no_full_year; any listed
        year not_measurable -> depends_not_measurable. Any other period -> combined_period_only. Not allowed under a
        group filter. The records behind the summed years count for record_count (§3.1, through metric()).
        """
        if ctx.gcol:
            raise EngineError("sum_full_years is not allowed under a group filter (CONTRACT §3)")
        if mn.get("op") != "metric" or mn.get("key") is not None or mn.get("period") is not None:
            raise EngineError("sum_full_years takes exactly one plain metric(id) reference (CONTRACT §3)")
        mid = mn["id"]
        years = list(self.inputs.full_years.get(mid, []))
        name = st.new()
        not_all = "CASE WHEN c.pid <> 'ALL' THEN 'combined_period_only'"
        if not years:
            st.add(name, f"""SELECT c.cid, CAST(NULL AS HUGEINT) AS v, {not_all} ELSE 'no_full_year' END AS r
FROM {ctx.table} c""")
            md = self.reg.metrics.get(mid)
            if md is None:
                raise EngineError(f"unknown metric {mid!r}")
            return _Node(name, md.scale, [])
        yctx = self._ctx_periods(years)          # cid i = the i-th listed year, in the list's order
        ev = self._metric(mid, yctx)
        joins = " ".join(f"LEFT JOIN {ev.vt} y{i} ON y{i}.cid = {i}" for i in range(1, len(years) + 1))
        bad = " OR ".join(f"y{i}.r IS NOT NULL OR y{i}.cid IS NULL" for i in range(1, len(years) + 1))
        total = " + ".join(f"y{i}.v" for i in range(1, len(years) + 1))
        st.add(name, f"""SELECT c.cid,
       CASE WHEN c.pid <> 'ALL' OR {bad} THEN NULL ELSE CAST({total} AS HUGEINT) END AS v,
       {not_all} WHEN {bad} THEN 'depends_not_measurable' END AS r
FROM {ctx.table} c {joins}""")
        rs = f"SELECT c.cid AS cid, x.record_id AS record_id FROM {ctx.table} c JOIN {ev.rt} x ON c.pid = 'ALL'"
        return _Node(name, ev.scale, [rs])

    def _owner_formula(self, ctx: _Ctx, st: _Stmt) -> _Node:
        """owner_formula() (v14 §3).

        By inputs.owner_formula, used as given (the facts are never read here): state none -> no_owner_formula; two ->
        two_owner_formulas; invalid -> owner_formula_invalid; ok with a non-empty `periods` list that does not hold
        the context's period -> out_of_scope (checked before the operands); otherwise its `ast` (metric(id) nodes
        joined by add / sub) evaluated in the same context as a registry formula, so under a group filter it runs
        under that filter as metric() does, and a not_measurable operand spreads as depends_not_measurable. Its
        record_count base set is that of the metric() references it evaluated.
        """
        of = getattr(self.inputs, "owner_formula", None) or {"state": "none"}
        state = of.get("state")
        name = st.new()
        fixed = {"none": "no_owner_formula", "two": "two_owner_formulas", "invalid": "owner_formula_invalid"}
        if state in fixed:
            st.add(name, f"""SELECT c.cid, CAST(NULL AS HUGEINT) AS v, {_s(fixed[state])} AS r
FROM {ctx.table} c""")
            return _Node(name, MONEY_SCALE, [])
        if state != "ok":
            raise EngineError(f"owner_formula input has an unknown state {state!r}")
        ast = of.get("ast")

        def only_refs(node: Any) -> bool:
            if not isinstance(node, dict):
                return False
            if node.get("op") == "metric":
                return node.get("key") is None and node.get("period") is None
            if node.get("op") in ("add", "sub"):
                a = node.get("args")
                return isinstance(a, list) and len(a) == 2 and all(only_refs(x) for x in a)
            return False

        if not only_refs(ast):
            raise EngineError("owner_formula ast may hold only metric(id) nodes joined by add / sub (CONTRACT §2)")
        periods = [str(p) for p in (of.get("periods") or [])]
        x = self._node(ast, ctx, st)
        inside = f"c.pid IN ({', '.join(_s(p) for p in periods)})" if periods else "TRUE"
        st.add(name, f"""SELECT c.cid, CASE WHEN {inside} THEN x.v END AS v,
       CASE WHEN NOT ({inside}) THEN 'out_of_scope' ELSE x.r END AS r
FROM {ctx.table} c JOIN {x.cte} x ON x.cid = c.cid""")
        rs = [f"SELECT q.cid, q.record_id FROM ({r}) q JOIN {ctx.table} c ON c.cid = q.cid WHERE {inside}"
              for r in x.rs]
        return _Node(name, x.scale, rs)

    @staticmethod
    def _mf_uncovered(kind: str) -> str:
        return (f"NOT EXISTS (SELECT 1 FROM mf WHERE mf.cover = {_s(kind)} AND mf.ps IS NOT NULL "
                f"AND mf.pe IS NOT NULL AND mf.ps <= c.pe AND mf.pe >= c.ps)")

    def _band_values(self, conds: list[dict[str, Any]]) -> list[str]:
        """Every band an ageing row could have: the bands of `receivable_age_bands`, every band shared code mapped a
        bucket to, every literal the conditions compare `age_band` with, and ""."""
        vals = {""}
        edges = list(self.inputs.receivable_age_bands or [])
        if edges:
            starts = [0] + [e + 1 for e in edges[:-1]]
            vals.update(f"{a}-{b}" for a, b in zip(starts, edges))
            vals.add(f"over-{edges[-1]}")
        for m in (getattr(self.inputs, "age_bands", None) or {}).values():
            vals.update(v for v in (m or {}).values() if isinstance(v, str))

        def lits(c: dict[str, Any]) -> None:
            if c["op"] in ("and", "or"):
                for a in c["args"]:
                    lits(a)
            elif c["op"] == "not":
                lits(c["arg"])
            elif c.get("field") == "age_band":
                vals.update([c["value"]] if c["op"] in ("eq", "ne") else c["values"])
        for c in conds:
            lits(c)
        return sorted(vals)

    @staticmethod
    def _band_aggs(n: Any, out: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The aggregates of a formula AST whose condition tests `age_band` (not through metric() references)."""
        def tests_band(c: dict[str, Any]) -> bool:
            if c["op"] in ("and", "or"):
                return any(tests_band(a) for a in c["args"])
            if c["op"] == "not":
                return tests_band(c["arg"])
            return c.get("field") == "age_band"
        if isinstance(n, dict):
            if n.get("op") == "agg" and isinstance(n.get("where"), dict) and tests_band(n["where"]):
                out.append(n)
            for v in n.values():
                if isinstance(v, (dict, list)):
                    SqlEngine._band_aggs(v, out)
        elif isinstance(n, list):
            for v in n:
                SqlEngine._band_aggs(v, out)
        return out

    def _bucket_reason(self, ast: dict[str, Any], ctx: _Ctx) -> str:
        """v34 §7: a formula with a condition on age_band is not_measurable `bucket_unmapped` in a period where any
        ageing row it would read has age_band "": an ageing row of the period (and group) with age_band "" for
        which the aggregate's condition holds with some band in place of the unknown one."""
        aggs = self._band_aggs(ast, [])
        if not aggs:
            return "CAST(NULL AS VARCHAR)"
        bands = self._band_values([a["where"] for a in aggs])
        group = f" AND t.{ctx.gcol} = c.gkey" if ctx.gcol else ""
        tests = []
        for a in aggs:
            could = " OR ".join(self._cond(a["where"], "t", b) for b in bands)
            tests.append(f"EXISTS (SELECT 1 FROM txn t WHERE {self._in_p('t', 'c')}{group} AND t.doc_type = 'ageing' "
                         f"AND t.age_band = '' AND ({could}))")
        return f"(CASE WHEN {' OR '.join(tests)} THEN 'bucket_unmapped' ELSE CAST(NULL AS VARCHAR) END)"

    @staticmethod
    def _aggs(n: Any, out: list[dict[str, Any]], field: str | None = None) -> list[dict[str, Any]]:
        """The aggregates of a formula AST (not through metric() references); with `field`, only those whose
        condition tests that field."""
        def tests(c: dict[str, Any]) -> bool:
            if c["op"] in ("and", "or"):
                return any(tests(a) for a in c["args"])
            if c["op"] == "not":
                return tests(c["arg"])
            return c.get("field") == field
        if isinstance(n, dict):
            if n.get("op") == "agg" and isinstance(n.get("where"), dict) and (field is None or tests(n["where"])):
                out.append(n)
            for v in n.values():
                if isinstance(v, (dict, list)):
                    SqlEngine._aggs(v, out, field)
        elif isinstance(n, list):
            for v in n:
                SqlEngine._aggs(v, out, field)
        return out

    def _terms_reason(self, ast: dict[str, Any], ctx: _Ctx) -> str:
        """v35 §2.2 point 4: an aggregate whose condition reads `past_terms` is blocked (`terms_unclear`) by an ageing
        row of the period (and group) whose past_terms is "" and for which that condition would hold if past_terms
        were `yes`, or would hold if it were `no`. A condition that does not read past_terms is never blocked."""
        aggs = self._aggs(ast, [], "past_terms")
        if not aggs:
            return "CAST(NULL AS VARCHAR)"
        group = f" AND t.{ctx.gcol} = c.gkey" if ctx.gcol else ""
        tests = []
        for a in aggs:
            could = f"{self._cond(a['where'], 't', pt='yes')} OR {self._cond(a['where'], 't', pt='no')}"
            tests.append(f"EXISTS (SELECT 1 FROM txn t WHERE {self._in_p('t', 'c')}{group} AND t.doc_type = 'ageing' "
                         f"AND t.past_terms = '' AND ({could}))")
        return f"(CASE WHEN {' OR '.join(tests)} THEN 'terms_unclear' ELSE CAST(NULL AS VARCHAR) END)"

    def _ageing_files_reason(self, ast: dict[str, Any], ctx: _Ctx) -> str:
        """v35 §2.2 point 3: `more_than_one_ageing` when the base set of any aggregate of the formula for P (rows dated
        in P as §3, after its condition and the group filter) holds ageing rows of two or more files."""
        aggs = self._aggs(ast, [])
        if not aggs:
            return "CAST(NULL AS VARCHAR)"
        group = f" AND t.{ctx.gcol} = c.gkey" if ctx.gcol else ""
        tests = [f"(SELECT count(DISTINCT t.file_id) FROM txn t WHERE {self._in_p('t', 'c')}{group} "
                 f"AND t.doc_type = 'ageing' AND {self._cond(a['where'], 't')}) > 1" for a in aggs]
        return f"(CASE WHEN {' OR '.join(tests)} THEN 'more_than_one_ageing' ELSE CAST(NULL AS VARCHAR) END)"

    def _src_reason(self, kinds: list[str] | None) -> str:
        """A SQL expression over the context row `c`: NULL when every kind of `sources_required` is covered, else the
        not_measurable reason of the first kind (in listed order) that fails (v30, v31 §3: `source_missing` unless the
        kind states another reason)."""
        whens: list[tuple[str, str]] = []
        if "sales_register" in (kinds or []):
            # v32 §3: a sales record that built no row because its currency has no printed rate, dated in P ->
            # no_printed_rate, checked before coverage. Held (v3) and unused (feeds = no, v6) records build no row
            # for those reasons first, so they never count here.
            whens.append(("EXISTS (SELECT 1 FROM sales_fx x WHERE x.rate IS NULL AND NOT x.held AND NOT x.unused "
                          "AND x.date >= c.ps AND x.date <= c.pe)", "'no_printed_rate'"))
        for k in kinds or []:
            if k == "trial_balance":    # v5 §3: covered when its as-at date lies in P; undated covers nothing
                whens.append(("NOT EXISTS (SELECT 1 FROM tbcov t WHERE t.as_at >= c.ps AND t.as_at <= c.pe)",
                              "'source_missing'"))
            elif k == "lender_statement":
                # v9 §3: a lender statement covers P when period_start <= P.end <= its statement_date (and it is
                # not a file whose rows all say feeds = no, v6); every facility among the job's lender-statement
                # files needs a covering file, or (v26) its linked ledger standing in; at least one facility.
                whens.append((f"NOT (EXISTS (SELECT 1 FROM lctl) AND NOT EXISTS (SELECT 1 FROM lctl fa WHERE NOT "
                              f"({self._stmt_cov('fa.facility', 'c.pe')} OR "
                              f"{self._ledger_cov('fa.facility', 'c.pe')})))", "'source_missing'"))
            elif k == "profit_and_loss":
                # v30 §3: a used P&L file with a month list covers P when the first day of its earliest month <= end
                # and its latest month-end >= start. None covers -> pl_not_by_month if a used P&L file is not by
                # month, else source_missing. Covered, but two used files list the same month-end inside P ->
                # more_than_one_pl (never summed).
                whens.append(("NOT EXISTS (SELECT 1 FROM plcov p WHERE p.lo <= c.pe AND p.hi >= c.ps)",
                              "CASE WHEN EXISTS (SELECT 1 FROM plnull) THEN 'pl_not_by_month' "
                              "ELSE 'source_missing' END"))
                whens.append(("EXISTS (SELECT 1 FROM plme a JOIN plme b ON a.d = b.d AND a.file_id < b.file_id "
                              "WHERE a.d >= c.ps AND a.d <= c.pe)", "'more_than_one_pl'"))
            elif k == "balance_sheet":
                # v31 §3: a balance-sheet file covers P when one of its record-table rows (doc_type = bs) is dated in
                # P. None -> source_missing; more than one such file -> more_than_one_balance_sheet.
                n = ("(SELECT count(DISTINCT t.file_id) FROM txn t WHERE t.doc_type = 'bs' "
                     "AND t.date >= c.ps AND t.date <= c.pe)")
                whens.append((f"{n} = 0", "'source_missing'"))
                whens.append((f"{n} > 1", "'more_than_one_balance_sheet'"))
            elif k == "financial_statements":
                # v34 §2.1/§7: whole fiscal years only; any other period -> annual_figure_only; a fiscal year is
                # covered as other files are (its [period_start, period_end] overlaps P).
                whens.append((f"NOT regexp_full_match(c.pid, '{_FY.pattern[1:-1]}')", "'annual_figure_only'"))
                whens.append((self._mf_uncovered(k), "'source_missing'"))
            elif k == "payroll_register":
                # v34 §2.1: a used payroll file with a used record that has no pay_date makes every period of that
                # file not measurable (no_pay_date), checked before coverage; a file with no pay date at all has
                # no span, so it affects every period.
                whens.append(("EXISTS (SELECT 1 FROM paynd n JOIN mf ON mf.file_id = n.file_id WHERE mf.ps IS NULL "
                              "OR mf.pe IS NULL OR (mf.ps <= c.pe AND mf.pe >= c.ps))", "'no_pay_date'"))
                whens.append((self._mf_uncovered(k), "'source_missing'"))
            elif k == "ageing":
                # v35 §2.2 point 3 (replaces v34 settled point 3): covered when one of its record-table rows
                # (doc_type = ageing) is dated on P's last day.
                whens.append(("NOT EXISTS (SELECT 1 FROM txn t WHERE t.doc_type = 'ageing' AND t.date = c.pe)",
                              "'source_missing'"))
            else:               # v6: `cover` (a bank book covers as bank_statement; a non-feeding file covers nothing)
                whens.append((self._mf_uncovered(k), "'source_missing'"))
        if not whens:
            return "CAST(NULL AS VARCHAR)"
        return "(CASE " + " ".join(f"WHEN {c} THEN {r}" for c, r in whens) + " ELSE CAST(NULL AS VARCHAR) END)"

    def _materialize(self, ast: dict[str, Any], ctx: _Ctx, out_scale: int, sources: list[str] | None) -> _Eval:
        st = _Stmt()
        root = self._node(ast, ctx, st)
        with_sql = st.with_sql()
        # sources_required first (§3), then v34 bucket_unmapped (§7), then v35 terms_unclear and more_than_one_ageing
        # (§2.2 points 4, 3), all before evaluation
        # v36 §2.3: then the metric's own printed_total reasons (left to right), never depends_not_measurable
        why = (f"coalesce({self._src_reason(sources)}, {self._bucket_reason(ast, ctx)}, "
               f"{self._terms_reason(ast, ctx)}, {self._ageing_files_reason(ast, ctx)}, {self._pts_reason(ast)})")
        vt = self._name("mv")
        self._x(f"""CREATE TABLE {vt} AS
{with_sql}
SELECT c.cid,
       CASE WHEN {why} IS NOT NULL THEN NULL WHEN x.r IS NOT NULL THEN NULL ELSE {_rescale('x.v', root.scale, out_scale)} END AS v,
       coalesce({why}, x.r) AS r
FROM {ctx.table} c JOIN {root.cte} x ON x.cid = c.cid""")
        types = {r[0]: r[1] for r in self._x(f"DESCRIBE {vt}").fetchall()}
        if types.get("v") != "HUGEINT":
            raise EngineError(f"internal: value column is {types.get('v')}, not HUGEINT")
        holes = self._x(f"SELECT count(*) FROM {vt} WHERE v IS NULL AND r IS NULL").fetchone()[0]
        if holes:
            raise EngineError("a balance aggregate picked a row with no balance")
        rt = self._name("mr")
        if root.rs:
            union = "\nUNION ALL\n".join(f"SELECT cid, record_id FROM ({q})" for q in root.rs)
        else:
            union = "SELECT CAST(NULL AS BIGINT) AS cid, CAST(NULL AS VARCHAR) AS record_id WHERE FALSE"
        self._x(f"""CREATE TABLE {rt} AS
{with_sql}
SELECT DISTINCT s.cid, s.record_id
FROM ({union}) s JOIN {vt} m ON m.cid = s.cid AND m.r IS NULL""")
        return _Eval(vt, rt, out_scale)

    def _metric(self, mid: str, ctx: _Ctx) -> _Eval:
        key = (mid, ctx.table)
        if key in self._evals:
            return self._evals[key]
        if key in self._busy:
            raise EngineError(f"metric {mid} refers to itself")
        md = self.reg.metrics.get(mid)
        if md is None:
            raise EngineError(f"unknown metric {mid!r}")
        self._busy.add(key)
        try:
            ev = self._materialize(md.ast, ctx, md.scale, list(md.sources_required))
        finally:
            self._busy.discard(key)
        self._evals[key] = ev
        return ev

    # -- §5: tables --
    def _table(self, td) -> dict[str, list[dict[str, Any]]]:
        pids = list(self.inputs.table_periods)
        gcol = _KEY_COLS.get(td.group_by)
        if gcol is None:
            raise EngineError(f"table {td.id}: cannot group by {td.group_by!r}")
        ctx = self._ctx_table(self._cond(td.rows_ast, "t"), gcol, pids)
        cols = [(c, self._materialize(c.ast, ctx, c.scale, None)) for c in td.columns]
        idx = {c.id: i for i, (c, _) in enumerate(cols)}
        sel = ", ".join(f"k{i}.v AS c{i}" for i in range(len(cols))) or "CAST(NULL AS HUGEINT) AS c_none"
        joins = " ".join(f"JOIN {ev.vt} k{i} ON k{i}.cid = c.cid" for i, (_, ev) in enumerate(cols))
        if td.share_of:
            si = idx[td.share_of]
            n, mx = self._x(f"SELECT count(*), coalesce(max(abs(v)), 0) FROM {cols[si][1].vt}").fetchone()
            if n * mx >= SUM_GUARD:
                raise EngineError(f"table {td.id}: column too large for an exact share total")
            share = (f"CASE WHEN x.c{si} IS NULL OR t.total IS NULL OR t.total <= 0 THEN NULL "
                     f"ELSE pg_rhe(x.c{si} * {_h(10 ** DIV_SCALE)}, t.total) END")
            total = f"SELECT pid, sum(c{si}) AS total FROM cells GROUP BY pid"
        else:
            share = "CAST(NULL AS HUGEINT)"
            total = "SELECT DISTINCT pid, CAST(NULL AS HUGEINT) AS total FROM cells"
        order = []
        for spec in td.sort:
            col, direction = spec["column"], str(spec.get("dir", "asc")).lower()
            if direction not in ("asc", "desc"):
                raise EngineError(f"table {td.id}: sort dir {direction!r}")
            if col == "key":
                expr = "gkey"
            elif col == "share" and td.share_of:
                expr = "share"
            elif col in idx:
                expr = f"c{idx[col]}"
            else:
                raise EngineError(f"table {td.id}: cannot sort by {col!r}")
            order.append(f"{expr} {direction.upper()} NULLS LAST")
        order.append("gkey ASC")
        limit = f"WHERE rn <= {int(td.limit)}" if td.limit is not None else ""
        col_list = ", ".join(f"c{i}" for i in range(len(cols)))
        rows = self._x(f"""WITH cells AS (SELECT c.cid, c.pid, c.gkey, {sel} FROM {ctx.table} c {joins}),
tot AS ({total}),
sh AS (SELECT x.*, {share} AS share FROM cells x JOIN tot t ON t.pid = x.pid),
rk AS (SELECT sh.*, row_number() OVER (PARTITION BY pid ORDER BY {', '.join(order)}) AS rn FROM sh)
SELECT pid, rn, gkey, share{', ' + col_list if col_list else ''} FROM rk {limit} ORDER BY pid, rn""").fetchall()
        out: dict[str, list[dict[str, Any]]] = {pid: [] for pid in pids}
        for row in rows:
            pid, _rn, gkey, sh = row[0], row[1], row[2], row[3]
            rec: dict[str, Any] = {"key": gkey}
            for i, (c, ev) in enumerate(cols):
                v = row[4 + i]
                rec[c.id] = None if v is None else _fmt(v, ev.scale)
            if td.share_of:
                rec["share"] = None if sh is None else _fmt(sh, DIV_SCALE)
            out[pid].append(rec)
        return out

    # -- §7: the payload --
    def payload(self) -> dict[str, Any]:
        self._setup()
        matching = self._match()
        supplier = self._match_suppliers()
        ctx0 = self._ctx_periods(list(self.inputs.periods))
        # v39 §2: the month metrics also over every calendar month of the files' dates, in a context of their own
        ctxm = self._ctx_periods(list(self.inputs.month_periods)) if self.inputs.month_periods else None
        by_month = set(self.inputs.month_metrics)
        metrics = []
        for mid in sorted(self.reg.metrics):
            rows = []
            for ctx in (ctx0, ctxm if mid in by_month else None):
                if ctx is None:
                    continue
                ev = self._metric(mid, ctx)
                rows += self._x(f"""SELECT c.pid, m.v, m.r, (SELECT count(*) FROM {ev.rt} x WHERE x.cid = c.cid) AS n
FROM {ctx.table} c JOIN {ev.vt} m ON m.cid = c.cid ORDER BY c.cid""").fetchall()
            for pid, v, r, n in rows:
                ok = r is None
                metrics.append({"id": mid, "period": pid, "value": _fmt(v, ev.scale) if ok else None,
                                "status": "ok" if ok else "not_measurable", "reason": r,
                                "record_count": int(n) if ok else None})
        metrics.sort(key=lambda d: (d["id"], d["period"]))
        tables = {tid: self._table(td) for tid, td in sorted(self.reg.tables.items())}
        return {
            "contract_version": CONTRACT_VERSION,
            "job_id": self.inputs.job_id,
            "fact_store": self.inputs.manifest["merkle_root"],
            "labels": self.inputs.labels_sha256,
            "periods": list(self.inputs.periods),
            "month_periods": list(self.inputs.month_periods),   # v39 §2
            "metrics": metrics,
            "tables": tables,
            "matching": matching,
            "ledgers": self._ledgers(),
            "bank_files": self._bank_files(),
            "account_balances": self._account_balances(),                 # H-4 per account (change request)
            "derived_balance_files": list(self._derived_balance_files),   # v28 §7
            "currency_conversions": self._currency_conversions(),         # v32 §7
            "possible_duplicate_payments": self._duplicate_payments(),
            **self._units_sections(),
            "quantity_coverage": self._quantity_coverage(),
            "biggest_payments_rows": self._biggest_payments(),
            "facility_limits": self._facility_limits(),
            "loan_monthly": self._loan_monthly(),
            "credit_tranches_overdue": self._credit_tranches_overdue(),
            "receivables_aged": self._receivables_aged(),
            "supplier_matching": supplier,
            "payables_due": self._payables_due(),
            "debt_sources": self._debt_sources(),
            "loan_ledger_ties": self._loan_ledger_ties(),
            "record_tables": self._record_tables(),                        # v34 §7
        }

    # -- §7 `record_tables` (v34) --
    _ROW_DOC_TYPE = {"bank_statement": "bank", "sales_register": "sales", "trial_balance": "tb",
                     "general_ledger": "gl", "lender_statement": "lender", "purchase_register": "purchase",
                     "credit_card_statement": "card", "profit_and_loss": "pl", "balance_sheet": "bs",
                     "financial_statements": "fs", "payment_register": "payment", "payroll_register": "payroll",
                     "ageing": "ageing", "government_tables": "gov", "sefa": "sefa"}

    def _record_tables(self) -> list[dict[str, Any]]:
        """One entry per manifest file, sorted by file_id: the row doc_type of §2.1 (an account ledger: `bank` for a
        bank book, else `ledger`), the number of record-table rows it built and the sum of their signed amounts."""
        got = {fid: (int(n), int(sv)) for fid, n, sv in self._x(
            "SELECT file_id, count(*), CAST(coalesce(sum(signed_u), 0) AS HUGEINT) FROM txn GROUP BY file_id"
        ).fetchall()}
        out = []
        for f in sorted(self.inputs.manifest["files"], key=lambda f: f["file_id"]):
            fid, dt = f["file_id"], f["doc_type"]
            if dt == "account_ledger" and fid in got:
                row_dt = "bank" if self._al_class.get(fid) == "bank" else "ledger"
            elif dt == "account_ledger":
                # v34 settled point 6: a ledger that builds no rows is named by the label of its first record (seq
                # order) that is not a composite voucher.
                first = self._x("""SELECT account_class FROM raw_al WHERE file_id = ? AND NOT is_composite
ORDER BY seq, record_id LIMIT 1""", [fid]).fetchone()
                row_dt = "bank" if first is not None and first[0] == "bank" else "ledger"
            else:
                row_dt = self._ROW_DOC_TYPE[dt]
            n, sv = got.get(fid, (0, 0))
            out.append({"file_id": fid, "doc_type": row_dt, "rows": n, "signed_total": _fmt(sv, MONEY_SCALE)})
        return out

    # -- §7 `currency_conversions` (v32) --
    def _currency_conversions(self) -> list[dict[str, Any]]:
        """One item per (file_id, currency) of the sales records not in the job's currency, sorted by both: the
        printed rate (or null), every such record counted (held ones too), original_total = Σ abs(Parquet amount) of
        the ones not held, converted_total = Σ amount of their record-table rows (null without a rate)."""
        rows = self._x("""SELECT x.file_id, x.cur, min(x.rate), count(*),
       coalesce(sum(x.orig_u) FILTER (WHERE NOT x.held), 0),
       (SELECT coalesce(sum(t.amount_u), 0) FROM txn t JOIN sales_cur c ON c.record_id = t.record_id
        WHERE t.doc_type = 'sales' AND t.file_id = x.file_id AND c.currency = x.cur)
FROM sales_fx x GROUP BY x.file_id, x.cur ORDER BY x.file_id, x.cur""").fetchall()
        return [{"file_id": fid, "currency": cur, "rate": rate, "records": int(n),
                 "original_total": _fmt(int(orig), MONEY_SCALE),
                 "converted_total": None if rate is None else _fmt(int(conv), MONEY_SCALE)}
                for fid, cur, rate, n, orig, conv in rows]

    # -- §7 `debt_sources` and `loan_ledger_ties` (v26; part B2) --
    def _debt_sources(self) -> dict[str, list[dict[str, Any]]]:
        """Per table period, one row per lender-statement facility (sorted): statement (covering statement files),
        ledger (its tied linked ledger stands in; the linked files covering the period last day) or none."""
        out: dict[str, list[dict[str, Any]]] = {}
        facs = [r[0] for r in self._x("SELECT DISTINCT facility FROM lctl ORDER BY 1").fetchall()]
        for pid in self.inputs.table_periods:
            pe = self.inputs.period_range(pid)[1].isoformat()
            items = []
            for fac in facs:
                sfiles = [r[0] for r in self._x("""SELECT DISTINCT mf.file_id FROM mf JOIN lctl lc ON lc.file_id = mf.file_id
WHERE mf.cover = 'lender_statement' AND mf.ps IS NOT NULL AND mf.ps <= CAST(? AS DATE)
  AND CAST(? AS DATE) <= lc.stmt AND lc.facility = ? ORDER BY 1""", [pe, pe, fac]).fetchall()]
                if sfiles:
                    items.append({"facility_ref": fac, "source": "statement", "file_ids": sfiles})
                    continue
                tied = self._x("SELECT count(*) FROM ltie WHERE tied AND facility = ?", [fac]).fetchone()[0]
                lfiles = [r[0] for r in self._x("""SELECT DISTINCT x.file_id FROM llink x JOIN mf ON mf.file_id = x.file_id
WHERE x.facility = ? AND mf.cover IS NOT NULL AND mf.ps IS NOT NULL AND mf.pe IS NOT NULL
  AND mf.ps <= CAST(? AS DATE) AND CAST(? AS DATE) <= mf.pe ORDER BY 1""", [fac, pe, pe]).fetchall()] if tied else []
                if lfiles:
                    items.append({"facility_ref": fac, "source": "ledger", "file_ids": lfiles})
                else:
                    items.append({"facility_ref": fac, "source": "none", "file_ids": []})
            out[pid] = items
        return out

    def _loan_ledger_ties(self) -> list[dict[str, Any]]:
        """One row per linked facility that a lender statement prints, sorted by facility_ref (v26 §7)."""
        rows = self._x("""SELECT t.facility, t.n, t.tied, t.fd, d.sb, d.lb
FROM ltie t LEFT JOIN ltie_fd d ON d.facility = t.facility ORDER BY t.facility""").fetchall()
        out = []
        for fac, n, tied, fd, sb, lb in rows:
            files = [r[0] for r in self._x("SELECT file_id FROM llink WHERE facility = ? ORDER BY 1",
                                           [fac]).fetchall()]
            first = None
            if fd is not None:
                first = {"date": fd.isoformat(),
                         "statement": None if sb is None else _fmt(int(sb), MONEY_SCALE),
                         "ledger": None if lb is None else _fmt(int(lb), MONEY_SCALE)}
            out.append({"facility_ref": fac, "file_ids": files, "tied": bool(tied), "dates_checked": int(n),
                        "first_difference": first})
        return out

    # -- §4.2 supplier bills <-> payments (v24; part A5) --
    def _match_suppliers(self) -> dict[str, Any]:
        """The mirror of §4 passes 1-3 with §4.1 item 1: a bill in place of an invoice, a payment in place of a
        receipt. No pins, no pass 4, no capped list. Changes no record-table field."""
        ms = self.inputs.matching
        lo, hi = self.inputs.all_range
        tol_num, tol_den = _ratio_parts(ms.tolerance_share)
        payments = self._x("""SELECT record_id, date, party_key, amount_u FROM txn
WHERE doc_type = 'bank' AND direction = 'out' AND amount_u > 0 AND hold = 'no'
  AND coalesce(party_key, '') <> ''
  AND coalesce(category, '') NOT IN ('own_transfer_out', 'loan_principal_repaid', 'interest_paid',
                                     'taxes_paid', 'salaries')
  AND date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)
ORDER BY date, seq, record_id""", [lo.isoformat(), hi.isoformat()]).fetchall()
        bills = self._x("""SELECT record_id, date, party_key, amount_u FROM txn
WHERE doc_type = 'purchase' AND direction = 'in' AND amount_u > 0
  AND date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)
ORDER BY date, invoice_no NULLS FIRST, record_id""", [lo.isoformat(), hi.isoformat()]).fetchall()
        open_amt: dict[str, int] = {}
        by_party: dict[str, list[tuple[str, date]]] = defaultdict(list)
        for rid, d, pk, amt in bills:
            open_amt[rid] = int(amt)
            by_party[pk].append((rid, d))
        matches: dict[str, tuple[str, list[str], int]] = {}
        ambiguous: set[str] = set()
        settled: dict[str, list[tuple[str, int]]] = {}

        def bounds(d: date, kind: str) -> tuple[date, date]:
            if kind == "tolerance":
                return (d - timedelta(days=ms.tolerance_days_after_invoice),
                        d + timedelta(days=ms.tolerance_days_before_invoice))
            return (d - timedelta(days=ms.exact_days_after_invoice), d + timedelta(days=ms.exact_days_before_invoice))

        def window(pk: str, w: tuple[date, date]) -> list[str]:
            return [rid for rid, d in by_party.get(pk, []) if open_amt[rid] > 0 and w[0] <= d <= w[1]]

        def qualifies(kind: str, amt: int, s: int) -> bool:
            if kind == "exact":
                return s == amt
            return abs(amt - s) * tol_den <= s * tol_num

        def qualifying(cands: list[str], kind: str, amt: int) -> list[list[str]]:
            found: list[list[str]] = []
            for k in range(1, ms.max_invoices_per_receipt + 1):
                if k > len(cands):
                    break
                for combo in itertools.combinations(cands, k):
                    if qualifies(kind, amt, sum(open_amt[c] for c in combo)):
                        found.append(list(combo))
                        if len(found) == 2:      # only one versus two or more matters here
                            return found
            return found

        for kind in ("exact", "tolerance"):          # passes 1 and 2
            for rid, d, pk, amt in payments:
                if rid in matches or rid in ambiguous:
                    continue
                amt = int(amt)
                q = qualifying(window(pk, bounds(d, kind))[:ms.max_candidates], kind, amt)
                if len(q) == 1:
                    s = sum(open_amt[c] for c in q[0])
                    settled[rid] = [(c, open_amt[c]) for c in q[0]]
                    for c in q[0]:
                        open_amt[c] = 0
                    matches[rid] = (kind, q[0], amt - s if kind == "tolerance" else 0)
                elif len(q) >= 2:
                    ambiguous.add(rid)
        for rid, d, pk, amt in payments:              # pass 3, part payment
            if rid in matches or rid in ambiguous:
                continue
            amt = int(amt)
            cands = [c for c in window(pk, bounds(d, "exact")) if open_amt[c] >= amt]
            if cands:
                open_amt[cands[0]] -= amt
                settled[rid] = [(cands[0], amt)]
                matches[rid] = ("partial", [cands[0]], 0)

        pay_date = {rid: d for rid, d, _pk, _a in payments}
        self._bill_paid: dict[str, list[tuple[date, int]]] = defaultdict(list)
        for rid in sorted(settled):
            for bid, w in settled[rid]:
                self._bill_paid[bid].append((pay_date[rid], w))
        self._bill_final_open = dict(open_amt)
        return {
            "matches": [{"payment_id": rid, "pass": m[0], "bill_ids": list(m[1]),
                         "difference": _fmt(m[2], MONEY_SCALE)} for rid, m in sorted(matches.items())],
            "ambiguous_payments": sorted(ambiguous),
        }

    # -- §7 `payables_due` (v24; part A5) --
    def _payables_due(self) -> dict[str, list[dict[str, Any]]]:
        """Per table period with last day `end`: each bill dated on or before end with an open amount above 0 on end
        goes to the band of its due date (payment terms, else the supplier median days to pay, else none)."""
        bills = self._x("""SELECT record_id, date, party_key, amount_u FROM txn
WHERE doc_type = 'purchase' AND direction = 'in' AND amount_u > 0 ORDER BY record_id""").fetchall()
        paid = self._bill_paid
        final_open = self._bill_final_open
        days_by_party: dict[str, list[int]] = defaultdict(list)
        for rid, d, pk, _a in bills:
            if final_open.get(rid) == 0 and paid.get(rid):
                days_by_party[pk].append((max(pd for pd, _w in paid[rid]) - d).days)
        median: dict[str, int] = {}
        for pk, xs in days_by_party.items():
            xs = sorted(xs)
            median[pk] = xs[(len(xs) - 1) // 2]     # lower middle for an even count
        terms = self.inputs.payment_terms
        names = ["overdue", "due-0-30", "due-31-60", "due-61-90", "later", "no-due-date"]
        out: dict[str, list[dict[str, Any]]] = {}
        for pid in self.inputs.table_periods:
            end = self.inputs.period_range(pid)[1]
            amt_b = [0] * 6
            cnt_b = [0] * 6
            med_b = [0] * 6
            for rid, d, pk, a in bills:
                if d > end:
                    continue
                open_u = int(a) - sum(w for pd, w in paid.get(rid, []) if pd <= end)
                if open_u <= 0:
                    continue
                by_med = 0
                if pk in terms:
                    due = d + timedelta(days=int(terms[pk]))
                elif pk in median:
                    due = d + timedelta(days=median[pk])
                    by_med = 1
                else:
                    due = None
                if due is None:
                    k = 5
                else:
                    gap = (due - end).days
                    k = 0 if gap < 0 else 1 if gap <= 30 else 2 if gap <= 60 else 3 if gap <= 90 else 4
                amt_b[k] += open_u
                cnt_b[k] += 1
                med_b[k] += by_med
            out[pid] = [{"band": names[k], "amount": _fmt(amt_b[k], MONEY_SCALE), "bills": cnt_b[k],
                         "by_median": med_b[k]} for k in range(6) if amt_b[k] > 0]
        return out

    # -- §7 `receivables_aged` (v23; part A4) --
    def _receivables_aged(self) -> dict[str, list[dict[str, Any]]]:
        """Per table period with last day `end`: every sales invoice going in dated on or before end; open on end =
        its amount minus what matches (the days_to_pay weights in `settled`) settled on it with receipts dated on or
        before end; an open amount above 0 goes to (its segment, the band of end minus its date in whole days). A
        band holds the days up to its number; the last band is over the last number."""
        bands = self._age_bands
        names, lo = [], 0
        for b in bands:
            names.append(f"{lo}-{b}")
            lo = b + 1
        names.append(f"over-{bands[-1]}")
        inv = self._x("""SELECT record_id, date, segment, amount_u FROM txn
WHERE doc_type = 'sales' AND direction = 'in' ORDER BY record_id""").fetchall()
        paid: dict[str, list[tuple[date, int]]] = defaultdict(list)
        for iid, d, w in self._x("""SELECT m.invoice_id, t.date, m.w_u FROM settled m
JOIN txn t ON t.record_id = m.receipt_id ORDER BY m.invoice_id, t.date, m.receipt_id""").fetchall():
            paid[iid].append((d, int(w)))
        out: dict[str, list[dict[str, Any]]] = {}
        for pid in self.inputs.table_periods:
            end = self.inputs.period_range(pid)[1]
            acc: dict[tuple[str, int], int] = defaultdict(int)
            for rid, d, sg, a in inv:
                if d > end:
                    continue
                open_u = int(a) - sum(w for pd, w in paid.get(rid, []) if pd <= end)
                if open_u <= 0:
                    continue
                age = (end - d).days
                k = next((i for i, b in enumerate(bands) if age <= b), len(bands))
                acc[(sg, k)] += open_u
            out[pid] = [{"segment": sg, "band": names[k], "amount": _fmt(v, MONEY_SCALE)}
                        for (sg, k), v in sorted(acc.items()) if v > 0]
        return out

    # -- §7 `loan_monthly` (v22; part A3) --
    def _loan_monthly(self) -> dict[str, dict[str, Any]]:
        """Per table period: the three calendar months after the month of its last day; per month the sum of
        principal + interest of the schedule rows in the job currency due in it (scale 6), and the count of rows due
        in those months in another currency."""
        out: dict[str, dict[str, Any]] = {}
        for pid in self.inputs.table_periods:
            pe = self.inputs.period_range(pid)[1]
            months, other = [], 0
            for k in (1, 2, 3):
                t = pe.year * 12 + (pe.month - 1) + k
                y, m = t // 12, t % 12 + 1
                first = date(y, m, 1)
                t2 = t + 1
                nxt = date(t2 // 12, t2 % 12 + 1, 1)
                amt, oth = self._x("""SELECT
  CAST(coalesce(sum(principal_u + interest_u) FILTER (WHERE currency = ?), 0) AS HUGEINT),
  count(*) FILTER (WHERE currency <> ?)
FROM srow WHERE due >= CAST(? AS DATE) AND due < CAST(? AS DATE)""",
                                   [self.inputs.currency, self.inputs.currency, first.isoformat(),
                                    nxt.isoformat()]).fetchone()
                months.append({"month": f"M{y:04d}-{m:02d}", "amount": _fmt(int(amt), MONEY_SCALE)})
                other += int(oth)
            out[pid] = {"months": months, "other_currency_rows": other}
        return out

    # -- §7 `credit_tranches_overdue` (v22; part A3) --
    def _credit_tranches_overdue(self) -> dict[str, dict[str, Any]]:
        """Tranches = schedule rows in the job currency. Per facility key, in (due, fact_id, row order) order, each
        takes the first unused bank row going out with category loan_principal_repaid, facility_id = the key, amount
        = its principal exactly and date on or before its due date, in (date, seq, record_id) order; one taking a
        row is settled. Per table period: overdue = due on or before the period last day and not settled, listed in
        (due, facility, fact_id) order."""
        tr = self._x("""SELECT fact_id, fkey, ridx, due, principal_u FROM srow WHERE currency = ?
ORDER BY fkey, due, fact_id, ridx""", [self.inputs.currency]).fetchall()
        pays: dict[str, list[tuple[str, date, int]]] = defaultdict(list)
        for rid, fid, d, a in self._x("""SELECT record_id, facility_id, date, amount_u FROM txn
WHERE doc_type = 'bank' AND direction = 'out' AND category = 'loan_principal_repaid'
ORDER BY date, seq, record_id""").fetchall():
            pays[fid].append((rid, d, int(a)))
        used: set[str] = set()
        open_tr = []
        for fact_id, fkey, ridx, due, pu in tr:
            pu = int(pu)
            hit = None
            for rid, d, a in pays.get(fkey, []):
                if rid not in used and a == pu and d <= due:
                    hit = rid
                    break
            if hit is None:
                open_tr.append((due, fkey, fact_id, ridx, pu))
            else:
                used.add(hit)
        open_tr.sort()
        out: dict[str, dict[str, Any]] = {}
        for pid in self.inputs.table_periods:
            pe = self.inputs.period_range(pid)[1]
            od = [t for t in open_tr if t[0] <= pe]
            out[pid] = {"count": len(od), "amount": _fmt(sum(t[4] for t in od), MONEY_SCALE),
                        "tranches": [{"fact_id": f, "facility": k, "due_date": d.isoformat(),
                                      "principal": _fmt(u, MONEY_SCALE)} for d, k, f, _i, u in od]}
        return out

    # -- §7 `facility_limits` (v21; part A2) --
    def _facility_limits(self) -> dict[str, list[dict[str, Any]]]:
        """Per table period: one row per facility fact dated in the period, sorted by (party_key, facility_id,
        fact_id); status other_currency (the fact currency is not the job one), used (drawn read as unused_limits
        reads it) or no_statement (no covering lender row); drawn and unused null unless used. Money at scale 6."""
        out: dict[str, list[dict[str, Any]]] = {}
        for pid in self.inputs.table_periods:
            ps, pe = (d.isoformat() for d in self.inputs.period_range(pid))
            rows = self._x("""SELECT f.fact_id, f.party_key, f.facility_id, f.limit_u, f.currency = ? AS same_cur,
       d.drawn_u, d.fact_id IS NOT NULL AS has_drawn
FROM ffact f LEFT JOIN fdrawn d ON d.fact_id = f.fact_id
WHERE f.as_at BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)
ORDER BY f.party_key, f.facility_id, f.fact_id""", [self.inputs.currency, ps, pe]).fetchall()
            items = []
            for fid, pk, fac, lim, same, drawn, has in rows:
                lim = int(lim)
                if not same:
                    status, dr, un = "other_currency", None, None
                elif has:
                    status, dr, un = "used", _fmt(int(drawn), MONEY_SCALE), _fmt(lim - int(drawn), MONEY_SCALE)
                else:
                    status, dr, un = "no_statement", None, None
                items.append({"fact_id": fid, "party_key": pk, "facility_id": fac, "limit": _fmt(lim, MONEY_SCALE),
                              "drawn": dr, "unused": un, "status": status})
            out[pid] = items
        return out

    # -- §7 `biggest_payments_rows` (v19; part 4.6c) --
    _BIG_LIMIT = 20

    def _biggest_payments(self) -> dict[str, list[dict[str, Any]]]:
        """Per table period: at most 20 record-table bank rows going out (own-account transfers left out), dated in
        the period, by amount descending then (date, seq, record_id). Voucher = the frozen bank-statement record's
        check_number when not null and not empty; bank-book rows have none. Amount at scale 6."""
        pids = list(self.inputs.table_periods)
        has_raw_bank = self._x(
            "SELECT count(*) FROM information_schema.tables WHERE table_name = 'raw_bank'").fetchone()[0]
        if has_raw_bank:
            vjoin = ("LEFT JOIN raw_bank b ON CAST(b.record_id AS VARCHAR) = CAST(t.record_id AS VARCHAR) "
                     "AND CAST(b.file_id AS VARCHAR) = CAST(t.file_id AS VARCHAR)")
            vexpr = "coalesce(b.check_number, '')"
        else:
            vjoin, vexpr = "", "''"
        out: dict[str, list[dict[str, Any]]] = {}
        for pid in pids:
            ps, pe = (d.isoformat() for d in self.inputs.period_range(pid))
            rows = self._x(f"""SELECT t.record_id, strftime(t.date, '%Y-%m-%d'), t.party_key, t.category, t.payee_kind,
       t.amount_u, {vexpr}
FROM txn t {vjoin}
WHERE t.doc_type = 'bank' AND t.direction = 'out' AND t.category <> 'own_transfer_out'
  AND t.date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)
ORDER BY t.amount_u DESC, t.date, t.seq, t.record_id
LIMIT {self._BIG_LIMIT}""", [ps, pe]).fetchall()
            out[pid] = [{"record_id": rid, "date": d, "party_key": pk, "category": cat, "payee_kind": kind,
                         "amount": _fmt(int(a), MONEY_SCALE), "voucher": v}
                        for rid, d, pk, cat, kind, a, v in rows]
        return out

    # -- §7 `quantity_coverage` (v18; part 4.4b) --
    def _quantity_coverage(self) -> dict[str, dict[str, int]]:
        """Per period of `inputs.periods`: N = record-table sales rows going in dated in the period (credit notes left
        out); n = those whose Parquet `lines` hold at least one line with a non-null `qty`. `units_from_text` never
        counts."""
        pids = list(self.inputs.periods)
        sales = [f["file_id"] for f in self.inputs.manifest["files"] if f["doc_type"] == "sales_register"]
        if not sales:
            return {pid: {"invoices": 0, "with_quantity": 0} for pid in pids}
        src = self._parquet(sales)
        self._x("DROP TABLE IF EXISTS qc_has")
        self._x(f"""CREATE TABLE qc_has AS
SELECT DISTINCT CAST(record_id AS VARCHAR) AS record_id
FROM (SELECT record_id, unnest(lines) AS l FROM {src})
WHERE struct_extract(l, 'qty') IS NOT NULL""")
        out: dict[str, dict[str, int]] = {}
        for pid in pids:
            ps, pe = (d.isoformat() for d in self.inputs.period_range(pid))
            n_all, n_q = self._x("""SELECT count(*),
       count(*) FILTER (WHERE EXISTS (SELECT 1 FROM qc_has h WHERE h.record_id = CAST(t.record_id AS VARCHAR)))
FROM txn t
WHERE t.doc_type = 'sales' AND t.direction = 'in' AND t.date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)""",
                                 [ps, pe]).fetchone()
            out[pid] = {"invoices": int(n_all), "with_quantity": int(n_q)}
        return out

    # -- §7 `units_by_type` and `price_per_unit_by_customer` (v17; part 4.4) --
    @staticmethod
    def _qty_u(text: Any) -> int:
        """A shared-code `units_text` qty string ("96", "1250.5") as exact micro-units; never through a float."""
        m = _NUM.fullmatch(str(text).strip()) if isinstance(text, str) else None
        if not m or len(m.group(2) or "") > MONEY_SCALE:
            raise EngineError(f"inputs.units qty {text!r} is not a decimal string with at most 6 places (v17 §2)")
        frac = (m.group(2) or "").ljust(MONEY_SCALE, "0")
        return int(m.group(1) + frac)

    def _units_sections(self) -> dict[str, dict[str, Any]]:
        """Per table period: units per unit id and price per unit per (customer, unit), over the period's invoices
        (record-table sales rows going in, credit notes left out), from their Parquet `lines`. The unit maps come from
        `inputs.units` as given (shared code); this engine never normalises a unit. Money and quantities are
        micro-unit HUGEINT sums; the price division is exact integer round-half-even to 10 places."""
        pids = list(self.inputs.table_periods)
        units = self.inputs.units or {}
        unit_names = units.get("unit_names") or {}
        units_text = units.get("units_text") or {}
        sales = [f["file_id"] for f in self.inputs.manifest["files"] if f["doc_type"] == "sales_register"]
        ubt: dict[str, Any] = {pid: {"rows": [], "lines_without_unit": 0, "texts_not_read": 0} for pid in pids}
        ppu: dict[str, Any] = {pid: {"rows": [], "lines_left_out": 0} for pid in pids}
        if not sales:
            return {"units_by_type": ubt, "price_per_unit_by_customer": ppu}

        self._x("CREATE TABLE u_map (unit VARCHAR, uid VARCHAR)")
        self._many("INSERT INTO u_map VALUES (?, ?)",
                   [(k, v) for k, v in sorted(unit_names.items()) if k is not None])
        text_rows = []
        for k, v in sorted(units_text.items()):
            if v is None:
                text_rows.append((k, None, None))
            else:
                if not isinstance(v.get("unit"), str) or v["unit"] == "":
                    raise EngineError(f"inputs.units.units_text[{k!r}] has no unit id (v17 §2)")
                text_rows.append((k, str(self._qty_u(v.get("qty"))), v["unit"]))
        self._x("CREATE TABLE u_text (txt VARCHAR, qty_u HUGEINT, uid VARCHAR)")
        self._many("INSERT INTO u_text VALUES (?, CAST(? AS HUGEINT), ?)", text_rows)

        src = self._parquet(sales)
        self._check_money_cols(f"(SELECT unnest(lines) AS l FROM {src})",
                               ["struct_extract(l, 'qty') AS qty", "struct_extract(l, 'value') AS value"])
        self._x(f"""CREATE TABLE u_lines AS
SELECT CAST(record_id AS VARCHAR) AS record_id,
       CAST(CAST(struct_extract(l, 'qty') AS DECIMAL(38,6)) * 1000000 AS HUGEINT) AS qty_u,
       CAST(struct_extract(l, 'unit') AS VARCHAR) AS unit,
       CAST(CAST(struct_extract(l, 'value') AS DECIMAL(38,6)) * 1000000 AS HUGEINT) AS value_u
FROM (SELECT record_id, unnest(lines) AS l FROM {src})""")
        self._x(f"""CREATE TABLE u_uft AS
SELECT CAST(record_id AS VARCHAR) AS record_id, CAST(units_from_text AS VARCHAR) AS uft FROM {src}""")
        # lines with their unit id; `counts` = qty not null and a unit id (v17 §7)
        self._x("""CREATE TABLE u_lx AS
SELECT l.record_id, l.qty_u, l.value_u, m.uid,
       (l.qty_u IS NOT NULL AND m.uid IS NOT NULL) AS counts
FROM u_lines l LEFT JOIN u_map m ON m.unit = l.unit""")
        # v33 §7: each sales row's printed currency and the rate its line values convert at (rnum / rden, exact):
        # the file's printed rate (§2.1 v32) when the row's currency is not the job's, else 1.
        self._x("""CREATE TABLE u_rate AS
SELECT t.record_id, t.currency AS cur, r.record_id IS NULL AS no_rate,
       coalesce(r.rnum, 1) AS rnum, coalesce(r.rden, 1) AS rden
FROM txn t
LEFT JOIN (SELECT t2.record_id, s.rnum, s.rden FROM txn t2
           JOIN srate s ON s.file_id = t2.file_id AND s.cur = t2.currency) r
  ON r.record_id = t.record_id AND t.currency <> ?
WHERE t.doc_type = 'sales'""", [self.inputs.currency])
        bad = self._x("SELECT count(*) FROM u_rate WHERE cur <> ? AND no_rate", [self.inputs.currency]).fetchone()[0]
        if bad:   # cannot happen: such a record builds no row (v32 §2.1)
            raise EngineError(f"{bad} sales rows of another currency have no printed rate (v33 §7)")
        n, mq, mv = self._x("""SELECT count(*), coalesce(max(abs(x.qty_u)), 0),
       coalesce(max(abs(x.value_u) * coalesce(r.rnum, 1) // coalesce(r.rden, 1) + 1), 0)
FROM u_lx x LEFT JOIN u_rate r ON r.record_id = x.record_id""").fetchone()
        mt = self._x("SELECT coalesce(max(abs(qty_u)), 0) FROM u_text").fetchone()[0]
        if (n + 1) * max(mq, mv, mt) >= SUM_GUARD:
            raise EngineError("line quantities or values too large for exact HUGEINT sums")

        for pid in pids:
            ps, pe = (d.isoformat() for d in self.inputs.period_range(pid))
            self._x("DROP TABLE IF EXISTS u_inv")
            self._x("""CREATE TABLE u_inv AS
SELECT t.record_id, t.party_key,
       EXISTS (SELECT 1 FROM u_lx x WHERE x.record_id = t.record_id AND x.counts) AS has_counting
FROM txn t
WHERE t.doc_type = 'sales' AND t.direction = 'in' AND t.date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)""",
                    [ps, pe])
            rows = self._x("""WITH contrib AS (
  SELECT x.record_id, x.uid, x.qty_u FROM u_lx x JOIN u_inv i ON i.record_id = x.record_id WHERE x.counts
  UNION ALL
  SELECT i.record_id, tm.uid, tm.qty_u
  FROM u_inv i JOIN u_uft f ON f.record_id = i.record_id JOIN u_text tm ON tm.txt = f.uft
  WHERE NOT i.has_counting AND f.uft IS NOT NULL AND f.uft <> '' AND tm.uid IS NOT NULL
)
SELECT uid, sum(qty_u), count(DISTINCT record_id) FROM contrib GROUP BY uid""").fetchall()
            lwu, tnr = self._x("""SELECT
  (SELECT count(*) FROM u_lx x JOIN u_inv i ON i.record_id = x.record_id
   WHERE x.qty_u IS NOT NULL AND x.uid IS NULL),
  (SELECT count(*) FROM u_inv i JOIN u_uft f ON f.record_id = i.record_id
   LEFT JOIN u_text tm ON tm.txt = f.uft
   WHERE NOT i.has_counting AND f.uft IS NOT NULL AND f.uft <> '' AND tm.uid IS NULL)""").fetchone()
            ubt[pid] = {"rows": [{"unit": uid, "units": _fmt(int(q), MONEY_SCALE), "invoices": int(c)}
                                 for uid, q, c in sorted(rows, key=lambda r: r[0])],
                        "lines_without_unit": int(lwu), "texts_not_read": int(tnr)}

            # v33 §7: a counting line of an invoice in another currency adds value x the printed rate, exact; a
            # product with more than 6 decimal places is an error, never rounded.
            inexact = self._x("""SELECT count(*)
FROM u_lx x JOIN u_inv i ON i.record_id = x.record_id JOIN u_rate r ON r.record_id = x.record_id
WHERE x.counts AND x.value_u IS NOT NULL AND (x.value_u * r.rnum) % r.rden <> 0""").fetchone()[0]
            if inexact:
                raise EngineError(f"{inexact} invoice line values convert to more than 6 decimal places at the "
                                  "printed rate (v33 §7: exact, never rounded)")
            prow = self._x("""SELECT i.party_key, x.uid, sum(x.qty_u), sum(x.value_u * r.rnum // r.rden),
       list(DISTINCT r.cur ORDER BY r.cur)
FROM u_lx x JOIN u_inv i ON i.record_id = x.record_id JOIN u_rate r ON r.record_id = x.record_id
WHERE x.counts AND x.value_u IS NOT NULL
GROUP BY i.party_key, x.uid""").fetchall()
            total, used = self._x("""SELECT count(*),
       count(*) FILTER (WHERE x.counts AND x.value_u IS NOT NULL)
FROM u_lx x JOIN u_inv i ON i.record_id = x.record_id""").fetchone()
            out = []
            for pk, uid, q, v, curs in sorted(prow, key=lambda r: (r[0], r[1])):
                q, v = int(q), int(v)
                price = None
                if q > 0:
                    num, den = v * 10 ** DIV_SCALE, q
                    a, r = divmod(abs(num), den)
                    if 2 * r > den or (2 * r == den and a % 2 == 1):
                        a += 1
                    price = _fmt(-a if num < 0 else a, DIV_SCALE)
                out.append({"party_key": pk, "unit": uid, "quantity": _fmt(q, MONEY_SCALE),
                            "value": _fmt(v, MONEY_SCALE), "price": price,
                            "currencies": sorted(curs)})   # v33 §7
            ppu[pid] = {"rows": out, "lines_left_out": int(total) - int(used)}
        return {"units_by_type": ubt, "price_per_unit_by_customer": ppu}

    # -- §7 `possible_duplicate_payments` (v15; 11 §3.6 spec D-1) --
    _DUP_EXCLUDED = ("own_transfer_out", "taxes_paid", "salaries", "loan_principal_repaid",
                     "sales_tax_paid", "income_tax_paid", "payroll_tax")   # v38
    _DUP_WINDOW = 7

    def _duplicate_payments(self) -> list[dict[str, Any]]:
        """One row per possible repeat (§3 repeat rule, window 7 days, any date) among the bank rows going out whose
        category is not an own transfer, tax, salary or loan principal; earlier = the latest earlier row of the same
        party and signed amount. Sorted by the repeat's (date, seq, record_id); amount at scale 6."""
        excl = ", ".join(_s(c) for c in self._DUP_EXCLUDED)
        where = f"(t.doc_type = 'bank' AND t.direction = 'out' AND t.category NOT IN ({excl}))"
        rows = self._x(f"""SELECT record_id, strftime(date, '%Y-%m-%d'), earlier_id,
       strftime(earlier_date, '%Y-%m-%d'), amount_u, party_key
FROM ({self._repeats_sql(where, self._DUP_WINDOW)})
ORDER BY date, seq, record_id""").fetchall()
        return [{"later_id": rid, "later_date": d, "earlier_id": eid, "earlier_date": ed,
                 "amount": _fmt(int(a), MONEY_SCALE), "party_key": pk}
                for rid, d, eid, ed, a, pk in rows]

    # -- §7 `ledgers` (v6): per account ledger in the record table, each fiscal year on the printed side --
    def _ledgers(self) -> list[dict[str, Any]]:
        if not self._x("SELECT count(*) FROM information_schema.tables WHERE table_name = 'al_rows'").fetchone()[0]:
            return []
        files = self._x("""SELECT r.file_id, c.side, c.open_p, c.s_p, min(r.date), max(r.date),
       list(DISTINCT r.account_class ORDER BY r.account_class)
FROM al_rows r JOIN al_ctl c ON c.file_id = r.file_id
GROUP BY r.file_id, c.side, c.open_p, c.s_p ORDER BY r.file_id""").fetchall()
        years = [pid for pid in self.inputs.table_periods if pid != "ALL"]
        out = []
        for fid, side, open_p, s_p, first, last, classes in files:
            if len(classes) != 1:
                raise EngineError(f"account ledger {fid} has rows of more than one account_class {classes}")
            periods: dict[str, dict[str, str]] = {}
            for pid in years:
                start, end = self.inputs.period_range(pid)
                if end < first or start > last:
                    continue
                before, upto, deb, cred = self._x("""SELECT
  coalesce(sum(delta_u) FILTER (WHERE date < CAST(? AS DATE)), CAST('0' AS HUGEINT)),
  coalesce(sum(delta_u) FILTER (WHERE date <= CAST(? AS DATE)), CAST('0' AS HUGEINT)),
  coalesce(sum(debit_u) FILTER (WHERE date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)), CAST('0' AS HUGEINT)),
  coalesce(sum(credit_u) FILTER (WHERE date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)), CAST('0' AS HUGEINT))
FROM al_rows WHERE file_id = ?""", [start.isoformat(), end.isoformat(), start.isoformat(), end.isoformat(),
                                     start.isoformat(), end.isoformat(), fid]).fetchone()
                periods[pid] = {"opening": _fmt(int(open_p + s_p * before), MONEY_SCALE),
                                "closing": _fmt(int(open_p + s_p * upto), MONEY_SCALE),
                                "debits": _fmt(int(deb), MONEY_SCALE), "credits": _fmt(int(cred), MONEY_SCALE)}
            out.append({"file_id": fid, "side": side, "account_class": classes[0], "periods": periods})
        return out

    # -- §7 `account_balances` (change request 2026-11-22 H-4; proposed contract addition) --
    def _account_balances(self) -> dict[str, dict[str, list[dict[str, Any]]]]:
        """Per quarter: each bank account's opening and closing balance (§3 opening_balance / closing_balance on
        the `doc_type = bank` rows of that account alone; listed when it has a row dated on or before the quarter's
        end), and each loan facility's balance owed at the end of the day before the quarter and of its last day,
        from the rows `balance_owed` reads for that quarter (statement, else a tied ledger, else none: nulls)."""
        out: dict[str, dict[str, list[dict[str, Any]]]] = {}
        money = lambda v: None if v is None else _fmt(int(v), MONEY_SCALE)   # noqa: E731
        facilities = [r[0] for r in self._x("SELECT DISTINCT facility FROM lctl ORDER BY facility").fetchall()]
        for pid in [p for p in self.inputs.periods if "Q" in p]:
            ps, pe = self.inputs.period_range(pid)
            s_, e_ = ps.isoformat(), pe.isoformat()
            bank = self._x("""WITH s AS (
  SELECT coalesce(nullif(bank_account, ''), 'main') AS acct, file_id, date, balance_u, signed_u,
         row_number() OVER (PARTITION BY coalesce(nullif(bank_account, ''), 'main')
                            ORDER BY date, seq, record_id) AS rn
  FROM txn WHERE doc_type = 'bank'),
a AS (SELECT acct, list(DISTINCT file_id ORDER BY file_id) AS files FROM s GROUP BY acct
      HAVING min(date) <= CAST(? AS DATE)),
io AS (SELECT acct, min(rn) AS rn FROM s WHERE date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE) GROUP BY acct),
bo AS (SELECT acct, max(rn) AS rn FROM s WHERE date < CAST(? AS DATE) GROUP BY acct),
co AS (SELECT acct, max(rn) AS rn FROM s WHERE date <= CAST(? AS DATE) GROUP BY acct)
SELECT a.acct, a.files,
       CASE WHEN io.rn IS NOT NULL THEN si.balance_u - si.signed_u
            WHEN bo.rn IS NOT NULL THEN sb.balance_u
            ELSE s1.balance_u - s1.signed_u END AS opening,
       sc.balance_u AS closing
FROM a
JOIN co ON co.acct = a.acct JOIN s sc ON sc.acct = a.acct AND sc.rn = co.rn
JOIN s s1 ON s1.acct = a.acct AND s1.rn = 1
LEFT JOIN io ON io.acct = a.acct LEFT JOIN s si ON si.acct = a.acct AND si.rn = io.rn
LEFT JOIN bo ON bo.acct = a.acct LEFT JOIN s sb ON sb.acct = a.acct AND sb.rn = bo.rn
ORDER BY a.acct""", [e_, s_, e_, s_, e_]).fetchall()
            rows_b = [{"account": acct, "files": list(files), "opening": money(o), "closing": money(c)}
                      for acct, files, o, c in bank]
            rows_l = []
            for fac in facilities:
                d = f"DATE '{e_}'"
                sc, lg = self._x(f"SELECT {self._stmt_cov('?', d)}, {self._ledger_cov('?', d)}",
                                 [fac, fac, fac]).fetchone()
                source = "statement" if sc else "ledger" if lg else "none"
                opening = closing = None
                if source != "none":
                    rows = self._LS_ROWS if source == "statement" else self._LL_ROWS
                    eod = f"""WITH r AS (SELECT x.*, row_number() OVER (ORDER BY x.date, x.seq, x.record_id) AS rn
                                          FROM ({rows}) x WHERE x.k = ?)
SELECT CASE WHEN EXISTS (SELECT 1 FROM r WHERE date <= CAST(? AS DATE))
            THEN (SELECT balance_u FROM r WHERE date <= CAST(? AS DATE) ORDER BY rn DESC LIMIT 1)
            ELSE (SELECT balance_u - signed_u FROM r WHERE rn = 1) END,
       (SELECT count(*) FROM r)"""
                    day_before = (ps - timedelta(days=1)).isoformat()
                    o, n = self._x(eod, [fac, day_before, day_before]).fetchone()
                    c, _ = self._x(eod, [fac, e_, e_]).fetchone()
                    if n:
                        opening, closing = money(o), money(c)
                rows_l.append({"facility": fac, "source": source, "opening": opening, "closing": closing})
            out[pid] = {"bank": rows_b, "loan": rows_l}
        return out

    # -- §7 `bank_files` (v7): every bank file, feeding or not, read from its frozen records --
    def _bank_files(self) -> list[dict[str, Any]]:
        """Per bank statement and per bank-class account ledger: yearly money in, money out and closing balance.

        Rows come from the frozen records (raw_bank / raw_al, not txn), composites skipped. Amount: a statement row's
        `amount`; a book row's debit - credit. Balance: a statement row's printed `balance` (null stays null); a book
        row's money balance (printed opening, negated on the Cr side, plus the running amount in seq order). A book
        without a printed opening or a Dr/Cr side has no money balance: its closing is null (it is not in the record
        table, so §2.1's refusal does not apply). All money is micro-unit HUGEINT.
        """
        files = self.inputs.manifest["files"]
        parts, bank_ids = [], []
        for f in files:
            fid = f["file_id"]
            if f["doc_type"] == "bank_statement":
                bank_ids.append(fid)
                bad = self._x("SELECT count(*) FROM raw_bank WHERE file_id = ? AND (amount IS NULL OR date IS NULL "
                              "OR seq IS NULL)", [fid]).fetchone()[0]
                if bad:
                    raise EngineError(f"bank statement {fid}: {bad} records have a null amount, date or seq (v7 §7)")
                parts.append(f"""SELECT CAST(record_id AS VARCHAR) AS record_id, file_id, seq, date,
       CAST(amount * 1000000 AS HUGEINT) AS amt_u, CAST(balance * 1000000 AS HUGEINT) AS bal_u
FROM raw_bank WHERE file_id = {_s(fid)}""")
            elif f["doc_type"] == "account_ledger" and self._al_class.get(fid) == "bank":
                bank_ids.append(fid)
                ctl = f.get("controls") or {}
                opening_u, side = self._opening_u(ctl.get("opening_balance")), ctl.get("balance_side_positive")
                if opening_u is None or side not in ("Dr", "Cr"):
                    start = "CAST(NULL AS HUGEINT)"
                else:
                    start = _h(opening_u if side == "Dr" else -opening_u)
                parts.append(f"""SELECT record_id, file_id, seq, date, delta_u AS amt_u,
       {start} + sum(delta_u) OVER (ORDER BY seq, record_id
                                    ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS bal_u
FROM raw_al WHERE file_id = {_s(fid)} AND NOT is_composite""")
        if not parts:
            return []
        self._x("CREATE TABLE bf_rows AS\n" + "\nUNION ALL\n".join(parts))
        types = {r[0]: r[1] for r in self._x("DESCRIBE bf_rows").fetchall()}
        if types.get("amt_u") != "HUGEINT" or types.get("bal_u") != "HUGEINT":
            raise EngineError(f"internal: bank-file money columns are {types}, not HUGEINT")
        years = [pid for pid in self.inputs.table_periods if pid != "ALL"]
        out = []
        spans = {r[0]: (r[1], r[2]) for r in
                 self._x("SELECT file_id, min(date), max(date) FROM bf_rows GROUP BY file_id").fetchall()}
        for fid in sorted(bank_ids):
            first, last = spans.get(fid, (None, None))     # a file with no records: no fiscal year overlaps it
            n_lab, n_feed, accts = self._x("""SELECT count(*), count(*) FILTER (WHERE feeds = 'yes'),
       list(DISTINCT coalesce(nullif(bank_account, ''), 'main') ORDER BY coalesce(nullif(bank_account, ''), 'main'))
FROM lab WHERE file_id = ?""", [fid]).fetchone()
            accts = list(accts or [])
            if len(accts) > 1:
                raise EngineError(f"bank file {fid} has label rows of more than one bank_account {accts} (v7 §2)")
            feeds = "no" if n_lab and not n_feed else "yes"
            periods: dict[str, dict[str, str | None]] = {}
            for pid in years:
                start, end = self.inputs.period_range(pid)
                if first is None or end < first or start > last:
                    continue
                m_in, m_out = self._x("""SELECT
  coalesce(sum(amt_u) FILTER (WHERE amt_u > 0 AND date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)), CAST('0' AS HUGEINT)),
  coalesce(sum(-amt_u) FILTER (WHERE amt_u < 0 AND date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)), CAST('0' AS HUGEINT))
FROM bf_rows WHERE file_id = ?""", [start.isoformat(), end.isoformat(), start.isoformat(), end.isoformat(),
                                     fid]).fetchone()
                row = self._x("""SELECT bal_u FROM bf_rows WHERE file_id = ? AND date <= CAST(? AS DATE)
ORDER BY date DESC, seq DESC, record_id DESC LIMIT 1""", [fid, end.isoformat()]).fetchone()
                closing = None if row is None or row[0] is None else _fmt(int(row[0]), MONEY_SCALE)
                periods[pid] = {"money_in": _fmt(int(m_in), MONEY_SCALE), "money_out": _fmt(int(m_out), MONEY_SCALE),
                                "closing": closing}
            out.append({"file_id": fid, "feeds": feeds, "bank_account": accts[0] if accts else "main",
                        "periods": periods})
        return out


def run(inputs: EngineInputs) -> dict:
    """Compute every metric, table and the matching block (CONTRACT.md §7) with DuckDB SQL."""
    eng = SqlEngine(inputs)
    try:
        return eng.payload()
    finally:
        eng.close()
