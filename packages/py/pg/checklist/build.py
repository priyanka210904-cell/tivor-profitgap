"""Step 0, the client checklist (04 §3 step 0), the code parts:

    rows = checklist_rows(sources)                  # one per client_sources row: the record and the TWO versions
    block = record_list_block(rows, labels)         # the per-record list code inserts into the email
    extra = industry_lines(pack, rows)              # 11 §5.5: the industry pack's required records no source covers
    email = render(draft, rows, labels, extra)      # the draft with both fixed blocks filled in
    problems = gate_problems(draft, rows, labels)   # [] = the email passes code's checks

`sources` are the client's sources: [{"id", "kind", "system"}]. `labels` maps a source id to the client's own
name for it ("HDFC current account ending 4421"), decrypted by the caller; labels are written into the email by
code only (the record list block), never shown to the AI, which writes its lines per source id.
"""

from __future__ import annotations

import re

from pg.core.registry import load_yaml

BEST = "{{block:best_practice_two_versions}}"
RECORDS = "{{block:record_list}}"


def _table() -> dict:
    return load_yaml("source_systems.yaml")


def copy(key: str) -> str:
    return load_yaml("copy.yaml")[key]


def checklist_rows(sources: list[dict]) -> list[dict]:
    table = _table()
    rows = []
    for s in sources:
        entry = table["systems"].get((s.get("system") or "").lower()) or table["kinds"].get(s["kind"]) \
            or table["kinds"]["other"]
        f1, f2 = entry["format_1"], entry.get("format_2")
        rows.append({"system_id": s["id"], "kind": s["kind"], "system": s.get("system"), "record": entry["record"],
                     "format_1": f1, "format_2": f2, "two_versions": f2 is not None,
                     "say_1": table["formats"][f1]["say"], "say_2": table["formats"][f2]["say"] if f2 else None})
    return rows


def rows_for_ai(rows: list[dict]) -> str:
    """The checklist rows as the email writer sees them: no client names, no account numbers."""
    lines = ["Checklist rows (system id | record | version 1 | version 2):"]
    lines += [f"{r['system_id']} | {r['record']} | {r['say_1']} | {r['say_2'] or 'none: ask for any digital version'}"
              for r in rows]
    return "\n".join(lines)


def exports_table_text() -> str:
    """The system-to-exports table, as the checklist tester sees it (04 step 0 tester route)."""
    table = _table()
    out = ["System-to-exports table (system or source | version 1 | version 2):"]
    for name, e in list(table["systems"].items()) + list(table["kinds"].items()):
        out.append(f"{name} | {table['formats'][e['format_1']]['say']} | "
                   f"{table['formats'][e['format_2']]['say'] if e.get('format_2') else 'none'}")
    return "\n".join(out)


# What each source kind (client_sources.kind) gives, as 04 §6.3 doc types (11 §5.5: no line twice).
SOURCE_GIVES = {"bank": {"bank_statement"}, "sales_register": {"sales_register"},
                "annual_statements": {"profit_and_loss", "balance_sheet"}, "payroll": {"payroll_register"},
                "accounting": {"profit_and_loss", "balance_sheet", "trial_balance", "sales_register",
                               "purchase_register", "general_ledger"}}


def industry_lines(pack: dict, rows: list[dict]) -> list[str]:
    """11 §5.5 (step 0): one code-written line for each `required` record of the client's industry pack that none of
    the client's sources gives, naming both versions where two exist. Records Tivor cannot read yet (no doc type) are
    not asked here (MR-12)."""
    from pg.intake.records import missing_required

    kinds = set().union(*(SOURCE_GIVES.get(r["kind"], set()) for r in rows)) if rows else set()
    out = []
    for rec in missing_required(pack, kinds):
        v = rec["two_versions"]
        what = f"{v[0]} and {v[1]}" if len(v) >= 2 else (v[0] if v else "any digital version")
        out.append(f"- {rec['label']}: {what}")
    return out


def record_list_block(rows: list[dict], labels: dict[str, str], extra: list[str] | tuple = ()) -> str:
    lines = []
    for r in rows:
        name = labels.get(r["system_id"]) or r["record"]
        what = f"{r['say_1']} and {r['say_2']}" if r["two_versions"] else r["say_1"]
        lines.append(f"- {name}: {what}")
    lines.extend(extra)
    lines.append(f"- {copy('scans_line')}")
    return "\n".join(lines)


def render(draft: dict, rows: list[dict], labels: dict[str, str], extra: list[str] | tuple = ()) -> dict:
    body = draft["body"].replace(BEST, copy("best_practice_two_versions")).replace(
        RECORDS, record_list_block(rows, labels, extra))
    return {"subject": draft["subject"], "body": body}


def _names_both(line: str, row: dict) -> bool:
    words = _table()["formats"]
    text = line.lower()
    first = any(w in text for w in words[row["format_1"]]["words"])
    return first and (not row["two_versions"] or any(w in text for w in words[row["format_2"]]["words"]))


def gate_problems(draft: dict, rows: list[dict], labels: dict[str, str]) -> list[str]:
    """04 step 0 gate, the parts code decides (the numeral scan runs at submit, the tester checks the rest)."""
    problems = []
    for block in (BEST, RECORDS):
        n = draft["body"].count(block)
        if n != 1:
            problems.append(f"the email must hold {block} exactly once (it holds it {n} times)")
    lines = {x["system_id"]: x["line"] for x in draft.get("per_system_lines", [])}
    for r in rows:
        if r["system_id"] not in lines:
            problems.append(f"no line for source {r['system_id']} ({r['record']})")
        elif not _names_both(lines[r["system_id"]], r):
            problems.append(f"the line for source {r['system_id']} does not name both versions "
                            f"({r['say_1']}{' and ' + r['say_2'] if r['two_versions'] else ''})")
    extra = set(lines) - {r["system_id"] for r in rows}
    if extra:
        problems.append(f"lines for sources the client does not have: {', '.join(sorted(extra))}")
    rendered = render(draft, rows, labels)["body"] if not problems else ""
    if rendered and copy("best_practice_two_versions") not in rendered:
        problems.append("the best-practice sentence is not in the email word for word")
    for label in labels.values():                        # client names appear only in code's block, never in AI text
        if label and re.search(re.escape(label), draft["body"] + " ".join(lines.values()), re.I):
            problems.append("the email text repeats a client account name; only the record list may show it")
            break
    return problems
