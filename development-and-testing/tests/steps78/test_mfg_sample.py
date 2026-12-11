"""Steps 6–8 on the second US sample: a machine shop with a July–June fiscal year (development-and-testing/testdata/sample_mfg).

Every label and figure is checked against the generator's own answer key (worked out in integer cents), never
against the engines' output.
"""

import json
from decimal import Decimal

import pytest

from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.compute_sql import engine as engine_sql
from pg.core import canonical
from pg.core.registry import ROOT
from pg.efm.step8 import run_step8
from scripts import sample_steps as S

SAMPLE_MFG = ROOT / "development-and-testing" / "testdata" / "sample_mfg"
KEY = json.loads((SAMPLE_MFG / "key.json").read_text(encoding="utf-8"))


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    base = tmp_path_factory.mktemp("mfg")
    job_dir, job = S.prepare(regenerate=False, data_dir=base, sample=SAMPLE_MFG)
    r6 = S.step6(job_dir, job, sample=SAMPLE_MFG)
    r7 = S.step7(job_dir, job, data_dir=base, sample=SAMPLE_MFG)
    # Contract v8 (owner decision Q16): F1-R0410 fits two invoices within the tolerance, so it is left unmatched for a
    # person; the person's answer is the payment the generator planted (its key), pinned for the re-run.
    (job_dir / "step8a").mkdir()
    canonical.write(job_dir / "step8a" / "pinned_matches.json", {"pins": [PIN]})
    r8 = run_step8(job_dir, replay_dir=SAMPLE_MFG / "replay") if r7["status"] == "passed" else None
    return {"job_dir": job_dir, "r6": r6, "r7": r7, "r8": r8}


PIN = {"receipt_id": "F1-R0410", "invoice_ids": KEY["matches"]["F1-R0410"], "pass": "tolerance"}


def test_before_the_persons_answer_two_payments_are_ambiguous_and_left_out(run, tmp_path):
    """Q16: without the pin, F1-R0410 fits F2-R0161 and F2-R0171 within the tolerance; it stays unmatched, so both
    invoices stay open and the later F1-R0432 fits both too. Customer collections are lower by exactly those two
    payments, both engines agreeing."""
    import shutil
    from pg.compute.inputs import load_inputs
    from pg.compute_py import engine as engine_py
    from pg.compute_sql import engine as engine_sql
    job = shutil.copytree(run["job_dir"], tmp_path / "job")
    shutil.rmtree(job / "step8a")
    inputs = load_inputs(job)
    p1, p2 = engine_py.run(inputs), engine_sql.run(inputs)
    assert canonical.dumps(p1) == canonical.dumps(p2)
    amb = {a["receipt_id"]: a["combinations"] for a in p1["matching"]["ambiguous_receipts"]}
    assert amb == {"F1-R0410": [["F2-R0161"], ["F2-R0171"]], "F1-R0432": [["F2-R0161"], ["F2-R0171"]]}
    pinned = load_inputs(run["job_dir"])
    with_pin = engine_py.run(pinned)
    by = {x["receipt_id"]: x for x in with_pin["matching"]["matches"]}
    assert (by["F1-R0410"]["invoice_ids"], by["F1-R0410"]["source"]) == (KEY["matches"]["F1-R0410"], "answer")
    assert (by["F1-R0432"]["invoice_ids"], by["F1-R0432"]["source"]) == (KEY["matches"]["F1-R0432"], "code")
    bank = {r["record_id"]: Decimal(r["amount"]) for r in _read(SAMPLE_MFG / "proved" / "F1.extraction.json")["records"]}
    coll = lambda p: Decimal(next(m["value"] for m in p["metrics"] if m["id"] == "customer_collections"  # noqa: E731
                                  and m["period"] == "ALL"))
    assert coll(with_pin) - coll(p1) == bank["F1-R0410"] + bank["F1-R0432"]


def test_the_generator_writes_the_same_bytes_twice(tmp_path):
    """Deterministic (06 §3.5): regenerating gives exactly the committed files."""
    import runpy
    runpy.run_path(str(SAMPLE_MFG / "generate.py"), run_name="sample_mfg")["main"](tmp_path)
    for rel in ("key.json", "facts.json", "proved/F1.extraction.json", "proved/F2.extraction.json",
                "replay/label_vote_1.json", "source/bank_operating_FY2024-FY2025.csv"):
        assert (tmp_path / rel).read_bytes() == (SAMPLE_MFG / rel).read_bytes(), rel


def test_step6_and_step7_pass(run):
    assert run["r6"]["status"] == "passed", run["r6"]["problems"]
    assert run["r7"]["status"] == "passed", run["r7"]["problems"]


def test_every_line_ends_with_the_label_the_key_expects(run):
    labels = _read(run["job_dir"] / "step7" / "labels.json")
    wrong = {rid: (labels[rid]["category"], want) for rid, want in KEY["expected_labels"].items()
             if labels[rid]["category"] != want}
    assert wrong == {}, list(wrong.items())[:5]


def test_each_labelling_route_is_used(run):
    """Rules, fact file (lender, related party, classification), memory, vote and person all label something."""
    labels = _read(run["job_dir"] / "step7" / "labels.json")
    sources = {lab["label_source"].split(":")[0] for lab in labels.values()}
    assert {"rule", "fact", "memory", "vote", "person", "question"} <= sources, sources
    assert any(lab["label_source"] == "fact:F-0005" for lab in labels.values())      # the landlord, by classification


def test_cross_client_memory_needs_two_clients(run):
    """Roadway (2 other clients) comes from memory; Tristate (1 other client) must be voted and asked instead."""
    labels = _read(run["job_dir"] / "step7" / "labels.json")
    bank = _read(SAMPLE_MFG / "proved" / "F1.extraction.json")["records"]
    src = lambda word: {labels[r["record_id"]]["label_source"] for r in bank if word in r["description"]}  # noqa: E731
    assert src("ROADWAY FREIGHT") == {"memory:global"} or all(s.startswith("memory") for s in src("ROADWAY FREIGHT"))
    assert not any(s.startswith("memory") for s in src("TRISTATE ELECTRIC"))


def test_the_name_nobody_answers_ends_unsorted_and_assumed(run):
    labels = _read(run["job_dir"] / "step7" / "labels.json")
    bank = _read(SAMPLE_MFG / "proved" / "F1.extraction.json")["records"]
    auction = [labels[r["record_id"]] for r in bank if "OAKMONT AUCTION" in r["description"]]
    assert auction and all(lab["category"] == "unsorted_assumed" and lab["tag"] == "A" for lab in auction)


def test_a_deposit_after_the_reference_is_held_and_asked(run):
    labels = _read(run["job_dir"] / "step7" / "labels.json")
    for rid in KEY["x17_held"]:
        assert labels[rid]["category"] == "customer_receipts" and labels[rid]["hold"] == "yes", rid


def test_step8_passes_and_the_engines_agree(run):
    assert run["r8"] is not None and run["r8"]["status"] == "passed", run["r8"] and run["r8"]["problems"]
    inputs = load_inputs(run["job_dir"])
    assert canonical.dumps(engine_py.run(inputs)) == canonical.dumps(engine_sql.run(inputs))


def test_the_periods_are_july_to_june_fiscal_years(run):
    efm = _read(run["job_dir"] / "step8" / "efm" / "v1" / "efm.json")
    # v39: every calendar month from the first to the last dated record of the answer key follows the years and quarters
    dates = sorted(r["date"] for p in (SAMPLE_MFG / "proved").glob("*.json")
                   for r in json.loads(p.read_text(encoding="utf-8"))["records"] if r.get("date"))
    (y, m), end = (int(dates[0][:4]), int(dates[0][5:7])), (int(dates[-1][:4]), int(dates[-1][5:7]))
    months = []
    while (y, m) <= end:
        months.append(f"M{y}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    assert (months[0], months[-1], len(months)) == ("M2023-07", "M2025-06", 24)
    assert efm["periods"] == [p for fy in ("FY2024", "FY2025") for p in [fy] + [f"{fy}Q{q}" for q in range(1, 5)]] + months   # ALL implied (04 §10.3)
    figs = {(m["id"], m["period"]): Decimal(m["value"]) for m in efm["metrics"] if m["value"] is not None}
    for fy in ("FY2024", "FY2025"):   # Q1 is July–September: the four quarters add up to the year
        assert sum(figs[("revenue_invoiced", f"{fy}Q{q}")] for q in range(1, 5)) == figs[("revenue_invoiced", fy)]


@pytest.mark.parametrize("period", sorted(KEY["metrics"]))
def test_every_key_figure_matches_in_the_locked_model(run, period):
    efm = _read(run["job_dir"] / "step8" / "efm" / "v1" / "efm.json")
    figs = {(m["id"], m["period"]): m for m in efm["metrics"]}
    wrong = {mid: (figs[(mid, period)]["value"], want) for mid, want in KEY["metrics"][period].items()
             if (mid, period) in figs and (figs[(mid, period)]["value"] is None
                                          or Decimal(figs[(mid, period)]["value"]) != Decimal(want))}
    missing = [mid for mid in KEY["metrics"][period] if (mid, period) not in figs]
    assert wrong == {} and missing == [], (wrong, missing)
