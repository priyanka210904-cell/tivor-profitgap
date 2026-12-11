"""Stage D: one fresh job of the G-US synthetic set (development-and-testing/testdata/synthetic3y/g_us_e2e; S6
synthetic only) through the real job engine, with every AI task done by a scripted worker through the real MCP
server (no AI). Nothing is marked passed by the test: each step passes only through its own gate. The test runs the
job until it is delivered or stops, and fails with the engine's own status of every step, the open escalations and
the gate's own words when it stops (the owner's rule: report the logs before changing anything).

The job holds every G-US file except the lender's term-loan statement: no document kind a person can choose fits a
lender's loan statement (pg.intake KIND_IDS has none), so it is left out and reported, never forced into a kind.

The scripted answers come from sources independent of the code being tested:

- intake: the kind, the dates and the units printed at the top of each file (read by hand; the CSV downloads print
  no title, so their first and last posting dates are read with Python's own CSV reader);
- the kind of the files code cannot name (the two bank CSV downloads, the card statement, the sales register):
  the job owner's choice at step 1, as a person reads the file;
- scope: written for this problem statement (areas M1 and M2);
- reading plans: the hand-written pairs in fixtures/recipes/g_us_*.json (A and B written separately);
- the step-5 tester: what the original prints at each spot it is shown: CSV by Python's CSV reader, XLSX by openpyxl
  (neither engine uses it), PDF by pdfminer's plain page text (a different path from engine A's layout lines; the
  value must be printed on that page);
- the step-5 diagnosis: no rule change ("unexplained"), stated honestly; the person decides at the escalation;
- the step-6 tester: each sampled record looked up in its original file the same three ways.
"""

from __future__ import annotations

import csv
import io
import json
import numbers
import os
import re
import uuid
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path

import pytest

from pg.core.registry import ROOT
from pg.db.connect import connect
from pg.recipes import split_extensions
from services.api import mock
from services.orchestrator import engine
from services.orchestrator.queue.dev import add_file
from tests.e2e import test_job_0_to_10 as E
from tests.mcp.test_queue import _call, _new_analyst

pytestmark = pytest.mark.whole_job        # left out of the normal run (owner answer G9, 2026-12-02)

SET = ROOT / "development-and-testing" / "testdata" / "synthetic3y" / "g_us_e2e"
RECIPES = ROOT / "development-and-testing" / "tests" / "fixtures" / "recipes"
CLIENT_ID = "00000000-0000-4000-8000-0000000000a5"
OWNER = E.OWNER
COMMON = E.COMMON
LOCALE = {"country": "US", "decimal": ".", "grouping": "3-3", "date_order": "MDY", "fy_start": "01-01"}
LEFT_OUT = {"harborline_term_loan_statement_Jan2023-Mar2026.pdf"}
PROBLEM = ("Sales held up over the last two years but profit has fallen in 2025 and the first quarter of 2026, and "
           "we want to know why and what to do about it. (synthetic)")


def _sources() -> list[Path]:
    return sorted(p for p in SET.iterdir() if p.suffix in (".csv", ".xlsx", ".pdf") and p.name not in LEFT_OUT)


# --- which plan, which intake answer, which label: by file name -------------------------------------------------------

PLANS = [  # (file name pattern, fixture stem, kind the job owner picks when code cannot tell)
    (r"_\d{4}-\d{2}\.pdf$", "g_us_bank_pdf", None),
    (r"^(summit|casco)_.*\.csv$", "g_us_bank_csv", "bank_statement"),
    (r"^meridian_card_", "g_us_card", "credit_card_statement"),
    (r"^qb_profit_and_loss_", "g_us_profit_and_loss", None),
    (r"^qb_trial_balance_", "g_us_trial_balance", None),
    (r"^qb_balance_sheet_", "g_us_balance_sheet_xlsx", None),
    (r"^balance_sheet_.*\.pdf$", "g_us_balance_sheet_pdf", None),
    (r"^qb_sales_register_", "g_us_sales_register", "sales_register"),
    (r"^qb_general_ledger_", "g_us_general_ledger", None),
]


def _plan_of(name: str) -> tuple[str, str | None]:
    return next((stem, kind) for pat, stem, kind in PLANS if re.search(pat, name))


def _recipe(name: str, reader: str) -> dict:
    stem, _ = _plan_of(name)
    plan = json.loads((RECIPES / f"{stem}{'_b' if reader == 'b' else ''}.json").read_text(encoding="utf-8"))
    core, ext = split_extensions(plan)
    return {"recipe": core, **({"recipe_extensions": ext} if ext else {})}


def _csv_rows(path: Path) -> list[list[str]]:
    return list(csv.reader(io.StringIO(path.read_text(encoding="utf-8"))))


def _facts(name: str) -> tuple[str, str, str, str, str]:
    """(kind in plain words, start as printed, end as printed, currency seen, units seen), read by hand from the
    top of each file; the CSV downloads print no title, so their first and last posting dates."""
    if m := re.search(r"_(\d{4})-(\d{2})\.pdf$", name):        # "Statement period 01/01/2023 - 01/31/2023"
        y, mo = int(m.group(1)), int(m.group(2))
        last = (date(y + mo // 12, mo % 12 + 1, 1) - date.resolution).day
        return ("Bank statement", f"{mo:02d}/01/{y}", f"{mo:02d}/{last:02d}/{y}", "CANNOT_DETERMINE",
                "CANNOT_DETERMINE")
    if name.endswith(".csv"):
        rows = _csv_rows(SET / name)
        return ("Bank account transaction download", rows[1][0], rows[-1][0], "CANNOT_DETERMINE", "CANNOT_DETERMINE")
    if name.startswith("meridian_card_"):
        return ("Business card statement", "03/01/2026", "03/31/2026", "CANNOT_DETERMINE", "CANNOT_DETERMINE")
    if name.startswith("balance_sheet_2023"):
        # "(In thousands of US dollars, except unit data)"
        return ("Balance sheet", "December 31, 2023", "December 31, 2023", "USD", "thousands")
    if name.startswith("qb_balance_sheet_"):
        as_of = {"2024-12-31": "December 31, 2024", "2025-12-31": "December 31, 2025",
                 "2026-03-31": "March 31, 2026"}[name[17:27]]
        return ("Balance sheet", as_of, as_of, "USD", "CANNOT_DETERMINE")
    if name.startswith("qb_trial_balance_"):
        return ("Trial balance", "December 31, 2025", "December 31, 2025", "CANNOT_DETERMINE", "CANNOT_DETERMINE")
    if name.startswith("qb_profit_and_loss_"):
        return ("Profit and loss", "January 2023", "March 2026", "CANNOT_DETERMINE", "CANNOT_DETERMINE")
    if name.startswith("qb_general_ledger_"):
        return ("General ledger", "January 1, 2023", "March 31, 2026", "CANNOT_DETERMINE", "CANNOT_DETERMINE")
    if name.startswith("qb_sales_register_"):
        return ("Invoices and credit memos by date", "January 1, 2023", "March 31, 2026", "CANNOT_DETERMINE",
                "CANNOT_DETERMINE")
    raise AssertionError(f"no intake answer for {name}")


SCOPE = {
    "areas": [
        {"area_id": "M1", "fit": "strong",
         "can_answer": "The problem statement says profit fell while sales held up. The monthly profit and loss, the "
                       "sales register and the general ledger print sales and every cost line by month, so this area "
                       "can show which costs grew faster than sales.",
         "cannot_answer": "Without product or item detail on the invoices, which products lose margin cannot be "
                          "determined (CANNOT_DETERMINE: sales by product, cost by product)."},
        {"area_id": "M2", "fit": "weak",
         "can_answer": "The bank statements and balance sheets print the cash at each month and year end, so this "
                       "area can show whether the fall in profit has reached the cash.",
         "cannot_answer": "The problem statement does not say cash is short, so this area may add little "
                          "(CANNOT_DETERMINE: whether cash is a concern)."},
    ],
    "basis": "Based on the problem slice and the file list slice.",
    "documents_that_would_help": ["Sales by product or item", "Purchase bills by supplier",
                                  "Payroll register by employee"],
    "notes": {"injection_suspect": "no", "text": "No crisis signal in the problem statement."},
    "problem_sentence": "Sales held steady but profit has fallen in the latest year and quarter, and the business "
                        "wants to know why and what to do.",
}
SCOPE_BLIND = {**SCOPE, "basis": "Based on the problem slice only."}


# --- what the original prints (independent readers) -----------------------------------------------------------------

@lru_cache(maxsize=None)
def _xlsx(name: str):
    import openpyxl
    return openpyxl.load_workbook(SET / name, data_only=True)


@lru_cache(maxsize=None)
def _pdf_pages(name: str) -> tuple[str, ...]:
    from pdfminer.high_level import extract_pages, extract_text
    n = sum(1 for _ in extract_pages(SET / name))
    return tuple(extract_text(SET / name, page_numbers=[i]) for i in range(n))


def _cell_text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, numbers.Real) and not isinstance(v, bool):
        return str(Decimal(str(v)))
    return str(v)


def _num(text: str) -> Decimal | None:
    t = text.strip().replace(",", "").replace("$", "")
    neg = t.startswith("(") and t.endswith(")")
    try:
        d = Decimal(t.strip("()"))
    except InvalidOperation:
        return None
    return -d if neg else d


def _same(printed: str, value: str, scale: int = 1) -> bool:
    p, v = printed.strip(), value.strip()
    if p == v:
        return True
    if re.fullmatch(r"\d{2}/\d{2}/\d{4}", p):
        return datetime.strptime(p, "%m/%d/%Y").date().isoformat() == v
    a, b = _num(p), _num(v)
    return a is not None and b is not None and (a == b or a * scale == b)


def _pdf_forms(value: str, scale: int) -> list[str]:
    """How a value is printed on a page: an ISO date as MM/DD or MM/DD/YYYY; an amount with grouping (in the
    statement's unit), with a minus or in brackets; anything else as itself."""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        d = date.fromisoformat(value)
        return [d.strftime("%m/%d/%Y"), d.strftime("%m/%d")]
    n = _num(value)
    if n is None:
        return [value]
    shown = n / scale
    text = f"{abs(shown):,.0f}" if scale > 1 else f"{abs(shown):,.2f}"
    return [f"-{text}", f"({text})"] if shown < 0 else [text]


def _pdf_seen(name: str, page: int, value: str) -> str:
    """The value as printed on that page (1-based), or "" when it is not printed there."""
    pages = _pdf_pages(name)
    if not 1 <= page <= len(pages):
        return ""
    words = " ".join(pages[page - 1].split())
    scale = 1000 if name.startswith("balance_sheet_2023") else 1
    for form in _pdf_forms(value, scale):
        if re.search(rf"(?<![\d.,]){re.escape(' '.join(form.split()))}(?![\d.,])", words):
            return form
    return ""


def _seen(name: str, where: str, value: str) -> tuple[dict, str, bool]:
    """(locator, printed value seen, agrees) for one value the tester is shown."""
    if m := re.fullmatch(r"line (\d+), field (\d+)", where):
        line, field = int(m.group(1)), int(m.group(2))
        rows = _csv_rows(SET / name)
        seen = rows[line - 1][field - 1] if line <= len(rows) and field <= len(rows[line - 1]) else ""
        return {"kind": "csv", "line": line, "field": field}, seen, _same(seen, value)
    if m := re.fullmatch(r"(.+)!([A-Z]{1,3})(\d+)", where):
        sheet, col, row = m.group(1), m.group(2), int(m.group(3))
        seen = _cell_text(_xlsx(name)[sheet][f"{col}{row}"].value)
        return {"kind": "xlsx", "sheet": sheet, "cell": f"{col}{row}"}, seen, _same(seen, value)
    if m := re.fullmatch(r"page (\d+), line (\d+)", where):
        page = int(m.group(1))
        seen = _pdf_seen(name, page, value)
        return {"kind": "pdf", "page": page, "line": int(m.group(2))}, seen, bool(seen)
    return {"kind": "csv"}, "", False


def _verifications(w, name: str) -> dict:
    out = []
    for raw in w.text().splitlines():
        parts = [p.strip() for p in raw.split(" | ")]
        if len(parts) != 4 or not re.fullmatch(r"(R-\d+|controls)\..+", parts[0]):
            continue
        vid, cid, where, value = parts
        record_id, field = vid.rsplit(".", 1)
        if where == "-":                                      # nothing printed to look at: say so, never guess
            out.append({"inventory_id": cid, "record_id": record_id, "field": field, "locator": {"kind": "csv"},
                        "printed_value_seen": "", "agrees": "cannot_see"})
            continue
        loc, seen, ok = _seen(name, where, value)
        out.append({"inventory_id": cid, "record_id": record_id, "field": field, "locator": loc,
                    "printed_value_seen": seen[:200], "agrees": "yes" if ok else "no"})
    assert out, "the step-5 tester was shown no values to check"
    return {"checklist": E.OK5, "findings": [], "verifications": out, "verdict": "pass", **COMMON}


def _texts(name: str) -> list[str]:
    """The original as lines of text, for finding a sampled record by its date and amount."""
    if name.endswith(".csv"):
        return [",".join(r) for r in _csv_rows(SET / name)]
    if name.endswith(".xlsx"):
        return [",".join(_cell_text(v) for v in r) for ws in _xlsx(name).worksheets
                for r in ws.iter_rows(values_only=True)]
    return [" ".join(p.split()) for p in _pdf_pages(name)]


def _found(name: str, when: str, amount: str) -> bool:
    scale = 1000 if name.startswith("balance_sheet_2023") else 1
    amt = _num(amount) if amount not in ("", "-") else None
    dates = [] if when in ("", "-") else (_pdf_forms(when, 1) if name.endswith(".pdf") else
                                         [when, datetime.strptime(when, "%Y-%m-%d").strftime("%m/%d/%Y")]
                                         if re.fullmatch(r"\d{4}-\d{2}-\d{2}", when) else [when])
    for text in _texts(name):
        if dates and not any(d in text for d in dates):
            continue
        if amt is None:
            return True
        for tok in re.findall(r"\(?-?\$?[\d,]+(?:\.\d+)?\)?", text):
            n = _num(tok)
            if n is not None and (abs(n) == abs(amt) or abs(n) * scale == abs(amt)):
                return True
    return False


def _freeze_check(w, files: dict) -> dict:
    missing = []
    for raw in w.text().splitlines():
        parts = [p.strip() for p in raw.split(" | ")]
        if len(parts) < 4 or parts[1] not in files:
            continue
        if not _found(files[parts[1]], parts[2], parts[3]):
            missing.append(parts[0])
    ok = {"verdict": "ok", "note": ""}
    bad = {"verdict": "problem", "note": f"not found as printed: {', '.join(missing)}"}
    return {"checklist": {"all_20_found": bad if missing else ok, "values_match": bad if missing else ok},
            "findings": [], "verifications": [], "verdict": "fail" if missing else "pass", **COMMON}


# --- the scripted worker -----------------------------------------------------------------------------------------------

def do_task(url: str, people: list[str], job_id: str, files: dict, task_id: str, kind: str, file_id: str | None,
            n: int) -> None:
    refusals = []
    for k in range(len(people)):
        try:
            w = E.Worker(url, people[(n + k) % len(people)], task_id)
            break
        except E.Refused as r:
            refusals.append(str(r))
    else:
        raise AssertionError(f"nobody could claim {kind}: {refusals}")
    if w.took_chain:
        return
    name = files.get(file_id) if file_id else None
    dump = os.environ.get("GUS_DUMP_DIR")
    if dump:
        Path(dump, f"{n:04d}_{kind}{'_' + name if name else ''}.txt").write_text(w.text(), encoding="utf-8")
    if kind == "intake_test":
        words, start, end, currency, units = _facts(name)
        w.submit("pg_submit_intake_check", {
            "file_id": file_id, "kind_seen": words, "entity_seen": "CANNOT_DETERMINE",
            "account_seen": "CANNOT_DETERMINE", "period_seen": {"start_printed": start, "end_printed": end},
            "currency_seen": currency, "units_seen": units, "locator": {"page": 1}, **COMMON})
    elif kind in ("scope", "scope_blind"):
        w.submit("pg_submit_scope", {**(SCOPE if kind == "scope" else SCOPE_BLIND),
                                     "model_self_report": COMMON["model_self_report"], "canaries_seen": []})
    elif kind in ("recipe", "read_b"):
        w.submit("pg_submit_recipe", {**_recipe(name, "a" if kind == "recipe" else "b"), **COMMON})
    elif kind == "recipe_test":
        w.submit("pg_submit_test_findings", {"checklist": E.OK3, "findings": [], "verifications": [],
                                             "verdict": "pass", **COMMON})
    elif kind == "extraction_test":
        w.submit("pg_submit_test_findings", _verifications(w, name))
    elif kind == "diagnose":
        w.submit("pg_submit_diagnosis", {
            "delta_signature_seen": "unexplained", "patch": [],
            "explanation": "The served evidence does not show a reading-rule change that would make the failing "
                           "check pass without changing what the file prints; no rule change is proposed.",
            **COMMON})
    elif kind == "freeze_test":
        w.submit("pg_submit_test_findings", _freeze_check(w, files))
    else:
        w.call("pg_task_release", {"reason": "stuck"})
        raise _Stop(f"no scripted answer for task kind {kind!r} yet (inputs: {list(w.inputs)})")


class _Stop(Exception):
    pass


# --- the job -------------------------------------------------------------------------------------------------------------

def _client() -> None:
    with connect() as conn:
        conn.execute("""INSERT INTO clients (id, code, name, country, industry_group, currency, fy_start_month, locale,
                                             is_synthetic, created_by)
                        VALUES (%s, 'C-GUS-SYN', 'Harbor & Pine Provisions LLC (synthetic)', 'US', 'consumer', 'USD',
                                1, %s::jsonb, true, %s)
                        ON CONFLICT (id) DO UPDATE SET locale = excluded.locale""",
                     (CLIENT_ID, json.dumps(LOCALE), mock.ADMIN_ID))


def _fresh_formats() -> None:
    import hashlib

    from pg.intake.fingerprint import layout_fingerprint
    from pg.parsers import inventory_a
    fps = set()
    for p in _sources():
        data = p.read_bytes()
        fps.add(layout_fingerprint(inventory_a(data, p.suffix[1:], hashlib.sha256(data).hexdigest())))
    with connect() as conn:
        conn.execute("UPDATE recipes SET status = 'retired' WHERE format_fingerprint = ANY(%s)", (list(fps),))
        conn.execute("UPDATE recipe_templates SET status = 'retired' WHERE format_fingerprint = ANY(%s)", (list(fps),))


@pytest.fixture()
def job(database, mcp_url, tmp_path, monkeypatch):
    data_dir = os.environ.get("GUS_DATA_DIR") or str(tmp_path / "data")
    monkeypatch.setenv("TIVOR_DATA_DIR", data_dir)
    _client()
    _fresh_formats()
    with connect() as conn:
        people = [_new_analyst(conn, member_of=CLIENT_ID) for _ in range(4)]
        conn.execute("""INSERT INTO client_members (client_id, user_id, added_by)
                        SELECT %s, id, %s FROM users WHERE email = %s ON CONFLICT DO NOTHING""",
                     (CLIENT_ID, mock.ADMIN_ID, OWNER))
        job_id = str(conn.execute(
            """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status,
                                 settings_snapshot, files_complete_at, clock_started_at)
               VALUES (%s, %s, %s, %s, %s, 'claude', 'running', '{}', now(), now()) RETURNING id""",
            (CLIENT_ID, f"GUS-{uuid.uuid4().hex[:8]}", mock.ANALYST_ID, mock.REVIEWER_ID, PROBLEM)).fetchone()[0])
        engine.start_job(conn, job_id)
    files = {add_file(job_id, str(p))[0]: p.name for p in _sources()}
    E.JOB_FILES.clear()
    E.JOB_FILES.update(files)
    E.JOB_JOB[:] = [job_id]
    print(f"\nG-US job {job_id}, {len(files)} files, data in {data_dir}")
    yield job_id, files, people
    if os.environ.get("GUS_KEEP") == "1":
        return
    with connect() as conn:
        conn.execute("""UPDATE tasks SET status = 'cancelled' WHERE status IN ('queued', 'claimed')
                          AND job_id IN (SELECT id FROM jobs WHERE code LIKE 'GUS-%')""")
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE code LIKE 'GUS-%' AND status <> 'cancelled'")


def _label_files(url: str, job_id: str, files: dict, steps: dict) -> bool:
    """Code's title rules do not name these files, so step 1 asks the job owner what each is (04 step 1)."""
    from services.orchestrator import intake_confirm

    acted = False
    for file_id, name in files.items():
        state = steps.get(f"1/{file_id[:8]}", ("",))[0]
        _, kind = _plan_of(name)
        if state not in ("escalated", "waiting_person") or kind is None or intake_confirm.confirmed(job_id, file_id):
            continue
        E._confirm(url, "pg_intake_confirm_prepare", {"file_id": file_id, "label": {"kind": kind}})
        acted = True
    return acted


REGISTER = "qb_sales_register_Jan2023-Mar2026.xlsx"


def _planted_register(url: str, job_id: str, files: dict) -> bool:
    """The sales register carries two planted errors (traps.json: a stray value inside Total 2024 and TOTAL, and
    invoice 3201 printed twice), so step 3 is right to stop on it. When the gate failed exactly the footing and the
    number sequence, and the full findings (the gate's notes are cut at 300 characters, so they are read again from
    the file with the same plan) are exactly the two in the answer key, the job owner marks the file "couldn't verify"
    (owner, 2026-12-01; CLAUDE.md §9.2 item 55): its records stay out of the locked numbers and it is listed for
    sign-off. Any other finding still stops the test."""
    import hashlib

    from pg.checks import layer_a
    from pg.parsers import inventory_a, read_a
    from pg.recipes import with_extensions

    key = json.loads((SET / "key.json").read_text(encoding="utf-8"))["files"][REGISTER]
    fid = next((f for f, n in files.items() if n == REGISTER), None)
    with connect() as conn:
        row = conn.execute(
            """SELECT e.id::text, g.checks FROM escalations e JOIN job_steps s ON s.id = e.job_step_id
               JOIN LATERAL (SELECT checks FROM gate_results WHERE job_step_id = s.id ORDER BY attempt DESC LIMIT 1) g
                 ON true
               WHERE e.job_id = %s AND s.file_id = %s AND s.step_no = 3 AND e.closed_at IS NULL""",
            (job_id, fid)).fetchone() if fid else None
    if row is None:
        return False
    esc, checks = row
    if {c["check_id"] for c in checks if not c.get("pass")} != {"tie_out:A-03", "tie_out:A-04"}:
        return False
    data = (SET / REGISTER).read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    sent = _recipe(REGISTER, "a")                     # the plan as the scripted worker submitted it
    plan = with_extensions(sent["recipe"], sent.get("recipe_extensions", {}))
    inv = inventory_a(data, "xlsx", sha, plan)
    ext = read_a(inv, plan, {"job_id": job_id, "file_id": fid, "file_sha256": sha, "doc": REGISTER, "format": "xlsx",
                             "currency": "USD", "locale": LOCALE})
    found = {c["check_id"]: c["evidence"] for c in layer_a.run(ext, inv)["checks"] if c["passed"] is False}
    footing = found.get("A-03", {}).get("problems", [])
    planted = (set(found) == {"A-03", "A-04"}
               and [(p["total"].split(",")[0], p["difference"], p.get("flag")) for p in footing]
               == [("Total 2024", key["stray_value"], "stray_value_in_total"),
                   ("TOTAL", key["stray_value"], "stray_value_in_total")]
               and list(found["A-04"]["duplicates"]) == [key["duplicate_invoice"]])
    if not planted:
        return False
    r = E._confirm(url, "pg_escalation_decide_prepare",
                   {"escalation_id": esc, "choice": "mark_unproven",
                    "reason": "Both planted errors were found: a value that is not an invoice is inside the year and "
                              "grand totals, and one invoice is printed twice. The printed totals cannot be proven."})
    assert r.structured_content["status"] == "confirmed", r
    return True


def _stop_report(url: str, job_id: str, files: dict, steps: dict, why: str) -> str:
    lines = [f"the job stopped: {why}", "steps not passed:"]
    for k, (st, attempt, note) in steps.items():
        if st not in ("passed", "skipped"):
            fid = k.split("/")[1] if "/" in k else None
            name = next((n for f, n in files.items() if fid and f.startswith(fid)), "")
            lines.append(f"  {k} {name}: {st} (try {attempt}) {note or ''}")
    with connect() as conn:
        for fid, reason, choices, key in conn.execute(
                """SELECT s.file_id::text, e.reason, e.choices, e.evidence_key FROM escalations e
                   JOIN job_steps s ON s.id = e.job_step_id WHERE e.job_id = %s AND e.closed_at IS NULL""",
                (job_id,)).fetchall():
            lines.append(f"  escalation: {files.get(fid, fid)}: {reason}, choices {choices}, evidence {key}")
    gate = _call(url, OWNER, "pg_gate_status", {"job_id": job_id})
    lines.append("gate status: " + (gate.content[0].text[:6000] if gate.content else ""))
    return "\n".join(lines) + E._gate_now(job_id)


def test_g_us_job_runs_from_step_0(mcp_url: str, job) -> None:
    job_id, files, people = job
    done: list[str] = []
    for _ in range(400):
        E._tick(job_id)
        steps = E._steps(job_id)
        if steps.get("15", ("",))[0] == "passed":
            return
        tasks = E._queued(job_id)
        if tasks:
            for task_id, kind, file_id in tasks:
                try:
                    do_task(mcp_url, people, job_id, files, task_id, kind, file_id, len(done))
                except _Stop as s:
                    pytest.fail(_stop_report(mcp_url, job_id, files, E._steps(job_id), str(s)), pytrace=False)
                done.append(kind)
            continue
        if not (_label_files(mcp_url, job_id, files, steps) or _planted_register(mcp_url, job_id, files)
                or E.person(mcp_url, job_id, steps)):
            pytest.fail(_stop_report(mcp_url, job_id, files, steps, f"nothing left to do after {len(done)} tasks"),
                        pytrace=False)
    pytest.fail("the job did not settle in 400 rounds")
