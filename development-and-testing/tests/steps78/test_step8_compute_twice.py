"""Step 8: compute twice and lock the model (04 §3 step 8, §10.6; 06 U-CMPT-01, U-CMPT-02, W-07, EFM-T01/T02, C-T05, C-T06).

These tests need BOTH engines. Engine 2 (pg.compute_sql) is written separately; they are skipped until it exists.
"""

import copy
import json
import random
from datetime import date, timedelta
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from helpers import SAMPLE, copy_job, job_through_step7
from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.core import canonical
from pg.efm.build import efm_hash_ok
from pg.efm.step8 import run_step8
from pg.freeze.store import freeze
from pg.labels.registry import load_labels

engine_sql = pytest.importorskip("pg.compute_sql.engine")
if not hasattr(engine_sql, "run"):
    pytest.skip("engine 2 is not built yet", allow_module_level=True)

REPLAY = SAMPLE / "replay"


@pytest.fixture(scope="module")
def after7(tmp_path_factory):
    base = tmp_path_factory.mktemp("s8")
    job_dir, job, _, r7 = job_through_step7(base)
    assert r7["status"] == "passed"
    return job_dir


@pytest.fixture(scope="module")
def step8(after7):
    r8 = run_step8(after7, replay_dir=REPLAY)
    efm = json.loads((after7 / "step8" / "efm" / "v1" / "efm.json").read_text(encoding="utf-8"))
    return after7, r8, efm


def test_step8_passes_and_the_engines_agree_byte_for_byte(step8):
    """W-07 / R-036."""
    job_dir, r8, efm = step8
    assert r8["status"] == "passed", (r8["problems"], json.loads((job_dir / "step8" / "compare.json").read_text())
                                      .get("differences", [])[:3])
    assert (job_dir / "step8" / "engine_py.json").read_bytes() == (job_dir / "step8" / "engine_sql.json").read_bytes()
    assert efm_hash_ok(efm)


def test_the_tester_recomputed_ten_headline_metrics_in_blind_mode(step8):
    job_dir, r8, _ = step8
    log = json.loads((job_dir / "step8" / "verify_queries.json").read_text(encoding="utf-8"))
    recomputes = [q for q in log if q["fn"] == "recompute"]
    assert len(recomputes) == 10
    assert all(q["mode"] == "blind" and set(q["rows"][0]) == {"sql_value", "status"} for q in recomputes)


def test_figures_carry_status_tag_and_provenance(step8):
    _, _, efm = step8
    figs = {(m["id"], m["period"]): m for m in efm["metrics"]}
    assert figs[("revenue_invoiced", "FY2023")]["status"] == "single_source"     # one version of the register
    assert figs[("after_interest_cash", "FY2022")]["tag"] == "D"
    # owner decision 5 (X4 b, 2026-10-15): the FY2023 advance's question timed out, so the figures built on matching
    # in FY2023 are assumptions (test_owner_decisions_3_6.py checks which ones)
    assert figs[("after_interest_cash", "FY2023")]["tag"] == "A"
    assert figs[("debt_outstanding", "FY2023")]["status"] == "not_measurable"
    assert figs[("debt_outstanding", "FY2023")]["if_missing"].startswith("Needs the lender's statement")
    assert all(m["tag"] in ("V", "D", "A") for m in efm["metrics"] if m["status"] != "not_measurable")
    assert not any(m["status"] == "verified" for m in efm["metrics"])   # nothing here is two-source proven (N14)


def test_xtests(step8):
    _, _, efm = step8
    res = {(x["id"], x["period"]): x for x in efm["xtests"]}
    for p in ("FY2022", "FY2023", "ALL"):
        for xid in ("X-01", "X-02", "X-03", "X-04"):
            assert res[(xid, p)]["result"] == "pass", (xid, p, res[(xid, p)])
    assert res[("X-05", "FY2022->FY2023")]["result"] == "pass"
    assert res[("X-06", "FY2023")]["result"] == "question"                   # debt needs the lender's statement
    assert res[("X-06", "FY2023")]["detail"]["implied_average_balance"]
    assert any(x["id"] == "X-17" for x in efm["xtests"])


def test_every_record_field_reaches_the_model(step8):
    """EFM-T01 / EFM-T02 (04 §10.4 rule 7)."""
    job_dir, _, _ = step8
    store = sorted((job_dir / "step6" / "fact_store").glob("v*"))[-1]
    schema = json.loads((job_dir / "step8" / "efm" / "v1" / "record_schema.json").read_text(encoding="utf-8"))
    for fid in ("F1", "F2"):
        frozen = pq.read_table(store / "records" / f"{fid}.parquet")
        model = pq.read_table(job_dir / "step8" / "efm" / "v1" / "records" / f"{fid}.parquet")
        for col in frozen.schema.names:
            assert col in model.schema.names, col
            assert model.column(col).to_pylist() == frozen.column(col).to_pylist(), col
        assert model.schema.names in schema.values()


def test_a_one_cent_engine_bug_stops_the_job(after7, tmp_path):
    """U-CMPT-02 / C-T05: engines differ -> escalated, report_bug only, no model built, no retry."""
    job_dir = copy_job(after7, tmp_path / "job")

    def buggy(inputs):
        p = engine_py.run(inputs)
        bad = copy.deepcopy(p)
        m = next(m for m in bad["metrics"] if m["id"] == "operating_spend" and m["period"] == "FY2023")
        m["value"] = str(round_cents(m["value"]))
        return bad

    efm = job_dir / "step8" / "efm"
    before = sorted(p.relative_to(efm).as_posix() for p in efm.rglob("*")) if efm.exists() else []
    r = run_step8(job_dir, replay_dir=REPLAY, engine_sql_run=buggy)
    assert r["status"] == "escalated" and r["escalation"]["choices"] == ["report_bug"]
    # no model built by this run; versions built earlier are kept unchanged (04 §10.4 rule 4)
    assert (sorted(p.relative_to(efm).as_posix() for p in efm.rglob("*")) if efm.exists() else []) == before
    diffs = json.loads((job_dir / "step8" / "compare.json").read_text(encoding="utf-8"))["differences"]
    assert diffs[0]["where"] == "metric operating_spend@FY2023"


def round_cents(value: str):
    from decimal import Decimal
    return Decimal(value) + Decimal("0.010000")


def test_clean_rerun_gives_the_same_model_hash(after7, step8, tmp_path):
    """C-T06 / R-131."""
    _, _, efm = step8
    job_dir = copy_job(after7, tmp_path / "job")
    run_step8(job_dir, replay_dir=REPLAY)
    again = json.loads((job_dir / "step8" / "efm" / "v1" / "efm.json").read_text(encoding="utf-8"))
    assert again["efm_sha256"] == efm["efm_sha256"]


def test_step8_is_locked_until_step7_passes(after7, tmp_path):
    job_dir = copy_job(after7, tmp_path / "job")
    g = json.loads((job_dir / "step7" / "gate.json").read_text(encoding="utf-8"))
    g["status"] = "waiting_person"
    (job_dir / "step7" / "gate.json").write_text(json.dumps(g), encoding="utf-8")
    assert run_step8(job_dir, replay_dir=REPLAY)["status"] == "locked"


def test_a_tester_citing_the_wrong_query_is_refused(after7, tmp_path):
    job_dir = copy_job(after7, tmp_path / "job")
    replay = tmp_path / "replay"
    replay.mkdir()
    data = json.loads((REPLAY / "compute_test.json").read_text(encoding="utf-8"))
    data["submission"]["recomputations"][0]["query_ids"] = ["VQ-0001"]      # the explain query, not a recompute
    (replay / "compute_test.json").write_text(json.dumps(data), encoding="utf-8")
    r = run_step8(job_dir, replay_dir=replay)
    assert r["status"] == "escalated" and not r["checks"]["tester_submission_accepted"]


# ---------------- U-CMPT-01: byte-equal on generated ledgers ----------------

LABELS_SCHEMA = pa.schema([("record_id", pa.string()), ("file_id", pa.string()), ("party_key", pa.string()),
                           ("category", pa.string()), ("label_source", pa.string()), ("tag", pa.string()),
                           ("hold", pa.string())])


def _money(cents: int) -> str:
    return f"{'-' if cents < 0 else ''}{abs(cents) // 100}.{abs(cents) % 100:02d}"


def random_job(base: Path, seed: int) -> Path:
    rng = random.Random(seed)
    cats = load_labels().categories
    ins = [k for k, c in cats.items() if c.direction == "in"] + ["unsorted_assumed"]
    outs = [k for k, c in cats.items() if c.direction == "out"] + ["unsorted_assumed"]
    parties = [f"PK-{i:04d}" for i in range(1, 7)]
    start = date(2022, 1, 1)
    invoices, bank = [], []
    for i in range(rng.randint(5, 40)):
        lines = [{"qty": str(q), "unit": "case", "rate": _money(r), "value": _money(q * r), "description": "item"}
                 for q, r in ((rng.randint(1, 50), rng.randint(100, 9000)) for _ in range(rng.randint(1, 3)))]
        total = sum(int(ln["qty"]) * int(ln["rate"].replace(".", "")) for ln in lines)
        if rng.random() < 0.05:
            total, lines = -total, [dict(ln, qty="-" + ln["qty"], value="-" + ln["value"]) for ln in lines]
        d = start + timedelta(days=rng.randint(0, 729))
        invoices.append((d, f"INV-{i:04d}", rng.choice(parties[:4]), total, lines))
    invoices.sort()
    for d, no, pk, total, _ in invoices:
        if total > 0 and rng.random() < 0.7:
            amt = total - (rng.choice([0, 0, 0, 500]) if total > 200000 else 0)
            bank.append((d + timedelta(days=rng.randint(0, 60)), amt, pk, "customer_receipts"))
    for _ in range(rng.randint(5, 60)):
        sign = rng.choice([1, -1])
        bank.append((start + timedelta(days=rng.randint(0, 729)), sign * rng.randint(1, 5_000_000),
                     rng.choice(parties), rng.choice(ins if sign > 0 else outs)))
    for _ in range(rng.randint(0, 3)):  # zero-amount lines (contract v2): direction `in`, never matched
        bank.append((start + timedelta(days=rng.randint(0, 729)), 0, rng.choice(parties[:4]),
                     rng.choice(["customer_receipts", "unsorted_assumed", "bank_charges"])))
    bank.sort(key=lambda b: b[0])
    bal = rng.randint(0, 10_000_000)
    brecs, labels = [], []
    for n, (d, amt, pk, cat) in enumerate(bank, start=1):
        bal += amt
        rid = f"F1-R{n:04d}"
        brecs.append({"record_id": rid, "seq": n, "locator": {"kind": "csv", "line": n + 2, "field": 3},
                      "printed": {"date": d.isoformat(), "amount": _money(amt), "balance": _money(bal)}, "flags": [],
                      "date": d.isoformat(),
                      "description": f"LINE {n}", "amount": _money(amt), "group": None, "check_number": None,
                      "balance": _money(bal)})
        labels.append({"record_id": rid, "file_id": "F1", "party_key": pk, "category": cat, "label_source": "test",
                       "tag": "A" if cat == "unsorted_assumed" else "V", "hold": "yes" if rng.random() < 0.03 else "no"})
    srecs = []
    for n, (d, no, pk, total, lines) in enumerate(invoices, start=1):
        rid = f"F2-R{n:04d}"
        srecs.append({"record_id": rid, "seq": n, "locator": {"kind": "csv", "line": n + 1, "field": 9},
                      "printed": {"date": d.isoformat(), "amount": _money(total)}, "flags": [], "invoice_no": no,
                      "date": d.isoformat(), "customer": pk, "amount": _money(total), "lines": lines,
                      "units_from_text": None})
        labels.append({"record_id": rid, "file_id": "F2", "party_key": pk, "category": "n/a",
                       "label_source": "not_labelled", "tag": "V", "hold": "no"})
    job_dir = base / f"job{seed}"
    (job_dir / "step7").mkdir(parents=True)
    (job_dir / "job.json").write_text(json.dumps({"job_id": f"J-{seed}", "job_code": f"J-{seed}", "country": "US",
                                                   "currency": "USD", "fy_start_month": 1}), encoding="utf-8")
    env = lambda fid, dt, recs: {"file_id": fid, "doc": fid, "doc_type": dt, "status": "extracted",  # noqa: E731
                                 "file_sha256": "0" * 64, "currency": "USD", "records": recs, "controls": {}}
    files = [env("F1", "bank_statement", brecs)] if brecs else []
    files.append(env("F2", "sales_register", srecs))
    freeze(job_dir / "step6" / "fact_store" / "v1", files, job_id=f"J-{seed}",
           trust={"F1": "single", "F2": "single"})
    pq.write_table(pa.Table.from_pylist(sorted(labels, key=lambda r: r["record_id"]), schema=LABELS_SCHEMA),
                   job_dir / "step7" / "labels.parquet")
    return job_dir


def _engines_agree(tmp_path, seed):
    inputs = load_inputs(random_job(tmp_path, seed))
    a, b = canonical.dumps(engine_py.run(inputs)), canonical.dumps(engine_sql.run(inputs))
    if a != b:
        from pg.efm.build import compare
        diffs = compare(json.loads(a), json.loads(b))["differences"][:3]
        pytest.fail(f"engines differ on seed {seed}: {diffs}")


@settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.integers(0, 10**9))
def test_engines_agree_on_generated_ledgers(tmp_path, seed):
    """The normal run: 25 generated ledgers."""
    _engines_agree(tmp_path, seed)


@pytest.mark.slow
@settings(max_examples=200, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.integers(0, 10**9))
def test_UCMPT01_engines_agree_on_200_generated_ledgers(tmp_path, seed):
    """06 U-CMPT-01 at its full size: byte-equal on 200 generated ledgers (owner 2026-10-27: a separate slow test,
    run with `-m slow`; the normal run keeps 25)."""
    _engines_agree(tmp_path, seed)


def test_step8_refuses_data_changed_after_step7(after7, tmp_path):
    """Audit fix 2: a change to the locked data after step 7 stops step 8 before any computing,
    even when the change keeps the balances consistent."""
    from decimal import Decimal
    job_dir = copy_job(after7, tmp_path / "job")
    f1 = sorted((job_dir / "step6" / "fact_store").glob("v*"))[-1] / "records" / "F1.parquet"
    t = pq.read_table(f1)
    desc = t.column("description").to_pylist()
    desc[3] = desc[3] + " X"                       # no money changed, no balance broken
    pq.write_table(t.set_column(t.schema.get_field_index("description"), "description",
                                pa.array(desc, pa.string())), f1)
    r = run_step8(job_dir, replay_dir=REPLAY)
    assert r["status"] == "escalated" and r["checks"] == {"inputs_unchanged": False}
    assert not (job_dir / "step8" / "engine_py.json").exists()


# ---------------- Step 8 input integrity (audit fix 2): expected fingerprints come from steps 6 and 7 ----------------

def _gate(job_dir, step):
    return json.loads((job_dir / f"step{step}" / "gate.json").read_text(encoding="utf-8"))


def _write_gate(job_dir, step, g):
    (job_dir / f"step{step}" / "gate.json").write_text(json.dumps(g), encoding="utf-8")


def _stopped(job_dir, r, text):
    assert r["status"] == "escalated" and r["checks"] == {"inputs_unchanged": False}, r
    assert any(text in p for p in r["problems"]), r["problems"]
    assert r["escalation"]["choices"] == ["report_bug"]
    assert not (job_dir / "step8" / "engine_py.json").exists()      # nothing was computed


def test_step8_records_and_checks_both_fingerprints_on_valid_inputs(step8):
    job_dir, r8, efm = step8
    g6, g7 = _gate(job_dir, 6), _gate(job_dir, 7)
    assert g6["merkle_root"] == g7["fact_store"] == efm["built_from"]["fact_store"].split(":")[1]
    assert g7["labels_sha256"] == efm["built_from"]["labels"]
    assert r8["status"] == "passed" and r8["checks"]["inputs_unchanged"]


def test_step8_refuses_labels_changed_after_step7(after7, tmp_path):
    job_dir = copy_job(after7, tmp_path / "job")
    path = job_dir / "step7" / "labels.parquet"
    t = pq.read_table(path)
    cats = t.column("category").to_pylist()
    i = next(i for i, c in enumerate(cats) if c == "rent")
    cats[i] = "raw_material"                                        # a still-valid category: only the hash can tell
    pq.write_table(t.set_column(t.schema.get_field_index("category"), "category", pa.array(cats, pa.string())), path)
    _stopped(job_dir, run_step8(job_dir, replay_dir=REPLAY), "labels are not the ones step 7's gate passed")


def test_step8_refuses_data_whose_manifest_was_rewritten_to_match(after7, tmp_path):
    """Do not accept a fingerprint regenerated from modified data: re-freezing the changed records makes the
    files agree with their own manifest, but not with steps 6 and 7's records."""
    from pg.freeze.store import content_hash, merkle_root
    job_dir = copy_job(after7, tmp_path / "job")
    store = sorted((job_dir / "step6" / "fact_store").glob("v*"))[-1]
    f1 = store / "records" / "F1.parquet"
    t = pq.read_table(f1)
    desc = t.column("description").to_pylist()
    desc[0] += " X"
    pq.write_table(t.set_column(t.schema.get_field_index("description"), "description", pa.array(desc, pa.string())), f1)
    man = json.loads((store / "manifest.json").read_text(encoding="utf-8"))
    for f in man["files"]:
        f["sha256"] = content_hash(store / "records" / f"{f['file_id']}.parquet")
    man["merkle_root"] = merkle_root({f["file_id"]: f["sha256"] for f in man["files"]})
    (store / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
    r = run_step8(job_dir, replay_dir=REPLAY)
    _stopped(job_dir, r, "not the version step 6 locked")
    assert any("not the version step 7 labelled" in p for p in r["problems"])


@pytest.mark.parametrize("key", ["fact_store", "labels_sha256"])
@pytest.mark.parametrize("bad", ["<missing>", None, 123, "abc", "Z" * 64])
def test_step8_refuses_a_missing_or_malformed_step7_fingerprint(after7, tmp_path, key, bad):
    job_dir = copy_job(after7, tmp_path / "job")
    g7 = _gate(job_dir, 7)
    if bad == "<missing>":
        del g7[key]
    else:
        g7[key] = bad
    _write_gate(job_dir, 7, g7)
    _stopped(job_dir, run_step8(job_dir, replay_dir=REPLAY), f"missing or malformed")


@pytest.mark.parametrize("damage", ["delete_gate", "drop_root", "bad_root"])
def test_step8_refuses_a_missing_or_malformed_step6_fingerprint(after7, tmp_path, damage):
    job_dir = copy_job(after7, tmp_path / "job")
    if damage == "delete_gate":
        (job_dir / "step6" / "gate.json").unlink()
    else:
        g6 = _gate(job_dir, 6)
        if damage == "drop_root":
            del g6["merkle_root"]
        else:
            g6["merkle_root"] = "not-a-hash"
        _write_gate(job_dir, 6, g6)
    _stopped(job_dir, run_step8(job_dir, replay_dir=REPLAY), "step 6's gate record")


@pytest.mark.parametrize("damage", ["labels_missing", "labels_corrupt", "manifest_corrupt", "frozen_file_missing"])
def test_step8_refuses_unreadable_inputs(after7, tmp_path, damage):
    job_dir = copy_job(after7, tmp_path / "job")
    store = sorted((job_dir / "step6" / "fact_store").glob("v*"))[-1]
    if damage == "labels_missing":
        (job_dir / "step7" / "labels.parquet").unlink()
    elif damage == "labels_corrupt":
        (job_dir / "step7" / "labels.parquet").write_bytes(b"not parquet")
    elif damage == "manifest_corrupt":
        (store / "manifest.json").write_text("{ not json", encoding="utf-8")
    else:
        (store / "records" / "F2.parquet").unlink()
    r = run_step8(job_dir, replay_dir=REPLAY)
    expected = "frozen file is missing" if damage == "frozen_file_missing" else "cannot be read"
    _stopped(job_dir, r, expected)


def test_step8_is_locked_or_stopped_when_step7_gate_is_missing_or_corrupt(after7, tmp_path):
    job_dir = copy_job(after7, tmp_path / "job")
    (job_dir / "step7" / "gate.json").unlink()
    assert run_step8(job_dir, replay_dir=REPLAY)["status"] == "locked"
    (job_dir / "step7" / "gate.json").write_text("{ not json", encoding="utf-8")
    r = run_step8(job_dir, replay_dir=REPLAY)
    assert r["status"] == "escalated" and "cannot be read" in r["problems"][0]
