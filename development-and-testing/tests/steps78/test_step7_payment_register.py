"""Step 7 labels a payment register (contract v34; owner decision B4, 2026-11-14): its payee becomes the party, and it
does not count (`feeds = no`) unless a person chose it over the bank for that period, so a job holding a payment
register passes step 8 with the register kept as records. The real steps 6, 7 and 8 on the pack's Indian synthetic
sample (06 §3.5 G-IN) with a synthetic payment register added."""

from __future__ import annotations

import csv
import json

import pyarrow.parquet as pq

from pg.efm.step8 import run_step8
from test_efm_record_fields import _envelope


def _job_with_payment_register(tmp_path, dates=None, answers=(), timeout=True, payees=None):
    import ledger_fixture as LF
    from pg.freeze.step6 import run_step6
    from scripts import sample_steps as S

    job_dir, job = S.prepare(regenerate=False, data_dir=tmp_path, sample=LF.SAMPLE)
    envs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((LF.SAMPLE / "proved").glob("*.extraction.json"))]
    pr = _envelope("payment_register", n_records=3)
    pr.update(file_id="F9", doc="F9-payment-register.csv", controls={})
    for rec, d in zip(pr["records"], dates or []):
        rec["date"], rec["printed"]["date"] = d, f"{d[8:10]}/{d[5:7]}/{d[0:4]}"
    for rec, name in zip(pr["records"], payees or []):
        rec["payee"] = rec["printed"]["payee"] = name
    with (job_dir / "files" / pr["doc"]).open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["payee", "date", "amount", "reference"])
        for r in pr["records"]:
            w.writerow([r["printed"][k] for k in ("payee", "date", "amount", "reference")])
    envs.append(pr)
    originals = {e["file_id"]: job_dir / "files" / e["doc"] for e in envs}
    r6 = run_step6(job_dir, job=job, extractions=envs, trust={e["file_id"]: "single" for e in envs}, originals=originals)
    assert r6["status"] == "passed", r6["problems"]
    r7 = LF.step7(job_dir, job, tmp_path, extra_answers=answers, timeout=timeout)
    if timeout:
        assert r7["status"] == "passed", r7["problems"]
    return job_dir, LF, r7


def test_step_7_names_the_payee_and_keeps_the_register_out_until_a_person_chooses_it(tmp_path):
    job_dir, _, r7 = _job_with_payment_register(tmp_path)
    assert not _payment_questions(job_dir)         # every payment date lies in a bank statement's dates: nothing to ask
    labels = [r for r in pq.read_table(job_dir / "step7" / "labels.parquet").to_pylist() if r["file_id"] == "F9"]
    assert len(labels) == 3
    for lab in labels:
        assert lab["feeds"] == "no" and lab["label_source"] == "not_used:payment_register"
        assert lab["party_key"] and lab["category"] == "n/a" and lab["payee_kind"] == "unconfirmed"
        assert lab["bank_account"] == "" and lab["hold"] == "no"


def test_a_job_with_a_payment_register_passes_step_8_with_the_register_kept_as_records(tmp_path):
    job_dir, LF, _ = _job_with_payment_register(tmp_path)
    r8 = run_step8(job_dir, replay_dir=LF.SAMPLE / "replay")
    assert r8["status"] == "passed", r8.get("problems")
    payload = json.loads((job_dir / "step8" / "engine_py.json").read_text(encoding="utf-8"))
    entry = next(e for e in payload["record_tables"] if e["file_id"] == "F9")
    assert entry == {"file_id": "F9", "doc_type": "payment", "rows": 0, "signed_total": "0.000000"}


UNCOVERED = ["2022-06-15", "2024-02-11", "2024-03-12"]     # the first date lies outside every bank statement's dates


def _payment_questions(job_dir):
    qs = json.loads((job_dir / "step7" / "questions.json").read_text(encoding="utf-8"))
    return [q for q in qs if q["origin"] == "payment_source"]


def _labels(job_dir):
    return {r["record_id"]: r for r in pq.read_table(job_dir / "step7" / "labels.parquet").to_pylist()
            if r["file_id"] == "F9"}


def test_dates_no_bank_statement_covers_hold_step_7_for_a_person(tmp_path):
    """Owner decision 2026-11-14: a person may choose the register only for periods no bank statement covers."""
    job_dir, _, r7 = _job_with_payment_register(tmp_path, dates=UNCOVERED, timeout=False)
    assert r7["status"] == "waiting_person"
    (q,) = _payment_questions(job_dir)
    assert q["blocks_gate"] and q["conservative_option"] == "A"
    assert [o["choice"] for o in q["options"]] == ["records", "count"]


def test_with_no_answer_the_register_stays_records_only_and_is_listed_for_sign_off(tmp_path):
    job_dir, _, r7 = _job_with_payment_register(tmp_path, dates=UNCOVERED)
    assert all(lab["feeds"] == "no" for lab in _labels(job_dir).values())
    signoff = json.loads((job_dir / "step7" / "signoff_items.json").read_text(encoding="utf-8"))
    assert any(i["kind"] == "payment_source_assumed" for i in signoff)


def test_when_a_person_counts_it_only_the_uncovered_payments_feed_and_are_sorted_like_bank_lines(tmp_path):
    ans = {"payment_source": "F9", "choice": "count", "by": "00000000-0000-4000-8000-000000000002"}
    # a payee the client's label memory knows (testdata/sample_in/statement/label_memory_seed.json: packing)
    job_dir, _, r7 = _job_with_payment_register(tmp_path, dates=UNCOVERED, answers=[ans], payees=["Prime Packaging"])
    labels = _labels(job_dir)
    first, *rest = (labels[k] for k in sorted(labels))
    assert first["feeds"] == "yes" and first["bank_account"] == "" and first["party_key"]
    assert first["category"] == "packing" and first["label_source"] != "not_used:payment_register"
    assert first["payee_kind"] in ("person", "not_person", "unconfirmed")
    assert all(lab["feeds"] == "no" for lab in rest)        # dated where a bank statement counts: never twice
