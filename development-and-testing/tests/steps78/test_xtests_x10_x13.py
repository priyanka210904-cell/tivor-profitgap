"""Cross-metric checks X-10 … X-13 (04 §10.5; R-037; audit defect A7, code-only part).

On the US sample's files (bank statements and sales registers) these checks can only report `not_measurable` with
the reason (X-13's comparison with a packing-credit ledger is tested on the Indian sample, test_indian_sample.py). Where a file they compare against is present, the comparison is not built yet, so a
blocking check fails and a question check asks: never a silent pass. These are 04 §10.5's ids; 06 §8 uses X-10 … X-13
for different tests.
"""

import copy
import json

import pytest

from helpers import SAMPLE, job_through_step7
from pg.core.decimal_ctx import D
from pg.core.registry import settings
from pg.efm.step8 import gate8, run_step8
from pg.labels.registry import load_labels
from pg.xtests import run_xtests

FYS = ["FY2022", "FY2023"]
SAMPLE_TYPES = {"bank_statement", "sales_register"}


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    job_dir, _, _, r7 = job_through_step7(tmp_path_factory.mktemp("x10"))
    assert r7["status"] == "passed"
    r8 = run_step8(job_dir, replay_dir=SAMPLE / "replay")
    efm = json.loads((job_dir / "step8" / "efm" / "v1" / "efm.json").read_text(encoding="utf-8"))
    payload = json.loads((job_dir / "step8" / "engine_py.json").read_text(encoding="utf-8"))
    facts = json.loads((job_dir / "facts.json").read_text(encoding="utf-8"))
    return r8, efm, payload, facts


def _run(payload, facts, doc_types):
    """run_xtests exactly as step 8 calls it, with the given facts and locked document types."""
    st = settings()
    band = st["xtests"]["interest_band_us"]
    return run_xtests(payload, fiscal_years=FYS, facts=facts, tolerance=D(st["cross_metric_tolerance"]),
                      interest_band=(D(band[0]), D(band[1])), x07_drop=D(st["xtests"]["x07_interest_drop"]),
                      matched_share_floor=D(st["matching"]["question_below_matched_share"]),
                      operating={k for k, c in load_labels().categories.items() if c.operating},
                      step7_x17=[], doc_types=doc_types)


def _rows(xtests, xid):
    return {x["period"]: x for x in xtests if x["id"] == xid}


def _gate(xtests):
    return gate8({"xtests": xtests, "engines_equal": True, "tester": {"accepted": True, "mismatches": []},
                  "efm_hash_ok": True})


def _fact(fid, kind, v, status="active"):
    return {"fact_id": fid, "kind": kind, "subject": kind, "status": status, "value": {"type": "text", "v": v}}


# ---- on the sample: every check reports, none passes silently, step 8 still passes ----

def test_the_sample_model_carries_x10_to_x13_with_reasons(sample):
    r8, efm, _, _ = sample
    assert r8["status"] == "passed", r8["problems"]
    figs = {(m["id"], m["period"]): m["value"] for m in efm["metrics"]}
    for xid, periods in (("X-10", FYS), ("X-11", FYS), ("X-12", FYS), ("X-13", ["ALL"])):
        rows = _rows(efm["xtests"], xid)
        assert sorted(rows) == sorted(periods), xid
        assert all(r["result"] == "not_measurable" and r["detail"]["reason"] for r in rows.values()), xid
    for p in FYS:
        assert _rows(efm["xtests"], "X-12")[p]["detail"]["related_party_net"] == figs[("related_party_net", p)]
        assert _rows(efm["xtests"], "X-10")[p]["detail"]["units_sold"] == figs[("units_sold", p)]


# ---- X-10 ----

def test_x10_is_a_question_check_that_never_passes_without_a_range(sample):
    _, _, payload, facts = sample
    rows = _rows(_run(payload, facts, SAMPLE_TYPES), "X-10")
    assert all(r["type"] == "question" and r["result"] == "not_measurable" for r in rows.values())
    assert rows["FY2023"]["detail"]["reason"] == "no physical range per shipment is set for this client's industry"


# ---- X-11 ----

@pytest.mark.parametrize("extra,kind,result", [
    (set(), "question", "not_measurable"),
    ({"profit_and_loss"}, "question", "not_measurable"),   # contract v30: no P&L months given, so no P&L covers the year
    ({"trial_balance"}, "block", "not_measurable"),   # A2/A3: no one dated it, so it is not used (listed)
    # contract v30: the P&L is compared with pl_income in its own question row next to the trial balance's block row
    ({"trial_balance", "profit_and_loss"}, {"block", "question"}, "not_measurable"),
])
def test_x11_blocks_only_with_a_trial_balance_and_never_passes_unbuilt(sample, extra, kind, result):
    _, _, payload, facts = sample
    xtests = _run(payload, facts, SAMPLE_TYPES | extra)
    rows = [x for x in xtests if x["id"] == "X-11"]
    kinds = kind if isinstance(kind, set) else {kind}
    assert {r["type"] for r in rows} == kinds and all(r["result"] == result for r in rows)
    assert ("blocking X-test failed: X-11@FY2023" in _gate(xtests)["problems"]) == (result == "fail")


# ---- X-12 ----

def test_x12_without_a_ledger_is_not_measurable_and_says_why(sample):
    _, _, payload, facts = sample
    rows = _rows(_run(payload, facts, SAMPLE_TYPES), "X-12")
    assert all(r["type"] == "block" and r["result"] == "not_measurable" for r in rows.values())
    assert rows["FY2022"]["detail"]["reason"] == "the related party's ledger is not in the files"


def test_x12_with_a_ledger_that_is_not_the_related_partys_is_not_measurable(sample):
    """Owner decision 2026-10-17: X-12 compares only the related party's own ledger (printed name = an active
    related-party fact). Another ledger in the files (here: a ledger doc type with no related-party match) does not
    count; the comparison itself is tested end to end in test_decision17_stage1_step8_ledgers.py."""
    _, _, payload, facts = sample
    rows = _rows(_run(payload, facts, SAMPLE_TYPES | {"account_ledger"}), "X-12")
    assert all(r["result"] == "not_measurable" for r in rows.values())
    assert rows["FY2022"]["detail"]["reason"] == "the related party's ledger is not in the files"


def test_x12_with_no_related_party_says_so(sample):
    _, _, payload, facts = sample
    p = copy.deepcopy(payload)
    for m in p["metrics"]:
        if m["id"] in ("related_party_in", "related_party_out", "related_party_net"):
            m["value"] = "0.000000"
    rows = _rows(_run(p, [f for f in facts if f["kind"] != "related_party"], SAMPLE_TYPES), "X-12")
    assert all(r["detail"]["reason"] == "no related party in the fact file and no related-party money"
               for r in rows.values())


# ---- X-13 ----

def test_x13_routing_via_packing_credit_without_a_ledger_blocks(sample):
    _, _, payload, facts = sample
    xtests = _run(payload, facts + [_fact("F-0099", "routing", "via_pc_account")], SAMPLE_TYPES)
    row = _rows(xtests, "X-13")["ALL"]
    assert row["type"] == "block" and row["result"] == "fail" and row["detail"]["routing_facts"] == ["F-0099"]
    assert "blocking X-test failed: X-13@ALL" in _gate(xtests)["problems"]


def test_x13_routing_via_packing_credit_with_no_packing_credit_ledger_blocks(sample):
    """An account ledger a person did not class as a packing-credit loan is not a packing-credit source: routing via
    the packing-credit account still blocks (owner decision 2026-10-22 builds the comparison only for such a ledger)."""
    _, _, payload, facts = sample
    xtests = _run(payload, facts + [_fact("F-0099", "routing", "via_pc_account")], SAMPLE_TYPES | {"account_ledger"})
    row = _rows(xtests, "X-13")["ALL"]
    assert row["result"] == "fail" and row["detail"]["reason"] == \
        "money is routed through the packing-credit account, but no packing-credit ledger is in the files"


@pytest.mark.parametrize("fact", [_fact("F-0098", "routing", "First Harbor Bank"),
                                  _fact("F-0097", "routing", "via_pc_account", status="superseded")])
def test_x13_ignores_other_routing_and_inactive_facts(sample, fact):
    _, _, payload, facts = sample
    row = _rows(_run(payload, facts + [fact], SAMPLE_TYPES), "X-13")["ALL"]
    assert row["result"] == "not_measurable"
    assert row["detail"]["reason"] == \
        "no packing-credit ledger is in the files and no fact says money is routed through one"


# ---- BS-BANK (contract v31; built as TB-BANK) ----

def _bs_run(payload, facts, bs_files, bs_bank=None, unclassified="0", lines="1"):
    """run_xtests with a balance sheet dated `bs_files`, and that quarter's balance-sheet bank figures set."""
    from pg.core.periods import Calendar, resolve
    cal = Calendar("US", 1)
    p = copy.deepcopy(payload)
    for d in (d for d in bs_files.values() if d):
        q = next(x for x in p["periods"]
                 if "Q" in x and resolve(cal, x)[0].isoformat() <= d <= resolve(cal, x)[1].isoformat())
        for mid, v in (("bs_bank_balance", bs_bank), ("bs_unclassified_lines", unclassified), ("bs_bank_lines", lines)):
            p["metrics"].append({"id": mid, "period": q, "value": v, "status": "ok"})
    st = settings()
    band = st["xtests"]["interest_band_us"]
    return run_xtests(p, fiscal_years=FYS, facts=facts, tolerance=D(st["cross_metric_tolerance"]),
                      interest_band=(D(band[0]), D(band[1])), x07_drop=D(st["xtests"]["x07_interest_drop"]),
                      matched_share_floor=D(st["matching"]["question_below_matched_share"]),
                      operating={k for k, c in load_labels().categories.items() if c.operating},
                      step7_x17=[], doc_types=SAMPLE_TYPES | {"balance_sheet"}, bs_files=bs_files,
                      period_range=lambda pid: resolve(cal, pid))


def _cash(payload, q):
    return next(m["value"] for m in payload["metrics"] if (m["id"], m["period"]) == ("closing_cash", q))


def test_bs_bank_passes_only_when_the_balance_sheet_equals_the_statement_exactly(sample):
    _, _, payload, facts = sample
    cash = _cash(payload, "FY2022Q4")
    row = _rows(_bs_run(payload, facts, {"BS1": "2022-12-31"}, bs_bank=cash), "BS-BANK")["FY2022Q4"]
    assert (row["type"], row["result"]) == ("block", "pass") and D(row["detail"]["difference"]) == 0
    off = str(D(cash) + D("0.01"))   # one cent out: no tolerance (N7)
    xt = _bs_run(payload, facts, {"BS1": "2022-12-31"}, bs_bank=off)
    assert _rows(xt, "BS-BANK")["FY2022Q4"]["result"] == "fail"
    assert "blocking X-test failed: BS-BANK@FY2022Q4" in _gate(xt)["problems"]


@pytest.mark.parametrize("bs_files,kw,result,reason", [
    ({"BS1": "2022-11-15"}, {}, "not_measurable", "not as at a quarter"),
    ({"BS1": "2022-12-31"}, {"unclassified": "2"}, "fail", "no class yet"),
    ({"BS1": "2022-12-31"}, {"lines": "0"}, "not_measurable", "no balance-sheet line is classed as bank"),
    ({"BS1": "2022-12-31", "BS2": "2022-12-31"}, {}, "fail", "more than one balance sheet"),
])
def test_bs_bank_never_passes_what_it_cannot_tie(sample, bs_files, kw, result, reason):
    _, _, payload, facts = sample
    rows = [x for x in _bs_run(payload, facts, bs_files, bs_bank=_cash(payload, "FY2022Q4"), **kw)
            if x["id"] == "BS-BANK"]
    assert rows and all(r["result"] == result and reason in r["detail"]["reason"] for r in rows)


def test_bs_bank_skips_a_balance_sheet_no_one_dated(sample):
    _, _, payload, facts = sample
    assert not _rows(_bs_run(payload, facts, {"BS1": ""}), "BS-BANK")
