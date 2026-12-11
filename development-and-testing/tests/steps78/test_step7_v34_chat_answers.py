"""Chat parity for step 7's v34 questions (U7): an answer given in chat (pg_answer, kept in the questions table) is
turned by `pg.labels.db._one` into exactly the format step 7 reads, and step 7 accepts it. Ageing list (A4a and its
"as at" date) and payment register (B4 refined), on the real step 7 with the pack's Indian synthetic sample."""

from __future__ import annotations

import json

import pyarrow.parquet as pq

from pg.labels.db import _one
from test_step7_ageing import _job_with_ageing
from test_step7_payment_register import UNCOVERED, _job_with_payment_register

BY = "00000000-0000-4000-8000-000000000002"


def _asked(job_dir, origin):
    return next(q for q in json.loads((job_dir / "step7" / "questions.json").read_text(encoding="utf-8"))
                if q["origin"] == origin)


def test_chat_answers_to_an_ageing_list_reach_step_7(tmp_path):
    job_dir, LF, _ = _job_with_ageing(tmp_path / "ask", timeout=False)
    cls, dated = _asked(job_dir, "ageing_class"), _asked(job_dir, "ageing_date")
    assert _one(cls, "B", None, BY, "t", None) == {"ageing_class": "F9", "choice": "payables", "by": BY, "at": "t"}
    other = dated["options"][-1]["id"]
    assert _one(dated, other, None, BY, "t", None) is None                     # "another date": waits for the date
    answers = [_one(cls, "B", None, BY, "t", None), _one(dated, other, {"as_at": "2024-03-31"}, BY, "t", None)]
    assert answers[1] == {"file_id": "F9", "as_at": "2024-03-31", "by": BY, "at": "t"}
    job_dir2, _, r7 = _job_with_ageing(tmp_path / "answer", answers=answers)
    assert r7["status"] == "passed", r7["problems"]
    labels = [r for r in pq.read_table(job_dir2 / "step7" / "labels.parquet").to_pylist() if r["file_id"] == "F9"]
    assert {(r["account_class"], r["as_at"]) for r in labels} == {("payables", "2024-03-31")}


def test_not_sure_in_chat_leaves_the_ageing_list_out(tmp_path):
    job_dir, _, _ = _job_with_ageing(tmp_path, timeout=False)
    cls = _asked(job_dir, "ageing_class")
    assert _one(cls, "assumption", None, BY, "t", None)["choice"] == "leave_out"   # the conservative option


def test_a_chat_answer_to_a_payment_register_reaches_step_7(tmp_path):
    job_dir, _, _ = _job_with_payment_register(tmp_path / "ask", dates=UNCOVERED, timeout=False)
    q = _asked(job_dir, "payment_source")
    answer = _one(q, "A", None, BY, "t", None)
    assert answer == {"payment_source": "F9", "choice": "records", "by": BY, "at": "t"}
    job_dir2, _, r7 = _job_with_payment_register(tmp_path / "answer", dates=UNCOVERED, answers=[answer])
    assert r7["status"] == "passed", r7["problems"]
    signoff = json.loads((job_dir2 / "step7" / "signoff_items.json").read_text(encoding="utf-8"))
    assert not [x for x in signoff if x["kind"] in ("rejected_answer", "payment_source_assumed")]
    assert not [q for q in json.loads((job_dir2 / "step7" / "questions.json").read_text(encoding="utf-8"))
                if q["origin"] == "payment_source" and q["answer"] is None]
