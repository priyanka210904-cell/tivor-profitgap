"""Golden run (AT-5.5, 06 §5.3 G-SYN-01), steps 6-8 on the synthetic golden corpus `testdata/synthetic/corpus`.

The extractions are reader A's output from branch SPC-RNG (steps 4-5) at commit 5baa4fb, copied as data only
(`tests/golden/synthetic/spc_rng/_source.json`): the 8 files whose layer a and layer b passed. The two planted trap
files fail layer a there and are left out; the scan is `cannot_extract`. The tester layer (d) was not run there.

Two differences between SPC-RNG's output and 04 §6.2-§6.3 are bridged here, in the loader, and nowhere else
(PROGRESS deviation D31): a §6.3 field the file does not print is absent instead of null (added as null, "not
printed"), and the printed characters of a split in/out column sit under `amount_in` / `amount_out` instead of
`amount` (the same characters, under the field's own name).

Step 7 and step 8 on this set come next (their replay answers are not recorded yet).
"""

from __future__ import annotations

import hashlib
import json
import shutil
from decimal import Decimal
from pathlib import Path

import pytest

from pg.freeze.step6 import run_step6
from pg.freeze.store import FIELDS, load_manifest, read_records

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = ROOT / "tests" / "golden" / "synthetic" / "spc_rng"
CORPUS = ROOT / "testdata" / "synthetic" / "corpus"
TRUTH = ROOT / "testdata" / "synthetic" / "truth"


def envelopes() -> list[dict]:
    out = []
    for p in sorted(GOLDEN.glob("*.extraction.json")):
        env = json.loads(p.read_text(encoding="utf-8"))
        for rec in env["records"]:
            rec["record_id"] = f"{env['file_id']}.{rec['record_id']}"   # SPC-RNG numbers per file (D31)
            if rec.get("parent_record_id"):
                rec["parent_record_id"] = f"{env['file_id']}.{rec['parent_record_id']}"
            for side in ("amount_in", "amount_out"):
                if side in rec["printed"] and "amount" not in rec["printed"]:
                    rec["printed"]["amount"] = rec["printed"][side]
            for name, _ in FIELDS[env["doc_type"]]:
                rec.setdefault(name, None)
        out.append(env)
    return out


@pytest.fixture(scope="module")
def step6(tmp_path_factory):
    job_dir = tmp_path_factory.mktemp("golden") / "J-GOLDEN-SYN"
    (job_dir / "files").mkdir(parents=True)
    envs = envelopes()
    for env in envs:
        shutil.copyfile(CORPUS / env["doc"], job_dir / "files" / env["doc"])
    r = run_step6(job_dir, job={"job_id": "GOLDEN-SYN", "job_code": "J-GOLDEN-SYN"}, extractions=envs,
                  trust={e["file_id"]: "single" for e in envs},
                  originals={e["file_id"]: job_dir / "files" / e["doc"] for e in envs})
    return job_dir, envs, r


def test_the_copied_extractions_are_the_corpus_files_spc_rng_read():
    src = json.loads((GOLDEN / "_source.json").read_text(encoding="utf-8"))
    assert src["commit"].startswith("5baa4fb") and len(src["files"]) == 8
    for name, f in src["files"].items():
        assert hashlib.sha256((CORPUS / name).read_bytes()).hexdigest() == f["sha256"]


def test_step6_freezes_every_proved_golden_file_and_the_trace_passes(step6):
    _, envs, r = step6
    assert r["status"] == "passed", r["problems"]
    assert len(r["sampled"]) == 20


def test_every_frozen_value_equals_the_answer_key_to_the_cent(step6):
    """Independent truth (CLAUDE.md §4.4): the corpus answer key, never the extraction itself."""
    job_dir, envs, _ = step6
    store = next((job_dir / "step6" / "fact_store").glob("v*"))
    for f in load_manifest(store)["files"]:
        key = json.loads((TRUTH / f"{f['doc']}.json").read_text(encoding="utf-8"))
        rows = read_records(store / "records" / f"{f['file_id']}.parquet")
        assert len(rows) == len(key["records"]), f["doc"]
        money = [n for n, k in FIELDS[f["doc_type"]] if k == "M"]
        checked = 0
        for row, want in zip(rows, key["records"]):
            for name in money:   # the key holds whole cents (`<field>_cents`): converted ÷ 100, exactly (item 1)
                cents = want.get(f"{name}_cents")
                if cents is None:
                    assert row[name] is None or row[name] == 0, (f["doc"], row["record_id"], name)
                    continue
                assert row[name] == Decimal(cents) / 100, (f["doc"], row["record_id"], name, row[name], cents)
                checked += 1
        assert checked, f["doc"]


# ---- steps 7 and 8 on the files the engines take (contract v29: bank statements, card statement, general ledger, trial
# balance). The P&L and balance sheet come with contract v30 and v31 (decision 17 stage 3, approved 2026-10-28).
ENGINE_TYPES = ("bank_statement", "credit_card_statement", "general_ledger", "trial_balance")
JOB = {"client_code": "C-GOLDEN", "client_id": "00000000-0000-4000-8000-0000000000c9",
       "client_name": "Harbor & Pine Provisions LLC (synthetic)", "country": "US", "currency": "USD",
       "fy_start_month": 1, "is_synthetic": True, "job_code": "J-GOLDEN-SYN",
       "job_id": "00000000-0000-4000-8000-0000000000b9"}


@pytest.fixture(scope="module")
def step7(tmp_path_factory):
    return through_step7(tmp_path_factory.mktemp("golden7"), ENGINE_TYPES)


def through_step7(root, types, *, facts=(), answers=()):
    from golden_labels import GoldenProvider
    from pg.core import canonical
    from pg.core.registry import as_int, settings
    from pg.labels.memory import LabelMemory, dev_keys
    from pg.labels.step7 import run_step7_with_retries
    job_dir = root / "jobs" / JOB["job_code"]
    (job_dir / "files").mkdir(parents=True)
    canonical.write(job_dir / "job.json", JOB)
    canonical.write(job_dir / "facts.json", [])
    envs = [e for e in envelopes() if e["doc_type"] in types]
    for env in envs:
        shutil.copyfile(CORPUS / env["doc"], job_dir / "files" / env["doc"])
    r6 = run_step6(job_dir, job=JOB, extractions=envs, trust={e["file_id"]: "single" for e in envs},
                   originals={e["file_id"]: job_dir / "files" / e["doc"] for e in envs})
    ck, pk = dev_keys(root / "dev_keys.json", JOB["client_id"], is_synthetic=True)
    mem = LabelMemory(root / "mem" / "client.json", root / "mem" / "platform.json", JOB["client_id"], ck, pk,
                      as_int(settings()["labels"]["memory_min_clients"]))
    r7 = run_step7_with_retries(job_dir, job=JOB, facts=list(facts), memory=mem, provider=GoldenProvider(),
                                answers=list(answers),
                                timeout_elapsed=True)
    return job_dir, r6, r7


def test_step7_labels_every_golden_bank_line_and_its_gate_passes(step7):
    job_dir, r6, r7 = step7
    assert r6["status"] == "passed" and r7["status"] == "passed", r7.get("problems")
    labels = json.loads((job_dir / "step7" / "labels.json").read_text(encoding="utf-8"))
    names = json.loads((job_dir / "step7" / "names.json").read_text(encoding="utf-8"))
    found = {n["normalised"] for n in names}
    assert {"square", "gusto"} <= found              # US narration prefixes (labels.yaml, 2026-10-28) cut the payee out
    assert not any(n.startswith(("orig co name", "purchase authorized on", "card purchase")) for n in found)
    # lines no vote could settle (no printed payee, a wire name holding money in and out) end unsorted and tagged A
    assumed = {r["party_key"] for r in labels.values() if r["category"] == "unsorted_assumed"}
    assert assumed and all(r["tag"] == "A" for r in labels.values() if r["category"] == "unsorted_assumed")


def test_step6_refuses_record_ids_that_repeat_between_files(tmp_path):
    """Steps 7 and 8 key on record_id across the job: SPC-RNG's per-file numbering (R-0001 in every file) is refused
    by name, never renumbered by step 6."""
    from pg.freeze.store import FreezeError, freeze
    envs = envelopes()[:2]
    for env in envs:
        for rec in env["records"]:
            rec["record_id"] = rec["record_id"].split(".", 1)[1]
    with pytest.raises(FreezeError, match="record ids must be unique in a job"):
        freeze(tmp_path / "v1", envs, job_id="J", trust={e["file_id"]: "single" for e in envs})


def test_each_bank_statement_is_its_own_account_and_the_card_its_card_account(step7):
    """Owner, 2026-10-28: the three banks' statements do not chain, so each is its own account (the questions timed out:
    kept separate, listed for sign-off); the card lines carry card:<last4>."""
    job_dir, _, _ = step7
    labels = json.loads((job_dir / "step7" / "labels.json").read_text(encoding="utf-8"))
    accounts = {r["bank_account"] for r in labels.values() if r["bank_account"]}
    assert accounts == {"main", "statement:credit_union_statement_feb2024", "statement:pacific_business_checking_apr2024",
                        "card:4417"}


@pytest.fixture(scope="module")
def step8(step7):
    from golden_labels import golden_compute_tester
    from pg.efm.step8 import run_step8
    job_dir, _, r7 = step7
    assert r7["status"] == "passed"
    return job_dir, run_step8(job_dir, tester_source=golden_compute_tester)


def test_step8_engines_are_byte_equal_on_the_golden_set_and_g8_passes(step8):
    job_dir, r8 = step8
    cmp = json.loads((job_dir / "step8" / "compare.json").read_text(encoding="utf-8"))
    assert cmp["engines_equal"] and cmp["engine_py_sha256"] == cmp["engine_sql_sha256"]
    assert r8["status"] == "passed", r8.get("problems")


def test_each_bank_files_money_in_and_out_per_year_equal_the_answer_key(step8):
    """Independent truth: the corpus answer key's lines (whole cents), summed per fiscal year by this test."""
    job_dir, _ = step8
    payload = json.loads((job_dir / "step8" / "engine_py.json").read_text(encoding="utf-8"))
    checked = 0
    for bf in payload["bank_files"]:
        key = json.loads((TRUTH / f"{bf['file_id']}.pdf.json").read_text(encoding="utf-8"))             if (TRUTH / f"{bf['file_id']}.pdf.json").exists() else             json.loads((TRUTH / f"{bf['file_id']}.docx.json").read_text(encoding="utf-8"))
        for fy, got in bf["periods"].items():
            year = int(fy[2:])
            lines = [Decimal(r["amount_cents"]) / 100 for r in key["records"] if int(r["date"][:4]) == year]
            assert Decimal(got["money_in"]) == sum((x for x in lines if x > 0), Decimal(0)), (bf["file_id"], fy)
            assert Decimal(got["money_out"]) == sum((-x for x in lines if x < 0), Decimal(0)), (bf["file_id"], fy)
            checked += 1
    assert checked >= 3


# ---- all 8 golden files (contract v30: P&L, v31: balance sheet). Step 7 does not yet date a balance sheet (the
# proposal's build order: "step 7 (card labels, balance-sheet date)"), so its lines are left out until it does.

@pytest.fixture(scope="module")
def step8_all(tmp_path_factory):
    from golden_labels import golden_compute_tester
    from pg.efm.step8 import run_step8
    job_dir, _, r7 = through_step7(tmp_path_factory.mktemp("golden8all"), tuple({e["doc_type"] for e in envelopes()}))
    assert r7["status"] == "passed", r7.get("problems")
    return job_dir, run_step8(job_dir, tester_source=golden_compute_tester)


def test_step8_engines_are_byte_equal_on_all_8_golden_files_and_g8_passes(step8_all):
    job_dir, r8 = step8_all
    cmp = json.loads((job_dir / "step8" / "compare.json").read_text(encoding="utf-8"))
    assert cmp["engines_equal"] and cmp["engine_py_sha256"] == cmp["engine_sql_sha256"]
    assert r8["status"] == "passed", r8.get("problems")
