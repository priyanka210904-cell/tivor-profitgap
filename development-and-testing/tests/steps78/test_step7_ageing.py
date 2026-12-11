"""Step 7 labels an ageing list (contract v34, choices A4a and A4b, owner 2026-11-14): its party becomes the party key, a
person says once per file whether it is money owed to the business (receivables) or by it (payables), and its "as at"
date is confirmed like a trial balance's (never guessed). Unanswered, the list builds no rows and is listed for
sign-off. The real steps 6, 7 and 8 on the pack's Indian synthetic sample (06 §3.5 G-IN) with a synthetic ageing list."""

from __future__ import annotations

import json

import pyarrow.parquet as pq

from pg.efm.step8 import run_step8
from test_efm_record_fields import _envelope

BY = "00000000-0000-4000-8000-000000000002"
ANSWERED = [{"ageing_class": "F9", "choice": "receivables", "by": BY}, {"file_id": "F9", "as_at": "2024-03-31", "by": BY}]


def _job_with_ageing(tmp_path, answers=(), timeout=True):
    import csv
    import ledger_fixture as LF
    from pg.freeze.step6 import run_step6
    from scripts import sample_steps as S

    job_dir, job = S.prepare(regenerate=False, data_dir=tmp_path, sample=LF.SAMPLE)
    envs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((LF.SAMPLE / "proved").glob("*.extraction.json"))]
    ag = _envelope("ageing", n_records=3)
    ag.update(file_id="F9", doc="F9-ageing.csv", controls={})
    for rec, bucket in zip(ag["records"], ["0-30", "31-60", "Over 90"]):
        rec["bucket"] = rec["printed"]["bucket"] = bucket
    with (job_dir / "files" / ag["doc"]).open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["party", "bucket", "amount"])
        for r in ag["records"]:
            w.writerow([r["printed"][k] for k in ("party", "bucket", "amount")])
    envs.append(ag)
    originals = {e["file_id"]: job_dir / "files" / e["doc"] for e in envs}
    r6 = run_step6(job_dir, job=job, extractions=envs, trust={e["file_id"]: "single" for e in envs}, originals=originals)
    assert r6["status"] == "passed", r6["problems"]
    return job_dir, LF, LF.step7(job_dir, job, tmp_path, extra_answers=answers, timeout=timeout)


def _labels(job_dir):
    return [r for r in pq.read_table(job_dir / "step7" / "labels.parquet").to_pylist() if r["file_id"] == "F9"]


def _questions(job_dir):
    return {q["origin"]: q for q in json.loads((job_dir / "step7" / "questions.json").read_text(encoding="utf-8"))}


def test_step_7_asks_receivable_or_payable_and_the_as_at_date_and_waits(tmp_path):
    job_dir, _, r7 = _job_with_ageing(tmp_path, timeout=False)
    assert r7["status"] == "waiting_person"
    qs = _questions(job_dir)
    cls, dated = qs["ageing_class"], qs["ageing_date"]
    assert [o["choice"] for o in cls["options"]] == ["receivables", "payables", "leave_out"]
    assert cls["conservative_option"] == "C" and cls["blocks_gate"]
    assert dated["conservative_option"] == "A" and dated["blocks_gate"]


def test_answered_the_list_is_labelled_with_its_party_class_and_date(tmp_path):
    job_dir, _, r7 = _job_with_ageing(tmp_path, answers=ANSWERED)
    assert r7["status"] == "passed", r7["problems"]
    labels = _labels(job_dir)
    assert len(labels) == 3
    for lab in labels:
        assert lab["account_class"] == "receivables" and lab["as_at"] == "2024-03-31"
        assert lab["party_key"] and lab["feeds"] == "yes" and lab["category"] == "n/a"


def test_unanswered_the_list_builds_no_rows_and_is_listed_for_sign_off(tmp_path):
    job_dir, _, r7 = _job_with_ageing(tmp_path)
    assert all(lab["account_class"] == "n/a" and lab["as_at"] == "" for lab in _labels(job_dir))
    signoff = json.loads((job_dir / "step7" / "signoff_items.json").read_text(encoding="utf-8"))
    assert any(i["kind"] == "ageing_class_assumed" for i in signoff)


def test_an_answered_ageing_list_reaches_step_8_and_builds_its_rows(tmp_path):
    job_dir, LF, _ = _job_with_ageing(tmp_path, answers=ANSWERED)
    r8 = run_step8(job_dir, replay_dir=LF.SAMPLE / "replay")
    assert r8["status"] == "passed", r8.get("problems")
    payload = json.loads((job_dir / "step8" / "engine_py.json").read_text(encoding="utf-8"))
    entry = next(e for e in payload["record_tables"] if e["file_id"] == "F9")
    assert entry["doc_type"] == "ageing" and entry["rows"] == 3
