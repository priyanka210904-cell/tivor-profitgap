"""Steps 6–8 on an Indian client (04 §10.6 C-T01-SYN, scoped to steps 6–8; 06 §3.5 G-IN; CLAUDE.md §9.3).

`development-and-testing/testdata/sample_in`: "Demo Exports Pvt Ltd (synthetic)": INR, lakh-grouped printed amounts, DD-MM-YYYY dates,
April–March fiscal years FY23-24 to FY25-26 plus Q1 FY26-27. Since owner decision 2026-10-17 (decision 17 stage 1)
its bank records are a Tally bank book (with an "(as per details)" payment every March), next to the sister
company's ledger and a packing-credit ledger; `statement/` is the same bank lines as a NEFT / RTGS bank statement.
Every figure is checked against the generator's independent key (worked out in integer paise), and both engines must
agree byte for byte.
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
from pg.freeze.store import read_records
from scripts import sample_steps as S

SAMPLE_IN = ROOT / "development-and-testing" / "testdata" / "sample_in"
KEY = json.loads((SAMPLE_IN / "key.json").read_text(encoding="utf-8"))


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    base = tmp_path_factory.mktemp("india")
    job_dir, job = S.prepare(regenerate=False, data_dir=base, sample=SAMPLE_IN)
    r6 = S.step6(job_dir, job, sample=SAMPLE_IN)
    r7 = S.step7(job_dir, job, data_dir=base, sample=SAMPLE_IN, answers=True, timeout_elapsed=False)
    r8 = run_step8(job_dir, replay_dir=SAMPLE_IN / "replay") if r7["status"] == "passed" else None
    return {"job_dir": job_dir, "job": job, "r6": r6, "r7": r7, "r8": r8}


def test_step6_locks_the_indian_files(run):
    assert run["r6"]["status"] == "passed", run["r6"]["problems"]
    store = sorted((run["job_dir"] / "step6" / "fact_store").glob("v*"))[-1]
    bank = read_records(store / "records" / "F1.parquet")
    first = next(r for r in bank if r["party"] == "Staff Salary")
    printed = json.loads(first["printed_json"])
    assert printed["date"].count("-") == 2 and printed["date"][2] == "-"         # DD-MM-YYYY kept as printed
    assert "," in printed["credit"] and Decimal(printed["credit"].replace(",", "")) == first["credit"]
    kinds = sorted(json.loads(p.read_text(encoding="utf-8"))["doc_type"] for p in (SAMPLE_IN / "proved").glob("*.json"))
    assert kinds == ["account_ledger", "account_ledger", "account_ledger", "sales_register"]


def _only_the_lender_is_asked(job_dir, lender):
    """Owner answer 5c (2026-11-27): the lender's "PC repayment" lines don't say PRINCIPAL, so a person decides; every
    other name is labelled by a rule, a fact or memory. The person's recorded answer is the key's category."""
    names = {n["party_key"]: n["name_as_printed"] for n in _read(job_dir / "step7" / "names.json")}
    asked = [q for q in _read(job_dir / "step7" / "questions.json") if q["subject"].startswith("party:")]
    assert [names[q["subject"].split(":", 1)[1]] for q in asked] == [lender]
    assert "unclear_wording" in asked[0]["why_queued"]
    assert asked[0]["answer"]["category"] == "loan_principal_repaid"


def test_step7_labels_every_line_as_the_key_says_with_one_person_answer_on_the_lender(run):
    assert run["r7"]["status"] == "passed", run["r7"]["problems"]
    _only_the_lender_is_asked(run["job_dir"], "Packing Credit A/c")
    labels = _read(run["job_dir"] / "step7" / "labels.json")
    wrong = {rid: (labels[rid]["category"], cat) for rid, cat in KEY["categories"].items() if labels[rid]["category"] != cat}
    assert wrong == {}, list(wrong.items())[:5]


def test_step8_passes_and_the_engines_agree(run):
    assert run["r8"] is not None and run["r8"]["status"] == "passed", run["r8"] and run["r8"]["problems"]
    inputs = load_inputs(run["job_dir"])
    assert canonical.dumps(engine_py.run(inputs)) == canonical.dumps(engine_sql.run(inputs))


def test_the_periods_are_indian_fiscal_years_and_quarters(run):
    efm = _read(run["job_dir"] / "step8" / "efm" / "v1" / "efm.json")
    fys = ["FY23-24", "FY24-25", "FY25-26", "FY26-27"]
    # v39: every calendar month from the first to the last dated record of the answer key follows the years and quarters
    dates = sorted(r["date"] for p in (SAMPLE_IN / "proved").glob("*.json")
                   for r in json.loads(p.read_text(encoding="utf-8"))["records"] if r.get("date"))
    (y, m), end = (int(dates[0][:4]), int(dates[0][5:7])), (int(dates[-1][:4]), int(dates[-1][5:7]))
    months = []
    while (y, m) <= end:
        months.append(f"M{y}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    assert (months[0], months[-1], len(months)) == ("M2023-04", "M2026-06", 39)
    assert efm["periods"] == [p for fy in fys for p in [fy] + [f"{fy}Q{q}" for q in range(1, 5)]] + months   # ALL implied (04 §10.3)
    assert efm["currency"] == "INR"
    figs = {(m["id"], m["period"]): m for m in efm["metrics"]}
    for q in ("FY26-27Q2", "FY26-27Q3", "FY26-27Q4"):                          # after the files end
        assert figs[("revenue_invoiced", q)]["status"] == "not_measurable", q


@pytest.mark.parametrize("period", sorted(KEY["metrics"]))
def test_every_key_figure_matches_in_the_locked_model(run, period):
    efm = _read(run["job_dir"] / "step8" / "efm" / "v1" / "efm.json")
    figs = {(m["id"], m["period"]): m for m in efm["metrics"]}
    wrong = {mid: (figs[(mid, period)]["value"], want) for mid, want in KEY["metrics"][period].items()
             if figs[(mid, period)]["value"] is None or Decimal(figs[(mid, period)]["value"]) != Decimal(want)}
    assert wrong == {}, wrong


def test_the_quarters_follow_april_to_march(run):
    """Q1 is April–June: revenue of the four quarters adds up to the fiscal year (key worked out by hand)."""
    efm = _read(run["job_dir"] / "step8" / "efm" / "v1" / "efm.json")
    figs = {(m["id"], m["period"]): Decimal(m["value"]) for m in efm["metrics"] if m["value"] is not None}
    for fy in ("FY23-24", "FY24-25", "FY25-26"):
        assert sum(figs[("revenue_invoiced", f"{fy}Q{q}")] for q in range(1, 5)) == figs[("revenue_invoiced", fy)]
    assert figs[("revenue_invoiced", "FY26-27Q1")] == figs[("revenue_invoiced", "FY26-27")]


def test_the_interest_check_uses_the_sanction_letter_rate(run):
    efm = _read(run["job_dir"] / "step8" / "efm" / "v1" / "efm.json")
    x06 = [x for x in efm["xtests"] if x["id"] == "X-06" and x["period"] == "FY24-25"]
    assert x06 and x06[0]["detail"]["rate_source"] == "F-0103" and x06[0]["detail"]["tag"] == "D"


@pytest.mark.parametrize("narration,name", [
    ("NEFT CR KAVERI FOODS PVT LTD INV 1001", "KAVERI FOODS PVT LTD"),
    ("RTGS DR SHAKTI CHEMICALS PVT LTD INV 7709", "SHAKTI CHEMICALS PVT LTD"),
    ("RTGS CR STATE BANK OF INDIA REF 4401", "STATE BANK OF INDIA"),
    ("IMPS DR PRIME PACKAGING 0423", "PRIME PACKAGING"),
    ("UPI CR ANNAPURNA TRADERS 0524", "ANNAPURNA TRADERS"),
    ("NEFT SWIFT LOGISTICS 0623", "SWIFT LOGISTICS"),
])
def test_indian_narrations_give_the_bare_party_name(narration, name):
    """Without the NEFT / RTGS / IMPS / UPI prefixes, a receipt never matched its invoice (party keys differed)."""
    from pg.labels.names import extract_name
    from pg.labels.registry import load_labels
    assert extract_name(narration, load_labels()) == name


def test_one_party_gets_one_key_whichever_way_the_money_moves(run):
    names = _read(run["job_dir"] / "step7" / "names.json")
    assert not any(n["name_as_printed"].upper().startswith(("NEFT", "RTGS", "IMPS", "UPI")) for n in names)
    labels = _read(run["job_dir"] / "step7" / "labels.json")
    store = sorted((run["job_dir"] / "step6" / "fact_store").glob("v*"))[-1]
    bank = read_records(store / "records" / "F1.parquet")
    sales = read_records(store / "records" / "F2.parquet")
    for customer in ("Kaveri Foods Pvt Ltd", "Annapurna Traders", "Global Spice Imports LLC"):
        receipt_keys = {labels[r["record_id"]]["party_key"] for r in bank if r["party"] == customer}
        invoice_keys = {labels[r["record_id"]]["party_key"] for r in sales if r["customer"] == customer}
        assert len(receipt_keys) == 1 and receipt_keys == invoice_keys, (customer, receipt_keys, invoice_keys)
    sister = {labels[r["record_id"]]["party_key"] for r in bank if r["party"] == "Sai Agro Industries"}
    assert len(sister) == 1                                                       # money in and out: one party


def test_figures_print_with_lakh_grouping(run):
    """C-T01-SYN: rupee figures print through pg.core.format the Indian way (CLAUDE.md §9.2 item 24)."""
    import runpy
    from pg.core.format import fmt
    lakh = runpy.run_path(str(SAMPLE_IN / "generate.py"), run_name="key_only")["lakh"]   # the generator's own printer
    efm = _read(run["job_dir"] / "step8" / "efm" / "v1" / "efm.json")
    figs = {(m["id"], m["period"]): m["value"] for m in efm["metrics"]}
    for mid in ("revenue_invoiced", "money_in", "money_out", "closing_cash"):
        for period in ("FY23-24", "FY24-25", "FY25-26", "ALL"):
            paise = int(Decimal(KEY["metrics"][period][mid]) * 100)
            assert fmt(figs[(mid, period)], "money_full", currency="INR") == "₹" + lakh(paise), (mid, period)


# ---------------------------------------------------------------- G-IN's ledgers (owner decisions 2026-10-17)

def _xtests(run, xid):
    return [x for x in _read(run["job_dir"] / "step8" / "evidence.json")["xtests"] if x["id"] == xid]


def test_every_ledgers_yearly_figures_match_the_key(run):
    """Contract v6 §7 `ledgers`: opening, closing, debits and credits per fiscal year on each ledger's printed side."""
    payload = _read(run["job_dir"] / "step8" / "engine_py.json")
    got = {x["file_id"]: x for x in payload["ledgers"]}
    assert sorted(got) == sorted(KEY["ledgers"]) == ["F1", "F3", "F4"]
    for fid, want in KEY["ledgers"].items():
        assert (got[fid]["side"], got[fid]["account_class"]) == (want["side"], want["account_class"]), fid
        assert sorted(got[fid]["periods"]) == sorted(want["periods"]), fid
        for fy, figs in want["periods"].items():
            assert {k: Decimal(v) for k, v in got[fid]["periods"][fy].items()} == \
                {k: Decimal(v) for k, v in figs.items()}, (fid, fy)


def test_the_march_composite_counts_once_through_its_parts(run):
    """04 A-14: an "(as per details)" payment is never a money line; its parts are, each with its own label."""
    store = sorted((run["job_dir"] / "step6" / "fact_store").glob("v*"))[-1]
    bank = read_records(store / "records" / "F1.parquet")
    composites = [r for r in bank if r["is_composite"]]
    assert len(composites) == 3                                                   # March 2024, 2025, 2026
    labels = _read(run["job_dir"] / "step7" / "labels.json")
    for c in composites:
        parts = [r for r in bank if r["parent_record_id"] == c["record_id"]]
        assert sum(r["credit"] for r in parts) == c["credit"]
        assert c["record_id"] not in KEY["categories"]
        assert sorted(labels[r["record_id"]]["category"] for r in parts) == ["packing", "raw_material"]


def test_x12_the_sister_companys_ledger_ties_to_the_bank_every_year(run):
    rows = {x["period"]: x for x in _xtests(run, "X-12")}
    assert sorted(rows) == ["FY23-24", "FY24-25", "FY25-26", "FY26-27"]
    for fy, x in rows.items():
        assert (x["result"], x["detail"]["party"], x["detail"]["difference"]) == \
            ("pass", "Sai Agro Industries", "0.000000"), fy
        want = Decimal(KEY["metrics"][fy]["related_party_in"]) - Decimal(KEY["metrics"][fy]["related_party_out"])
        assert Decimal(x["detail"]["bank_net"]) == want, fy


def test_x05_every_ledger_is_one_continuous_file(run):
    rows = [x for x in _xtests(run, "X-05") if x["detail"].get("ledger")]
    assert sorted({x["detail"]["ledger"] for x in rows}) == ["current account bank", "packing credit a c",
                                                             "sai agro industries"]
    assert all(x["result"] == "pass" and x["detail"]["one_file"] == "yes" for x in rows)
    assert len(rows) == 9                                                         # 3 ledgers x 3 year-ends


def _fy_of(iso: str) -> str:
    y, m = int(iso[:4]), int(iso[5:7])
    start = y if m >= 4 else y - 1
    return f"FY{start % 100:02d}-{(start + 1) % 100:02d}"


def _pc_truth() -> dict[str, tuple[Decimal, Decimal]]:
    """Each fiscal year's (packing-credit ledger debits, bank book's payments to that ledger), read straight from the
    sample's extraction files (independent of both engines and of step 7)."""
    f4 = _read(SAMPLE_IN / "proved" / "F4.extraction.json")
    f1 = _read(SAMPLE_IN / "proved" / "F1.extraction.json")
    name = f4["controls"]["ledger_name"]["printed"]
    out: dict[str, list[Decimal]] = {}
    for r in f4["records"]:
        if r.get("debit"):
            out.setdefault(_fy_of(r["date"]), [Decimal(0), Decimal(0)])[0] += Decimal(r["debit"])
    for r in f1["records"]:
        if r.get("party") == name and r.get("credit"):                 # a bank book's credit is money out
            out.setdefault(_fy_of(r["date"]), [Decimal(0), Decimal(0)])[1] += Decimal(r["credit"])
    return {fy: (v[0], v[1]) for fy, v in out.items()}


def test_x13_the_packing_credit_ledgers_debits_tie_to_the_banks_payments_every_year(run):
    """Owner decision 2026-10-22 ("ledger debits"): for each year the packing-credit ledger covers, its debits equal
    the bank book's payments to it, exactly."""
    rows = {x["period"]: x for x in _xtests(run, "X-13")}
    assert sorted(rows) == ["FY23-24", "FY24-25", "FY25-26", "FY26-27"]
    truth = _pc_truth()
    for fy, x in rows.items():
        debits, paid = truth.get(fy, (Decimal(0), Decimal(0)))
        assert debits == paid, fy                                          # the sample itself ties
        assert (x["result"], x["detail"]["bank_names_the_ledger"]) == ("pass", "yes"), fy
        assert (Decimal(x["detail"]["ledger_debits"]), Decimal(x["detail"]["bank_money_out"])) == (debits, paid), fy
    assert sum(t[0] for t in truth.values()) > 0                          # repayments really were compared


def _x13_rows(run, change=None, pc=None):
    """X-13 on the sample's agreed payload, with `change(payload)` planted first; `pc` replaces the ledgers given."""
    import copy
    from pg.core.decimal_ctx import D
    from pg.core.registry import settings
    from pg.labels.registry import load_labels
    from pg.xtests import run_xtests
    jd = run["job_dir"]
    payload = copy.deepcopy(_read(jd / "step8" / "engine_py.json"))
    if change:
        change(payload)
    names = {n["name_as_printed"]: n["party_key"] for n in _read(jd / "step7" / "names.json")}
    led = next(x for x in payload["ledgers"] if x["account_class"] == "packing_credit_loan")
    pc = pc if pc is not None else [{"file_id": led["file_id"], "party_key": names["Packing Credit A/c"]}]
    st = settings()
    band = st["xtests"]["interest_band_in"]
    fys = ["FY23-24", "FY24-25", "FY25-26", "FY26-27"]
    xt = run_xtests(payload, fiscal_years=fys, facts=_read(jd / "facts.json"), tolerance=D(st["cross_metric_tolerance"]),
                    interest_band=(D(band[0]), D(band[1])), x07_drop=D(st["xtests"]["x07_interest_drop"]),
                    matched_share_floor=D(st["matching"]["question_below_matched_share"]),
                    operating={k for k, c in load_labels().categories.items() if c.operating}, step7_x17=[],
                    doc_types={"account_ledger", "sales_register"}, pc_ledgers=pc)
    return {x["period"]: x for x in xt if x["id"] == "X-13"}, led["file_id"]


def test_x13_a_one_paisa_difference_blocks_and_asks(run):
    def plant(p):
        led = next(x for x in p["ledgers"] if x["account_class"] == "packing_credit_loan")
        cell = led["periods"]["FY24-25"]
        cell["debits"] = f"{Decimal(cell['debits']) + Decimal('0.01'):.6f}"
    rows, fid = _x13_rows(run, plant)
    assert rows["FY24-25"]["result"] == "fail" and rows["FY24-25"]["detail"]["difference"] == "0.010000"
    assert rows["FY24-25"]["question"]["subject"] == f"xtest:X-13@FY24-25:{fid}"
    assert all(rows[y]["result"] == "pass" for y in ("FY23-24", "FY25-26", "FY26-27"))


def test_x13_a_ledger_the_bank_book_never_names_blocks(run):
    rows, fid = _x13_rows(run)
    rows_none, _ = _x13_rows(run, pc=[{"file_id": fid, "party_key": None}])
    assert rows_none["FY24-25"]["result"] == "fail"
    assert rows_none["FY24-25"]["detail"]["bank_names_the_ledger"] == "no"
    assert rows_none["FY24-25"]["detail"]["bank_money_out"] == "0.000000"


def test_x13_a_year_the_ledger_does_not_cover_is_not_measurable(run):
    def plant(p):
        led = next(x for x in p["ledgers"] if x["account_class"] == "packing_credit_loan")
        del led["periods"]["FY25-26"]
    rows, _ = _x13_rows(run, plant)
    assert rows["FY25-26"]["result"] == "not_measurable" and rows["FY25-26"]["detail"]["reason"]


def test_the_statement_version_gives_the_same_figures(tmp_path):
    """The same bank lines printed as a bank statement (`statement/`) give every key figure too."""
    st = SAMPLE_IN / "statement"
    job_dir, job = S.prepare(regenerate=False, data_dir=tmp_path, sample=st)
    assert S.step6(job_dir, job, sample=st)["status"] == "passed"
    r7 = S.step7(job_dir, job, data_dir=tmp_path, sample=st, answers=True, timeout_elapsed=False)
    assert r7["status"] == "passed", r7["problems"]
    _only_the_lender_is_asked(job_dir, "STATE BANK OF INDIA")
    r8 = run_step8(job_dir, replay_dir=st / "replay")
    assert r8["status"] == "passed", r8["problems"]
    efm = _read(job_dir / "step8" / "efm" / "v1" / "efm.json")
    figs = {(m["id"], m["period"]): m["value"] for m in efm["metrics"]}
    assert _read(st / "key.json")["metrics"] == KEY["metrics"]
    wrong = [(mid, p) for p, vals in KEY["metrics"].items() for mid, want in vals.items()
             if figs[(mid, p)] is None or Decimal(figs[(mid, p)]) != Decimal(want)]
    assert wrong == []
