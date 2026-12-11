"""Step 5: every layer of the extraction gate, the tester, the third method, tries and decisions (synthetic only)."""

import copy
from decimal import Decimal

import pytest

from readers_support import PAIRS, SYNTHETIC, read
from pg.checks import layer_a, layer_b, layer_d
from pg.recipes import templates, validate
from services.api import mock
from pg.checks import extraction_gate as gate_step
from pg.parsers import reading as readers_step


# ---- Step 5 layers on the synthetic corpus: clean files pass, planted errors are caught, and the cause is named. ----

TRAPS = {"sales_register_2023.xlsx": {"A-03", "A-13"},
         "ap_ledger_coastal_packaging_2023.docx": {"A-01", "A-02", "A-03", "A-13"}}


def failed(ext, inv):
    return {c["check_id"] for c in layer_a.run(ext, inv)["checks"] if c["passed"] is False}


@pytest.mark.parametrize("folder", ["corpus", "variants"])
@pytest.mark.parametrize("name", sorted(PAIRS))
def test_layer_a_passes_clean_files_and_fails_only_the_traps(name, folder):
    r = read(name, folder)
    assert failed(r["ext_a"], r["inv_a"]) == TRAPS.get(name, set())
    assert failed(r["ext_b"], r["inv_b"]) == TRAPS.get(name, set())


@pytest.mark.parametrize("name", sorted(PAIRS))
def test_layer_b_readers_agree(name):
    r = read(name)
    out = layer_b.run(r["ext_a"], r["ext_b"], r["inv_a"], r["inv_b"])
    assert out["result"] == "pass", out["differences"][:3]


def test_traps_are_explained_by_their_cause():
    r = read("sales_register_2023.xlsx")
    sigs = [s for d in layer_a.diagnose(layer_a.run(r["ext_a"], r["inv_a"]), r["ext_a"], r["inv_a"]) for s in d["signatures"]]
    assert any(s["cause"] == "orphan_or_stray_value" and s["locator"]["cell"] == "G187" for s in sigs)
    r = read("ap_ledger_coastal_packaging_2023.docx")
    sigs = [s for d in layer_a.diagnose(layer_a.run(r["ext_a"], r["inv_a"]), r["ext_a"], r["inv_a"]) for s in d["signatures"]]
    assert {s.get("record_id") for s in sigs} == {"R-0019"}


@pytest.mark.parametrize("name, record, field, checks", [
    ("pacific_business_checking_apr2024.pdf", 5, "amount", {"A-01", "A-02", "A-12"}),       # statement: balances
    ("meridian_card_statement_may2024.pdf", 3, "amount", {"A-01", "A-03", "A-12"}),         # card: group totals
    ("summit_checking_statement_dec2023.pdf", 0, "amount", {"A-01", "A-02", "A-03", "A-12"}),  # daily balances
    ("trial_balance_2023.xlsx", 2, "debit", {"A-03", "A-07", "A-12"}),                       # debits = credits
    ("qb_general_ledger_2023.xlsx", 10, "amount", {"A-01", "A-02", "A-03", "A-12"}),         # per account
    ("balance_sheet_2023.pdf", 0, "amount", {"A-03", "A-12"}),                                # rollup footing
    ("credit_union_statement_feb2024.docx", 4, "amount", {"A-01", "A-02", "A-12"}),
])
def test_one_cent_off_is_caught(name, record, field, checks):
    r = read(name)
    ext = copy.deepcopy(r["ext_a"])
    rec = ext["records"][record]
    rec[field] = str(Decimal(rec[field]) + Decimal("0.01"))
    assert checks <= failed(ext, r["inv_a"])


@pytest.mark.parametrize("name", ["meridian_card_statement_may2024.pdf", "pacific_business_checking_apr2024.pdf",
                                  "summit_checking_statement_dec2023.pdf"])
def test_every_control_cell_names_a_value_the_gate_can_find(name):
    """Layer d looks a control up by its cell name; a name that leads nowhere made the tester's check impossible
    ("group_totals.fees.total" kept as a plain value, an into_name total named without its group)."""
    from pg.pipeline.standins import _dig

    for role in ("ext_a", "ext_b"):
        controls = read(name)[role]["controls"]
        for cell_name in controls.get("_cells", {}):
            assert layer_d._control(controls, cell_name) is not None, f"{role}: {cell_name}"
            assert _dig(controls, cell_name) is not None, f"{role}: {cell_name}"


def test_profit_and_loss_identities_month_by_month():
    r = read("profit_and_loss_by_month_2023.xlsx")
    ext = copy.deepcopy(r["ext_a"])
    months = ext["controls"]["gross_profit_period"]
    months[3] = str(Decimal(months[3]) + 1)
    assert "A-07" in failed(ext, r["inv_a"])


def test_balance_sheet_must_balance():
    r = read("balance_sheet_2023.pdf")
    ext = copy.deepcopy(r["ext_a"])
    ext["controls"]["total_equity"] = "1.00"
    assert "A-07" in failed(ext, r["inv_a"])


def test_dates_outside_the_statement_period_and_duplicate_checks():
    r = read("summit_checking_statement_dec2023.pdf")
    ext = copy.deepcopy(r["ext_a"])
    ext["records"][2]["date"] = "2024-02-01"
    assert "A-05" in failed(ext, r["inv_a"])
    r = read("credit_union_statement_feb2024.docx")
    ext = copy.deepcopy(r["ext_a"])
    checks = [x for x in ext["records"] if x.get("check_number")]
    checks[1]["check_number"] = checks[0]["check_number"]
    out = {c["check_id"]: c for c in layer_a.run(ext, r["inv_a"])["checks"]}
    assert out["A-04"]["passed"] is False and out["A-04"]["evidence"]["duplicates"]


def test_a_dropped_record_is_caught_and_its_amount_named():
    r = read("pacific_business_checking_apr2024.pdf")
    ext = copy.deepcopy(r["ext_a"])
    ext["records"].pop(7)
    res = layer_a.run(ext, r["inv_a"])
    assert "A-01" in {c["check_id"] for c in res["checks"] if c["passed"] is False}
    sigs = [s for d in layer_a.diagnose(res, ext, r["inv_a"]) for s in d["signatures"]]
    assert any(s["cause"] == "orphan_or_stray_value" for s in sigs)  # the dropped line's amount is in no record


def test_layer_b_finds_a_changed_value_and_never_picks_a_side():
    r = read("meridian_card_statement_may2024.pdf")
    ext_b = copy.deepcopy(r["ext_b"])
    ext_b["records"][4]["amount"] = "1.00"
    ext_b["controls"]["new_balance"] = "0.01"
    out = layer_b.run(r["ext_a"], ext_b, r["inv_a"], r["inv_b"])
    kinds = {(d["kind"], d.get("field")) for d in out["differences"]}
    assert ("value", "amount") in kinds and ("control", "new_balance") in kinds


def test_layer_c_twins():
    from pg.parsers import inventory_a, read_a
    from pg.recipes import templates
    out = {}
    for fmt, pair in (("csv", "demo_bank_csv"), ("pdf", "demo_bank_pdf")):
        data = (SYNTHETIC / fmt / f"demo_checking_statement_jan2024.{fmt}").read_bytes()
        inv = inventory_a(data, fmt, "x")
        out[fmt] = (read_a(inv, templates()[pair][0], {"job_id": "t", "file_id": fmt, "file_sha256": "x", "doc": fmt,
                                                        "format": fmt, "currency": "USD", "locale": {"date_order": "MDY", "decimal": "."}}), inv)
    assert layer_b.twins(out["csv"][0], None, out["csv"][1], None)["result"] == "n/a_single_format"
    assert layer_b.twins(out["csv"][0], out["pdf"][0], out["csv"][1], out["pdf"][1])["result"] == "pass"
    changed = copy.deepcopy(out["pdf"][0])
    changed["records"][2]["amount"] = "-4300.01"
    res = layer_b.twins(out["csv"][0], changed, out["csv"][1], out["pdf"][1])
    assert res["result"] == "fail" and any(d.get("field") == "amount" for d in res["differences"])


def _diff(name, rec, field, b_value):
    r = read(name)
    x = r["ext_a"]["records"][rec]
    cid = x["cells"].get(field) or x["cells"].get("amount_in") or x["cells"].get("amount_out")
    src = {"cell": cid, "locator": r["inv_a"]["cells"][cid]["locator"], "printed": r["inv_a"]["cells"][cid]["printed_text"]}
    return {"kind": "value", "field": field, "a": x[field], "b": b_value, "source": {"a": src, "b": src}}


@pytest.mark.parametrize("name, fmt, rec, field, wrong", [
    ("trial_balance_2023.xlsx", "xlsx", 2, "debit", "305.23"),
    ("credit_union_statement_feb2024.docx", "docx", 3, "amount", "-999.99"),
])
def test_third_method_reads_the_spot_a_third_way(name, fmt, rec, field, wrong):
    out = layer_b.third_method(_diff(name, rec, field, wrong), (SYNTHETIC / "corpus" / name).read_bytes(), fmt)
    assert out["agrees_with"] == "reading_1" and out["recommendation"]["choice"] == "reading_1"
    assert layer_b.third_method(_diff(name, rec, field, wrong) | {"a": wrong, "b": _diff(name, rec, field, "")["a"]},
                                (SYNTHETIC / "corpus" / name).read_bytes(), fmt)["agrees_with"] == "reading_2"


def test_third_method_on_a_pdf_uses_ocr_of_the_spot():
    import shutil
    if not shutil.which("tesseract"):
        pytest.skip("Tesseract is not installed")
    name = "pacific_business_checking_apr2024.pdf"
    out = layer_b.third_method(_diff(name, 0, "amount", "2502.13"), (SYNTHETIC / "corpus" / name).read_bytes(), "pdf")
    assert out["method"] == "page picture + OCR" and out["agrees_with"] == "reading_1"


def test_third_method_without_a_cell_goes_to_a_person():
    out = layer_b.third_method({"kind": "control", "field": "closing_balance", "a": "1", "b": "2"}, b"", "pdf")
    assert out["agrees_with"] == "unreadable" and out["recommendation"]["choice"] is None


def test_job_checks_tie_the_statements_together():
    names = ["trial_balance_2023.xlsx", "balance_sheet_2023.pdf", "qb_general_ledger_2023.xlsx",
             "profit_and_loss_by_month_2023.xlsx", "sales_register_2023.xlsx"]
    readings = {n: read(n)["ext_a"] for n in names}
    out = layer_a.links(readings)
    assert len(out["links"]) > 40 and out["differences"] == 0
    readings["balance_sheet_2023.pdf"]["records"][0]["amount"] = "1.00"
    assert layer_a.links(readings)["differences"] >= 2


# ---- Layer (d): what the tester is served, the route rule, and how code checks each claim at its spot in the file. ----

def served(name="credit_union_statement_feb2024.docx", fmt="docx"):
    r = read(name)
    task = layer_d.make_task(r["ext_a"], r["ext_b"], (SYNTHETIC / "corpus" / name).read_bytes(), fmt, seed="t")
    return r, task




def run(task, sub, r):
    return layer_d.run(task, sub, r["ext_a"], r["inv_a"])


def test_the_task_covers_every_value_and_every_printed_control():
    r, task = served()
    ids = [v for b in task["verify"] for v in b]
    assert "controls.opening_balance" in ids and "controls.closing_balance" in ids
    assert all(f"{rec['record_id']}.amount" in ids for rec in r["ext_a"]["records"])
    assert task["served_routes"] == ["page_image"] and layer_d.route_ok(task)
    assert run(task, honest(task), r)["result"] == "pass"


def test_a_pdf_task_has_page_images_and_large_files_get_a_sample():
    r, task = served("pacific_business_checking_apr2024.pdf", "pdf")
    assert len(task["images"]) == 5
    ext = copy.deepcopy(r["ext_a"])
    ext["records"] = [dict(x, record_id=f"R-{i:05d}") for i in range(12) for x in ext["records"]][:1100]
    ids = layer_d.coverage_set(ext, "seed")
    assert ids == layer_d.coverage_set(ext, "seed") and len(ids) < sum(1 for x in ext["records"] for f in ("date", "amount", "balance") if x.get(f))


def test_refusals():
    r, task = served()
    bad = dict(task, served_routes=["cells"])
    assert not layer_d.route_ok(bad) and run(bad, honest(bad), r)["result"] == "fail"
    sub = honest(task)
    del sub["checklist"]["dates"]
    sub["verified"] = sub["verified"][1:]
    out = run(task, sub, r)
    assert out["result"] == "fail" and len(out["problems"]) == 2
    assert layer_d.run(task, None, r["ext_a"], r["inv_a"])["result"] == "waiting"


def test_a_control_cut_out_of_a_line_is_checked_at_its_characters():
    r, task = served()
    sub = honest(task)
    v = next(x for x in sub["verified"] if x["value_id"] == "controls.opening_balance")
    v.update(result="differs", page_shows="$12,450.18", expected="12450.81")
    out = run(task, sub, r)
    assert out["findings"][0]["status"] == "rejected"  # the page shows the value the reading has


def test_claims_confirmed_and_rejected_and_rules_applied_to_every_record():
    r, task = served("pacific_business_checking_apr2024.pdf", "pdf")
    rec = r["ext_a"]["records"][0]
    printed = r["inv_a"]["cells"][rec["cells"].get("amount_in") or rec["cells"]["amount_out"]]["printed_text"]
    sub = honest(task)
    sub["findings"] = [
        {"kind": "wrong_value", "value_id": f"{rec['record_id']}.amount", "page_shows": printed,
         "expected": str(-Decimal(rec["amount"]))},                     # sign flipped: fits the page
        {"kind": "missing_record", "locator": {"page": 1, "line": 11}},                     # a summary line: no record
        {"kind": "fake_record", "record_id": rec["record_id"]},
        {"kind": "something_else", "record_id": rec["record_id"], "severity": "cosmetic"},
    ]
    sub["rules"] = [{"rule": "negate", "column": "amount_out"}, {"rule": "date_order", "order": "DMY"}]
    out = run(task, sub, r)
    status = [f["status"] for f in out["findings"]]
    assert status[0] == "confirmed" and status[1] in ("confirmed", "rejected") and status[2] == "unconfirmed"
    assert out["result"] == "fail"
    negated = [f for f in out["findings"] if f.get("from_rule", {}).get("rule") == "negate"]
    assert len(negated) == sum(1 for x in r["ext_a"]["records"] if "amount_out" in x["cells"])


# ---- Step 5 end to end on the demo job: readings saved by step 4, the gate per file, the tester, tries, escalation, ----

@pytest.fixture
def job(tmp_path, monkeypatch):
    monkeypatch.setenv("READINGS_DIR", str(tmp_path))
    j = mock.job_context(mock.JOBS[mock.JOB_ID])
    assert readers_step.run(j) == "passed"
    return j


def honest(task):
    return {"checklist": {i: "pass" for i in task["checklist"]},
            "verified": [{"value_id": v, "result": "match"} for b in task["verify"] for v in b], "findings": []}


def by_name(job, start):
    return next(f for f in job["files"] if f["name"].startswith(start))


def test_labels_after_an_honest_tester(job):
    gate_step.run(job)
    labels = {}
    for f in job["files"]:
        task = gate_step.tester_task(job, f)
        report = gate_step.submit_tester(job, f, honest(task)) if task else gate_step.check_file(job, f)
        labels[f["name"]] = report["confidence"]["level"]
    assert labels["demo_checking_statement_jan2024.pdf"] == labels["demo_checking_statement_jan2024.csv"] == "FULLY_CHECKED"
    assert labels["pacific_business_checking_apr2024.pdf"] == "CHECKED_ONE_SOURCE"
    assert labels["sales_register_2023.xlsx"] == labels["ap_ledger_coastal_packaging_2023.docx"] == "NEEDS_A_LOOK"
    assert labels["scanned_statement_apr2024.pdf"] == "NOT_SUPPORTED"
    assert job["reports"][5]["job_checks"]["differences"] == 0


def test_a_scan_is_escalated_at_once_and_a_person_decides(job):
    scan = by_name(job, "scanned")
    report = gate_step.check_file(job, scan)
    assert report["tries"]["escalated"] and report["tries"]["recommendation"]["choice"] == "send_back"
    report = gate_step.decide(job, scan, {"file_choice": "exclude_file", "by": "Demo Analyst"})
    assert report["confidence"]["level"] == "EXCLUDED" and report["decision"]["by"] == "Demo Analyst"


def test_same_failure_twice_escalates_and_there_is_no_accept_anyway(job):
    ap = by_name(job, "ap_ledger")
    report = gate_step.check_file(job, ap)
    assert not report["tries"]["escalated"]
    with pytest.raises(ValueError):
        gate_step.decide(job, ap, {"file_choice": "mark_unproven", "by": "x"})  # still has tries
    a, b = templates()["synthetic_ap_ledger"]
    readers_step.read_file(job, ap, validate({**copy.deepcopy(a), "version": 2}), validate(b))
    report = gate_step.check_file(job, ap)
    assert report["tries"]["escalated"] and "twice" in report["tries"]["why"]
    assert report["tries"]["recommendation"]["choice"] == "send_back"
    with pytest.raises(ValueError):
        gate_step.decide(job, ap, {"file_choice": "accept_anyway", "by": "x"})
    report = gate_step.decide(job, ap, {"file_choice": "send_back", "by": "Demo Analyst"})
    assert report["tries"]["limit"] == 4 and not report["tries"]["escalated"]
    readers_step.read_file(job, ap, validate({**copy.deepcopy(a), "version": 3}), validate(b))
    report = gate_step.check_file(job, ap)
    assert report["tries"]["escalated"]
    report = gate_step.decide(job, ap, {"file_choice": "mark_unproven", "by": "Demo Analyst"})
    assert report["confidence"]["level"] == "COULDNT_VERIFY" and report["result"] != "pass"


def test_a_difference_gets_a_third_read_and_a_decision(job):
    tb = by_name(job, "trial_balance")
    a, b = templates()["synthetic_trial_balance"]
    wrong = copy.deepcopy(b)
    wrong["columns"]["debit"], wrong["columns"]["credit"] = b["columns"]["credit"], b["columns"]["debit"]
    readers_step.read_file(job, tb, a, validate(wrong))
    report = gate_step.check_file(job, tb)
    diffs = report["layers"]["b"]["differences"]
    assert diffs and all("third_method" in d for d in diffs if d.get("source"))
    report = gate_step.decide(job, tb, {"diff_id": diffs[0]["diff_id"], "choice": "reading_1", "by": "Demo Analyst"})
    assert report["layers"]["b"]["differences"][0]["decision"]["choice"] == "reading_1"
    assert report["result"] != "pass"  # a decision never passes the file: the wrong recipe is fixed and read again
    with pytest.raises(ValueError):
        gate_step.decide(job, tb, {"diff_id": "D-nothere", "choice": "reading_1", "by": "x"})


def test_tester_findings_are_confirmed_by_code(job):
    pdf = by_name(job, "pacific")
    gate_step.check_file(job, pdf)
    task = gate_step.tester_task(job, pdf)
    sub = honest(task)
    first = next(v for v in sub["verified"] if v["value_id"].endswith(".amount"))
    first.update(result="differs", page_shows="9,999.99", expected="9999.99")
    report = gate_step.submit_tester(job, pdf, sub)
    finding = report["layers"]["d"]["findings"][0]
    assert finding["status"] == "rejected" and report["result"] == "pass"  # the page does not say that


@pytest.mark.parametrize("name", sorted(PAIRS))
def test_the_ai_pass_never_checks_more_numbers_than_the_file_has(name):
    """Item 108's "AI checked X of Y numbers": Y counts every value the pass can be given, the printed controls
    included, so X never exceeds Y; with up to 1,000 records (item 109) X is all of them."""
    ext = read(name)["ext_a"]
    every, cover = layer_d.every_value(ext), layer_d.coverage_set(ext, seed="t")
    assert set(cover) <= set(every)
    if len(ext["records"]) <= layer_d.FULL_LIMIT:
        assert set(cover) == set(every)
