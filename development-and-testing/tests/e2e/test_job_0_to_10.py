"""One synthetic job through steps 0 to 10 in the real job engine, with every AI task done by a scripted worker
through the real MCP server (no AI; 08 Phase 3 part F "scripted whole jobs"; 06 §2.2 e2e).

The job is the Indian synthetic sample (development-and-testing/testdata/sample_in: a bank book, two party ledgers
and a sales register as CSV; S6 synthetic only). Nothing is skipped by the test: the files are uploaded, the engine
runs every registered step, and each queued task is claimed in its own fresh work session, its inputs fetched and
its answer submitted. The scripted answers come from sources independent of the code being tested:

- intake: the first and last dates printed in each file (read by hand into FACTS below);
- scope: the recorded demo answers (development-and-testing/tests/fixtures/replay/demo);
- reading plans: the hand-written recipes in development-and-testing/tests/fixtures/recipes/sample_in_*.json
  (recipe A for reader A, recipe B, written separately, for reader B);
- the step-5 tester: what is printed at each spot it is shown (the original cell, by line and field);
- label votes and the person's label answers: the sample generator's answer key (key.json), over the lines no
  hard rule settles;
- the step-8 check: pg_verify's blind recompute;
- step 10's blind analysis and analysis: a fixed reading of the problem, built only from what the tasks serve (the
  figure and table catalogue, the Not received line, the must-answer list); every figure is a placeholder.

People's decisions (confirming the scope and the reading plans, answering questions) are made by the job owner
through the confirm forms, as a person does in Claude Code; the reviewer (not the job owner) releases the locked
model for analysis when the analysis gate asks for it. The test fails with the engine's own status of every
step when the job stops anywhere before step 10 has passed.
"""

from __future__ import annotations

import copy
import csv
import os
import json
import re
import uuid
from decimal import Decimal, InvalidOperation
from pathlib import Path

import mcp.types as types
import pytest

from pg.core.registry import ROOT
from pg.db.connect import connect
from pg.labels.submit import served_items
from pg.recipes import split_extensions
from pg.storage import get_bytes
from services.api import mock
from services.mcp.dev_tokens import mint_dev_token
from services.orchestrator import engine
from services.orchestrator.queue.dev import add_file
from services.orchestrator.steps_registry import STEP_DEFS
from tests.conftest import session_call
from tests.e2e.mcp_client import fixtures
from tests.fixtures.client_facts import add_facts
from tests.mcp.test_queue import _call, _new_analyst, _session

SAMPLE = ROOT / "development-and-testing" / "testdata" / "sample_in"
RECIPES = ROOT / "development-and-testing" / "tests" / "fixtures" / "recipes"
KEY = json.loads((SAMPLE / "key.json").read_text(encoding="utf-8"))
OWNER = "analyst@tivor.local"
COMMON = {"basis": "The served inputs only.", "model_self_report": "scripted (no AI)", "canaries_seen": []}
DEMO = fixtures("demo")

# What a person sees on the first and last page images of each file (read by hand from the files).
FACTS = {
    "bank_book": ("Bank book", "01-04-2023", "28-06-2026"),
    "ledger_packing_credit": ("Account ledger", "10-05-2023", "10-05-2026"),
    "ledger_sai_agro_industries": ("Account ledger", "15-06-2023", "25-06-2026"),
    "sales_register": ("Sales register", "06-04-2023", "17-06-2026"),
    "export_sales_register": ("Sales register", "04-04-2023", "23-06-2026"),     # the customers add-on (F6)
}
# Files a test adds to the job besides the sample's own (test_job_10_to_14.py adds the customers add-on).
EXTRA_SOURCES: list[Path] = []


def _sources() -> list[Path]:
    """The job's files: the sample's CSVs plus any add-on a test asked for."""
    return sorted((SAMPLE / "source").glob("*.csv")) + list(EXTRA_SOURCES)


def _stem(path: Path) -> str:
    return next(k for k in FACTS if path.name.startswith(k))


def _source(stem: str) -> Path:
    return next(p for p in _sources() if _stem(p) == stem)
OK3 = {k: {"verdict": "ok", "note": ""} for k in
       ("date_format", "sign", "scale", "totals", "informational_tables", "not_records", "coverage")}
OK5 = {k: {"verdict": "ok", "note": ""} for k in
       ("dates", "scale", "direction", "fake_records", "missing_records", "swaps", "text", "values_verified")}


# The side each ledger's balance is printed on: the column (Debit or Credit) of its Opening and Closing Balance rows,
# as a person reads it in the file. One plan per file, so each names its own side (the shared fixture says Dr).
LEDGER_SIDE = {"bank_book": "Dr", "ledger_packing_credit": "Cr", "ledger_sai_agro_industries": "Cr"}


def _recipe(kind: str, reader: str, stem: str | None = None) -> dict:
    """The pg_submit_recipe input for a stored plan: the recipe.v1 part and its recipe_extensions, as an AI sends it."""
    name = ("sample_in_export_sales" if stem == "export_sales_register" else
            "sample_in_sales" if kind == "sales_register" else "sample_in_ledger")
    plan = json.loads((RECIPES / f"{name}{'_b' if reader == 'b' else ''}.json").read_text(encoding="utf-8"))
    if kind == "account_ledger":
        plan["constants"]["balance_side_positive"] = LEDGER_SIDE[stem]
    core, ext = split_extensions(plan)
    return {"recipe": core, **({"recipe_extensions": ext} if ext else {})}


# --- the job ---------------------------------------------------------------------------------------------------------

def _client_in() -> None:
    c = mock.CLIENTS[mock.CLIENT_IN_ID]
    with connect() as conn:
        conn.execute("""INSERT INTO clients (id, code, name, country, industry_group, currency, fy_start_month, locale,
                                             is_synthetic, created_by)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, true, %s)
                        ON CONFLICT (id) DO UPDATE SET locale = excluded.locale""",
                     (c["id"], c["code"], c["name"], c["country"], c["industry_group"], c["currency"],
                      c["fy_start_month"], json.dumps({"decimal": ".", "grouping": "2-2-3", "date_order": "DMY"}),
                      mock.ADMIN_ID))


def _fresh_formats() -> None:
    """Each run starts with the sample's formats new (no confirmed plan, no template): retired, never deleted."""
    import hashlib

    from pg.intake.fingerprint import layout_fingerprint
    from pg.parsers import inventory_a
    fps = set()
    for p in _sources():
        data = p.read_bytes()
        fps.add(layout_fingerprint(inventory_a(data, "csv", hashlib.sha256(data).hexdigest())))
    with connect() as conn:
        conn.execute("UPDATE recipes SET status = 'retired' WHERE format_fingerprint = ANY(%s)", (list(fps),))
        conn.execute("UPDATE recipe_templates SET status = 'retired' WHERE format_fingerprint = ANY(%s)", (list(fps),))


def _resumed_files(job_id: str) -> dict[str, str]:
    """{file id: sample stem} of a kept job's files, matched by their bytes (dev-only resume)."""
    import hashlib

    by_sha = {hashlib.sha256(p.read_bytes()).digest(): _stem(p) for p in _sources()}
    with connect() as conn:
        rows = conn.execute("SELECT id::text, sha256 FROM files WHERE job_id = %s", (job_id,)).fetchall()
    return {fid: by_sha[bytes(sha)] for fid, sha in rows if bytes(sha) in by_sha}


@pytest.fixture()
def job(tmp_path, monkeypatch):
    """A fresh job of the Indian sample. Dev only (never in CI): E2E_KEEP=1 keeps the job and its data folder
    (E2E_DATA_DIR) when the test ends; E2E_RESUME_JOB=<job id> carries on with that kept job, so a long run need not
    start again from step 0 while scripted answers are being written. The official result is always a fresh job."""
    keep, resume = os.environ.get("E2E_KEEP") == "1", os.environ.get("E2E_RESUME_JOB")
    data_dir = os.environ.get("E2E_DATA_DIR") if (keep or resume) else None
    assert not (keep or resume) or data_dir, "E2E_KEEP and E2E_RESUME_JOB need E2E_DATA_DIR (the kept data folder)"
    monkeypatch.setenv("TIVOR_DATA_DIR", data_dir or str(tmp_path / "data"))
    _client_in()
    if resume:
        with connect() as conn:
            # the people who already worked on the job come back (a writer chain's sections go to its owner only),
            # signalled present again, plus four new ones
            prior = [r[0] for r in conn.execute(
                """SELECT u.email FROM users u JOIN leases l ON l.user_id = u.id JOIN tasks t ON t.id = l.task_id
                   WHERE t.job_id = %s AND u.email LIKE 't-%%@tivor.local'
                   GROUP BY u.email ORDER BY max(l.claimed_at) DESC""", (resume,)).fetchall()]
            conn.execute("""UPDATE presence SET last_human_signal_at = now()
                            WHERE user_id IN (SELECT id FROM users WHERE email = ANY(%s))""", (prior,))
            people = prior + [_new_analyst(conn, member_of=mock.CLIENT_IN_ID) for _ in range(4)]
        files = _resumed_files(resume)
        JOB_FILES.clear()
        JOB_FILES.update(files)
        JOB_JOB[:] = [resume]
        yield resume, files, people
        return
    _fresh_formats()
    with connect() as conn:
        people = [_new_analyst(conn, member_of=mock.CLIENT_IN_ID) for _ in range(4)]
        conn.execute("""INSERT INTO client_members (client_id, user_id, added_by)
                        SELECT %s, id, %s FROM users WHERE email = %s ON CONFLICT DO NOTHING""",
                     (mock.CLIENT_IN_ID, mock.ADMIN_ID, OWNER))
        job_id = str(conn.execute(
            """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status,
                                 settings_snapshot, files_complete_at, clock_started_at)
               VALUES (%s, %s, %s, %s, %s, 'claude', 'running', '{}', now(), now()) RETURNING id""",
            (mock.CLIENT_IN_ID, f"E2E-{uuid.uuid4().hex[:8]}", mock.ANALYST_ID, mock.REVIEWER_ID,
             "We sell a lot of spices but there is no cash at the end of the year. (synthetic)")).fetchone()[0])
        engine.start_job(conn, job_id)
        # the client's fact file, as the team recorded it (a related party, the lenders, the account classes)
        add_facts(conn, mock.CLIENT_IN_ID, json.loads((SAMPLE / "facts.json").read_text(encoding="utf-8")),
                  mock.ANALYST_ID)
    files = {}
    for p in _sources():
        files[add_file(job_id, str(p))[0]] = _stem(p)
    JOB_FILES.clear()
    JOB_FILES.update(files)
    JOB_JOB[:] = [job_id]
    yield job_id, files, people
    if keep:
        print(f"\nE2E_KEEP: job {job_id} kept in {data_dir}")
        return
    _fresh_formats()
    with connect() as conn:
        conn.execute("""UPDATE tasks SET status = 'cancelled' WHERE status IN ('queued', 'claimed')
                          AND job_id IN (SELECT id FROM jobs WHERE code LIKE 'E2E-%')""")
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE code LIKE 'E2E-%' AND status <> 'cancelled'")


# --- the engine and the queue ----------------------------------------------------------------------------------------

def _tick(job_id: str) -> None:
    from services.orchestrator.queue.leases import expire_leases

    with connect() as conn:                  # as the driver does each cycle (drive.py 2): holds past expiry end
        expire_leases(conn)
    for _ in range(60):
        with connect() as conn:
            if not engine.tick(conn, job_id, STEP_DEFS):
                return


def _steps(job_id: str) -> dict[str, tuple]:
    with connect() as conn:
        rows = conn.execute("""SELECT step_no, sub_step, file_id::text, status::text, attempt, escalation_note
                               FROM job_steps WHERE job_id = %s ORDER BY step_no, sub_step NULLS FIRST, file_id""",
                            (job_id,)).fetchall()
    return {f"{n}{s or ''}" + (f"/{f[:8]}" if f else ""): (st, a, note) for n, s, f, st, a, note in rows}


def _queued(job_id: str) -> list[tuple[str, str, str | None]]:
    with connect() as conn:
        return conn.execute("""SELECT t.id::text, t.kind, s.file_id::text FROM tasks t
                               JOIN job_steps s ON s.id = t.job_step_id
                               WHERE t.job_id = %s AND t.status = 'queued' ORDER BY t.priority DESC, t.created_at""",
                            (job_id,)).fetchall()


def _accept_form():
    async def yes(context, params):
        return types.ElicitResult(action="accept", content={"confirm": True})
    return yes


def _confirm(url: str, tool: str, args: dict):
    r = session_call(url, lambda s: s.call_tool(tool, args), mint_dev_token(OWNER, "claude-code-dev"),
                     elicitation_callback=_accept_form())
    assert not r.is_error, r
    return r


class Refused(Exception):
    """The server would not give this person the task (another person first, same person did the work, ...)."""


class Worker:
    """One task in one fresh work session: claim, read the brief, fetch every input, submit."""

    def __init__(self, url: str, email: str, task_id: str):
        self.url, self.email, self.task_id = url, email, task_id
        self.ws = _session(url, email)
        claim = _call(url, email, "pg_task_claim", {"session_id": self.ws, "task_id": task_id})
        if claim.is_error:
            raise Refused(json.loads(claim.content[0].text)["error"]["reason"])
        self.inputs: dict[str, str] = {}
        # Claiming a writer chain's parent makes this person the chain owner and closes the parent at once; the
        # answer says to stop (claim.CHAIN_TAKEN): the sections come later, each in a fresh chat.
        self.took_chain = (claim.structured_content or {}).get("next", "").startswith("You now write this job's")
        if self.took_chain:
            return
        brief = _call(url, email, "pg_task_brief", {"task_id": task_id, "session_id": self.ws})
        assert not brief.is_error, brief.content[0].text
        for ref in brief.structured_content["inputs"]:
            self.inputs[f"{ref['kind']}:{ref['route']}:{ref['slice_id']}"] = self._whole(ref)

    def _whole(self, ref: dict) -> str | None:
        """Every page of one input, as a reader follows next_page (03 §12.1): one fence around the joined pages
        (each page's fence names the whole slice's sha256, so the pages join back to exactly the slice)."""
        parts, n, head = [], 1, None
        while n:
            page = _call(self.url, self.email, "pg_task_inputs", {"task_id": self.task_id, "session_id": self.ws,
                                                                   "slice": ref["slice_id"], "page": n})
            assert not page.is_error, (ref, n, page.content[0].text[:600])
            sc = page.structured_content
            text = sc.get("content")
            if not isinstance(text, str) or not text.startswith("<client_document ") or sc.get("pages", 1) == 1:
                return text
            first, _, rest = text.partition("\n")
            head = head or first
            parts.append(rest.removesuffix("\n</client_document>"))
            n = sc.get("next_page")
        return head + "\n" + "".join(parts) + "\n</client_document>"

    def text(self) -> str:
        return "\n".join(v for v in self.inputs.values() if isinstance(v, str))

    def call(self, tool: str, args: dict):
        return _call(self.url, self.email, tool, {"task_id": self.task_id, "session_id": self.ws, **args})

    def submit(self, tool: str, payload: dict):
        r = self.call(tool, payload)
        if r.is_error:                     # the whole refusal: pytest would cut an assertion's text short
            pytest.fail(f"{tool} refused: {r.content[0].text if r.content else r}", pytrace=False)
        body = r.structured_content or {}
        assert body.get("verdict", "accepted") == "accepted", (tool, body)
        return body


# --- the scripted answers, one per task kind -------------------------------------------------------------------------

def _truth_by_name() -> dict[str, str]:
    """Each name's answer from the answer key, over the lines a vote or a person decides: lines a hard rule of
    labels.yaml settles are left out (a lender's drawdowns are `financing_in` by rule; only its other payments are
    asked, owner answer 5c). The category always comes from the key, never from the rule. A name whose asked lines
    hold more than one category has no single answer and is left out."""
    from pg.labels.names import normalise
    from pg.labels.registry import load_labels
    from pg.labels.step7 import hard_rule

    reg = load_labels()
    facts = json.loads((SAMPLE / "facts.json").read_text(encoding="utf-8"))
    lenders = {normalise(f["value"]["v"], reg) for f in facts if f["kind"] == "routing" and f["subject"] == "lender"}
    related = {normalise(f["value"]["v"], reg) for f in facts if f["kind"] == "related_party"}
    out: dict[str, set] = {}
    for env in sorted((SAMPLE / "proved").glob("*.extraction.json")):
        for r in json.loads(env.read_text(encoding="utf-8"))["records"]:
            if r["record_id"] not in KEY["categories"] or not r.get("party"):
                continue
            line = {"direction": "in" if r.get("debit") else "out", "norm": normalise(r["party"], reg),
                    "description": " ".join(x for x in (r["voucher_type"], r["party"], r["description"]) if x)}
            rule = hard_rule(line, reg, lenders, related)
            if rule is not None and not rule.ask:
                continue
            out.setdefault(r["party"], set()).add(KEY["categories"][r["record_id"]])
    return {name: cats.pop() for name, cats in out.items() if len(cats) == 1}


TRUTH = _truth_by_name()


def _printed(stem: str, line: int, field: int) -> str:
    """What the original file prints at a line and field (Python's own CSV reader: not either engine)."""
    path = _source(stem)
    rows = list(csv.reader(path.read_text(encoding="utf-8").splitlines()))
    return rows[line - 1][field - 1] if line <= len(rows) and field <= len(rows[line - 1]) else ""


def _agrees(printed: str, value: str) -> bool:
    """A careful person's comparison: the date or the amount printed there is the extracted value."""
    text = printed.strip()
    if re.fullmatch(r"\d{2}-\d{2}-\d{4}", text):
        d, m, y = text.split("-")
        return f"{y}-{m}-{d}" == value
    try:
        return Decimal(text.replace(",", "")) == Decimal(value)
    except InvalidOperation:
        return text == value


def _verifications(w: "Worker", stem: str) -> dict:
    """The step-5 tester: for every value it is asked about, what is printed at that spot of the original."""
    out = []
    for line in w.text().splitlines():
        parts = [p.strip() for p in line.split(" | ")]
        if len(parts) != 4 or not re.fullmatch(r"(R-\d+|controls)\..+", parts[0]):
            continue
        vid, cid, value = parts[0], parts[1], parts[3]
        record_id, field = vid.rsplit(".", 1)
        m = re.fullmatch(r"line (\d+), field (\d+)", parts[2])
        if not m:                                     # nothing printed to look at: say so, never guess
            out.append({"inventory_id": cid, "record_id": record_id, "field": field, "locator": {"kind": "csv"},
                        "printed_value_seen": "", "agrees": "cannot_see"})
            continue
        seen = _printed(stem, int(m.group(1)), int(m.group(2)))
        out.append({"inventory_id": cid, "record_id": record_id, "field": field,
                    "locator": {"kind": "csv", "line": int(m.group(1)), "field": int(m.group(2))},
                    "printed_value_seen": seen, "agrees": "yes" if _agrees(seen, value) else "no"})
    assert out, "the step-5 tester was shown no values to check"
    return {"checklist": OK5, "findings": [], "verifications": out, "verdict": "pass", **COMMON}


def _found_in_original(stem: str, date: str, amount: str) -> bool:
    """Is there a line in the original printed with this date and this amount (either sign, any money column)?"""
    path = _source(stem)
    iso = re.fullmatch(r"\d{4}-\d{2}-\d{2}", date)
    want_date = "-".join(reversed(date.split("-"))) if iso else date if date not in ("-", "") else None
    try:
        want = abs(Decimal(amount.replace(",", "")))
    except InvalidOperation:                                  # no amount listed
        want = None
    for row in csv.reader(path.read_text(encoding="utf-8").splitlines()):
        if want_date and want_date not in row:
            continue
        for cell in row:
            try:
                if want is not None and Decimal(cell.replace(",", "")) == want:
                    return True
            except InvalidOperation:
                continue
    return False


def _freeze_check(w: "Worker", files: dict) -> dict:
    """The step-6 tester: each of the 20 sampled records, looked up in its original file."""
    missing = []
    for line in w.text().splitlines():
        parts = [p.strip() for p in line.split(" | ")]
        if len(parts) != 5 or parts[1] not in files:
            continue
        if not _found_in_original(files[parts[1]], parts[2], parts[3]):
            missing.append(parts[0])
    ok = {"verdict": "ok", "note": ""}
    bad = {"verdict": "problem", "note": f"not found as printed: {', '.join(missing)}"}
    return {"checklist": {"all_20_found": bad if missing else ok, "values_match": bad if missing else ok},
            "findings": [], "verifications": [], "verdict": "fail" if missing else "pass", **COMMON}


METRIC_LINE = re.compile(r"^([a-z0-9_]+(?:\[[a-z0-9_]+\])?) \| [a-z_]+ \| (.+)$")
AQ_LINE = re.compile(r"^aq:([a-z0-9_]+) \| ([A-Z0-9]+) \| (mandatory|-) \| ")


def _served_catalogue(inputs: dict) -> tuple[dict[str, list[str]], list[str]]:
    """What the served catalogues list: {metric id: [periods with a figure]} and the mandatory question ids, in the
    order served. A scripted analyst uses only these (as an AI would), never the answer key."""
    metrics, mandatory = {}, []
    for text in inputs.values():
        for line in text.splitlines():
            m = METRIC_LINE.match(line)
            if m and "[" in m.group(2):
                metrics[m.group(1)] = re.findall(r"([A-Z0-9-]+(?:Q\d)?) \[[VDA]\]", m.group(2))
            q = AQ_LINE.match(line)
            if q and q.group(3) == "mandatory":
                mandatory.append(q.group(1))
    return metrics, mandatory


# the branches a careful analyst would open for "little profit and no cash" (problem statement of the sample)
BLIND_BRANCHES = [("Sales billed", "revenue_invoiced"), ("Running costs", "operating_spend"),
                  ("Interest", "interest_cost"), ("Loan repayments", "financing_out"),
                  ("Money to and from the sister company", "related_party_net")]


def _blind_answer(inputs: dict) -> dict:
    metrics, mandatory = _served_catalogue(inputs)
    unknown = [m for _, m in BLIND_BRANCHES if m not in metrics]
    assert not unknown and mandatory, f"the served catalogue lacks {unknown} or the mandatory questions"
    tree = [{"node_id": "b0", "parent": None, "text": "Why the business keeps little profit and no cash",
             "leaf_ref": None}]
    tree += [{"node_id": f"b{i}", "parent": "b0", "text": text, "leaf_ref": f"m:{mid}"}
             for i, (text, mid) in enumerate(BLIND_BRANCHES, start=1)]
    return {"tree": tree,
            "must_answer": [{"leaf_ref": f"aq:{q}", "why": "every owner asks this"} for q in mandatory],
            **COMMON}


def _served_lines(inputs: dict, pattern: str) -> list[str]:
    rx = re.compile(pattern)
    return [m.group(1) for text in inputs.values() for line in text.splitlines() if (m := rx.match(line))]


def _analysis_answer(inputs: dict) -> dict:
    """A careful analyst's answer to the sample's problem, written only from what the task serves: the metric
    catalogue (ids, periods, trust tags), the Not received line, the must-answer list and, when served, the model's
    tables. Figures travel only as placeholders; code fills them."""
    metrics, mandatory = _served_catalogue(inputs)
    tags = {}
    for text in inputs.values():
        for line in text.splitlines():
            m = METRIC_LINE.match(line)
            if m and "[" in m.group(2):
                tags[m.group(1)] = dict(re.findall(r"([A-Z0-9-]+(?:Q\d)?) \[([VDA])\]", m.group(2)))
    years = sorted({p for ps in metrics.values() for p in ps if p.startswith("FY") and "Q" not in p})
    mp, prev = years[-1], years[-2]                       # the latest year with figures, and the one before
    not_received = set(_served_lines(inputs, r"^nr:([a-z_]+) \| "))
    tables = {f"{tid}@{pid}" for text in inputs.values() for line in text.splitlines()
              if (t := re.match(r"^t:([a-z_]+) \| (.+)$", line))
              for tid in [t.group(1)] for pid in re.findall(r"([A-Z0-9-]+) \[[VDA-]\]", t.group(2))}
    must = _served_lines({k: v for k, v in inputs.items() if "Must-answer items" in v}, r"^((?:m|aq):\S+) \| ")
    assert must, "no must-answer list was served"

    def fig(mid: str) -> str:
        assert mp in metrics.get(mid, []), f"{mid} has no figure in {mp} in the served catalogue"
        return f"m:{mid}@{mp}"

    def tag(*mids: str) -> str:
        t = {tags[m][mp] for m in mids}
        return "ASSUMPTION" if "A" in t else "VERIFIED" if t == {"V"} else "DERIVED"

    def finding(fid: str, text: str, mids: tuple, extra: tuple = ()) -> dict:
        return {"finding_id": fid, "claim_template_with_placeholders": text,
                "cites": [fig(m) for m in mids] + list(extra), "tag": tag(*mids) if mids else "VERIFIED"}

    cash_cites = (f"t:sources_uses@{mp}",) if f"sources_uses@{mp}" in tables else ()
    cash_text = (f"Where the cash came from and went is set out in {{{{t:sources_uses@{mp}}}}}; money in was "
                 if cash_cites else "Money in was ")
    findings = [
        finding("F1", f"Sales billed were {{{{{fig('revenue_invoiced')}}}}} and the result after interest was "
                      f"{{{{{fig('after_interest_invoiced')}}}}}.", ("revenue_invoiced", "after_interest_invoiced")),
        finding("F2", cash_text + f"{{{{{fig('money_in')}}}}} and money out was {{{{{fig('money_out')}}}}}.",
                ("money_in", "money_out"), cash_cites),
        finding("F3", f"Interest paid was {{{{{fig('interest_cost')}}}}} and loan repayments were "
                      f"{{{{{fig('financing_out')}}}}}, against new borrowing of {{{{{fig('financing_in')}}}}}.",
                ("interest_cost", "financing_out", "financing_in")),
        finding("F4", f"Customers paid {{{{{fig('customer_collections')}}}}}, the share matched to invoices was "
                      f"{{{{{fig('collections_matched_share')}}}}}, and customers took {{{{{fig('days_receivable')}}}}} "
                      f"to pay.", ("customer_collections", "collections_matched_share", "days_receivable")),
        finding("F5", f"Running costs were {{{{{fig('operating_spend')}}}}}.", ("operating_spend",)),
        finding("F6", f"The net flow with the sister company was {{{{{fig('related_party_net')}}}}}.",
                ("related_party_net",)),
        finding("F7", f"Customer money reached the bank as {{{{{fig('customer_receipts_total')}}}}}.",
                ("customer_receipts_total",)),
    ]
    absent = [f"nr:{i}" for i in ("profit_and_loss", "balance_sheet") if i in not_received]
    assert absent, "the served Not received line names neither a profit and loss nor a balance sheet"
    findings.append(finding("F8", "The files cannot show the profit and loss or the balance sheet.", (), tuple(absent)))
    answers = {"aq_cash_from": ("finding", "F2"), "aq_cash_to": ("finding", "F2"), "aq_debt_funding": ("finding", "F3"),
               "aq_customers_paid": ("finding", "F4"), "aq_export_proceeds": ("finding", "F7"),
               "aq_loan_balance": ("cannot_answer", absent[-1]), "aq_cannot_show": ("finding", "F8")}
    assert set(mandatory) == set(answers), f"mandatory questions served: {mandatory}"
    leaves = [("Sales billed", "revenue_invoiced"), ("Running costs", "operating_spend"),
              ("Interest", "interest_cost"), ("Loan repayments", "financing_out"),
              ("Money to and from the sister company", "related_party_net")]
    tree = [{"node_id": "root", "parent": None, "text": "Why the business keeps little profit and no cash",
             "leaf_ref": None, "metric_gap": "no"}]
    tree += [{"node_id": f"n{i}", "parent": "root", "text": t, "leaf_ref": f"m:{mid}", "metric_gap": "no"}
             for i, (t, mid) in enumerate(leaves, start=1)]
    covered = {f"m:{mid}" for _, mid in leaves} | {f"aq:{q}" for q in answers}
    assert not set(must) - covered, f"must-answer items not covered: {set(must) - covered}"
    spend = fig("operating_spend")
    rec = {"rec_id": "R1", "subject": "action:A1",
           "options": [{"option_key": "cut", "label": "Bring running costs back to last year's level",
                        "effect_ref": spend},
                       {"option_key": "keep", "label": "Keep running costs as they are", "effect_ref": spend}],
           "recommendation": {"recommended_option_key": "cut", "strength": "moderate",
                              "reasoning_tpl": f"Running costs were {{{{{spend}}}}}.",
                              "evidence": [{"kind": "metric", "ref": spend[2:]}],
                              "counter_evidence_tpl": "Some running costs follow the sales billed.",
                              "would_change_if_tpl": "The rise in running costs came with matching sales."},
           "finding_ids": ["F5"]}
    return {"tree": tree,
            "hypotheses": [f"Running costs take most of what customers pay ({{{{{spend}}}}}).",
                           f"Interest and loan repayments drain the cash ({{{{{fig('financing_out')}}}}}).",
                           f"Money sent to the sister company leaves less cash ({{{{{fig('related_party_net')}}}}})."],
            "findings": findings,
            "mandatory_answers": [{"aq_id": q, "outcome": o, "ref": r} for q, (o, r) in answers.items()],
            "recommendations": [rec],
            "actions": [{"action_id": "A1", "owner_role": "owner", "target_metric": "operating_spend",
                         "by": "next_quarter_end"}],
            "levers": [{"lever_id": "L1", "action_id": "A1", "metric_ref": spend[2:], "target_basis": "past_period",
                        "target_ref": f"operating_spend@{prev}"}],
            **COMMON}


def step10_answer(kind: str, inputs: dict) -> dict:
    if kind == "analyse_blind":
        return _blind_answer(inputs)
    return _analysis_answer(inputs)


def do_task(url: str, people: list[str], job_id: str, files: dict, task_id: str, kind: str, file_id: str | None,
            n: int) -> None:
    refusals = []
    for k in range(len(people)):
        try:
            w = Worker(url, people[(n + k) % len(people)], task_id)
            break
        except Refused as r:
            refusals.append(str(r))
    else:
        raise AssertionError(f"nobody could claim {kind}: {refusals}")
    stem = files.get(file_id) if file_id else None
    if w.took_chain:                       # nothing to submit: the parent is closed by the claim itself
        return
    if kind == "intake_test":
        words, start, end = FACTS[stem]
        w.submit("pg_submit_intake_check", {
            "file_id": file_id, "kind_seen": words, "entity_seen": "CANNOT_DETERMINE", "account_seen": "CANNOT_DETERMINE",
            "period_seen": {"start_printed": start, "end_printed": end}, "currency_seen": "INR",
            "units_seen": "units", "locator": {"page": 1}, **COMMON})
    elif kind in ("scope", "scope_blind"):
        w.submit("pg_submit_scope", {**copy.deepcopy(DEMO[kind]), "model_self_report": COMMON["model_self_report"],
                                       "canaries_seen": []})
    elif kind == "recipe":
        w.submit("pg_submit_recipe", {**_recipe(_kind_of(file_id), "a", stem), **COMMON})
    elif kind == "read_b":
        w.submit("pg_submit_recipe", {**_recipe(_kind_of(file_id), "b", stem), **COMMON})
    elif kind == "recipe_test":
        w.submit("pg_submit_test_findings", {"checklist": OK3, "findings": [], "verifications": [], "verdict": "pass",
                                             **COMMON})
    elif kind == "extraction_test":
        w.submit("pg_submit_test_findings", _verifications(w, stem))
    elif kind == "label_vote":
        names = served_items(w.text())
        unknown = [n["name"] for n in names if n["name"] not in TRUTH]
        assert not unknown, f"the answer key has no category for {unknown}"
        w.submit("pg_submit_labels", {"votes": [{"party_key": n["party_key"], "category": TRUTH[n["name"]],
                                                 "reason_quote": n["name"]} for n in names], **COMMON})
    elif kind == "person_vote":                # every party of the Indian sample is a business
        w.submit("pg_submit_labels", {"persons": [{"party_key": n["party_key"], "is_person": "no",
                                                   "reason_quote": n["name"]} for n in served_items(w.text())],
                                      **COMMON})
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
    elif kind == "freeze_test":
        w.submit("pg_submit_test_findings", _freeze_check(w, files))
    elif kind in ("analyse_blind", "analyse"):
        _dump(w, kind)
        w.submit("pg_submit_analysis", step10_answer(kind, w.inputs))
    elif kind in EXTRA_TASKS:
        _dump(w, kind)
        try:
            EXTRA_TASKS[kind](w, {"job_id": job_id, "files": files, "kind": kind})
        except BaseException:              # give the work back, as a stuck person does, so a resumed run can take it
            w.call("pg_task_release", {"reason": "stuck"})
            raise
    else:
        _dump(w, kind)
        w.call("pg_task_release", {"reason": "stuck"})
        raise AssertionError(f"no scripted answer for task kind {kind!r} yet; inputs: {list(w.inputs)}")


# Scripted answers for the task kinds after step 10 (tests/e2e/test_job_10_to_14.py fills it): kind -> fn(worker, ctx)
EXTRA_TASKS: dict = {}
# People's decisions after step 10 (same file): fn(url, job_id, steps) -> True when something was decided
EXTRA_PERSON: list = []


def _dump(w: "Worker", kind: str) -> None:
    """Dev aid: with E2E_DUMP set, write the task's served inputs to <E2E_DUMP>.<kind>.txt."""
    dump = os.environ.get("E2E_DUMP")
    if dump and Path(dump).parent.exists():
        Path(f"{dump}.{kind}.txt").write_text("\n\n=====\n".join(f"{k}\n{v}" for k, v in w.inputs.items()),
                                              encoding="utf-8")


def _kind_of(file_id: str) -> str:
    with connect() as conn:
        return conn.execute("SELECT kind_detected FROM files WHERE id = %s", (file_id,)).fetchone()[0]


def person(url: str, job_id: str, steps: dict) -> bool:
    """The job owner's decisions when a step waits for a person. True = something was decided."""
    with connect() as conn:
        if steps.get("2", ("",))[0] == "waiting_person":
            pass
        tested = conn.execute(
            """SELECT r.id::text FROM recipes r JOIN tasks t ON t.id = r.proposed_task_id
               WHERE t.job_id = %s AND r.status = 'tested'""", (job_id,)).fetchall()
    if steps.get("2", ("",))[0] == "waiting_person":
        diff = _call(url, OWNER, "pg_scope_get", {"job_id": job_id}).structured_content["differences"]
        r = _confirm(url, "pg_scope_confirm_prepare",
                     {"job_id": job_id, "choices": {d["area_id"]: "include" for d in diff}})
        assert r.structured_content["status"] == "confirmed", r
        return True
    if tested:
        for (rid,) in tested:
            r = _confirm(url, "pg_recipe_confirm_prepare", {"recipe_id": rid})
            assert r.structured_content["status"] == "confirmed", r
        return True
    if answer_questions(url, job_id) > 0:
        return True
    if release(job_id, steps):
        return True
    return any(fn(url, job_id, steps) for fn in EXTRA_PERSON)


def release(job_id: str, steps: dict) -> bool:
    """The reviewer (not the job owner) releases the locked model version for analysis (gate A01) and, when the
    gate asks for it (S08, no approved registry yet), confirms its figure ids. The web and panel controls are not
    built (input_gate.release_for_analysis says so), so the test calls the action they will call. Found 2026-11-30:
    step 10 waits with no note, so the test reads what the gate itself says is missing (A01 RELEASE_MISSING, S08
    METRIC_REGISTRY_UNAVAILABLE), never the note's wording."""
    from pg.analysis.input_gate import GateRequest, confirm_metric_ids, evaluate, release_for_analysis
    from pg.analysis.input_gate.evidence import load_evidence

    if (steps.get("10") or ("",))[0] != "waiting_person":
        return False
    with connect() as conn:
        version = conn.execute("SELECT max(version) FROM efm_versions WHERE job_id = %s", (job_id,)).fetchone()[0]
        if version is None:
            return False
        codes = {c.to_dict()["reason_code"] for c in evaluate(load_evidence(conn, GateRequest(job_id, version))).checks}
        done = {k for (k,) in conn.execute("""SELECT d.kind FROM human_decisions d JOIN efm_versions e
                                              ON e.id = d.efm_version_id WHERE d.job_id = %s AND e.version = %s""",
                                           (job_id, version))}
        acted = False
        if "RELEASE_MISSING" in codes and "release_for_analysis" not in done:
            release_for_analysis(conn, job_id, version, mock.REVIEWER_ID, via="web")
            acted = True
        if "METRIC_REGISTRY_UNAVAILABLE" in codes and "confirm_metric_ids" not in done:
            confirm_metric_ids(conn, job_id, version, mock.REVIEWER_ID, via="web")
            acted = True
    return acted


KEY_FILE = {"bank_book": "F1", "sales_register": "F2", "ledger_sai_agro_industries": "F3",
            "ledger_packing_credit": "F4"}       # the sample generator's file names in key.json


def _key_record(record_id: str) -> str | None:
    """A job record (<file id>-R0032) as the answer key names it: the generator's record in the same file with the
    same date, party and amounts (the key numbers records its own way, so matched by what is printed)."""
    from pg.efm.verify import job_dir_of
    from pg.freeze.store import read_records
    from pg.compute.inputs import latest_fact_store

    file_id = record_id.rsplit("-", 1)[0]
    with connect() as conn:
        folder = job_dir_of(conn, next(iter(JOB_JOB)))
    store = latest_fact_store(folder)
    row = next(r for r in read_records(store / "records" / f"{file_id}.parquet") if r["record_id"] == record_id)
    proved = json.loads((SAMPLE / "proved" / f"{KEY_FILE[JOB_FILES[file_id]]}.extraction.json").read_text("utf-8"))
    norm = lambda v: None if v is None else Decimal(str(v))                     # noqa: E731
    for r in proved["records"]:
        if r["date"] == str(row["date"]) and r.get("party") == row.get("party") \
                and norm(r.get("debit")) == norm(row.get("debit")) and norm(r.get("credit")) == norm(row.get("credit")):
            return r["record_id"]
    return None


JOB_FILES: dict[str, str] = {}               # file id -> sample stem, filled by the job fixture
JOB_JOB: list[str] = []                      # the job id, filled by the job fixture


def answer_questions(url: str, job_id: str) -> int:
    """The job owner answers the open questions (pg_questions -> pg_answer_prepare, confirmed in the form). A label
    question gets the category the answer key gives that name; any other question gets the option the platform
    recommends, which is what a person who agrees with the proof does (W13). Returns how many were answered."""
    from pg.efm.verify import job_dir_of
    from pg.labels.registry import load_labels

    r = _call(url, OWNER, "pg_questions", {"job_id": job_id})
    assert not r.is_error, r.content[0].text
    questions = r.structured_content["questions"]
    if not questions:
        return 0
    with connect() as conn:
        fork = dict(conn.execute("SELECT id::text, fork_key FROM questions WHERE job_id = %s", (job_id,)).fetchall())
        folder = job_dir_of(conn, job_id)
    names_file = folder / "step7" / "names.json"
    names = ({n["party_key"]: n["name_as_printed"] for n in json.loads(names_file.read_text(encoding="utf-8"))}
             if names_file.exists() else {})
    reg = load_labels()
    answers = []
    for q in questions:
        key = None
        fk = fork.get(q["q_id"]) or ""
        if fk.startswith("7:label:party:"):
            want = TRUTH.get(names.get(fk.split(":", 3)[3], ""))
            key = next((o["option_key"] for o in q["options"] if want and o["label"] == reg.categories[want].label),
                       None)
        elif fk.startswith("7:X-17:record:"):          # money from a related party: does it pay a customer?
            want = KEY["categories"].get(_key_record(fk.split(":", 3)[3]))
            pays = want == "customer_receipts"
            key = next((o["option_key"] for o in q["options"] if ("customer receipts" in o["label"]) == pays), None)
        if key is None:
            key = next((o["option_key"] for o in q["options"] if o.get("recommended")), None)
        assert key is not None, f"no answer for question {q['q_id']} ({fk}): {q}"
        answers.append({"q_id": q["q_id"], "choice": key, "reason": "agrees with the records"})
    r = session_call(url, lambda s: s.call_tool("pg_answer_prepare", {"job_id": job_id, "answers": answers}),
                     mint_dev_token(OWNER, "claude-code-dev"), elicitation_callback=_accept_form())
    assert not r.is_error, r.content[0].text
    return len(answers)


def _gate_now(job_id: str) -> str:
    """The analysis input gate's checks that do not pass right now (for the failure message)."""
    from pg.analysis.input_gate import GateRequest, evaluate
    from pg.analysis.input_gate.evidence import load_evidence

    with connect() as conn:
        version = conn.execute("SELECT max(version) FROM efm_versions WHERE job_id = %s", (job_id,)).fetchone()[0]
        if version is None:
            return ""
        d = evaluate(load_evidence(conn, GateRequest(job_id, version)))
    bad = [c.to_dict() for c in d.checks if c.to_dict()["status"] not in ("pass", "not_applicable")]
    return f"\n  analysis gate {d.status}:\n" + "\n".join(
        f"    {c['check_id']} {c['status']} {c['reason_code']}: {c['explanation'][:300]}" for c in bad)


def run_job(url: str, job, until, what: str, rounds: int = 80) -> dict:
    """Tick the engine, do every queued task and every person's decision, until `until(steps)` holds. Fails with
    every step's status when the job stops before that."""
    job_id, files, people = job
    done: list[str] = []
    for _ in range(rounds):
        _tick(job_id)
        steps = _steps(job_id)
        if until(steps):
            return steps
        tasks = _queued(job_id)
        if tasks:
            for task_id, kind, file_id in tasks:
                do_task(url, people, job_id, files, task_id, kind, file_id, len(done))
                done.append(kind)
            continue
        if not person(url, job_id, steps):
            pytest.fail(f"the job stopped before {what}:\n" + "\n".join(f"  {k}: {v}" for k, v in steps.items())
                        + _gate_now(job_id))
    pytest.fail(f"the job did not reach {what} in {rounds} rounds")


def test_a_job_runs_from_step_0_to_step_10_without_stopping(mcp_url: str, job) -> None:
    run_job(mcp_url, job, lambda st: st.get("10", ("",))[0] == "passed", "step 10")
    job_id = job[0]
    steps = _steps(job_id)
    assert all(steps[k][0] in ("passed", "skipped") for k in ("0", "1", "2", "3", "4", "5", "6", "7", "8", "10")), steps
