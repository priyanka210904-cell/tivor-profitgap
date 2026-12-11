"""A payroll register through the real steps 6, 7 and 8 (contract v34, owner 2026-11-14). Step 7 asks nothing about it:
each record gets the plain label (no party, category n/a, counts yes; employee names are never party names). Step 8
builds one `payroll` row per record that has a pay date, in both engines byte for byte, and the step-8 tester's view of
the model holds them as money out (gross). The pack's Indian synthetic sample (06 §3.5 G-IN) with one synthetic payroll
file; every name and figure is made up (S6)."""

from __future__ import annotations

import csv
import json
from decimal import Decimal

import pyarrow.parquet as pq

from pg.efm.step8 import run_step8
from test_efm_record_fields import _envelope

COLS = ["employee_ref", "period", "pay_date", "gross", "overtime", "net"]


def _job(tmp_path):
    import ledger_fixture as LF
    from pg.freeze.step6 import run_step6
    from scripts import sample_steps as S

    job_dir, job = S.prepare(regenerate=False, data_dir=tmp_path, sample=LF.SAMPLE)
    envs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((LF.SAMPLE / "proved").glob("*.extraction.json"))]
    env = _envelope("payroll_register", n_records=2)
    env.update(file_id="F12", doc="F12-payroll.csv", controls={})
    for n, rec in enumerate(env["records"], 1):
        rec["record_id"] = f"F12-R{n:03d}"
    with (job_dir / "files" / env["doc"]).open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(COLS)
        for r in env["records"]:
            w.writerow([r["printed"].get(k, "") for k in COLS])
    envs.append(env)
    originals = {e["file_id"]: job_dir / "files" / e["doc"] for e in envs}
    r6 = run_step6(job_dir, job=job, extractions=envs, trust={e["file_id"]: "single" for e in envs}, originals=originals)
    assert r6["status"] == "passed", r6["problems"]
    return job_dir, LF, env, LF.step7(job_dir, job, tmp_path, extra_answers=(), timeout=True)


def test_step_7_labels_payroll_plainly_and_asks_nothing(tmp_path):
    job_dir, _, _, r7 = _job(tmp_path)
    assert r7["status"] == "passed", r7["problems"]
    labels = [r for r in pq.read_table(job_dir / "step7" / "labels.parquet").to_pylist() if r["file_id"] == "F12"]
    assert len(labels) == 2
    for lab in labels:
        assert not lab["party_key"] and lab["category"] == "n/a" and lab["feeds"] == "yes" and lab["hold"] == "no"
    qs = json.loads((job_dir / "step7" / "questions.json").read_text(encoding="utf-8"))
    assert not [q for q in qs if "F12-payroll.csv" in (q.get("files") or [])]


def test_step_8_builds_payroll_rows_in_both_engines_and_the_tester_sees_gross_as_money_out(tmp_path):
    from pg.compute.inputs import latest_fact_store
    from pg.efm.step8 import model_records_of
    from pg.core import canonical

    job_dir, LF, env, _ = _job(tmp_path)
    r8 = run_step8(job_dir, replay_dir=LF.SAMPLE / "replay")
    assert r8["status"] == "passed", r8.get("problems")
    py = (job_dir / "step8" / "engine_py.json").read_bytes()
    assert py == (job_dir / "step8" / "engine_sql.json").read_bytes()
    entry = next(e for e in json.loads(py)["record_tables"] if e["file_id"] == "F12")
    assert entry["doc_type"] == "payroll" and entry["rows"] == 2
    efm = max((job_dir / "step8" / "efm").glob("v*"), key=lambda d: int(d.name[1:]))   # the locked model step 8 wrote
    manifest = canonical.read(latest_fact_store(job_dir) / "manifest.json")
    seen = {r["record_id"]: r for r in model_records_of(efm, manifest) if r["file_id"] == "F12"}
    assert len(seen) == 2
    for rec in env["records"]:        # independent truth: the gross and pay date written into the file
        row = seen[rec["record_id"]]
        assert row["direction"] == "out" and Decimal(row["amount"]) == Decimal(rec["printed"]["gross"].replace(",", ""))
        assert row["date"] == str(rec["pay_date"])
