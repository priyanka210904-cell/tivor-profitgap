"""Contract v34 (owner 2026-11-14): the console shows step 7's new decisions as it shows its other intake questions
(S7-2): which side an ageing list is (A4a), the date it is "as at", and whether a payment register counts on dates no
bank statement covers (B4 refined). Each is answered on the web, checked, kept in step 7's own answer format and
reaches step 7. (In chat the same questions come through pg_questions / pg_answer; pg.labels.db turns those answers into
the same formats.) Like the other intake questions, they carry no recommendation (04 §6.8): the screen says so.

The Indian demo job runs on a temporary copy of `development-and-testing/testdata/sample_in` that adds its bank-statement
version (F5), a synthetic ageing list (F9) and a synthetic payment register (F10) with one payment dated where no bank
statement covers it. Every name and figure is made up (S6). The real sample is unchanged."""

import csv
import json
import re
import shutil

import pytest

from services.api.demo import jobs as routes
from services.api.schemas import Step7AnswerIn
from services.orchestrator import real_steps
from test_efm_record_fields import _envelope
from test_indian_console import JOB, console  # noqa: F401  (console is a fixture)
from test_step7_console import BANNED, _texts

SAMPLE_IN = real_steps.SAMPLES[JOB]
DATES = ["2022-06-15", "2024-02-11", "2024-03-12"]     # the first lies outside every bank statement's dates


def _add(sample, env, cols):
    with (sample / "source" / env["doc"]).open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for r in env["records"]:
            w.writerow([r["printed"][k] for k in cols])
    (sample / "proved" / f"{env['file_id']}.extraction.json").write_text(json.dumps(env, default=str), encoding="utf-8")


@pytest.fixture
def asks(console, tmp_path, monkeypatch):
    sample = tmp_path / "sample"
    shutil.copytree(SAMPLE_IN, sample, ignore=shutil.ignore_patterns("vote_variant", "statement"))
    stmt = json.loads((SAMPLE_IN / "statement" / "proved" / "F1.extraction.json").read_text(encoding="utf-8"))
    stmt = json.loads(json.dumps(stmt).replace('"F1-R', '"F5-R'))
    stmt["file_id"] = "F5"
    (sample / "proved" / "F5.extraction.json").write_text(json.dumps(stmt), encoding="utf-8")
    shutil.copyfile(SAMPLE_IN / "statement" / "source" / stmt["doc"], sample / "source" / stmt["doc"])
    ag = _envelope("ageing", n_records=3)
    ag.update(file_id="F9", doc="ageing_F9.csv", controls={})
    for n, (rec, bucket) in enumerate(zip(ag["records"], ["0-30", "31-60", "Over 90"]), 1):
        rec["record_id"], rec["bucket"], rec["printed"]["bucket"] = f"F9-R{n:03d}", bucket, bucket
    _add(sample, ag, ["party", "bucket", "amount"])
    pr = _envelope("payment_register", n_records=3)
    pr.update(file_id="F10", doc="payment_register_F10.csv", controls={})
    for n, (rec, d) in enumerate(zip(pr["records"], DATES), 1):
        rec["record_id"], rec["date"], rec["printed"]["date"] = f"F10-R{n:03d}", d, f"{d[8:10]}/{d[5:7]}/{d[0:4]}"
    _add(sample, pr, ["payee", "date", "amount", "reference"])
    monkeypatch.setitem(real_steps.SAMPLES, JOB, sample)
    routes.run_all_steps(JOB)
    return sample


def _by_kind(kind):
    return [q for q in routes.labels_queue(JOB)["questions"] if q["kind"] == kind]


def _answer(q, option, **kw):
    return routes.labels_decide(JOB, Step7AnswerIn(question_id=q["question_id"], option=option, **kw))


def test_the_new_kinds_are_shown_with_their_choices_and_say_there_is_no_recommendation(asks):
    [cls] = _by_kind("ageing_class")
    assert "ageing_F9" in cls["text"]
    assert [o["label"] for o in cls["options"]] == ["Money customers owe (receivables)",
                                                    "Money the business owes (payables)",
                                                    "Not sure: leave it out of the figures"]
    [dated] = _by_kind("ageing_date")
    assert "ageing_F9" in dated["text"] and dated["options"][-1]["needs"] == "date"
    assert dated["date_range"]["from"] < dated["date_range"]["to"]
    [pay] = _by_kind("payment_source")
    assert "payment_register_F10" in pay["text"]
    assert [o["label"] for o in pay["options"]] == ["No: keep it as records only",
                                                    "Yes: count its payments on those dates"]
    assert all(q["blocks"] and q["recommendation"] is None and q["no_recommendation"] for q in [cls, dated, pay])


def test_no_banned_words_on_these_screens(asks):
    text = " ".join(_texts(_by_kind("ageing_class") + _by_kind("ageing_date") + _by_kind("payment_source"))).lower()
    assert [w for w in BANNED if re.search(rf"\b{re.escape(w)}\b", text)] == []


def test_answers_are_kept_in_step_7s_own_formats_and_accepted_by_step_7(asks):
    [cls] = _by_kind("ageing_class")
    _answer(cls, "A")                                                    # receivables
    [dated] = _by_kind("ageing_date")
    _answer(dated, dated["options"][-1]["id"], as_at=dated["date_range"]["to"])
    [pay] = _by_kind("payment_source")
    _answer(pay, "A")                                                    # records only

    out = real_steps.DATA / "jobs" / "J-DEMO-IN-0001" / "step7"
    stored = {q["origin"]: q for q in json.loads((out / "questions.json").read_text(encoding="utf-8"))
              if q.get("origin") in ("ageing_class", "ageing_date", "payment_source")}
    assert stored["ageing_class"]["answer"]["by"] and stored["ageing_class"]["answer"]["choice"] == "A"
    assert stored["ageing_date"]["answer"]["as_at"] == dated["date_range"]["to"]
    assert stored["payment_source"]["answer"]["choice"] == "A"
    rejected = [s for s in json.loads((out / "signoff_items.json").read_text(encoding="utf-8"))
                if s["kind"] == "rejected_answer"]
    assert rejected == []                                                # step 7 accepted every kept answer
    view = {q["kind"]: q for q in routes.labels_queue(JOB)["questions"] if q["answer"]}
    assert {"ageing_class", "ageing_date", "payment_source"} <= set(view)
    assert view["ageing_class"]["answer"]["category"] == "Money customers owe (receivables)"
