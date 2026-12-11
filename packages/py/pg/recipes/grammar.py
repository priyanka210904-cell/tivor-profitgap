"""Recipe rules that a JSON Schema cannot say (04 §6.5.1). Run after `pg.schemas.validate("recipe.v1", …)`.

    problems = check_recipe(recipe)   # [] when the recipe follows the grammar

Also used on the result of a diagnosis patch (04 §4.8) before the file is re-run.
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterator

MAX_REGEX = 300
BACKREF = re.compile(r"\\[1-9]|\\k<|\(\?P=")

# 04 §6.2 + §6.3: the record fields and controls of each doc type.
COMMON_FIELDS = {"description", "label", "row_text"}
DOC_TYPE_FIELDS: dict[str, set[str]] = {
    "bank_statement": {"date", "description", "amount", "group", "check_number", "balance"},
    "credit_card_statement": {"date", "transaction_date", "description", "amount", "group", "reference", "card_last4"},
    "account_ledger": {"date", "voucher_type", "voucher_no", "ref", "party", "description", "debit", "credit",
                       "is_composite", "parent_record_id"},
    "general_ledger": {"account", "date", "type", "num", "name", "memo", "amount", "balance"},
    "trial_balance": {"account", "code", "debit", "credit"},
    "balance_sheet": {"section", "label", "amount"},
    "profit_and_loss": {"section", "label", "period", "total"},
    "financial_statements": {"statement", "label", "period_start", "period_end", "value", "basis", "unit"},
    "sales_register": {"invoice_no", "date", "customer", "amount", "lines", "qty", "unit", "rate", "value",
                       "description", "units_from_text"},
    "purchase_register": {"invoice_no", "date", "vendor", "amount", "lines", "qty", "unit", "rate", "value",
                          "description", "units_from_text"},
    "payment_register": {"payee", "date", "amount", "reference", "other"},
    "government_tables": {"table", "line_label", "line_number", "column", "value"},
    "sefa": {"aln", "program", "federal_agency", "pass_through", "amount"},
    "ageing": {"party", "bucket", "amount"},
    "payroll_register": {"employee_ref", "period", "pay_date", "gross", "overtime", "deductions", "net"},   # Q2 2026-11-14
}
# Columns the sign convention reads before code works out the record's signed amount.
SIGN_FIELDS = {
    "signed_amount": set(),
    "dr_cr_columns": {"debit", "credit"},
    "in_out_columns": {"amount_in", "amount_out"},
    "dr_cr_suffix": {"dr_cr"},
}
DOC_TYPE_CONTROLS: dict[str, set[str]] = {
    "bank_statement": {"opening_balance", "closing_balance", "group_totals", "daily_balances"},
    "credit_card_statement": {"previous_balance", "new_balance", "group_totals"},
    # ledger_name: the printed name step 6 needs to lock the ledger (decision 17 stage 1, `ledger_problems`)
    "account_ledger": {"balance_side_positive", "opening_balance", "closing_balance", "total_debit", "total_credit",
                       "page_checkpoints", "ledger_name"},
    "general_ledger": {"accounts", "grand_total"},
    "trial_balance": {"total_debit", "total_credit"},
    "balance_sheet": {"total_assets", "total_liabilities", "total_equity", "total_liabilities_and_equity", "subtotals"},
    "profit_and_loss": {"periods", "net_income_period", "net_income_total", "section_totals"},
    "financial_statements": {"total_assets", "total_liabilities", "total_equity", "revenue", "net_income",
                             "eps_basic", "eps_diluted", "cash_beginning", "cash_ending",
                             # 04 §6.3 "cash-flow section totals" (owner 2026-11-14, B1; the design readers' names)
                             "net_cash_operating", "net_cash_investing", "net_cash_financing"},
    "sales_register": {"printed_grand_total", "period_totals", "conversion"},   # conversion: D115
    "purchase_register": {"printed_grand_total", "period_totals", "conversion"},
    "payment_register": {"total", "per_payee_totals"},
    "government_tables": {"total"},
    "sefa": {"total_federal_expenditures", "subtotals"},
    "ageing": {"party_totals", "grand_total"},
    "payroll_register": {"period_totals"},
}


def _regexes(node: Any, path: str = "") -> Iterator[tuple[str, str]]:
    """Every regex in the recipe: keys ending in _regex, and the items of paragraphs_regex / rows_between."""
    if isinstance(node, dict):
        for key, value in node.items():
            here = f"{path}/{key}" if path else key
            if key.endswith("_regex") and isinstance(value, str):
                yield here, value
            elif key in ("paragraphs_regex", "rows_between") and isinstance(value, list):
                for i, item in enumerate(value):
                    if isinstance(item, str):
                        yield f"{here}/{i}", item
            else:
                yield from _regexes(value, here)
    elif isinstance(node, list):
        for i, item in enumerate(node):
            yield from _regexes(item, f"{path}/{i}")


def _when_fields(node: Any) -> Iterator[str]:
    if isinstance(node, dict):
        for key, value in node.items():
            if key.endswith("_regex") and key != "label_regex":
                yield key[: -len("_regex")]
            elif key == "field" and isinstance(value, str):
                yield value
            else:
                yield from _when_fields(value)
    elif isinstance(node, list):
        for item in node:
            yield from _when_fields(item)


def _uses_same_as_above(node: Any) -> bool:
    if isinstance(node, dict):
        return node.get("op") == "same_as_above" or any(_uses_same_as_above(v) for v in node.values())
    if isinstance(node, list):
        return any(_uses_same_as_above(v) for v in node)
    return False


def _filled_fields(recipe: dict[str, Any]) -> set[str]:
    """The record fields a plan puts a value in: its columns (and their `as` field), every region's columns, the wide
    field (an exploded wide table also fills `amount`), constants, region `set` values, and the amount a sign
    convention builds from money-in and money-out columns."""
    filled: set[str] = set(recipe.get("constants") or {})
    for part in [recipe, *recipe.get("regions", [])]:
        for name, column in (part.get("columns") or {}).items():
            filled |= {name, column.get("as")} - {None}
        filled |= set(part.get("set") or {})
        wide = part.get("wide") or {}
        if wide.get("field"):
            filled.add(wide["field"])
            if wide.get("explode"):
                filled.add("amount")
    if (recipe.get("sign") or {}).get("convention") == "in_out_columns":
        filled.add("amount")
    return filled


def check_recipe(recipe: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    doc_type = recipe.get("doc_type")
    convention = (recipe.get("sign") or {}).get("convention", "signed_amount")
    fields = DOC_TYPE_FIELDS.get(doc_type, set()) | COMMON_FIELDS | SIGN_FIELDS.get(convention, set())

    rows = recipe.get("row_classes") or [{"class": "record", "when": "default"}]
    if rows[-1] != {"class": "record", "when": "default"}:
        problems.append('row_classes: the last row class must be {"class": "record", "when": "default"}')
    for i, row in enumerate(rows[:-1]):
        if row.get("when") == "default":
            problems.append(f"row_classes/{i}: only the last row class may use \"default\"")

    for where, pattern in _regexes(recipe):
        if len(pattern) > MAX_REGEX:
            problems.append(f"{where}: a regex may be at most {MAX_REGEX} characters")
        if BACKREF.search(pattern):
            problems.append(f"{where}: back-references are not allowed (RE2 syntax)")
        try:
            re.compile(pattern)
        except re.error as err:
            problems.append(f"{where}: not a valid regex ({err.msg})")

    for name, column in recipe.get("columns", {}).items():
        if column.get("as"):   # D115: a currency column of a record field
            if column["as"] not in fields:
                problems.append(f"columns/{name}/as: {column['as']} is not a record field of {doc_type}")
            if not column.get("currency"):
                problems.append(f"columns/{name}: a column with 'as' needs its 'currency'")
        elif name not in fields and column.get("output") is not False:
            # a column read on purpose but not part of the record (a register's GST or amount-received column) may
            # have any name with "output": false, as the reader and the saved templates already allow; its money
            # values then count as used (A-10). J-2026-AFE04F's sales register could not be covered otherwise.
            problems.append(f"columns/{name}: not a record field of {doc_type} (a column read but not kept needs "
                            '"output": false)')
    for part in [recipe, *[r for r in recipe.get("regions") or [] if isinstance(r, dict)]]:
        cols = {**recipe.get("columns", {}), **(part.get("columns") or {})}
        wide_field = (part.get("wide") or recipe.get("wide") or {}).get("field")
        for name, column in cols.items():
            src = column.get("from") if isinstance(column, dict) else None
            if src is None or (src in cols and "from" not in cols[src]):
                continue
            # J-2026-844864 (2026-12-10): `from: label` with label the wide table's field crashed the reader
            # (KeyError 'label') and used up reader B's try with no reason it could act on
            why = (f"{src} is the wide table's field, filled from each money column's header after the columns are "
                   "read" if src == wide_field else f"{src} is not a column of the plan that has its own col")
            problems.append(f"columns/{name}/from: {why}; a derived column cuts from a read column only. A value that "
                            "is the same on every line (a statement) goes in the region's set or in constants")
    from pg.freeze.store import FIELDS as KINDS
    kinds = dict(KINDS.get(doc_type or "", []))
    for part in [recipe, *[r for r in recipe.get("regions") or [] if isinstance(r, dict)]]:
        wide = part.get("wide")
        if not isinstance(wide, dict) or not wide.get("field") or not kinds:
            continue
        mode = "keyed" if wide.get("keyed") else "explode" if wide.get("explode") else "list"
        need = {"keyed": ("J", "a field that holds one amount per header (payroll deductions)"),
                "list": ("P", "a field that holds one amount per period column"),
                "explode": ("S", "a text field that takes each money column's header (a line's label)")}[mode]
        field = wide["field"]
        if kinds.get(field) != need[0]:
            # J-2026-844864 (2026-12-10): keyed into `value` made every statement line's value a dict of three
            # amounts with no label; it passed step 4 and could never agree with reader A
            fits = [n for n, k in kinds.items() if k == need[0]]
            problems.append(f"wide/field: {mode} needs {need[1]}; {field} is not one in {doc_type}"
                            + (f" (use {', '.join(fits)})" if fits else f" ({doc_type} has none: {mode} does not fit)"))
    mapped = set(recipe.get("columns", {}))     # a column read but not kept ("output": false) may steer a condition
    for i, row in enumerate(rows):
        for name in _when_fields(row.get("when")):
            if name not in fields and name not in mapped:
                problems.append(f"row_classes/{i}/when: {name} is not a record field of {doc_type} or a mapped column")
    for i, foot in enumerate(recipe.get("foots", [])):
        for name in foot.get("fields", []):
            if name not in fields:
                problems.append(f"foots/{i}/fields: {name} is not a record field of {doc_type}")
    filled = _filled_fields(recipe)
    for i, foot in enumerate(recipe.get("foots", [])):
        for name in foot.get("fields", []):
            if name in fields and name not in filled:   # J-2026-C3A915 try 6: "the printed total has no value"
                problems.append(f"foots/{i}/fields: {name} is never filled by this plan, so every total would have "
                                f"no value to add up; the plan fills {', '.join(sorted(filled)) or 'no field'}")
    for i, foot in enumerate(recipe.get("foots", [])):
        # recipe.v1 (frozen, d3c0bf2) also lists rows_between / class covering; the reader cannot apply them
        if not (isinstance(foot.get("sums"), str) and foot["sums"] in FOOT_SUMS):
            problems.append(f"foots/{i}/sums: the reader covers only {', '.join(sorted(FOOT_SUMS))}")
    for i, row in enumerate(rows):
        if "date_in_block" in json.dumps(row.get("when")):     # in recipe.v1, but the reader cannot apply it
            problems.append(f"row_classes/{i}/when: the date_in_block condition is not applied by the reader")
    if convention == "dr_cr_suffix" and not (recipe.get("sign") or {}).get("suffix"):
        problems.append("sign: dr_cr_suffix needs `suffix`, which printed side is negative ({\"Dr\": \"-\", \"Cr\": \"+\"})")
    for name in recipe.get("controls", {}):
        if name not in DOC_TYPE_CONTROLS.get(doc_type, set()):
            problems.append(f"controls/{name}: not a control of {doc_type}")

    region_ids = [r.get("id") for r in recipe.get("regions", [])]
    for rid in {r for r in region_ids if region_ids.count(r) > 1}:
        problems.append(f"regions: region id {rid} is used more than once")

    fingerprint = recipe.get("format_fingerprint") or {}
    if fingerprint.get("doc_type") not in (None, doc_type):
        problems.append("format_fingerprint/doc_type: must equal doc_type")

    fmt = recipe.get("format")
    for name, column in recipe.get("columns", {}).items():
        col = column.get("col")
        if isinstance(col, dict) and "chars" in col:
            if fmt != "txt_fixed":
                problems.append(f"columns/{name}: chars positions are only for txt_fixed files")
            else:
                start, end = (int(x) for x in col["chars"].split("-"))
                if not 1 <= start <= end:
                    problems.append(f"columns/{name}: chars must be from-to with 1 <= from <= to")
    text = recipe.get("text") or {}
    if "delimiter" in text and fmt != "csv":
        problems.append("text/delimiter: only for csv files")
    if "expand_tabs" in text and fmt != "txt_fixed":
        problems.append("text/expand_tabs: only for txt_fixed files")
    return list(dict.fromkeys(problems + _extension_problems(recipe)))   # a top-level column shared by regions once


FOOT_SUMS = {"records_since_previous_total", "records_in_region", "subtotals_since_previous_total", "region", "all",
             "context", "rollup"}   # reader_interpret.covers and SUMS_ALIAS
CONTROL_ROW_FOOTS = {"records_since_previous_total", "context", "region", "all", "rollup"}   # reader_interpret.covers
NUMBER_TEXT = re.compile(r"[-+(]?[\d.,\s]+\)?")


# Column and region keys the reader runs that recipe.v1 cannot hold: they travel in recipe_extensions
# (column_keys, regions) and are checked here, so an unknown key is still refused at submit.
COLUMN_EXTENSION_KEYS = {"line", "extract_regex", "control", "from", "output", "map", "row_scale"}
REGION_EXTENSION_KEYS = {"start_regex", "end_regex", "header_lines", "set", "columns", "sign", "kind", "control",
                         "pairs"}


def _extension_problems(recipe: dict[str, Any]) -> list[str]:
    """The shape of the layout keys that travel in `recipe_extensions` (d3c0bf2: recipe.v1 is frozen and the AI schema
    types them only as objects/arrays), so a malformed one is refused at submit instead of reaching the reader (a
    `continuation` with no `when` stopped the job engine for every job, 2026-11-04)."""
    problems: list[str] = []
    cont = recipe.get("continuation")
    if cont is not None:
        if not isinstance(cont, dict) or "when" not in cont:
            problems.append("continuation: needs a `when` condition")
        else:
            for key in ("join", "sum"):
                if key in cont and not (isinstance(cont[key], list) and cont[key]
                                        and all(isinstance(f, str) for f in cont[key])):
                    problems.append(f"continuation/{key}: a list of field names")
            # 2026-11-30: a part that only repeats the voucher above must also name what its voucher looks like,
            # or a voucher printed twice would be read as one voucher with a part and its duplicate would hide
            if cont.get("children") and _uses_same_as_above(cont["when"]) and not cont.get("parent_when"):
                problems.append("continuation/parent_when: with children and same_as_above, say what the voucher row "
                                "above looks like (e.g. {\"party_regex\": \"^\\\\(as per details\\\\)$\"})")
            if "parent_when" in cont and not isinstance(cont["parent_when"], (dict, str)):
                problems.append("continuation/parent_when: a row condition")
            if _uses_same_as_above(cont.get("parent_when")):
                problems.append("continuation/parent_when: same_as_above belongs in continuation/when only")
    elsewhere = {k: v for k, v in recipe.items() if k != "continuation"}
    if _uses_same_as_above(elsewhere):
        problems.append("same_as_above: only a continuation's `when` may compare a row with the record above")
    from pg.schemas import bundled
    region_def = set(bundled("recipe.v1")["$defs"]["region"]["properties"])
    for i, region in enumerate(recipe.get("regions") or []):
        if isinstance(region, dict):
            for key in set(region) - region_def - REGION_EXTENSION_KEYS:
                problems.append(f"regions/{i}/{key}: not a region setting")
    for i, rule in enumerate(recipe.get("control_rows") or []):
        if not isinstance(rule, dict):
            problems.append(f"control_rows/{i}: must be an object")
            continue
        for key in ("name", "when"):
            if key not in rule:
                problems.append(f"control_rows/{i}: needs `{key}`")
        if not (isinstance(rule.get("fields"), dict) and rule["fields"]):
            problems.append(f"control_rows/{i}/fields: names at least one control field and the column it is in")
        if "foots" in rule and rule["foots"] not in CONTROL_ROW_FOOTS:
            problems.append(f"control_rows/{i}/foots: one of {', '.join(sorted(CONTROL_ROW_FOOTS))}")
        mapped = set(recipe.get("columns") or {}) | {f for r in recipe.get("regions") or [] for f in r.get("columns") or {}}
        if "within" in rule:
            within = rule["within"]
            if not (isinstance(within, list) and within and all(isinstance(f, str) for f in within)):
                problems.append(f"control_rows/{i}/within: a list of field names the total shares with its lines")
            elif missing := [f for f in within if f not in mapped]:
                problems.append(f"control_rows/{i}/within: {', '.join(missing)} is not a column of this plan")
        if "subtracts_label_regex" in rule:
            try:
                re.compile(rule["subtracts_label_regex"])
            except (re.error, TypeError):
                problems.append(f"control_rows/{i}/subtracts_label_regex: not a valid pattern")
        for key in ("within", "subtracts_label_regex"):
            if key in rule and not rule.get("foots"):
                problems.append(f"control_rows/{i}/{key}: only for a total that foots (give `foots`)")
        if "also_a_line" in rule and (not isinstance(rule["also_a_line"], bool) or rule.get("foots")):
            problems.append(f"control_rows/{i}/also_a_line: true or false, and only for a printed figure that is "
                            f"not itself a total (no `foots`)")
    from pg.schemas import bundled
    column_def = bundled("recipe.v1")["$defs"]["column"]["properties"]
    date_formats = set(column_def.get("format", {}).get("enum") or []) | {"FY", "quarter"}
    for name, col in (recipe.get("columns") or {}).items():
        if not isinstance(col, dict):
            continue
        for key in set(col) - set(column_def) - COLUMN_EXTENSION_KEYS:
            problems.append(f"columns/{name}/{key}: not a column setting")
        if "format" in col and col["format"] not in date_formats and not (
                isinstance(col["format"], str) and re.fullmatch(r"(DD|MM|Mon|YYYY|YY|[-/., ])+", col["format"])):
            problems.append(f"columns/{name}/format: a date pattern (DD, MM, Mon, YYYY, YY and separators) or FY")
        if "map" in col and not (isinstance(col["map"], dict) and col["map"]
                                 and all(isinstance(k, str) and isinstance(v, str) for k, v in col["map"].items())):
            problems.append(f"columns/{name}/map: an object of printed text -> code, both strings")
        if col.get("format") == "FY" and name not in ("period_start", "period_end"):
            problems.append(f"columns/{name}/format: FY is only for period_start and period_end")
        if col.get("format") == "quarter" and name != "period_start":
            problems.append(f"columns/{name}/format: quarter is only for period_start (the quarter ending on "
                            "period_end)")
        if col.get("format") == "quarter" and "period_end" not in (recipe.get("columns") or {}):
            problems.append(f"columns/{name}/format: quarter needs a period_end column (the quarter ends there)")
    for name, value in (recipe.get("constants") or {}).items():
        if isinstance(value, (int, float)) and not isinstance(value, bool) \
                or isinstance(value, str) and NUMBER_TEXT.fullmatch(value.strip() or "x"):
            problems.append(f"constants/{name}: a plan describes layout, never a number")
    return problems


def recipe_guide(fmt: str, delimiter: str = ",") -> str:
    """What a recipe writer needs besides the schema (04 §6.5.1): how patterns are matched here, and the field and
    control names of every doc type (§6.3). Served with the sample (slice kind fact_sheet)."""
    lines = [
        "How Tivor runs a recipe on this file",
        "- A row's text, joined by commas (what header_row_regex, row_text_regex, after_regex / before_regex and",
        "  label_regex are matched against), is the row's cells joined by commas, empty cells included, in every format",
        "  (PDF, CSV, Excel, Word): a bank statement's header row reads like \"Date,Description,Withdrawal,Deposit,Balance\",",
        "  and a row with Date, an empty cell and Particulars is \"Date,,Particulars\".",
        "- description_regex / label_regex test the mapped column of that name; without one, the row's text cells.",
        "- `columns`: field -> {\"col\": its 1-based position (col: 2) or, in Excel, its letter (col: \"B\")} or",
        "  {\"col\": {\"header_regex\": ...}} (a pattern that matches that one header cell). A fixed-width text file",
        "  (format txt_fixed, a .txt with no delimiter) gives each field its characters: {\"col\": {\"chars\": \"13-41\"}}",
        "  (1-based, inclusive). Every number in a plan is a string, except col positions, pages, table_index and",
        "  version. Date columns may give \"format\": tokens DD, MM, Mon, YY, YYYY with the printed",
        "  separators (DD/MM/YYYY, DD-Mon-YY, Mon DD, YYYY), or DD/MM or MM/DD when only the period line prints the year.",
        "  A column may also be: `line` true (a field of one invoice line); `from` another field plus `extract_regex`",
        "  (a value cut out of that column's text, e.g. a check number inside the description); `output` false (read",
        "  on purpose, not part of the record; in recipe_extensions.column_output); `carry_down` true (a blank date",
        "  takes the date above); `as` a field plus currency (one of several currency columns).",
        "- `regions`: at least one, also for a file that is one table. Each has an id and a where: {\"pages\": \"all\"}",
        "  (PDF), {\"sheet\": \"<sheet name>\", \"range\": \"used\"} (Excel) or {\"table_index\": 0} (CSV, text, a Word",
        "  table). A where may add after_regex and before_regex: the region is only the rows after the first row",
        "  matching after_regex and before the next row matching before_regex. A region may also have",
        "  header_row_regex (without one, format_fingerprint.header_regex), repeat_header and scale_override.",
        "- `row_classes` decide each row's class (record, total, subtotal, not_a_record, informational, header,",
        "  bf_echo) by conditions; `foots` say what each total or subtotal row covers: records_since_previous_total,",
        "  records_in_region, subtotals_since_previous_total, {\"rows_between\": [start pattern, end pattern]} or",
        "  {\"class\": <a row class>}.",
        "- `controls`: printed single balances (opening_balance, closing_balance), each {label_regex, region?,",
        "  may_be_in_paragraph?}. The pattern must match both the label's own cell and the row's text, so do not end",
        "  it with $ when the amount is printed on the same row (^Beginning balance, not ^Beginning balance$): the",
        "  amount after the label is taken. may_be_in_paragraph true: the balance is inside a sentence.",
        "- `control_rows`: printed totals kept whole or per group, account or month: {name, when, fields: {control",
        "  field: column field}, key, foots}. A register's GRAND TOTAL row is one of these.",
        "- `continuation`: rows that belong to the record above (a wrapped description, an invoice's further lines):",
        "  {when, join: [fields whose text is added], sum: [fields whose amounts are added]}; or `children` true when",
        "  the rows are components of the record above (Tally \"(as per details)\"): each becomes its own record with",
        "  parent_record_id, the parent is kept as is_composite, and code checks the parent = the sum of its components.",
        "  When each part prints the voucher's own date, type and number, use {\"field\": \"voucher_no\", \"op\":",
        "  \"same_as_above\"} (continuation only: the same printed value as the voucher above) together with",
        "  `parent_when`, a condition the voucher row must meet ({\"party_regex\": \"^\\\\(as per details\\\\)$\"}); a",
        "  voucher printed twice then stays two records.",
        "- An account ledger (doc_type account_ledger) names, in recipe_extensions.constants, its printed name and its",
        "  positive side: \"ledger_name\": {\"kind\": \"text\", \"label_regex\": \"(?i) bank ?book$\"} (a pattern that finds the",
        "  name's own cell) or, when the name sits right of a label cell (\"Ledger,<name>\"), {\"kind\": \"text\",",
        "  \"label_regex\": \"^Ledger$\", \"take\": \"right\"}; never the name itself. \"balance_side_positive\": \"Dr\" or \"Cr\",",
        "  the column its Opening and Closing Balance print in.",
        "- `context`: heading rows that set a field for the rows under them (an account name, a section).",
        "- `line_patterns`: a record printed as one line of text, cut into fields by a pattern's named groups.",
        "- `wide`: values printed across columns: {header_regex of those headers, field}: one per period column (a P&L",
        "  by month); with `keyed` true one amount per column under its header (a payroll's deductions: PF, ESI, TDS);",
        "  with `explode` true one record per filled column, the field taking the header (an ageing's bucket).",
        "- `year`: {from_row_regex} = the row that prints the period, for dates printed without a year.",
        "- `constants`: a control the document states in words only (never a number).",
        "- PDF: regions use where {\"pages\": \"all\"}. Columns use col: {\"header_regex\": ...} (the header cell's text).",
        "  When the header does not place a column, give its place on the page in pdf.column_x, in points as decimal",
        "  strings: \"pdf\": {\"column_x\": [{\"field\": \"amount\", \"x0\": \"480\", \"x1\": \"560\"}]}; the column keeps",
        "  its entry in columns (its header, or col 1 when it has none) and its place wins. A table that",
        "  repeats its header on each page needs \"repeat_header\": true on the region.",
        "  The sample shows each PDF cell's place, for example x530-572. A row skips its empty columns, so a value",
        "  belongs to the header whose place it shares, not to the next column in the row: read every total and",
        "  balance row that way, and name that header's mapped column in control_rows fields.",
        "  Page footers are rows too: class them informational, for example {\"row_text_regex\": \"^Page [0-9]+ of [0-9]+$\"}.",
        "- Money columns are read exactly from the printed digits; brackets and trailing minus are negative.",
        "- `sign`: {convention, brackets_negative?, trailing_minus?, unicode_minus?}. Conventions: signed_amount (one",
        "  amount column), in_out_columns (amount_in, amount_out), dr_cr_columns (debit, credit). Amounts printed with",
        "  a Dr/Cr suffix cannot be described in a submitted plan yet: say so in notes.",
        "- `scale`: the unit the money is printed in (units, thousands, millions, lakhs, crores).",
        "- Code then checks: every footing (zero tolerance), opening + movements = closing, the running balance,",
        "  voucher and invoice numbers (one record per number), dates, the printed scale note, no total or",
        "  brought-forward line as a record, and that every money cell in the file is a record, a total, a header",
        "  or a skipped region.",
        "- format_fingerprint is {producer, header_regex} (header_regex, not header_row_regex: that one belongs to a",
        "  region). A register that prints each amount in several currency columns maps every column to the one field:",
        "  {\"amount_eur\": {\"col\": \"E\", \"as\": \"amount\", \"currency\": \"EUR\"}, \"amount_inr\": {\"col\": \"G\", \"as\": \"amount\",",
        "  \"currency\": \"INR\"}}; a footing or row condition then names `amount`, never the per-currency column names.",
        "- Layout keys the recipe object does not list (control_rows, continuation, line_patterns, wide, year, context,",
        "  constants) go in the separate optional input field recipe_extensions, never inside recipe. A region in recipe",
        "  holds only id, where, header_row_regex, repeat_header and scale_override; its other keys (start_regex,",
        "  end_regex, header_lines, set, columns, sign, kind) go in recipe_extensions.regions as {\"id\": <same id>, ...}.",
        "  Column settings recipe.v1 lacks go in recipe_extensions.column_keys as {\"<field>\": {...}}: `map`",
        "  turns printed text into the code the checks use ({\"Income Statement\": \"income_statement\"}; text not in",
        "  the map is flagged), and \"format\": \"FY\" reads a fiscal-year label (FY2023-24, 2023-24, FY24) as a",
        "  period: map the year column to period_end, and to period_start with \"from\": \"period_end\".",
        "  A period printed as its end month (\"Mar 2023\", format \"Mon YYYY\") is read as that month's last day; when",
        "  the row also prints a quarter label (\"Q1 2023\"), map that column to period_start with \"format\":",
        "  \"quarter\": the start is the first day of the 3 months ending on period_end (\"2023-01-01\").",
        "  A units column (\"₹ crore\", \"₹ lakh\", \"'000\") that differs by row gets \"row_scale\": true: each row's",
        "  money is scaled by its own unit, never the file's. A basis column (Standalone / Consolidated) maps to",
        "  `basis` with a `map` to standalone / consolidated, so the two are never mixed.",
        "  To read a column",
        "  without keeping it (a description or currency-code column), name it in recipe_extensions.column_output as",
        "  {\"description\": false}. The column settings `line`, `from` + `extract_regex`, and a date `format` other than",
        "  DD-Mon-YY, DD/MM/YY, DD/MM/YYYY, MM/DD/YYYY, YYYY-MM-DD or DD.MM.YYYY go in recipe_extensions.column_keys, per",
        "  column: {\"qty\": {\"line\": true}, \"date\": {\"format\": \"DD-MM-YYYY\"}}; a derived column (`from`) has no `col`",
        "  and goes there whole: {\"check_number\": {\"from\": \"description\", \"extract_regex\": \"^CHECK (\\\\d+)\"}}.",
        "  A per-currency printed grand total is a control_rows entry in recipe_extensions.",
        "  When only some currency columns of a row are totals (a \"VALUE IN INR\" row whose INR cell totals the INR",
        "  invoices while its EUR and USD cells are conversions), add \"currencies\": [\"INR\"] to that control_rows entry:",
        "  code then reads and foots only those columns of the row.",
        "- Conversion rates printed in a label (\"VALUE IN INR (EUR @ 89.35)\"): \"rates\": {\"field\", \"to_regex\",",
        "  \"regex\"} on that control_rows entry. Rates held only inside the conversion cells' formulas (\"=E51*90\"):",
        "  \"rates\": {\"from\": \"formula\", \"to_regex\": \"^VALUE IN (?P<to>[A-Z]{3})\\\\b\"} when the row prints its",
        "  target currency, or {\"from\": \"formula\", \"to_field\": \"amount_inr\"} (the column already in the target",
        "  currency) when it prints none. Code takes a rate only from a formula of the form =<total above>*<number>.",
        "- A row that prints a total is not a record: list it in control_rows, for example",
        "  {\"name\": \"grand_total\", \"when\": {\"row_text_regex\": \"<the row's text>\"},",
        "  \"fields\": {\"<control name>\": \"<the mapped column it is printed in>\"}, \"foots\": \"rollup\"}.",
        "  Use the control names listed below for the doc_type: code reads them, and a missing one fails the check.",
        "- financial_statements: every printed total is kept per period (04 §6.3). `statement` is exactly",
        "  balance_sheet, income_statement or cash_flow. Statements printed with one column per period cannot be",
        "  described in a submitted plan yet: say so in notes.",
        "  A long export (one row per line and period, with statement, label, period_end and value columns) is one",
        "  region: map those columns; each total row's \"key\": \"period_end\" then comes from its own row. Give each",
        "  total \"foots\": \"rollup\" and \"within\": [\"statement\", \"period_end\"], so it adds only its own period's",
        "  lines; a line it takes away that is printed positive (\"Less accumulated depreciation\", the costs under",
        "  gross profit) is named by \"subtracts_label_regex\" on that total. Each subtotal has a name of its own.",
        "  A control that is also a line of the totals below it (net sales under gross profit, the cash at the",
        "  beginning under the cash at the end) is a control_rows entry with \"also_a_line\": true and no foots.",
        "- One record over several rows: mark the columns that repeat per line with \"line\": true (they fill the",
        "  record's `lines`), and give `continuation`, a condition on mapped columns that is true for a follow-on row.",
        "- sales_register and purchase_register: one record per invoice. `amount` is the invoice total (the sum of",
        "  its lines), and each line's own money goes in `value`; a register that prints only line amounts has no",
        "  invoice total column, so say so in your notes (04 §6.3).",
        "",
        "Registers with one money column per currency (an export sales register: Invoice No, Invoice Date, Customer",
        "Name, Description, Value Euro, Value USD, INR, No of FCL). Checked on real files; follow it exactly:",
        "- recipe.regions: one region, {\"id\": \"sales\", \"where\": {\"sheet\": \"<sheet name>\", \"range\": \"used\"},",
        "  \"header_row_regex\": \"^<header cells as printed, joined by commas>\"}. Copy the header text character for",
        "  character (\"No of FCL\" and \"No.of FCL\" are different files) and do not end it with $: empty cells to the",
        "  right of the header add trailing commas. format_fingerprint.header_regex is the same pattern.",
        "- Sheets with no cells (Sheet2, Sheet3) need nothing; content right of the last header column is not read.",
        "- columns: invoice_no, date (\"format\": \"DD.MM.YYYY\" for 27.04.2024), customer, description, one column per",
        "  currency {\"col\": 5, \"as\": \"amount\", \"currency\": \"EUR\"} (USD, INR likewise), and the container count",
        "  (No of FCL) as an invoice-line quantity {\"col\": 8, \"line\": true} named \"qty\": units sold are counted in",
        "  containers, as printed (some are part containers such as 0.5; never rounded). Never \"output\" inside recipe.columns.",
        "- An invoice may print over several rows: the first row has the number, date and customer, the rows under it",
        "  only a description, and the amount may be on ANY of those rows (often only the last). So never class",
        "  \"invoice_no nonempty and amount empty\" as not_a_record: that row is the invoice. recipe_extensions.continuation:",
        "  {\"when\": {\"all\": [{\"field\": \"invoice_no\", \"op\": \"empty\"}, {\"field\": \"customer\", \"op\": \"empty\"},",
        "  {\"field\": \"description\", \"op\": \"nonempty\"}]}, \"join\": [\"description\"], \"sum\": [\"amount\"]}.",
        "- The column totals row (labelled TOTAL in Description, or with no label at all) is a control_rows entry:",
        "  {\"name\": \"column_totals\", \"when\": <its condition>, \"fields\": {\"printed_grand_total\": \"amount\"},",
        "  \"foots\": \"all\"}. Labelled: {\"description_regex\": \"^TOTAL$\"}, and then no other totals rule. Unlabelled",
        "  (no row says TOTAL): the row under the invoices whose count AND first currency column are filled,",
        "  {\"all\": [{\"field\": \"invoice_no\", \"op\": \"empty\"}, {\"field\": \"description\", \"op\": \"empty\"},",
        "  {\"field\": \"qty\", \"op\": \"nonempty\"}, {\"field\": \"amount_eur\", \"op\": \"nonempty\"}]}. A row with only a",
        "  container count and one stray amount (,,,,,,3078720.00,40) is NOT a total: it is informational.",
        "- Rows under the totals that convert them to rupees (VALUE IN INR, TOTAL VALUE IN RS., or the same rows with",
        "  no label): use control_rows `into` \"conversion\" ONLY when the rate is printed as text in the row (\"EUR @",
        "  90\"). A rate that is only inside a formula (=E51*90) or not shown is not printed: class those rows",
        "  informational, by label ({\"description_regex\": \"^(VALUE IN INR|TOTAL VALUE IN RS\\\\.)$\"}) and by the",
        "  catch-all below. A conversion control with no printed rate fails A-07.",
        "- row_classes, in this order: the conversion rows (informational, when labelled); {\"class\": \"informational\",",
        "  \"when\": {\"all\": [{\"field\": \"invoice_no\", \"op\": \"empty\"}, {\"field\": \"description\", \"op\": \"empty\"}]}}",
        "  (blank rows, a lone stray number, unlabelled conversion rows); {\"class\": \"record\", \"when\": \"default\"}.",
        "- Read dates as printed. A typing error in a date (22.03.3035, 13.03.20026) is not fixed by the plan: code",
        "  flags it for the client; mention it in notes.",
        "",
        "Fields (columns) and controls by doc_type:",
    ]
    for doc_type, fields in DOC_TYPE_FIELDS.items():
        lines.append(f"- {doc_type}: fields {', '.join(sorted(fields | COMMON_FIELDS))}; "
                     f"controls {', '.join(sorted(DOC_TYPE_CONTROLS.get(doc_type, set())))}")
    lines.append("- In sales_register and purchase_register a record is one invoice: one record per invoice, never one "
                 "per line. `amount` is the invoice total (an \"Invoice Total\" column, printed once per invoice). "
                 "The columns of each line (description, qty, unit, rate, and `value` = the line amount) are marked "
                 "`line` true, so they become the invoice's lines. When an invoice prints over several rows, add a "
                 "continuation rule so the rows after the first join it; for rows that repeat the invoice number and "
                 "leave the invoice total blank: \"continuation\": "
                 '{"when": {"all": [{"field": "invoice_no", "op": "nonempty"}, {"field": "amount", "op": "empty"}]}}. '
                 "Code refuses a reading where one invoice number appears on two records (A-04) and checks that the "
                 "lines add up to the invoice total (A-03). Map every money column the file prints: an unmapped money "
                 "column is unread and fails the coverage check.")
    lines.append("- sign helper fields: " + "; ".join(f"{k}: {', '.join(sorted(v)) or '-'}" for k, v in SIGN_FIELDS.items()))
    return "\n".join(lines)
