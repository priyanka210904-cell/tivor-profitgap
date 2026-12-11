"""A test-only rehearsal job on public data: Crown Crafts' FY2022-FY2024 statements (SEC filings, one CSV, one row
per line and period; development-and-testing/testdata/us/corpus, source note in testdata/us/notes_crown.md) through
the real job engine, with every AI task done by a scripted worker through the real MCP server (no AI). Nothing is
marked passed by the test: each step passes only through its own gate.

The client is a test client (`is_synthetic`, public figures only; S6), US, fiscal year from April, ending on the
Sunday nearest 31 March (`clients.fy_week_end`, migration 0029): the statements print 3 Apr 2022, 2 Apr 2023 and
31 Mar 2024 as year ends.

The scripted answers come from sources independent of the code being tested:

- intake: the first and last dates printed in the file (read by hand into FACTS);
- scope: written for this problem statement (areas M1 and M2);
- reading plans: the hand-written plans fixtures/recipes/crown_fs_csv.json (A) and crown_fs_csv_b.json (B, written
  separately, with different row tests and column finders);
- the step-5 tester: what the original CSV prints at each spot it is shown (Python's own CSV reader);
- the step-6 tester: each sampled record looked up in the original CSV;
- the step-8 check: pg_verify's blind recompute.

The file holds no sales register, so sales invoiced (the one figure every job needs, 04 §10.2) cannot be measured:
the job owner goes ahead without it when step 8 asks, as a person may (recorded, listed for sign-off).
"""

from __future__ import annotations

import csv
import json
import uuid
from decimal import Decimal, InvalidOperation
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

CSV_PATH = ROOT / "development-and-testing" / "testdata" / "us" / "corpus" / "crown_crafts_FY2022-FY2024_statements.csv"
RECIPES = ROOT / "development-and-testing" / "tests" / "fixtures" / "recipes"
CLIENT_ID = "00000000-0000-4000-8000-0000000000c7"
OWNER = E.OWNER
COMMON = E.COMMON
ROWS = list(csv.reader(CSV_PATH.read_text(encoding="utf-8").splitlines()))

# What a person sees at the top and bottom of the file: statements for three fiscal years, the first starting
# 29 Mar 2021 (cash flow period_start) and the last ending 31 Mar 2024.
FACTS = ("Financial statements", "2021-03-29", "2024-03-31")

SCOPE = {
    "areas": [
        {"area_id": "M1", "fit": "strong",
         "can_answer": "The problem statement says profit has fallen while sales held up. The statements print net "
                       "sales, gross profit, operating income and net income for each year, so this area can show "
                       "where the margin went between the years.",
         "cannot_answer": "Without a sales register or cost ledger, which products or customers lose margin cannot "
                          "be determined (CANNOT_DETERMINE: sales by product and customer, cost of goods by line)."},
        {"area_id": "M2", "fit": "strong",
         "can_answer": "The problem statement says cash is low at the year end. The cash flow statements print cash "
                       "from operations, investing and financing and the cash at each year end, so this area can "
                       "show where the cash went.",
         "cannot_answer": "Without bank statements or ageing reports, the timing of collections and payments inside "
                          "a year cannot be determined (CANNOT_DETERMINE: bank statements, receivables ageing)."},
    ],
    "basis": "Based on the problem slice and the file list slice (one financial statements file).",
    "documents_that_would_help": ["Sales register by product and by customer", "Receivables ageing report",
                                  "Bank statements for the same years", "The same statements as PDF"],
    "notes": {"injection_suspect": "no", "text": "No crisis signal in the problem statement."},
    "problem_sentence": "The business keeps its sales but its profit has fallen and cash is low at the year end, and "
                        "it wants to understand why.",
}
SCOPE_BLIND = {**SCOPE, "basis": "Based on the problem slice only."}


GROSS_ROW = {"a": {"all": [{"label_regex": "^Property, plant and equipment - gross$"},
                           {"statement_regex": "^balance_sheet$"}]},
             "b": {"row_text_regex": '^balance_sheet,\\"?Property, plant and equipment - gross\\"?,'}}


def _recipe(reader: str) -> dict:
    """The plan as submitted. pg_submit_recipe takes at most 20 control rows (schemas/ai/recipe.v1.json); the full
    plans have 22, so two are left out here: diluted shares (not money) and the gross property subtotal, whose row
    is then not a record (net property, plant and equipment still foots against its own lines). 54 printed totals
    foot instead of 60."""
    plan = json.loads((RECIPES / f"crown_fs_csv{'_b' if reader == 'b' else ''}.json").read_text(encoding="utf-8"))
    plan["control_rows"] = [c for c in plan["control_rows"] if c["name"] not in ("diluted_shares", "ppe_gross")]
    plan["row_classes"] = [{"class": "not_a_record", "when": GROSS_ROW[reader]}, *plan["row_classes"]]
    return plan


def _printed(line: int, field: int) -> str:
    return ROWS[line - 1][field - 1] if line <= len(ROWS) and field <= len(ROWS[line - 1]) else ""


def _agrees(printed: str, value: str, line: int) -> bool:
    """A careful person's comparison. Amounts print in thousands except the per-share lines (the unit column)."""
    text = printed.strip()
    if text == value:
        return True
    try:
        p, v = Decimal(text.replace(",", "")), Decimal(value)
    except InvalidOperation:
        return False
    unit = ROWS[line - 1][6] if len(ROWS[line - 1]) > 6 else ""
    return p == v or ("thousands" in unit and p * 1000 == v)


def _verifications(w) -> dict:
    import re

    import os
    if os.environ.get("CROWN_DUMP"):
        Path(os.environ["CROWN_DUMP"]).write_text(w.text(), encoding="utf-8")
    out = []
    for raw in w.text().splitlines():
        parts = [p.strip() for p in raw.split(" | ")]
        if len(parts) != 4 or not re.fullmatch(r"(R-\d+|controls)\..+", parts[0]):
            continue
        vid, cid, value = parts[0], parts[1], parts[3]
        record_id, field = vid.rsplit(".", 1)
        m = re.fullmatch(r"line (\d+), field (\d+)", parts[2])
        if not m:
            out.append({"inventory_id": cid, "record_id": record_id, "field": field, "locator": {"kind": "csv"},
                        "printed_value_seen": "", "agrees": "cannot_see"})
            continue
        line, fld = int(m.group(1)), int(m.group(2))
        seen = _printed(line, fld)
        out.append({"inventory_id": cid, "record_id": record_id, "field": field,
                    "locator": {"kind": "csv", "line": line, "field": fld},
                    "printed_value_seen": seen, "agrees": "yes" if _agrees(seen, value, line) else "no"})
    assert out, "the step-5 tester was shown no values to check"
    return {"checklist": E.OK5, "findings": [], "verifications": out, "verdict": "pass", **COMMON}


def _found(date: str, amount: str, statement: str) -> bool:
    """Is a line of that statement printed with this amount and, when the record has one, this date? A balance-sheet
    line is dated only by its period_end column, which the plan reads as the period, so step 6 shows it with no
    date ("-"): a person then finds it by its statement and amount."""
    try:
        want = abs(Decimal(amount.replace(",", "")))
    except InvalidOperation:
        return False
    for row in ROWS[1:]:
        if row[0] != statement or date not in ("-", "", row[2], row[3]):
            continue
        try:
            p = abs(Decimal(row[5]))
        except InvalidOperation:
            continue
        if p == want or p * 1000 == want:
            return True
    return False


def _freeze_check(w, files: dict) -> dict:
    missing = []
    for raw in w.text().splitlines():
        parts = [p.strip() for p in raw.split(" | ")]
        if len(parts) != 5 or parts[1] not in files:
            continue
        if not _found(parts[2], parts[3], parts[4]):
            missing.append(parts[0])
    ok = {"verdict": "ok", "note": ""}
    bad = {"verdict": "problem", "note": f"not found as printed: {', '.join(missing)}"}
    return {"checklist": {"all_20_found": bad if missing else ok, "values_match": bad if missing else ok},
            "findings": [], "verifications": [], "verdict": "fail" if missing else "pass", **COMMON}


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
    import os
    if os.environ.get("CROWN_DUMP_DIR"):
        Path(os.environ["CROWN_DUMP_DIR"], f"{n:03d}_{kind}.txt").write_text(w.text(), encoding="utf-8")
    if kind == "intake_test":
        words, start, end = FACTS
        w.submit("pg_submit_intake_check", {
            "file_id": file_id, "kind_seen": words, "entity_seen": "CANNOT_DETERMINE",
            "account_seen": "CANNOT_DETERMINE", "period_seen": {"start_printed": start, "end_printed": end},
            "currency_seen": "USD", "units_seen": "thousands", "locator": {"page": 1}, **COMMON})
    elif kind in ("scope", "scope_blind"):
        w.submit("pg_submit_scope", {**(SCOPE if kind == "scope" else SCOPE_BLIND),
                                     "model_self_report": COMMON["model_self_report"], "canaries_seen": []})
    elif kind == "recipe":
        core, ext = split_extensions(_recipe("a"))
        w.submit("pg_submit_recipe", {"recipe": core, "recipe_extensions": ext, **COMMON})
    elif kind == "read_b":
        core, ext = split_extensions(_recipe("b"))
        w.submit("pg_submit_recipe", {"recipe": core, "recipe_extensions": ext, **COMMON})
    elif kind == "recipe_test":
        w.submit("pg_submit_test_findings", {"checklist": E.OK3, "findings": [], "verifications": [],
                                             "verdict": "pass", **COMMON})
    elif kind == "extraction_test":
        w.submit("pg_submit_test_findings", _verifications(w))
    elif kind == "freeze_test":
        w.submit("pg_submit_test_findings", _freeze_check(w, files))
    elif kind == "label_test":
        w.submit("pg_submit_test_findings", {
            "findings": [], "verifications": [], "verdict": "pass",
            "checklist": {"sample_correct": {"verdict": "ok", "note": "fits"},
                          "sensitive_classes": {"verdict": "ok", "note": "none"}}, **COMMON})
    elif kind == "compute_test":
        text = w.text()
        wanted = json.loads(text[text.index("{"): text.rindex("}") + 1])["metrics_to_recompute"]
        recs = []
        for m in wanted:
            q = w.call("pg_verify", {"job_id": job_id, "query": {"fn": "recompute", "args": m}})
            assert not q.is_error, q.content[0].text
            recs.append({**m, "query_ids": [q.structured_content["query_id"]], "matches_definition": "yes",
                         "note": "fits"})
        w.submit("pg_submit_recompute", {"recomputations": recs, **COMMON})
    else:
        raise AssertionError(f"no scripted answer for task kind {kind!r} yet; inputs: {list(w.inputs)}")


# --- the job ---------------------------------------------------------------------------------------------------------

def _client() -> None:
    with connect() as conn:
        conn.execute("""INSERT INTO clients (id, code, name, country, industry_group, currency, fy_start_month,
                                             fy_week_end, locale, is_synthetic, created_by)
                        VALUES (%s, 'C-CROWN-PUBLIC', 'Crown Crafts, Inc. (public SEC filings; test only)', 'US',
                                'wholesale', 'USD', 4, 'sunday', %s::jsonb, true, %s)
                        ON CONFLICT (id) DO UPDATE SET fy_week_end = excluded.fy_week_end""",
                     (CLIENT_ID, json.dumps({"country": "US", "decimal": ".", "grouping": "3-3", "date_order": "MDY",
                                             "fy_start": "04-01"}), mock.ADMIN_ID))


def _fresh_formats() -> None:
    import hashlib

    from pg.intake.fingerprint import layout_fingerprint
    from pg.parsers import inventory_a
    data = CSV_PATH.read_bytes()
    fp = layout_fingerprint(inventory_a(data, "csv", hashlib.sha256(data).hexdigest()))
    with connect() as conn:
        conn.execute("UPDATE recipes SET status = 'retired' WHERE format_fingerprint = %s", (fp,))
        conn.execute("UPDATE recipe_templates SET status = 'retired' WHERE format_fingerprint = %s", (fp,))


@pytest.fixture()
def job(database, mcp_url, tmp_path, monkeypatch):
    monkeypatch.setenv("TIVOR_DATA_DIR", str(tmp_path / "data"))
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
            (CLIENT_ID, f"CROWN-{uuid.uuid4().hex[:8]}", mock.ANALYST_ID, mock.REVIEWER_ID,
             "Our sales held up but profit fell and there is little cash at the year end. Why?")).fetchone()[0])
        engine.start_job(conn, job_id)
    file_id, _ = add_file(job_id, str(CSV_PATH))
    files = {file_id: "statements"}
    E.JOB_FILES.clear()
    E.JOB_FILES.update(files)
    E.JOB_JOB[:] = [job_id]
    yield job_id, files, people
    _fresh_formats()
    with connect() as conn:
        conn.execute("""UPDATE tasks SET status = 'cancelled' WHERE status IN ('queued', 'claimed')
                          AND job_id IN (SELECT id FROM jobs WHERE code LIKE 'CROWN-%')""")
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE code LIKE 'CROWN-%' AND status <> 'cancelled'")


def _label_file(url: str, job_id: str, files: dict, steps: dict) -> bool:
    """Code's title rules do not name a statements export, so step 1 asks the job owner what the file is (04 step 1:
    a choice from a list). The owner picks financial statements; the check then runs once more."""
    from services.orchestrator import intake_confirm

    acted = False
    for file_id in files:
        state = steps.get(f"1/{file_id[:8]}", ("",))[0]
        if state not in ("escalated", "waiting_person") or intake_confirm.confirmed(job_id, file_id):
            continue
        E._confirm(url, "pg_intake_confirm_prepare",
                   {"file_id": file_id, "label": {"kind": "financial_statements"}})
        acted = True
    return acted


def _run(url: str, job_id: str, files: dict, people: list[str], until: str) -> dict:
    done: list[str] = []
    for _ in range(80):
        E._tick(job_id)
        steps = E._steps(job_id)
        if steps.get(until, ("",))[0] == "passed":
            return steps
        tasks = E._queued(job_id)
        if tasks:
            for task_id, kind, file_id in tasks:
                do_task(url, people, job_id, files, task_id, kind, file_id, len(done))
                done.append(kind)
            continue
        if not (_label_file(url, job_id, files, steps) or E.person(url, job_id, steps)):
            pytest.fail(f"the job stopped before step {until}:\n"
                        + "\n".join(f"  {k}: {v}" for k, v in steps.items()) + E._gate_now(job_id))
    pytest.fail("the job did not settle")


def test_crown_runs_from_step_0_to_step_8(mcp_url: str, job) -> None:
    job_id, files, people = job
    steps = _run(mcp_url, job_id, files, people, "8")
    assert all(steps[k][0] in ("passed", "skipped") for k in steps if k.split("/")[0] in
               ("0", "1", "2", "3", "4", "5", "6", "7", "8")), steps
