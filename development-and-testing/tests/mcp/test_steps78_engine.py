"""Steps 6-8 in the job engine with live (scripted) AI work through the MCP server (step 3 of the MCP work).

06 W-08 (labels): three separate fresh sessions vote; only unanimous votes are accepted; a disagreement goes to the
person's queue. 06 W-07 (compute twice): the engines agree and a separate session recomputes the headline figures
through pg_verify; G8 passes only then.

The job is the Indian synthetic sample (06 §3.5 G-IN), locked by step 6 into a temporary data folder. Label memory is
NOT seeded, so the names no rule or fact covers really go to the vote. The scripted AI answers from the sample
generator's own categories (the answer key + the locked records: independent of every engine and of step 7); it does
what a person's AI session does, through the real MCP server: fresh session, claim, fetch every input, submit.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from pg.core.registry import ROOT, settings
from pg.db.connect import connect
from pg.labels.registry import load_labels
from pg.labels.submit import served_items
from scripts import sample_steps as S
from services.api import mock
from services.orchestrator import engine
from tests.mcp.test_partner_submit import person  # noqa: F401  (fixture: an analyst and a job of theirs)
from tests.mcp.test_questions_tools import _accept, _call
from tests.mcp.test_queue import _reason, _session

SAMPLE_IN = ROOT / "development-and-testing" / "testdata" / "sample_in"
KEY = json.loads((SAMPLE_IN / "key.json").read_text(encoding="utf-8"))
HEADLINE = settings()["compute_test"]["headline_metrics"]


def _truth() -> dict[str, str]:
    """Each bank-book party's category, from the generator's answer key and the locked records (one per name).

    A name with money both ways whose money-out lines share one category gets that category: the packing-credit
    lender's drawdowns (money in) are sorted by its fact, and only its "PC repayment" lines (money out), which don't
    say PRINCIPAL, are voted on and asked (owner answer 5c, 2026-11-27)."""
    env = json.loads((SAMPLE_IN / "proved" / "F1.extraction.json").read_text(encoding="utf-8"))
    out: dict[str, set] = {}
    paid: dict[str, set] = {}
    for r in env["records"]:
        if r["record_id"] in KEY["categories"]:
            out.setdefault(r["party"], set()).add(KEY["categories"][r["record_id"]])
            if r.get("credit"):                     # a credit to the bank account is money out
                paid.setdefault(r["party"], set()).add(KEY["categories"][r["record_id"]])
    truth = {name: next(iter(cats)) for name, cats in out.items() if len(cats) == 1}
    truth |= {name: next(iter(paid[name])) for name in out if name not in truth and len(paid.get(name, ())) == 1}
    return truth


TRUTH = _truth()


def _record_sample_facts(conn, client_id: str, user_id: str, skip: tuple[str, ...] = ()) -> None:
    """The sample's own client facts (`sample_in/facts.json`) that the database keeps, recorded as a person would: the
    sister company, the two lenders and the three ledgers' account classes. Step 7 asks before any vote while a ledger
    has no class (2026-11-19), and a lender's lines are sorted by its fact, never voted on. Stored the way
    pg.facts.add stores a fact; that form takes label categories only, so account classes are written here directly.
    `skip` leaves out the facts about those subjects (client_facts is append-only, so a test cannot remove one)."""
    from pg.crypto.envelope import encrypt_value
    from pg.crypto.keys import client_dek
    from pg.facts import FORMS
    stored = {kind: affects for kind, _, affects in FORMS.values()}
    facts = json.loads((SAMPLE_IN / "facts.json").read_text(encoding="utf-8"))
    dek, _ = client_dek(conn, client_id)
    for f in (x for x in facts if x["kind"] in stored and x["subject"] not in skip):
        if conn.execute("SELECT 1 FROM client_facts WHERE client_id = %s AND fact_code = %s",
                        (client_id, f["fact_id"])).fetchone():
            continue
        rid = conn.execute("SELECT nextval(pg_get_serial_sequence('client_facts', 'id'))").fetchone()[0]
        body = json.dumps({"statement": f["statement"], "value": f["value"], "scope": f["scope"]},
                          sort_keys=True).encode("utf-8")
        conn.execute(
            """INSERT INTO client_facts (id, fact_code, client_id, kind, affects_numbers, subject, value_type, body_enc,
                                         confidence, source, channel, job_id, recorded_by)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'owner_stated', 'worker', 'web', NULL, %s)""",
            (rid, f["fact_id"], client_id, f["kind"], stored[f["kind"]], f["subject"], f["value"]["type"],
             encrypt_value(dek, body, table="client_facts", column="body_enc", row_id=str(rid)), user_id))


@pytest.fixture()
def job(person, tmp_path, monkeypatch):                     # noqa: F811
    """The person's database job for the Indian demo client: steps 0-5 passed (other owners' steps), the clock
    started, and the Indian sample locked by step 6 into this job's folder. No label memory."""
    # Steps 7 and 8 are under test: step 6 is the stand-in that passes from the freeze this fixture runs on disk
    # (the real step 6 needs step 5's readings and page images, which these jobs do not have).
    from services.orchestrator.steps78 import FreezeStep
    from services.orchestrator.steps_registry import STEP_DEFS
    monkeypatch.setitem(STEP_DEFS, "6", FreezeStep())
    email, job_id = person
    data = tmp_path / "data"
    monkeypatch.setenv("TIVOR_DATA_DIR", str(data))
    jd, sample_job = S.prepare(regenerate=False, data_dir=data, sample=SAMPLE_IN)
    assert S.step6(jd, sample_job, sample=SAMPLE_IN)["status"] == "passed"
    with connect() as conn:
        # the job belongs to the client whose records it holds (the Indian demo client: INR, April-March years;
        # the seed adds only the US demo client, so it is added here when missing)
        c = mock.CLIENTS[mock.CLIENT_IN_ID]
        conn.execute("""INSERT INTO clients (id, code, name, country, industry_group, currency, fy_start_month, locale,
                                             is_synthetic, created_by)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, true, %s) ON CONFLICT (id) DO NOTHING""",
                     (c["id"], c["code"], c["name"], c["country"], c["industry_group"], c["currency"],
                      c["fy_start_month"], json.dumps({"decimal": ".", "grouping": "3-2", "date_order": "DMY"}),
                      mock.ADMIN_ID))
        conn.execute("UPDATE jobs SET client_id = %s WHERE id = %s", (mock.CLIENT_IN_ID, job_id))
        owner = conn.execute("SELECT owner_id::text FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
        _record_sample_facts(conn, mock.CLIENT_IN_ID, owner)
        code = conn.execute("SELECT code FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
        jd.rename(jd.parent / code)
        conn.execute("UPDATE jobs SET clock_started_at = now() WHERE id = %s", (job_id,))
        engine.start_job(conn, job_id)
        conn.execute("""UPDATE job_steps SET status = 'passed' WHERE job_id = %s AND file_id IS NULL
                        AND sub_step IS NULL AND step_no <= 5""", (job_id,))
    return email, job_id


def _ticks(job_id: str) -> None:
    for _ in range(30):
        with connect() as conn:
            if not engine.tick(conn, job_id):
                return


def _step(job_id: str, no: int) -> tuple[str, int]:
    with connect() as conn:
        return conn.execute("""SELECT status::text, attempt FROM job_steps WHERE job_id = %s AND step_no = %s
                               AND sub_step IS NULL AND file_id IS NULL""", (job_id, no)).fetchone()


def _open_tasks(job_id: str) -> list[tuple[str, str]]:
    with connect() as conn:
        return conn.execute("""SELECT id::text, kind FROM tasks WHERE job_id = %s AND status = 'queued'
                               ORDER BY created_at, id""", (job_id,)).fetchall()


def _work(url: str, email: str, task_id: str, kind: str, job_id: str, vote_for=None):
    """One fresh session does one task through the MCP server: claim, fetch every input, submit."""
    ws = _session(url, email)
    claim = _call(url, email, "pg_task_claim", {"session_id": ws, "task_id": task_id})
    assert not claim.is_error, claim
    with connect() as conn:
        slice_ids = conn.execute("SELECT input_slice_ids::text[] FROM tasks WHERE id = %s", (task_id,)).fetchone()[0]
    served = []
    for sid in slice_ids:
        page = _call(url, email, "pg_task_inputs", {"task_id": task_id, "session_id": ws, "slice": sid})
        assert not page.is_error, page
        served.append(page.structured_content["content"])
    text = "\n".join(served)
    base = {"model_self_report": "scripted-test", "canaries_seen": []}
    if kind == "label_vote":
        names = served_items(text)
        votes = [{"party_key": n["party_key"], "category": (vote_for or {}).get(n["name"], TRUTH[n["name"]]),
                  "reason_quote": n["name"]} for n in names]
        return _call(url, email, "pg_submit_labels",
                     {"task_id": task_id, "session_id": ws, "votes": votes, "basis": "By name.", **base})
    if kind == "person_vote":   # part 4.6: every payee of the Indian sample is a business
        persons = [{"party_key": n["party_key"], "is_person": "no", "reason_quote": n["name"]}
                   for n in served_items(text)]
        return _call(url, email, "pg_submit_labels",
                     {"task_id": task_id, "session_id": ws, "persons": persons, "basis": "By name.", **base})
    if kind == "label_test":
        return _call(url, email, "pg_submit_test_findings", {
            "task_id": task_id, "session_id": ws, "findings": [], "verifications": [], "verdict": "pass",
            "checklist": {"sample_correct": {"verdict": "ok", "note": "fits"},
                          "sensitive_classes": {"verdict": "ok", "note": "none"}},
            "basis": "Re-judged the sample.", **base})
    if kind == "compute_test":
        wanted = json.loads(text[text.index("{"): text.rindex("}") + 1])["metrics_to_recompute"]
        recs = []
        for m in wanted:
            q = _call(url, email, "pg_verify", {"job_id": job_id, "session_id": ws, "task_id": task_id,
                                                "query": {"fn": "recompute", "args": m}})
            assert not q.is_error, q
            recs.append({**m, "query_ids": [q.structured_content["query_id"]], "matches_definition": "yes",
                         "note": "fits"})
        return _call(url, email, "pg_submit_recompute",
                     {"task_id": task_id, "session_id": ws, "recomputations": recs, "basis": "Recomputed.", **base})
    raise AssertionError(kind)


def _run_job(url, email, job_id, until: int = 8, vote_for=None, rounds: int = 12) -> list[str]:
    """Tick the engine and let the scripted AI do every queued task, until step `until` is done or nothing moves."""
    done = []
    for _ in range(rounds):
        _ticks(job_id)
        if _step(job_id, until)[0] in ("passed", "escalated", "waiting_person"):
            break
        tasks = _open_tasks(job_id)
        if not tasks:
            break
        for tid, kind in tasks:
            r = _work(url, email, tid, kind, job_id, vote_for)
            assert not r.is_error, (kind, r)
            done.append(kind)
    return done


def _folder() -> Path:
    [folder] = [p for p in (Path(os.environ["TIVOR_DATA_DIR"]) / "jobs").iterdir() if p.is_dir()]
    return folder


def _label_questions(url: str, email: str, job_id: str) -> list[dict]:
    """Step 7's open label questions on a name, as the person sees them (pg_questions), with the party each is about
    (from the question rows' fork keys `7:label:party:<key>`)."""
    r = _call(url, email, "pg_questions", {"job_id": job_id})
    assert not r.is_error, r
    with connect() as conn:
        fork = dict(conn.execute("SELECT id::text, fork_key FROM questions WHERE job_id = %s", (job_id,)).fetchall())
    out = []
    for q in r.structured_content["questions"]:
        if fork[q["q_id"]].startswith("7:label:party:"):
            out.append(dict(q, party_key=fork[q["q_id"]].split(":", 3)[3]))
    return out


def _answer_label_questions(url: str, email: str, job_id: str) -> int:
    """The person answers step 7's label questions with the generator's categories (a person agreeing with the
    records), through pg_answer, choosing the option shown with that category's name; a category not offered is
    typed by hand, which is a decide_label decision (no MCP tool writes those for step 7 yet). Returns how many."""
    folder = _folder()
    names = {n["party_key"]: n["name_as_printed"] for n in json.loads((folder / "step7" / "names.json").read_text(encoding="utf-8"))}
    reg = load_labels()
    n = 0
    for q in _label_questions(url, email, job_id):
        want = TRUTH[names[q["party_key"]]]
        key = next((o["option_key"] for o in q["options"] if o["label"] == reg.categories[want].label), None)
        if key is not None:
            r = _call(url, email, "pg_answer_prepare", {"job_id": job_id, "answers": [
                {"q_id": q["q_id"], "choice": key, "reason": "agrees with the records"}]}, elicit=_accept())
            assert not r.is_error, r
        else:
            _decide_by_hand(email, job_id, q["q_id"], want)
        n += 1
    return n


def _decide_by_hand(email: str, job_id: str, q_id: str, category: str) -> None:
    with connect() as conn:
        user = conn.execute("SELECT id FROM users WHERE email = %s", (email,)).fetchone()[0]
        conn.execute("""INSERT INTO human_decisions (job_id, kind, payload_enc, decided_by, via)
                        VALUES (%s, 'decide_label', %s, %s, 'web')""",
                     (job_id, json.dumps({"q_id": q_id, "category": category, "reason": "agrees with the records"})
                      .encode(), user))


# ---------------------------------------------------------------- W-08 and W-07: the whole of steps 6-8

def test_steps_6_to_8_run_with_three_fresh_voters_a_label_check_and_the_step8_check(mcp_url: str, job) -> None:
    email, job_id = job
    done = _run_job(mcp_url, email, job_id, until=7)
    # 04 §9.4: big names labelled only by the vote wait for a person (no label memory here); the person answers
    assert _step(job_id, 7)[0] == "waiting_person"
    assert _answer_label_questions(mcp_url, email, job_id) > 0
    done += _run_job(mcp_url, email, job_id)
    assert done.count("label_vote") % 3 == 0 and done.count("label_vote") >= 3      # every batch: three voters
    assert done.count("label_test") == 1 and done.count("compute_test") == 1
    assert [_step(job_id, n)[0] for n in (6, 7, 8)] == ["passed", "passed", "passed"]
    with connect() as conn:
        # W-08: each vote of a batch was done in its own work session
        rows = conn.execute("""SELECT t.independence_group, count(DISTINCT l.work_session_id), count(*)
                               FROM tasks t JOIN leases l ON l.task_id = t.id
                               WHERE t.job_id = %s AND t.kind = 'label_vote' GROUP BY 1""", (job_id,)).fetchall()
        assert rows and all(sessions == n == 3 for _, sessions, n in rows), rows
        # W-07: the step-8 check's queries are stored and blind
        assert conn.execute("""SELECT count(*), bool_and(v.mode = 'blind') FROM verify_queries v
                               JOIN tasks t ON t.id = v.task_id WHERE t.job_id = %s""", (job_id,)).fetchone() \
            == (len(HEADLINE), True)
    folder = _folder()
    gate8 = json.loads((folder / "step8" / "gate.json").read_text(encoding="utf-8"))
    assert gate8["status"] == "passed" and gate8["checks"]["tester_recomputations_match"] is True
    labels = json.loads((folder / "step7" / "labels.json").read_text(encoding="utf-8"))
    wrong = {rid: (labels[rid]["category"], cat) for rid, cat in KEY["categories"].items() if labels[rid]["category"] != cat}
    assert wrong == {}                                        # every money line labelled as the generator says


def test_a_split_vote_goes_to_the_person_and_the_step_waits(mcp_url: str, job) -> None:
    email, job_id = job
    name = "Swift Logistics"                                  # one voter disagrees on this name
    split = {"n": 0}

    def vote_for():
        split["n"] += 1
        return {name: "packing"} if split["n"] == 2 else None   # the second voter only

    done = []
    for _ in range(8):
        _ticks(job_id)
        if _step(job_id, 7)[0] in ("passed", "escalated", "waiting_person"):
            break
        for tid, kind in _open_tasks(job_id):
            v = vote_for() if kind == "label_vote" else None
            r = _work(mcp_url, email, tid, kind, job_id, v)
            assert not r.is_error, r
            done.append(kind)
    assert _step(job_id, 7)[0] == "waiting_person"
    folder = _folder()
    names = {n["party_key"]: n["name_as_printed"] for n in json.loads((folder / "step7" / "names.json").read_text(encoding="utf-8"))}
    questions = json.loads((folder / "step7" / "questions.json").read_text(encoding="utf-8"))
    split = [q for q in questions if "split_vote" in q.get("why_queued", ())]
    assert [names[q["subject"].split(":", 1)[1]] for q in split] == [name]      # only the disputed name, to the person


def test_one_session_cannot_vote_twice_on_the_same_names(mcp_url: str, job) -> None:
    email, job_id = job
    _ticks(job_id)
    votes = [tid for tid, kind in _open_tasks(job_id) if kind == "label_vote"]
    assert len(votes) >= 3
    with connect() as conn:
        group = {tid: conn.execute("SELECT independence_group FROM tasks WHERE id = %s", (tid,)).fetchone()[0]
                 for tid in votes}
    first = votes[0]
    sibling = next(t for t in votes[1:] if group[t] == group[first])
    ws = _session(mcp_url, email)
    assert not _call(mcp_url, email, "pg_task_claim", {"session_id": ws, "task_id": first}).is_error
    assert not _call(mcp_url, email, "pg_task_release", {"session_id": ws, "task_id": first, "reason": "other"}).is_error
    r = _call(mcp_url, email, "pg_task_claim", {"session_id": ws, "task_id": sibling})
    assert _reason(r) == "REFUSED_SAME_SESSION"


# ---------------------------------------------------------------- W-08: the person's queue, biggest money first

def test_w08_the_persons_label_queue_is_sorted_by_money_biggest_first(mcp_url: str, job) -> None:
    """06 W-08: disagreements on the biggest amounts go to the person's queue sorted by money. The order is checked
    against each name's money worked out here from the sample's own bank-book lines (|debit - credit| of every line
    that is not a composite voucher's header), not from the code under test."""
    from decimal import Decimal

    from pg.labels import decide

    email, job_id = job
    _run_job(mcp_url, email, job_id, until=7)
    assert _step(job_id, 7)[0] == "waiting_person"
    with connect() as conn:
        items = decide.queue(conn, job_id)["items"]
    assert len(items) >= 2, "the sample sends several big names to the person (no label memory)"
    env = json.loads((SAMPLE_IN / "proved" / "F1.extraction.json").read_text(encoding="utf-8"))
    money: dict[str, Decimal] = {}
    for r in env["records"]:
        if r["is_composite"]:
            continue
        move = Decimal(r["debit"] or "0") - Decimal(r["credit"] or "0")
        money[r["party"]] = money.get(r["party"], Decimal(0)) + abs(move)
    names = [i["name"] for i in items]
    assert all(n in money for n in names)
    assert names == sorted(names, key=lambda n: (-money[n], n))       # biggest money first
    assert money[names[0]] > money[names[-1]]
