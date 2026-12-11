"""Step 7 in the console: the demo job runs the real steps 6 and 7 on the synthetic US sample (development-and-testing/testdata/sample78);
a person answers the questions in the console; other steps are marked as placeholders.
The routes are 02 §19's `labels.queue` (GET /api/jobs/{job_id}/labels) and `labels.decide` (POST, same path).

The route functions are called directly (no HTTP client needed). Everything is written to a temporary folder.
"""

import copy
import json
import re
from datetime import datetime, timedelta, timezone

import pytest

from pg.core.errors import TivorError
from services.api import mock
from services.api.demo import jobs as routes
from services.api.schemas import JobIn, Step7AnswerIn
from services.orchestrator import real_steps

DEMO = mock.JOB_ID
T0 = datetime(2026, 10, 15, 9, 0, tzinfo=timezone.utc)

# 05-UI.md §3.2, the only banned-word list (main screens). Whole words, any case.
BANNED = ["gate", "layer", "tester", "test agent", "route", "vendor", "model", "llm", "lane", "recipe", "template",
          "parser", "locator", "schema", "extraction", "extract", "reconciliation", "reconcile", "mcp", "connector",
          "task queue", "task", "lease", "worker", "provenance", "pipeline", "g5", "g14", "unproven", "proved",
          "needs review", "confidence score", "accuracy", "agent", "orchestrator", "hash", "efm", "freeze",
          "override", "accept anyway"]


@pytest.fixture
def console(tmp_path, monkeypatch):
    """A clean demo job, a temporary data folder and a clock the test controls."""
    monkeypatch.setattr(real_steps, "DATA", tmp_path / "data")
    clock = {"now": T0}
    monkeypatch.setattr(real_steps, "now", lambda: clock["now"])
    saved = copy.deepcopy(mock.JOBS)
    yield clock
    mock.JOBS.clear()
    mock.JOBS.update(saved)


def _steps(view):
    return {s["step"]: s for s in view["steps"]}


def _texts(obj):
    """Every string in a view, for the banned-word scan (ids and codes excluded)."""
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, list):
        return [t for x in obj for t in _texts(x)]
    if isinstance(obj, dict):
        return [t for k, v in obj.items() if k not in ("question_id", "id", "category", "option", "status", "kind")
                for t in _texts(v)]
    return []


def _answer(question_id, **kw):
    return routes.labels_decide(DEMO, Step7AnswerIn(question_id=question_id, **kw))


def test_run_stops_at_step_7_waiting_for_a_person(console):
    view = routes.run_all_steps(DEMO)
    steps = _steps(view)
    assert all(steps[n]["status"] == "skipped" and not steps[n]["real"] for n in range(6))    # placeholders
    assert steps[6]["status"] == "passed" and steps[6]["real"]
    assert steps[7]["status"] == "waiting_person" and steps[7]["real"]
    assert all(steps[n]["status"] == "locked" for n in range(8, 16))
    assert view["status"] == "waiting_human"
    assert all(steps[n]["note"] for n in range(6)) and "not built" in steps[0]["note"].lower()


def test_step_7_view_shows_questions_with_recommendation_and_proof(console):
    routes.run_all_steps(DEMO)
    v = routes.labels_queue(DEMO)
    assert v["status"] == "waiting_person" and v["ran"]
    assert len(v["checks"]) == 12 and {c["ok"] for c in v["checks"]} == {True, False}   # 12 with part 4.6's check
    labels = [q for q in v["questions"] if q["kind"] == "label"]
    words = [q for q in v["questions"] if q["kind"] == "warning_word"]
    # one customer receipt with a warning word, and the related party's receipt (owner decision Q15, 2026-10-22);
    # the ninth name is the tax payee whose wording doesn't say which tax (owner answer 5b-us, 2026-11-27)
    assert len(labels) == 9 and len(words) == 2
    assert sum("OHIO DEPT OF TAXATION" in q["text"] for q in labels) == 1
    receipt_word = next(q for q in words if q["text"].startswith("This receipt"))
    assert sorted(q["text"].split(".")[0] for q in words) == [
        "This money came from a related party", "This receipt's description mentions a word that often means it is not a payment for goods sold"]
    assert sum(q["blocks"] for q in v["questions"]) == 6      # the tax payee (5b-us) is above the money threshold
    for q in v["questions"]:
        assert "{{" not in q["text"] and q["options"]
    first = labels[0]
    assert re.search(r"[A-Z]{3,} [A-Z]{3,}", first["text"])                 # the real name, as printed
    rec = first["recommendation"]
    assert rec["option"] in {o["id"] for o in first["options"]} and rec["strength"] in ("strong", "moderate", "weak")
    assert rec["why"] and rec["would_change"] and "{{" not in rec["would_change"]
    assert rec["proof"] and all(re.search(r"line \d+", p["where"]) and p["shows"] for p in rec["proof"])
    assert first["money"].startswith("$")
    assert v["money_in"] and all(row["amount"].startswith("$") for row in v["money_in"] + v["money_out"])
    assert receipt_word["word"] == "advance" and receipt_word["recommendation"] is None


def test_the_screen_text_has_no_banned_words(console):
    routes.run_all_steps(DEMO)
    text = " ".join(_texts(routes.labels_queue(DEMO)) + _texts(routes.get_job(DEMO))).lower()
    hits = [w for w in BANNED if re.search(rf"\b{re.escape(w)}\b", text)]
    assert hits == []


def test_answers_that_do_not_fit_are_refused(console):
    routes.run_all_steps(DEMO)
    v = routes.labels_queue(DEMO)
    q = next(q for q in v["questions"] if q["kind"] == "label" and q["recommendation"])
    other = next(o["id"] for o in q["options"] if o["id"] != q["recommendation"]["option"])
    with pytest.raises(TivorError) as e:
        _answer("Q7-9999", option="A")
    assert e.value.code == "not_found"
    with pytest.raises(TivorError) as e:
        _answer(q["question_id"], option="Z")
    assert e.value.code == "invalid"
    with pytest.raises(TivorError) as e:                     # a different choice needs the person's reason
        _answer(q["question_id"], option=other)
    assert e.value.code == "invalid" and "why" in e.value.message.lower()
    with pytest.raises(TivorError) as e:                     # money in cannot be a kind of money out
        _answer(q["question_id"], category="rent", reason="test")
    assert e.value.code == "invalid"
    with pytest.raises(TivorError) as e:
        _answer(q["question_id"], category="no_such_category", reason="test")
    assert e.value.code == "invalid"
    assert routes.labels_queue(DEMO)["questions"][0]["answer"] is None    # nothing was stored


def test_answering_every_blocking_question_lets_step_7_pass(console):
    routes.run_all_steps(DEMO)
    for q in [q for q in routes.labels_queue(DEMO)["questions"] if q["blocks"]]:
        v = _answer(q["question_id"], option=q["recommendation"]["option"])
    assert v["status"] == "passed"
    assert all(q["answer"] for q in v["questions"] if q["blocks"])
    job = routes.get_job(DEMO)
    assert _steps(job)[7]["status"] == "passed"
    assert _steps(job)[8]["status"] == "ready"                  # step 8 is real: it runs on the next "Run all"
    assert job["status"] != "delivered"


def test_a_different_choice_with_a_reason_is_kept_for_sign_off(console):
    routes.run_all_steps(DEMO)
    q = next(q for q in routes.labels_queue(DEMO)["questions"] if q["kind"] == "label" and q["recommendation"]
             and len(q["options"]) > 2)
    other = next(o for o in q["options"] if o["id"] not in (q["recommendation"]["option"], "A"))
    v = _answer(q["question_id"], option=other["id"], reason="The owner says these are scrap sales.")
    got = next(x for x in v["questions"] if x["question_id"] == q["question_id"])
    assert got["answer"]["option"] == other["id"] and got["answer"]["reason"] == "The owner says these are scrap sales."
    assert any("differ" in s.lower() or "recommendation" in s.lower() for s in v["sign_off"])


def test_an_answer_cannot_be_given_twice(console):
    routes.run_all_steps(DEMO)
    q = next(q for q in routes.labels_queue(DEMO)["questions"] if q["blocks"])
    _answer(q["question_id"], option=q["recommendation"]["option"])
    with pytest.raises(TivorError) as e:
        _answer(q["question_id"], option=q["recommendation"]["option"])
    assert e.value.code == "changed"


def test_answers_survive_running_the_steps_again(console):
    routes.run_all_steps(DEMO)
    q = next(q for q in routes.labels_queue(DEMO)["questions"] if q["blocks"])
    _answer(q["question_id"], option=q["recommendation"]["option"])
    routes.run_all_steps(DEMO)
    again = next(x for x in routes.labels_queue(DEMO)["questions"] if x["question_id"] == q["question_id"])
    assert again["answer"] is not None


def test_after_the_timeout_unanswered_questions_become_assumptions(console):
    routes.run_all_steps(DEMO)
    console["now"] = T0 + timedelta(minutes=29)
    assert _steps(routes.run_all_steps(DEMO))[7]["status"] == "waiting_person"
    console["now"] = T0 + timedelta(minutes=31)
    view = routes.run_all_steps(DEMO)
    assert _steps(view)[7]["status"] == "passed"
    v = routes.labels_queue(DEMO)
    assert any("no answer came" in s.lower() for s in v["sign_off"])


def test_the_x17_question_can_be_answered(console):
    routes.run_all_steps(DEMO)
    q = next(q for q in routes.labels_queue(DEMO)["questions"]
             if q["kind"] == "warning_word" and q["text"].startswith("This receipt"))
    v = _answer(q["question_id"], option="C")
    got = next(x for x in v["questions"] if x["question_id"] == q["question_id"])
    assert got["answer"]["option"] == "C"


def test_a_job_without_checked_files_stops_honestly_at_step_6(console):
    created = routes.create_job(JobIn(client_id=mock.CLIENT_ID, problem="A new synthetic job."))
    view = routes.run_all_steps(created["id"])
    steps = _steps(view)
    assert steps[6]["status"] == "waiting_files" and "reading the numbers" in steps[6]["note"].lower()
    assert steps[7]["status"] == "locked"
    v = routes.labels_queue(created["id"])
    assert v["ran"] is False


def test_step_7_is_never_shown_as_passed_without_running(console):
    """Before Run, step 7 is locked, and its view says it has not run."""
    v = routes.labels_queue(DEMO)
    assert v["ran"] is False and _steps(routes.get_job(DEMO))[7]["status"] == "locked"
    assert not json.dumps(v).count("passed")


# ---------------------------------------------------------------- fixes 1, 2, 3, 6 (2026-10-15)

def test_the_routes_are_the_architecture_names():
    """02 §19 owns API paths: labels.queue = GET and labels.decide = POST on <jobs>/{job_id}/labels. The demo console
    serves them under /api/demo (services/api/demo); the product API takes the same names under /api/jobs."""
    paths = {(r.path, m) for r in routes.router.routes for m in r.methods}
    assert ("/api/demo/jobs/{job_id}/labels", "GET") in paths and ("/api/demo/jobs/{job_id}/labels", "POST") in paths
    assert not any("/steps/7" in path for path, _ in paths)


def test_every_option_shows_its_effect_worked_out_by_code(console):
    """W13 / item 107: each option with its code-computed effect, shown neutrally; item 57: a missing figure says why."""
    routes.run_all_steps(DEMO)
    names = {n["name_as_printed"]: n for n in json.loads(
        (real_steps.DATA / "jobs" / "J-DEMO-0001" / "step7" / "names.json").read_text(encoding="utf-8"))}
    q = next(q for q in routes.labels_queue(DEMO)["questions"] if "HARBOR DELI" in q["text"])
    money = names["HARBOR DELI CO"]["money_in"]                              # code's sum of the name's locked lines
    assert money == "122014.60"
    for o in q["options"]:
        assert o["effect"] and "$122,015" in o["effect"], o            # the same amount, whichever option
        assert "recommend" not in o["effect"].lower()                  # neutral: the effect never argues
    by = {o["category"]: o["effect"] for o in q["options"]}
    assert "assumption" in by["unsorted_assumed"].lower()
    assert "customer receipts" in by["customer_receipts"].lower()
    assert all(o["effect_note"] for o in q["options"])                 # item 57: the figures come at the next step
    word = next(q for q in routes.labels_queue(DEMO)["questions"] if q["kind"] == "warning_word")
    assert all(o["effect"] for o in word["options"])


def _audit_rows():
    path = real_steps.DATA / "jobs" / "J-DEMO-0001" / "audit" / "audit_events.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def test_every_answer_is_in_the_audit_log_ids_and_hashes_only(console):
    """S4: who, what, when, job, client, input/output hashes; refused answers included; no free text (02 §8)."""
    from pg import audit
    routes.run_all_steps(DEMO)
    q = next(q for q in routes.labels_queue(DEMO)["questions"] if q["kind"] == "label" and q["recommendation"])
    other = next(o["id"] for o in q["options"] if o["id"] != q["recommendation"]["option"])
    secret = "Owner said so on the call with Mr Example"
    with pytest.raises(TivorError):
        _answer(q["question_id"], option="Z", reason=secret)
    _answer(q["question_id"], option=other, reason=secret)
    rows = [r for r in _audit_rows() if r["action"] == "labels.decide"]
    assert [r["outcome"] for r in rows] == ["refused", "ok"]
    for r in rows:
        assert r["actor_kind"] == "person" and r["channel"] == "web" and r["user_id"] == real_steps.PERSON
        assert r["job_id"] == DEMO and r["client_id"] == mock.CLIENT_ID and r["at"]
        assert q["question_id"] in r["reason"] and r["input_sha256"]
    assert secret not in json.dumps(_audit_rows())                        # free text only as a hash
    assert audit.verify(real_steps.DATA / "jobs" / "J-DEMO-0001") == []  # the chain is intact


def test_money_set_aside_is_shown_not_hidden(console):
    """Own-account transfers are left out of money in and out, and held receipts out of collections: say so."""
    routes.run_all_steps(DEMO)
    v = routes.labels_queue(DEMO)
    aside = {row["what"]: row for row in v["set_aside"]}
    assert aside["own_transfer_in"]["amount"] == "$10,000" and aside["own_transfer_out"]["amount"] == "$10,000"
    assert aside["held"]["amount"] == "$5,000" and "customer collections" in aside["held"]["label"].lower()
    assert all(row["label"] for row in v["set_aside"])


# ---------------------------------------------------------------- fixes 1, 2, 3 (2026-10-15, second pass)

def test_placeholders_never_make_a_job_delivered(console):
    """A step that is not built is `skipped` (02 step_status_t) and says so; the job is not `delivered`, and it says
    which steps are not built (CLAUDE.md W4, honest labels §7)."""
    routes.run_all_steps(DEMO)
    for q in [q for q in routes.labels_queue(DEMO)["questions"] if q["blocks"]]:
        _answer(q["question_id"], option=q["recommendation"]["option"])
    view = routes.run_all_steps(DEMO)
    steps = _steps(view)
    assert steps[6]["status"] == "passed" and steps[7]["status"] == "passed" and steps[8]["real"]
    assert all(steps[n]["status"] == "skipped" and "not built" in steps[n]["note"].lower()
               for n in list(range(6)) + [9])
    # step 10 runs only on a gate PASS (no locked model version here), so 11-15 are never reached: locked, and
    # their note says "not reached", never "skipped"
    assert steps[10]["status"] == "locked"
    assert all(steps[n]["status"] == "locked" and "not reached" in steps[n]["note"].lower()
               and "skipped" not in steps[n]["note"].lower() for n in range(11, 16))
    assert not any(steps[n]["status"] == "passed" and not steps[n]["real"] for n in steps)
    assert view["status"] == "running" and view["status"] != "delivered"
    assert "9" in view["status_note"] and "not built" in view["status_note"].lower()


def test_questions_that_timed_out_say_so(console):
    """Item 92 / 04 §11.3: at the timeout the conservative option is applied, tagged A and listed for sign-off.
    The question then says that, instead of looking open."""
    routes.run_all_steps(DEMO)
    v = routes.labels_queue(DEMO)
    # 9 + the related party's receipt (Q15) + the tax payee whose wording doesn't say which tax (owner answer 5b-us)
    assert v["counts"] == {"open": "11", "timed_out": "0", "answered": "0"}
    assert not any(q["timed_out"] for q in v["questions"])
    console["now"] = T0 + timedelta(minutes=31)
    routes.run_all_steps(DEMO)
    v = routes.labels_queue(DEMO)
    late = [q for q in v["questions"] if q["timed_out"]]
    assert len(late) == 11 and all(q["answer"] is None for q in late)
    assert all("no answer came in time" in q["timed_out_text"].lower() for q in late)
    assert v["counts"] == {"open": "0", "timed_out": "11", "answered": "0"}
    q = late[0]
    v = _answer(q["question_id"], option=q["recommendation"]["option"])     # a late answer replaces the assumption
    got = next(x for x in v["questions"] if x["question_id"] == q["question_id"])
    assert got["answer"] is not None and got["timed_out"] is False
    assert v["counts"] == {"open": "0", "timed_out": "10", "answered": "1"}


def test_the_job_lists_the_files_its_numbers_come_from(console):
    """The demo job's steps 6 and 7 read the sample's files; uploads are kept but not read (steps 0-5 not built)."""
    job = routes.get_job(DEMO)
    used = {f["name"]: f for f in job["checked_files"]}
    assert set(used) == {"bank_checking_FY2022-FY2023.csv", "sales_register_FY2022-FY2023.csv"}
    assert {f["kind"] for f in used.values()} == {"Bank statement", "Sales register"}
    assert all(f["read"] is False for f in job["files"])                   # the mock uploads are never read
    assert "not read" in job["files_note"].lower()
    other = routes.create_job(JobIn(client_id=mock.CLIENT_ID, problem="A new synthetic job."))
    assert routes.get_job(other["id"])["checked_files"] == []


# ---------------------------------------------------------------- owner decision X2 (a), 2026-10-15: re-sort questions

def test_a_reviewed_payment_is_resorted_in_the_console(console, monkeypatch):
    """A payment's warning-word answer (Yes/No) opens a re-sort question in the console; the person picks the
    category; a category that does not fit the money is refused; the screen keeps to plain words."""
    from test_step7_retries import Scripted, _finding

    def rule(task, sub):
        sub["findings"] = [_finding("F1", [], "description contains 'interest' => bank_charges")]
        return sub
    monkeypatch.setattr(real_steps, "ReplayProvider", lambda path: Scripted(test=rule))
    routes.run_all_steps(DEMO)
    pay = next(q for q in routes.labels_queue(DEMO)["questions"]
               if q["kind"] == "warning_word" and q["text"].startswith("Does this payment"))
    assert "re-sorted" in next(o["effect"] for o in pay["options"] if o["id"] == "C")
    assert "assumption" in next(o["effect"] for o in pay["options"] if o["id"] == "A")    # owner decision 2
    v = _answer(pay["question_id"], option="C")
    resort = [q for q in v["questions"] if q["kind"] == "resort"]
    assert len(resort) == 1 and resort[0]["options"][0]["category"] == "unsorted_assumed"
    assert all(o["effect"] and "$" in o["effect"] for o in resort[0]["options"])
    assert "interest_paid" in {c["category"] for c in resort[0]["other_categories"]}
    assert "customer_receipts" not in {c["category"] for c in resort[0]["other_categories"]}
    with pytest.raises(TivorError) as e:
        _answer(resort[0]["question_id"], category="customer_receipts")
    assert e.value.code == "invalid"
    v = _answer(resort[0]["question_id"], category="interest_paid")
    got = next(q for q in v["questions"] if q["question_id"] == resort[0]["question_id"])
    assert got["answer"]["category"] == "interest_paid"
    rid = next(s for s in json.loads((real_steps.DATA / "jobs" / "J-DEMO-0001" / "step7" / "signoff_items.json")
                                      .read_text(encoding="utf-8")) if s["kind"] == "x17_resorted")["record_id"]
    labels = json.loads((real_steps.DATA / "jobs" / "J-DEMO-0001" / "step7" / "labels.json").read_text(encoding="utf-8"))
    assert (labels[rid]["category"], labels[rid]["label_source"]) == ("interest_paid", "person")
    text = " ".join(_texts(v)).lower()
    assert [w for w in BANNED if re.search(rf"\b{re.escape(w)}\b", text)] == []
