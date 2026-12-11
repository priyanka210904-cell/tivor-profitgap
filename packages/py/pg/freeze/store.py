"""Freeze (step 6, 04-PIPELINE.md §3 step 6; 02 §5.4 `fact_store_versions`).

Writes the proved records of every in-scope file to Parquet (money as decimal128(38,6), printed text kept),
fingerprints each file's content with SHA-256 and all files together with a Merkle root, and records
counts and totals. `verify` recomputes everything from the Parquet files, so a one-cent change after
locking is caught before step 7 runs (04 P6-1).

The content hash is taken over the canonical JSON of the rows read back from Parquet, not over the
Parquet bytes, so it does not depend on the Parquet library version (R-131 reproducibility).
"""

from __future__ import annotations

import json
import re
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from pg.core import canonical, money
from pg.core.dates import ORDERS, parse_printed
from pg.core.decimal_ctx import D, fixed

DEC = pa.decimal128(38, 6)
SCHEMA_ID = "pg.fact_store.v1"
CODE_VERSION = "freeze-0.1"

_COMMON = [("record_id", pa.string()), ("seq", pa.int64()), ("file_id", pa.string()),
           ("locator_json", pa.string()), ("printed_json", pa.string()), ("flags_json", pa.string()),
           ("inventory_ids_json", pa.string())]                         # 04 §6.2 common fields
_LINE = pa.struct([("qty", DEC), ("unit", pa.string()), ("rate", DEC), ("value", DEC), ("description", pa.string())])
# 04 §6.3: a trial balance's blank debit or credit cell is 0 ("0 if blank"), so it has no printed characters
BLANK_IS_ZERO = {("trial_balance", "debit"), ("trial_balance", "credit"),
                 # an account ledger's Debit/Credit too: the reader keeps the blank side as 0 (dr_cr_columns, one side
                 # per voucher) and the engines count a blank side as 0; only the printed side has characters
                 ("account_ledger", "debit"), ("account_ledger", "credit")}

# A bank amount read from separate money-in / money-out columns keeps its printed characters under that column
# (sign `in_out_columns`), as layers B and D read it.
IN_OUT = ("amount_in", "amount_out")


def printed_parts(printed: dict, name: str) -> list[str]:
    """A money field's printed characters (N4), one item per printed line, in line-number order. A record whose lines
    continue below it keeps each further line's characters as `<name>#<line>` (reader_interpret continuation). A line
    that prints a dash or nothing holds no amount and is left out when another line holds one."""
    names = [name, *IN_OUT] if name == "amount" else [name]
    first = next((printed[n] for n in names if printed.get(n)), None)
    later = sorted((int(m[2]), v) for k, v in printed.items()
                   if v and (m := re.fullmatch(r"(.+)#(\d+)", k)) and m[1] in names)
    parts = ([first] if first else []) + [v for _, v in later]
    amounts = [p for p in parts if (n := money.tokenize(p)) is None or n.kind != "null"]
    return amounts or parts[:1]


def _printed_money(printed: dict, name: str) -> str | None:
    """The printed characters of a money field as one text; parts printed on several lines are shown "a + b"."""
    return " + ".join(printed_parts(printed, name)) or None


def is_money_out(printed: dict, name: str) -> bool:
    """Is this amount printed in a column known to be money out (and nothing of it in the money-in column)? Such an
    amount is stored with the opposite sign (sign `in_out_columns`; a statement's Debit/Credit columns)."""
    sides = {k.split("#")[0] for k, v in printed.items() if v and k.split("#")[0] in IN_OUT}
    return name == "amount" and sides == {"amount_out"}


def parts_add_up(parts: list[str], value: Decimal, scale: str = "units", money_out: bool = False) -> bool:
    """Do the parts of an amount printed over several lines add up exactly to the stored value? Only a
    money-out column's value has the opposite sign, and it must have it; in every other column the sign must be the
    printed one (a Cr mark is negative). A part that is not an exact amount, or an unknown
    scale, proves nothing, so the answer is no. A decimal style no part decides ("1,234") is tried both ways: the
    stored value must equal one of the two sums exactly."""
    if scale not in money.SCALES:
        return False
    style = money.infer_convention(parts)
    for s in (style,) if style else ("dot", "comma"):
        read = [money.parse(p, s) for p in parts]
        if any(n is None or n.value is None or n.kind == "percent" for n in read):
            continue
        total = money.scaled(sum((-n.value if n.drcr == "CR" else n.value for n in read), Decimal(0)), scale)
        if value == (-total if money_out else total):
            return True
    return False


# The record fields of every doc type in 04 §6.3, in the order printed there. Kinds: M money (exact decimal),
# D date (ISO or null), S text as printed, B yes/no, L invoice lines, P money per period, J an object kept as JSON
# (column `<name>_json`, like locator_json), C the record's own currency (D115: a register printing invoices in several
# currency columns; a record without one is in the file's currency, stated once in the envelope, 04 §6). Each one
# reaches the model unchanged (04 §10.4 rule 7, EFM-T01).
FIELDS: dict[str, list[tuple[str, str]]] = {
    "bank_statement": [("date", "D"), ("description", "S"), ("amount", "M"), ("group", "S"), ("check_number", "S"),
                       ("balance", "M")],
    "credit_card_statement": [("date", "D"), ("transaction_date", "D"), ("description", "S"), ("amount", "M"),
                              ("group", "S"), ("reference", "S"), ("card_last4", "S")],
    "account_ledger": [("date", "D"), ("voucher_type", "S"), ("voucher_no", "S"), ("ref", "S"), ("party", "S"),
                       ("description", "S"), ("debit", "M"), ("credit", "M"), ("is_composite", "B"),
                       ("parent_record_id", "S")],
    "general_ledger": [("account", "S"), ("date", "D"), ("type", "S"), ("num", "S"), ("name", "S"), ("memo", "S"),
                       ("amount", "M"), ("balance", "M")],
    "trial_balance": [("account", "S"), ("code", "S"), ("debit", "M"), ("credit", "M")],
    # owner's definition of 2026-10-23 (decision C2 (b)): amount = effect on the balance owed, balance after the line
    "lender_statement": [("date", "D"), ("description", "S"), ("amount", "M"), ("balance", "M")],
    "balance_sheet": [("section", "S"), ("label", "S"), ("amount", "M")],
    "profit_and_loss": [("section", "S"), ("label", "S"), ("period", "P"), ("total", "M")],
    "financial_statements": [("statement", "S"), ("label", "S"), ("period_start", "D"), ("period_end", "D"),
                             ("value", "M")],
    "sales_register": [("invoice_no", "S"), ("date", "D"), ("customer", "S"), ("amount", "M"), ("currency", "C"),
                       ("units_from_text", "S"), ("lines", "L")],
    "purchase_register": [("invoice_no", "S"), ("date", "D"), ("vendor", "S"), ("amount", "M"),
                          ("units_from_text", "S"), ("lines", "L")],
    "payment_register": [("payee", "S"), ("date", "D"), ("amount", "M"), ("reference", "S"), ("other", "J")],
    "government_tables": [("table", "S"), ("line_label", "S"), ("line_number", "S"), ("column", "S"), ("value", "M")],
    "sefa": [("aln", "S"), ("program", "S"), ("federal_agency", "S"), ("pass_through", "S"), ("amount", "M")],
    "ageing": [("party", "S"), ("bucket", "S"), ("amount", "M")],
    "payroll_register": [("employee_ref", "S"), ("period", "S"), ("pay_date", "D"), ("gross", "M"),   # Q2 2026-11-14
                         ("overtime", "M"), ("deductions", "J"), ("net", "M")],
}
_ARROW = {"M": DEC, "D": pa.date32(), "S": pa.string(), "B": pa.bool_(), "L": pa.list_(_LINE), "P": pa.list_(DEC),
          "J": pa.string(), "C": pa.string()}


def column(name: str, kind: str) -> str:
    return f"{name}_json" if kind == "J" else name


SCHEMAS = {dt: pa.schema(_COMMON + [(column(n, k), _ARROW[k]) for n, k in fields]) for dt, fields in FIELDS.items()}
# The record fields of 04 §6.3 per doc type: every one must reach the model (04 §10.4 rule 7).
DOC_FIELDS = {k: [f.name for f in s if f.name not in ("file_id", "locator_json", "printed_json", "flags_json",
                                                      "inventory_ids_json")]
              for k, s in SCHEMAS.items()}


class FreezeError(RuntimeError):
    """`files`: the file ids whose readings the freeze refused (a reading problem the file's step 5 can fix)."""

    def __init__(self, message: str, files: tuple[str, ...] = ()) -> None:
        super().__init__(message)
        self.files = files


def _dec(text: str | None) -> Decimal | None:
    return None if text is None else D(text).quantize(Decimal("0.000001"))


def _value(kind: str, v: Any) -> Any:
    if v is None:
        return None
    if kind == "M":
        return _dec(v)
    if kind == "D":
        return date.fromisoformat(v)
    if kind == "L":
        return [{"qty": _dec(ln["qty"]), "unit": ln["unit"], "rate": _dec(ln["rate"]), "value": _dec(ln["value"]),
                 "description": ln["description"]} for ln in v]
    if kind == "P":
        return [_dec(x) for x in v]
    if kind == "J":
        return canonical.dumps(v).decode()
    return v


def _row(rec: dict, file_id: str, doc_type: str, currency: str | None = None) -> dict[str, Any]:
    if doc_type not in FIELDS:
        raise FreezeError(f"doc type {doc_type!r} has no frozen schema yet")
    row = {"record_id": rec["record_id"], "seq": rec["seq"], "file_id": file_id,
           "locator_json": canonical.dumps(rec["locator"]).decode(),
           "printed_json": canonical.dumps(rec["printed"]).decode(),
           "flags_json": canonical.dumps(rec.get("flags", [])).decode(),
           # the cell inventory (04 §6.6, layer 0) is not built yet: a record without ids keeps an empty list
           "inventory_ids_json": canonical.dumps(rec.get("inventory_ids", [])).decode()}
    for name, kind in FIELDS[doc_type]:
        row[column(name, kind)] = (rec[name] if name in rec else currency) if kind == "C" else _value(kind, rec[name])
    return row


def _plain(value: Any) -> Any:
    """A Parquet value as canonical-JSON-safe data: Decimal -> fixed 6 places, date -> ISO."""
    if isinstance(value, Decimal):
        return fixed(value, 6)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    return value


def read_records(path: Path) -> list[dict[str, Any]]:
    """Rows of a frozen Parquet file, in seq order, with exact Decimals."""
    rows = pq.read_table(path).to_pylist()
    return sorted(rows, key=lambda r: r["seq"])


def content_hash(path: Path) -> str:
    return canonical.digest([_plain(r) for r in read_records(path)])


def merkle_root(file_hashes: dict[str, str]) -> str:
    level = [canonical.sha256_hex(f"{fid}:{h}".encode()) for fid, h in sorted(file_hashes.items())]
    if not level:
        raise FreezeError("nothing to freeze")
    while len(level) > 1:
        if len(level) % 2:
            level.append(level[-1])
        level = [canonical.sha256_hex((level[i] + level[i + 1]).encode()) for i in range(0, len(level), 2)]
    return level[0]


def _totals(rows: list[dict], doc_type: str) -> dict[str, str]:
    """Record count and the sum of every money field except running balances (informational; step 5 proved them)."""
    out = {"record_count": str(len(rows))}
    currencies = sorted({r["currency"] for r in rows if r["currency"]}) if any(k == "C" for _, k in FIELDS[doc_type]) else []
    for name, kind in FIELDS[doc_type]:
        if kind == "M" and name != "balance" and len(currencies) > 1:   # never one sum across currencies (D115)
            for cur in currencies:
                out[f"sum_{name}_{cur}"] = fixed(sum((r[name] for r in rows if r[name] is not None
                                                      and r["currency"] == cur), Decimal(0)), 6)
        elif kind == "M" and name != "balance":
            out[f"sum_{name}"] = fixed(sum((r[name] for r in rows if r[name] is not None), Decimal(0)), 6)
    if doc_type in ("bank_statement", "lender_statement") and rows and rows[-1]["balance"] is not None:
        out["last_balance"] = fixed(rows[-1]["balance"], 6)   # only where the statement prints a running balance
    return out


def _dates(rows: list[dict], doc_type: str) -> list[date]:
    """The dates a file covers: its `date` field, else a statement's period, else none (e.g. a trial balance)."""
    names = [n for n, k in FIELDS[doc_type] if k == "D"]
    return [r[n] for r in rows for n in names if r[n] is not None]


def as_at_problems(as_at: Any, date_order: str | None) -> list[str]:
    """Owner decision A2 (c), 2026-10-16: a trial balance's printed "as at" date is kept in its controls as
    {printed, value, locator}. The value must be exactly what the printed characters say in the file's date order;
    anything else is refused, never corrected (N5). G6 then re-reads `printed` at `locator` in the original."""
    if not isinstance(as_at, dict) or not {"printed", "value", "locator"} <= set(as_at):
        return ["the as_at control needs printed, value and locator"]
    printed, value = as_at["printed"], as_at["value"]
    if not isinstance(printed, str) or not printed.strip() or not isinstance(as_at["locator"], dict) \
            or not as_at["locator"].get("kind"):
        return ["the as_at control has no printed characters or no locator"]
    try:
        recorded = date.fromisoformat(value) if isinstance(value, str) and len(value) == 10 else None
    except ValueError:
        recorded = None
    if recorded is None:
        return [f"the as_at value {value!r} is not a real ISO date"]
    if date_order not in ORDERS:
        return ["the as_at date cannot be checked: the file has no recorded date order"]
    read = parse_printed(printed, date_order)
    if read != recorded:
        return [f"the as_at value {value} is not what the printed date {printed!r} says ({date_order})"]
    return []


def ledger_problems(controls: dict) -> list[str]:
    """Decision 17 stage 1 (owner rule, 2026-10-16): an account ledger carries its printed name as
    `ledger_name = {printed, locator}` (G6 re-reads it in the original) and its printed positive side
    `balance_side_positive` (04 §6.3: `Dr` or `Cr`); without the side its lines cannot be signed, so it is refused."""
    problems = []
    name = controls.get("ledger_name")
    if not isinstance(name, dict) or not isinstance(name.get("printed"), str) or not name["printed"].strip() \
            or not isinstance(name.get("locator"), dict) or not name["locator"].get("kind"):
        problems.append("an account ledger needs its printed ledger_name with its locator")
    if controls.get("balance_side_positive") not in ("Dr", "Cr"):
        problems.append(f"the balance_side_positive control must be Dr or Cr, got {controls.get('balance_side_positive')!r}")
    return problems


def _check_envelopes(extractions: list[dict], trust: dict[str, str]) -> None:
    """Refuse, before anything is written, every file the freeze cannot take (so no half-written version is left)."""
    problems = []
    # Steps 7 and 8 key labels and figures on `record_id` across the whole job, so an id may not repeat between files
    # (it would join two files' records silently); refused by name, never renumbered here (N5)
    owner: dict[str, str] = {}
    for env in sorted(extractions, key=lambda e: str(e.get("file_id"))):
        for rec in env.get("records", []):
            rid = rec.get("record_id")
            if rid in owner and owner[rid] != env.get("file_id"):
                problems.append(f"record id {rid} is in both {owner[rid]} and {env.get('file_id')}; "
                                "record ids must be unique in a job")
            owner.setdefault(rid, env.get("file_id"))
    refused: list[str] = []
    for env in sorted(extractions, key=lambda e: str(e.get("file_id"))):
        before = len(problems)
        fid, doc_type = env.get("file_id"), env.get("doc_type")
        if env.get("status") != "extracted":
            problems.append(f"{fid}: only proved files are frozen")
        if doc_type not in SCHEMAS:
            problems.append(f"{fid}: document type {doc_type!r} has no frozen-record schema yet "
                            f"(supported: {', '.join(sorted(SCHEMAS))})")
        if fid not in trust:
            problems.append(f"{fid}: no step-5 trust level was given")
        if doc_type in FIELDS:   # every field of the doc type must be there (null allowed): EFM-T01
            needed = ["record_id", "seq", "locator", "printed"] + [n for n, k in FIELDS[doc_type] if k != "C"]
            for rec in env.get("records", []):
                for name in needed:
                    if name not in rec:
                        problems.append(f"{fid} {rec.get('record_id', '?')}: missing field '{name}'")
                printed = rec.get("printed") or {}
                for name, kind in FIELDS[doc_type]:   # 04 §6.2: every money value keeps its printed characters (N4)
                    if kind == "M" and rec.get(name) is not None and not _printed_money(printed, name)                             and not ((doc_type, name) in BLANK_IS_ZERO and D(str(rec[name])) == 0):
                        problems.append(f"{fid} {rec.get('record_id', '?')}: money field '{name}' has no printed characters")
                    elif kind == "M" and rec.get(name) is not None and len(parts := printed_parts(printed, name)) > 1 \
                            and not parts_add_up(parts, D(str(rec[name])), env.get("scale_printed") or "units",
                                                 is_money_out(printed, name)):
                        problems.append(f"{fid} {rec.get('record_id', '?')}: money field '{name}' is printed over "
                                        f"{len(parts)} lines ({' + '.join(parts)}) that do not add up to the stored "
                                        f"value {rec[name]}")
        if doc_type == "account_ledger":
            problems += [f"{fid}: {p}" for p in ledger_problems(env.get("controls") or {})]
        if doc_type in ("trial_balance", "balance_sheet") and "as_at" in (env.get("controls") or {}):  # v31
            problems += [f"{fid}: {p}" for p in as_at_problems(env["controls"]["as_at"],
                                                               (env.get("locale_used") or {}).get("date_order"))]
        if len(problems) > before:
            refused.append(str(fid))
    if problems:
        shown = problems[:20] + ([f"… and {len(problems) - 20} more"] if len(problems) > 20 else [])
        raise FreezeError("; ".join(shown), tuple(refused))


def freeze(store_dir: Path, extractions: list[dict], *, job_id: str, trust: dict[str, str], version: int = 1) -> dict:
    """Freeze proved extractions (status `extracted`) into `store_dir`. Returns the manifest.

    `trust` is each file's step-5 level: full | single (04 §7.2). A file that is `excluded_unproven` is never
    passed in here (CLAUDE.md §9.2 item 90)."""
    if store_dir.exists() and any(store_dir.iterdir()):
        raise FreezeError(f"{store_dir} already holds a frozen version; a new version gets a new folder")
    _check_envelopes(extractions, trust)
    files, hashes = [], {}
    for env in sorted(extractions, key=lambda e: e["file_id"]):
        fid, doc_type = env["file_id"], env["doc_type"]
        recs = sorted(env["records"], key=lambda r: r["seq"])
        table = pa.Table.from_pylist([_row(r, fid, doc_type, env["currency"]) for r in recs], schema=SCHEMAS[doc_type])
        path = store_dir / "records" / f"{fid}.parquet"
        path.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(table, path)
        rows = read_records(path)
        if len(rows) != len(recs):
            raise FreezeError(f"{fid}: wrote {len(recs)} records, read back {len(rows)}")
        hashes[fid] = content_hash(path)
        dates = _dates(rows, doc_type)
        files.append({"file_id": fid, "doc": env["doc"], "doc_type": doc_type, "source_sha256": env["file_sha256"],
                      "sha256": hashes[fid], "period_start": min(dates).isoformat() if dates else None,
                      "period_end": max(dates).isoformat() if dates else None,
                      "trust": trust[fid], "currency": env["currency"], "controls": env["controls"],
                      "totals": _totals(rows, doc_type)})
    manifest = {"schema": SCHEMA_ID, "job_id": job_id, "version": version, "merkle_root": merkle_root(hashes),
                "files": files, "code_version": CODE_VERSION}
    canonical.write(store_dir / "manifest.json", manifest)
    return manifest


def verify(store_dir: Path) -> list[str]:
    """Recompute every file hash and the Merkle root from the Parquet files. Returns the problems found."""
    manifest = canonical.read(store_dir / "manifest.json")
    problems, hashes = [], {}
    for f in manifest["files"]:
        path = store_dir / "records" / f"{f['file_id']}.parquet"
        if not path.exists():
            problems.append(f"{f['file_id']}: frozen file is missing")
            continue
        hashes[f["file_id"]] = h = content_hash(path)
        if h != f["sha256"]:
            problems.append(f"{f['file_id']}: content changed after it was locked")
    if not problems and merkle_root(hashes) != manifest["merkle_root"]:
        problems.append("the fingerprint over all files does not match")
    return problems


def load_manifest(store_dir: Path) -> dict:
    return canonical.read(store_dir / "manifest.json")


def printed_of(row: dict) -> dict[str, str]:
    return json.loads(row["printed_json"])


def locator_of(row: dict) -> dict:
    return json.loads(row["locator_json"])


def inventory_ids_of(row: dict) -> list[str]:
    """The cells of the original a record was read from (04 §6.2); what `locator.reread` checks."""
    return json.loads(row.get("inventory_ids_json") or "[]")
