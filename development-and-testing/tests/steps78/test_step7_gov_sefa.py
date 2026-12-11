"""Government tables and SEFA through the real steps 6, 7 and 8 (contract v34, owner 2026-11-14: records only). Step 7
asks nothing about them: each record gets the plain label (no party, category n/a, feeds yes); step 8 builds one row
per record in `record_tables` in both engines, and no figure uses them. The pack's Indian synthetic sample (06 §3.5
G-IN) with one synthetic file of each type; every name and figure is made up (S6)."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pyarrow.parquet as pq

from pg.efm.step8 import run_step8
from test_efm_record_fields import _envelope

TYPES = {"F10": ("government_tables", ["table", "line_label", "line_number", "column", "value"]),
         "F11": ("sefa", ["aln", "program", "federal_agency", "pass_through", "amount"])}


def _job(tmp_path):
    import ledger_fixture as LF
    from pg.freeze.step6 import run_step6
    from scripts import sample_steps as S

    job_dir, job = S.prepare(regenerate=False, data_dir=tmp_path, sample=LF.SAMPLE)
    envs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((LF.SAMPLE / "proved").glob("*.extraction.json"))]
    for fid, (doc_type, cols) in TYPES.items():
        env = _envelope(doc_type, n_records=2)
        env.update(file_id=fid, doc=f"{fid}-{doc_type}.csv", controls={})
        for n, rec in enumerate(env["records"], 1):
            rec["record_id"] = f"{fid}-R{n:03d}"
        with (job_dir / "files" / env["doc"]).open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(cols)
            for r in env["records"]:
                w.writerow([r["printed"][k] for k in cols])
        envs.append(env)
    originals = {e["file_id"]: job_dir / "files" / e["doc"] for e in envs}
    r6 = run_step6(job_dir, job=job, extractions=envs, trust={e["file_id"]: "single" for e in envs}, originals=originals)
    assert r6["status"] == "passed", r6["problems"]
    return job_dir, LF, LF.step7(job_dir, job, tmp_path, extra_answers=(), timeout=True)


def test_step_7_labels_them_plainly_and_asks_nothing(tmp_path):
    job_dir, _, r7 = _job(tmp_path)
    assert r7["status"] == "passed", r7["problems"]
    labels = [r for r in pq.read_table(job_dir / "step7" / "labels.parquet").to_pylist() if r["file_id"] in TYPES]
    assert len(labels) == 4
    for lab in labels:
        assert not lab["party_key"] and lab["category"] == "n/a" and lab["feeds"] == "yes" and lab["hold"] == "no"
    qs = json.loads((job_dir / "step7" / "questions.json").read_text(encoding="utf-8"))
    assert not [q for q in qs if set(q.get("files") or []) & {f"{f}-{t}.csv" for f, (t, _) in TYPES.items()}]


def test_step_8_builds_their_rows_in_both_engines_and_no_figure_uses_them(tmp_path):
    job_dir, LF, _ = _job(tmp_path)
    r8 = run_step8(job_dir, replay_dir=LF.SAMPLE / "replay")
    assert r8["status"] == "passed", r8.get("problems")
    py = (job_dir / "step8" / "engine_py.json").read_bytes()
    sql = (job_dir / "step8" / "engine_sql.json").read_bytes()
    assert py == sql
    payload = json.loads(py)
    want = {"F10": "gov", "F11": "sefa"}
    for fid, doc_type in want.items():
        entry = next(e for e in payload["record_tables"] if e["file_id"] == fid)
        assert entry["doc_type"] == doc_type and entry["rows"] == 2
    # no figure can use them: the approved registry loads (its lint refuses a formula selecting gov or sefa rows, see
    # test_registry_v34_types) and no metric needs either file type
    import yaml
    from pg.compute.registry import load_metrics
    load_metrics()
    metrics = yaml.safe_load(open(Path(__file__).resolve().parents[3] / "registry" / "metrics.yaml", encoding="utf-8"))["metrics"]
    for m in metrics:
        assert not {"government_tables", "sefa"} & set(m.get("sources_required") or []), m["id"]
        assert "doc_type = gov" not in m.get("formula", "") and "sefa" not in m.get("formula", ""), m["id"]
