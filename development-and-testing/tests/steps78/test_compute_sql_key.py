"""Compute engine 2 (pg.compute_sql, DuckDB SQL) against the independent answer key and the contract.

Never compares against engine 1 (CONTRACT.md §8). Expected values come from development-and-testing/testdata/sample78/key.json, from
exact `fractions.Fraction` arithmetic on key values, or from small hand-checked registries below.
"""

from __future__ import annotations

import importlib.util
import io
import re
import shutil
import sys
import time
import tokenize
from fractions import Fraction
from pathlib import Path

import pyarrow.parquet as pq
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT / "packages" / "py") not in sys.path:
    sys.path.insert(0, str(ROOT / "packages" / "py"))

from pg.compute.inputs import load_inputs  # noqa: E402
from pg.compute_sql import engine as sql_engine  # noqa: E402
from pg.core import canonical  # noqa: E402

SAMPLE = ROOT / "development-and-testing" / "testdata" / "sample78"
KEY = canonical.read(SAMPLE / "key.json")
PKG = ROOT / "packages" / "py" / "pg" / "compute_sql"


# ------------------------------------------------------------------------------------------- fixtures

def _build_fixture(out: Path) -> Path:
    spec = importlib.util.spec_from_file_location("engine_fixture_for_sql_tests", SAMPLE / "engine_fixture.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.build(out)


@pytest.fixture(scope="module")
def job_dir(tmp_path_factory) -> Path:
    return _build_fixture(tmp_path_factory.mktemp("sql_engine") / "engine_fixture")


@pytest.fixture(scope="module")
def inputs(job_dir):
    return load_inputs(job_dir)


@pytest.fixture(scope="module")
def payload(inputs):
    return sql_engine.run(inputs)


@pytest.fixture(scope="module")
def by_key(payload):
    return {(m["id"], m["period"]): m for m in payload["metrics"]}


# ------------------------------------------------------------------------------------------- helpers

def _fx(text: str) -> Fraction:
    return Fraction(text)          # exact from a decimal string


def _fixed(q: Fraction, places: int) -> str:
    """Independent reference: half-even to `places`, exact, never "-0"."""
    n = round(q * 10 ** places)    # round() on a Fraction is exact and half-even
    sign = "-" if n < 0 else ""
    n = abs(n)
    if places == 0:
        return f"{sign}{n}"
    return f"{sign}{n // 10 ** places}.{n % 10 ** places:0{places}d}"


def _key(period: str, mid: str) -> Fraction:
    return _fx(KEY["metrics"][period][mid])


# ------------------------------------------------------------------------------------------- the key

KEY_CASES = [(per, mid) for per in sorted(KEY["metrics"]) for mid in sorted(KEY["metrics"][per])]


@pytest.mark.parametrize("period,mid", KEY_CASES, ids=[f"{p}-{m}" for p, m in KEY_CASES])
def test_metric_matches_answer_key(by_key, period, mid):
    m = by_key[(mid, period)]
    want = KEY["metrics"][period][mid]
    assert m["status"] == "ok", m
    value = m["value"]
    if "." in want:                                   # money: compare trimmed to 2 decimals, rest must be 0
        head, tail = value[:value.index(".") + 3], value[value.index(".") + 3:]
        assert head == want and set(tail) <= {"0"}, (value, want)
    else:                                             # count
        assert value == want, (value, want)
    assert isinstance(m["record_count"], int) and not isinstance(m["record_count"], bool)


DERIVED_MONEY = {
    "net_borrowing_flow": lambda p: _key(p, "financing_in") - _key(p, "financing_out"),
    "related_party_net": lambda p: _key(p, "related_party_in") - _key(p, "related_party_out"),
    "trade_type_receipts": lambda p: _key(p, "money_in") - _key(p, "financing_in") - _key(p, "related_party_in"),
    "contribution": lambda p: _key(p, "revenue_invoiced") - _key(p, "variable_spend"),
    "operating_margin": lambda p: _key(p, "revenue_invoiced") - _key(p, "operating_spend"),
    "pl_after_interest": lambda p: _key(p, "revenue_invoiced") - _key(p, "operating_spend") - _key(p, "interest_cost"),
    "after_interest_cash":
        lambda p: _key(p, "customer_collections") - _key(p, "operating_spend") - _key(p, "interest_cost"),
    "after_interest_invoiced":
        lambda p: _key(p, "revenue_invoiced") - _key(p, "operating_spend") - _key(p, "interest_cost"),
}
DERIVED_RATIO = {
    "collections_matched_share": lambda p: _key(p, "customer_collections") / _key(p, "customer_receipts_total"),
    "contribution_pct": lambda p: (_key(p, "revenue_invoiced") - _key(p, "variable_spend")) / _key(p, "revenue_invoiced"),
    "margin_before_interest_pct":
        lambda p: (_key(p, "revenue_invoiced") - _key(p, "operating_spend")) / _key(p, "revenue_invoiced"),
    "margin_after_interest_pct":
        lambda p: (_key(p, "revenue_invoiced") - _key(p, "operating_spend") - _key(p, "interest_cost"))
        / _key(p, "revenue_invoiced"),
    "rm_pct_of_sales": lambda p: _key(p, "raw_material_spend") / _key(p, "revenue_invoiced"),
    "revenue_per_unit": lambda p: _key(p, "revenue_invoiced") / _key(p, "units_sold"),
}


@pytest.mark.parametrize("period", sorted(KEY["metrics"]))
def test_derived_metrics_from_key(by_key, period):
    for mid, f in DERIVED_MONEY.items():
        assert by_key[(mid, period)]["value"] == _fixed(f(period), 6), mid
    for mid, f in DERIVED_RATIO.items():
        assert by_key[(mid, period)]["value"] == _fixed(f(period), 10), mid


def test_debt_outstanding_needs_a_lender_statement(payload):
    for m in payload["metrics"]:
        if m["id"] == "debt_outstanding":
            assert (m["value"], m["status"], m["reason"], m["record_count"]) == \
                (None, "not_measurable", "source_missing", None)


def test_quarters_add_up_to_years(by_key, inputs):
    # a metric whose required record type this job has no file of at all (e.g. payroll_cost_from_register, v35) is
    # not measurable in every period and has nothing to add up
    present = {f["doc_type"] for f in inputs.manifest["files"]}
    additive = [mid for mid, md in inputs.registry.metrics.items()
                if md.ast["op"] == "agg" and md.ast["fn"] == "sum" and set(md.sources_required) <= present]
    assert len(additive) > 10
    for fy in ("FY2022", "FY2023"):
        for mid in additive:
            total = sum(_fx(by_key[(mid, f"{fy}Q{q}")]["value"]) for q in range(1, 5))
            assert total == _fx(by_key[(mid, fy)]["value"]), (mid, fy)


def test_balances_against_parquet(by_key, inputs, job_dir):
    rows = pq.read_table(inputs.fact_store_dir / "records" / "F1.parquet",
                         columns=["record_id", "seq", "date", "amount", "balance"]).to_pylist()
    rows.sort(key=lambda r: (r["date"], r["seq"], r["record_id"]))
    for pid in inputs.periods:
        start, end = inputs.period_range(pid)
        before = [r for r in rows if r["date"] < start]
        opening = before[-1]["balance"] if before else rows[0]["balance"] - rows[0]["amount"]
        closing = [r for r in rows if r["date"] <= end][-1]["balance"]
        assert by_key[("opening_cash", pid)]["value"] == f"{opening:.6f}", pid
        assert by_key[("closing_cash", pid)]["value"] == f"{closing:.6f}", pid
        assert by_key[("opening_cash", pid)]["record_count"] == 1
        assert by_key[("closing_cash", pid)]["record_count"] == 1


# ------------------------------------------------------------------------------------------- matching

def test_matching_reproduces_planted_payments(payload):
    mine = {m["receipt_id"]: m["invoice_ids"] for m in payload["matching"]["matches"]}
    assert mine == KEY["matches"]
    assert all(m["pass"] in ("exact", "tolerance", "partial") for m in payload["matching"]["matches"])
    ids = [m["receipt_id"] for m in payload["matching"]["matches"]]
    assert ids == sorted(ids)


def test_matching_block_shape(payload):
    mb = payload["matching"]
    # contract v8 (§4.1, §7): ambiguous payments and the fingerprints of the two 8a input lists (both empty here)
    assert set(mb) == {"matches", "unmatched_receipts", "open_invoices", "capped_receipts", "ambiguous_receipts",
                       "accepted_list_sha256", "pinned_list_sha256"}
    empty = canonical.sha256_hex(canonical.dumps([]))
    assert (mb["ambiguous_receipts"], mb["accepted_list_sha256"], mb["pinned_list_sha256"]) == ([], empty, empty)
    assert all((m["deduction_ids"], m["source"]) == ([], "code") for m in mb["matches"])
    assert mb["capped_receipts"] == sorted(mb["capped_receipts"])
    assert mb["unmatched_receipts"] == sorted(mb["unmatched_receipts"])
    inv = [o["invoice_id"] for o in mb["open_invoices"]]
    assert inv == sorted(inv)
    money = re.compile(r"^-?\d+\.\d{6}$")
    for m in mb["matches"]:
        assert money.match(m["difference"])
        if m["pass"] != "tolerance":
            assert m["difference"] == "0.000000"
    for o in mb["open_invoices"]:
        assert money.match(o["open_amount"]) and _fx(o["open_amount"]) > 0


# ------------------------------------------------------------------------------------------- payload shape

def test_payload_covers_every_metric_period_and_table(payload, inputs):
    assert payload["contract_version"] == "40"
    assert payload["job_id"] == inputs.job_id
    assert payload["fact_store"] == inputs.manifest["merkle_root"]
    assert payload["labels"] == inputs.labels_sha256
    assert payload["periods"] == list(inputs.periods)
    pairs = [(m["id"], m["period"]) for m in payload["metrics"]]
    assert pairs == sorted(pairs)
    # v39 (§2, §7): every metric for every period, plus each month metric for every calendar month, and nothing else
    assert payload["month_periods"] == list(inputs.month_periods) and inputs.month_metrics
    assert sorted(pairs) == sorted([(mid, p) for mid in inputs.registry.metrics for p in inputs.periods]
                                   + [(mid, p) for mid in inputs.month_metrics for p in inputs.month_periods])
    assert set(payload["tables"]) == set(inputs.registry.tables)
    for tid, td in inputs.registry.tables.items():
        assert list(payload["tables"][tid]) == list(inputs.table_periods)
        for rows in payload["tables"][tid].values():
            for row in rows:
                want = {"key"} | {c.id for c in td.columns} | ({"share"} if td.share_of else set())
                assert set(row) == want
    for m in payload["metrics"]:
        assert set(m) == {"id", "period", "value", "status", "reason", "record_count"}
        if m["status"] == "ok":
            assert isinstance(m["value"], str) and m["reason"] is None and isinstance(m["record_count"], int)
            scale = inputs.registry.metrics[m["id"]].scale
            assert re.match(r"^-?\d+$" if scale == 0 else rf"^-?\d+\.\d{{{scale}}}$", m["value"]), m
            assert not re.match(r"^-0(\.0*)?$", m["value"])
        else:
            assert m["value"] is None and m["record_count"] is None and m["reason"]


def test_tables_against_key_and_rules(payload, inputs):
    t = payload["tables"]
    # month revenue equals the sales register's printed per-month control totals (manifest, not the engine)
    controls = {}
    for f in inputs.manifest["files"]:
        if f["doc_type"] == "sales_register":
            controls.update({f"M{k}": _fx(v) for k, v in f["controls"]["period_totals"].items()})
    assert controls and {r["key"]: _fx(r["revenue_invoiced"]) for r in t["month_wise"]["ALL"]} == controls
    # top customer's share in the table equals the scalar metric
    for per in ("FY2022", "FY2023", "ALL"):
        rows = t["top_customers"][per]
        assert rows and len(rows) <= 10
        top = [m for m in payload["metrics"] if m["id"] == "top_customer_share" and m["period"] == per][0]
        assert rows[0]["share"] == top["value"]
        # month-wise revenue adds up to the key's revenue; category_out adds up to money_out
        months = t["month_wise"][per]
        assert len(months) == (24 if per == "ALL" else 12)
        assert sum(_fx(r["revenue_invoiced"]) for r in months) == _key(per, "revenue_invoiced")
        assert sum(_fx(r["operating_spend"]) for r in months) == _key(per, "operating_spend")
        for r in months:
            assert _fx(r["operating_net"]) == _fx(r["revenue_invoiced"]) - _fx(r["operating_spend"])
        assert [r["key"] for r in months] == sorted(r["key"] for r in months)
        assert sum(_fx(r["amount"]) for r in t["category_out"][per]) == _key(per, "money_out")
        assert sum(_fx(r["amount"]) for r in t["category_in"][per]) == _key(per, "money_in")
        amounts = [_fx(r["amount"]) for r in t["category_out"][per]]
        assert amounts == sorted(amounts, reverse=True)
        total = sum(amounts)
        for r in t["category_out"][per]:
            assert r["share"] == _fixed(_fx(r["amount"]) / total, 10)


def test_canonical_and_deterministic(payload, inputs):
    first = canonical.dumps(payload)               # raises on any float or Decimal
    second = canonical.dumps(sql_engine.run(inputs))
    assert first == second


def test_runtime_is_seconds(inputs):
    t0 = time.perf_counter()
    sql_engine.run(inputs)
    assert time.perf_counter() - t0 < 60


# ------------------------------------------------------------------------------------------- no floats

def test_package_source_has_no_float():
    for path in PKG.rglob("*.py"):
        src = path.read_text(encoding="utf-8")
        assert "float(" not in src, path
        assert not re.search(r"\b(DOUBLE|FLOAT[48]?|REAL)\b", src), path
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            if tok.type == tokenize.NUMBER:
                t = tok.string.lower()
                assert not ("." in t or ("e" in t and not t.startswith("0x")) or t.endswith("j")), (path, tok)


def test_executed_sql_has_no_float_division(inputs):
    eng = sql_engine.SqlEngine(inputs)
    try:
        eng.payload()
        log = list(eng.sql_log)
        # every result table the engine built holds exact types only
        types = eng.con.execute("SELECT DISTINCT data_type FROM information_schema.columns").fetchall()
    finally:
        eng.close()
    assert len(log) > 50
    for sql in log:
        code = re.sub(r"'(?:[^']|'')*'", "''", sql)          # drop string literals (file paths)
        assert not re.search(r"(?<!/)/(?!/)", code), sql      # `/` gives a DOUBLE in DuckDB; only `//` allowed
        assert not re.search(r"\b(DOUBLE|FLOAT[48]?|REAL)\b", code, re.I), sql
    assert not any(t[0].upper() in ("DOUBLE", "FLOAT", "REAL") for t in types), types


def test_half_even_macro_matches_exact_reference():
    import duckdb
    con = duckdb.connect()
    con.execute(sql_engine._RHE_MACRO)
    pairs = [(n, d) for n in range(-61, 62) for d in range(-12, 13) if d != 0]
    big = 10 ** 30
    pairs += [(big + 5, 10), (big + 15, 10), (-(big + 25), 10), (7 * big + 1, 2 * big), (3 * big, 2 * big)]
    con.execute("CREATE TABLE p (n HUGEINT, d HUGEINT)")
    con.executemany("INSERT INTO p VALUES (CAST(? AS HUGEINT), CAST(? AS HUGEINT))", [(str(n), str(d)) for n, d in pairs])
    got = con.execute("SELECT n, d, pg_rhe(n, d) FROM p").fetchall()
    for n, d, q in got:
        assert q == round(Fraction(n, d)), (n, d, q)
    assert con.execute("SELECT pg_rhe(CAST(5 AS HUGEINT), CAST(0 AS HUGEINT))").fetchone()[0] is None


# ------------------------------------------------------------------------------------------- semantics

def _custom_registry(dst: Path) -> Path:
    dst.mkdir(parents=True, exist_ok=True)
    for name in ("labels.yaml", "settings.yaml"):
        shutil.copyfile(ROOT / "registry" / name, dst / name)

    def m(mid, formula, type_="money", sources=None, base=None):
        d = {"id": mid, "display_name": mid.replace("_", " "), "definition": "test", "includes": "test",
             "excludes": "test", "sources_required": sources or [], "if_missing": "test", "polarity": "neutral",
             "type": type_, "display": "money_short", "formula": formula}
        if base:
            d["base"] = base
        return d

    metrics = [
        m("money_in", "sum(records where doc_type = bank and direction = in and category != own_transfer_in)",
          sources=["bank_statement"]),
        m("one", "1"), m("three", "3"), m("zero", "0"), m("minus_one", "0 - 1"),
        m("tie_a", "ratio(0.00000000005, metric(one))", "ratio", base="one"),
        m("tie_b", "ratio(0.00000000015, metric(one))", "ratio", base="one"),
        m("tie_c", "ratio(0.00000000025, metric(one))", "ratio", base="one"),
        m("tie_neg", "ratio(0 - 0.00000000015, metric(one))", "ratio", base="one"),
        m("tiny_neg", "ratio(0 - 0.00000000004, metric(one))", "ratio", base="one"),
        m("third", "ratio(1, metric(three))", "ratio", base="three"),
        m("two_thirds", "ratio(2, metric(three))", "ratio", base="three"),
        m("base_zero", "ratio(1, metric(zero))", "ratio", base="zero"),
        m("base_negative", "ratio(1, metric(minus_one))", "ratio", base="minus_one"),
        m("money_two_thirds", "2 / 3"),
        m("count_half_down", "5 / 2", "count"),
        m("count_half_up", "7 / 2", "count"),
        m("div_zero", "1 / metric(zero)"),
        m("depends", "metric(div_zero) + 1"),
        m("bare_ref", "metric(div_zero)"),
        m("if_present_fallback", "if_present(metric(div_zero), 7)"),
        m("prev_in", "metric(money_in@PREV)"),
        m("prev_or_seven", "if_present(metric(money_in@PREV), 7)"),
        m("growth", "(metric(money_in) - metric(money_in@PREV)) / metric(money_in@PREV)"),
        m("needs_lender", "sum(records where doc_type = bank)", sources=["lender_statement"]),
        m("abs_min_max", "abs(0 - 5) + min(metric(one), metric(three)) * max(metric(one), metric(three))"),
        m("half_in", "metric(money_in) * 0.5"),
        m("bank_in_count", "count(records where doc_type = bank and direction = in)", "count"),
        m("party_count", "count_distinct(party_key)(records where doc_type = sales and direction = in)", "count"),
        m("top_99", "top_sum(99, party_key)(records where doc_type = sales and direction = in)"),
        m("no_lender_balance", "closing_balance(records where doc_type = lender)"),
    ]
    tables = [{
        "id": "month_close", "display_name": "test", "group_by": "month",
        "rows": "records where doc_type = bank",
        "columns": [{"id": "closing", "type": "money", "formula": "closing_balance(records where doc_type = bank)"},
                    {"id": "prev_in", "type": "money", "formula": "metric(money_in@PREV)"}],
        "share_of": None, "sort": [{"column": "prev_in", "dir": "desc"}], "limit": 3,
    }]
    doc = {"status": "draft", "version": "test", "metrics": metrics, "tables": tables}
    (dst / "metrics.yaml").write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return dst


@pytest.fixture(scope="module")
def custom(job_dir, tmp_path_factory, by_key):
    reg = _custom_registry(tmp_path_factory.mktemp("sql_registry") / "registry")
    inp = load_inputs(job_dir, registry_dir=reg)
    p = sql_engine.run(inp)
    return inp, {(m["id"], m["period"]): m for m in p["metrics"]}, p


def _v(c, mid, per="FY2022"):
    m = c[1][(mid, per)]
    return m["value"] if m["status"] == "ok" else m["reason"]


def test_rounding_semantics(custom):
    assert _v(custom, "tie_a") == "0.0000000000"
    assert _v(custom, "tie_b") == "0.0000000002"
    assert _v(custom, "tie_c") == "0.0000000002"
    assert _v(custom, "tie_neg") == "-0.0000000002"
    assert _v(custom, "tiny_neg") == "0.0000000000"
    assert _v(custom, "third") == "0.3333333333"
    assert _v(custom, "two_thirds") == "0.6666666667"
    assert _v(custom, "money_two_thirds") == "0.666667"
    assert _v(custom, "count_half_down") == "2"
    assert _v(custom, "count_half_up") == "4"
    assert _v(custom, "abs_min_max") == "8.000000"


def test_not_measurable_semantics(custom):
    assert _v(custom, "base_zero") == "base_not_positive"
    assert _v(custom, "base_negative") == "base_not_positive"
    assert _v(custom, "div_zero") == "division_by_zero"
    assert _v(custom, "depends") == "depends_not_measurable"
    assert _v(custom, "bare_ref") == "depends_not_measurable"
    assert _v(custom, "if_present_fallback") == "7.000000"
    assert custom[1][("if_present_fallback", "FY2022")]["record_count"] == 0
    assert _v(custom, "needs_lender") == "source_missing"
    assert _v(custom, "no_lender_balance") == "no_records"


def test_prev_semantics(custom, by_key):
    inp = custom[0]
    for per in ("FY2022", "FY2022Q1", "ALL"):
        assert _v(custom, "prev_in", per) == "no_previous_period"
        assert _v(custom, "growth", per) == "depends_not_measurable"
        assert _v(custom, "prev_or_seven", per) == "7.000000"
    pairs = [("FY2023", "FY2022"), ("FY2023Q1", "FY2022Q4"), ("FY2022Q3", "FY2022Q2"), ("FY2023Q4", "FY2023Q3")]
    for per, prev in pairs:
        assert _v(custom, "prev_in", per) == by_key[("money_in", prev)]["value"]
        assert custom[1][("prev_in", per)]["record_count"] == by_key[("money_in", prev)]["record_count"]
        assert _v(custom, "prev_or_seven", per) == by_key[("money_in", prev)]["value"]
    g = (_key("FY2023", "money_in") - _key("FY2022", "money_in")) / _key("FY2022", "money_in")
    assert _v(custom, "growth", "FY2023") == _fixed(Fraction(round(g * 10 ** 10), 10 ** 10), 6)
    assert _v(custom, "half_in", "FY2022") == _fixed(_key("FY2022", "money_in") / 2, 6)
    assert _v(custom, "bank_in_count", "FY2022") == str(by_key[("bank_in_total", "FY2022")]["record_count"])
    # top_sum over every party = all invoices; the sample's one credit note (CN-0001, 85.00) is not netted
    assert _v(custom, "top_99", "ALL") == _fixed(_key("ALL", "revenue_invoiced") + 85, 6)
    assert int(_v(custom, "party_count", "ALL")) >= 4
    assert inp.periods[0] == "FY2022"


def test_table_with_balance_prev_sort_and_limit(custom, job_dir):
    inp, _, p = custom
    rows = pq.read_table(inp.fact_store_dir / "records" / "F1.parquet",
                         columns=["record_id", "seq", "date", "balance"]).to_pylist()
    rows.sort(key=lambda r: (r["date"], r["seq"], r["record_id"]))
    last = {}
    for r in rows:
        last[f"M{r['date'].year:04d}-{r['date'].month:02d}"] = f"{r['balance']:.6f}"
    t = p["tables"]["month_close"]
    assert [r["key"] for r in t["FY2022"]] == ["M2022-01", "M2022-02", "M2022-03"]   # all prev null -> by key
    assert all(r["prev_in"] is None for r in t["FY2022"])
    assert [r["key"] for r in t["FY2023"]] == ["M2023-01", "M2023-02", "M2023-03"]   # all prev 0 -> by key
    assert all(r["prev_in"] == "0.000000" for r in t["FY2023"])
    for per in ("FY2022", "FY2023", "ALL"):
        for r in t[per]:
            assert r["closing"] == last[r["key"]]
    assert all(r["prev_in"] is None for r in t["ALL"])


# ------------------------------------------------------------------------------------------- contract v2: zero lines

def test_zero_bank_receipt_is_in_but_never_a_receipt(job_dir, tmp_path):
    """CONTRACT v2 §2.1/§4: a 0.00 bank line is `in`, yet it is not a receipt: not matched, not listed unmatched."""
    from decimal import Decimal

    import pyarrow as pa
    job = shutil.copytree(job_dir, tmp_path / "zero_job")
    store = job / "step6" / "fact_store" / "v1" / "records"
    labels_path = job / "step7" / "labels.parquet"
    bank_t, sales_t, lab_t = (pq.read_table(p) for p in (store / "F1.parquet", store / "F2.parquet", labels_path))
    labels = {r["record_id"]: r for r in lab_t.to_pylist()}
    # an invoice still open at the end of the sample: a zero receipt from that customer on that day would pass
    # every window test, so only the amount > 0 rule keeps it out (v1 pass 3 would have part-matched it)
    inv = [r for r in sales_t.to_pylist() if r["record_id"] == "F2-R0198"][0]
    bank = bank_t.to_pylist()
    prior = [r for r in bank if r["date"] <= inv["date"]][-1]
    zero = dict(prior, record_id="F1-R9999", seq=max(r["seq"] for r in bank) + 1, date=inv["date"],
                description="ACH CREDIT ZERO TEST", amount=Decimal("0.000000"), balance=prior["balance"],
                check_number=None)
    pq.write_table(pa.Table.from_pylist(bank + [zero], schema=bank_t.schema), store / "F1.parquet")
    labels["F1-R9999"] = dict(labels[prior["record_id"]], record_id="F1-R9999", category="customer_receipts",
                              party_key=labels[inv["record_id"]]["party_key"], hold="no")
    pq.write_table(pa.Table.from_pylist([labels[k] for k in sorted(labels)], schema=lab_t.schema), labels_path)

    inp = load_inputs(job)
    eng = sql_engine.SqlEngine(inp)
    try:
        p = eng.payload()
        direction, amount_u, matched = eng.con.execute(
            "SELECT direction, amount_u, matched FROM txn WHERE record_id = 'F1-R9999'").fetchone()
    finally:
        eng.close()
    assert (direction, amount_u, matched) == ("in", 0, "none")
    assert p["contract_version"] == "40"
    assert "F1-R9999" not in {m["receipt_id"] for m in p["matching"]["matches"]}
    assert "F1-R9999" not in p["matching"]["unmatched_receipts"]
    assert "F2-R0198" in {o["invoice_id"] for o in p["matching"]["open_invoices"]}
    vals = {(m["id"], m["period"]): m for m in p["metrics"]}
    assert vals[("customer_receipts_total", "ALL")]["value"] == "1287592.400000"   # adds 0
    assert vals[("customer_receipts_total", "ALL")]["record_count"] == 182         # but the line is in the base set


# ------------------------------------------------------------------------------------------- contract v3

def _label_rows(job: Path):
    lab_t = pq.read_table(job / "step7" / "labels.parquet")
    return lab_t, {r["record_id"]: r for r in lab_t.to_pylist()}


def _txn_ids(inp) -> set[str]:
    eng = sql_engine.SqlEngine(inp)
    try:
        eng.payload()
        return {r[0] for r in eng.con.execute("SELECT record_id FROM txn").fetchall()}
    finally:
        eng.close()


def test_sales_row_on_hold_is_left_out_of_the_record_table(job_dir, tmp_path, payload):
    """CONTRACT v3 §2.1: a sales row with hold = yes (an excluded invoice) is in no metric, table or matching."""
    import pyarrow as pa
    job = shutil.copytree(job_dir, tmp_path / "hold_job")
    lab_t, labels = _label_rows(job)
    held = "F2-R0198"                      # an invoice still open at the end of the sample (never matched)
    assert held in {o["invoice_id"] for o in payload["matching"]["open_invoices"]}
    labels[held] = dict(labels[held], hold="yes", label_source="fact:exclusion-test")
    pq.write_table(pa.Table.from_pylist([labels[k] for k in sorted(labels)], schema=lab_t.schema),
                   job / "step7" / "labels.parquet")
    store = next((job / "step6" / "fact_store").glob("v*")) / "records"
    inv = [r for r in pq.read_table(store / "F2.parquet").to_pylist() if r["record_id"] == held][0]
    amt = _fx(str(inv["amount"]))
    qty = abs(sum(_fx(str(line["qty"])) for line in inv["lines"]))
    assert amt > 0
    fy = f"FY{inv['date'].year}"           # calendar fiscal year (fy_start_month 1)

    inp = load_inputs(job)
    p = sql_engine.run(inp)
    vals = {(m["id"], m["period"]): m for m in p["metrics"]}
    for per in (fy, "ALL"):
        assert _fx(vals[("revenue_invoiced", per)]["value"]) == _key(per, "revenue_invoiced") - amt, per
        assert vals[("invoice_count", per)]["value"] == str(int(KEY["metrics"][per]["invoice_count"]) - 1), per
        assert _fx(vals[("units_sold", per)]["value"]) == _key(per, "units_sold") - qty, per
    other = "FY2022" if fy == "FY2023" else "FY2023"
    assert _fx(vals[("revenue_invoiced", other)]["value"]) == _key(other, "revenue_invoiced")
    # never matched, never listed open; every other planted payment still matches as before
    mb = p["matching"]
    assert held not in {o["invoice_id"] for o in mb["open_invoices"]}
    assert all(held not in m["invoice_ids"] for m in mb["matches"])
    assert {m["receipt_id"]: m["invoice_ids"] for m in mb["matches"]} == KEY["matches"]
    # out of the record table, so in no table either
    assert held not in _txn_ids(inp)
    months = {r["key"]: _fx(r["revenue_invoiced"]) for r in p["tables"]["month_wise"]["ALL"]}
    base = {r["key"]: _fx(r["revenue_invoiced"]) for r in payload["tables"]["month_wise"]["ALL"]}
    mkey = f"M{inv['date'].year:04d}-{inv['date'].month:02d}"
    assert months[mkey] == base[mkey] - amt
    assert {k: v for k, v in months.items() if k != mkey} == {k: v for k, v in base.items() if k != mkey}
    assert p["contract_version"] == "40"


def test_bank_row_on_hold_stays_in_the_record_table(inputs):
    """v3 changes nothing for bank rows: hold = yes there only keeps the receipt out of matching (§4)."""
    held = [r["record_id"] for r in pq.read_table(inputs.labels_path).to_pylist()
            if r["hold"] == "yes" and r["file_id"] == "F1"]
    assert held                                          # the sample's customer advances
    assert set(held) <= _txn_ids(inputs)


def test_matching_only_inside_the_job_periods(inputs, payload):
    """CONTRACT v3 §4: rows dated outside inputs.all_range never take part in matching and are never listed."""
    import dataclasses
    from datetime import date
    lo, hi = date(2022, 3, 1), date(2022, 12, 31)
    narrow = dataclasses.replace(inputs, all_range=(lo, hi))
    when = {}
    for fid in ("F1", "F2"):
        for r in pq.read_table(inputs.fact_store_dir / "records" / f"{fid}.parquet",
                               columns=["record_id", "date"]).to_pylist():
            when[r["record_id"]] = r["date"]

    def inside(rid):
        return lo <= when[rid] <= hi

    eng = sql_engine.SqlEngine(narrow)
    try:
        p = eng.payload()
        matched = dict(eng.con.execute("SELECT record_id, matched FROM txn").fetchall())
    finally:
        eng.close()
    mb, full = p["matching"], payload["matching"]
    # the sample has rows on both sides of the narrowed range, receipts and invoices alike
    assert any(not inside(m["receipt_id"]) for m in full["matches"])
    assert any(not inside(i) for m in full["matches"] for i in m["invoice_ids"])
    assert any(not inside(o["invoice_id"]) for o in full["open_invoices"])
    # nothing outside takes part or is listed
    for m in mb["matches"]:
        assert inside(m["receipt_id"]) and all(inside(i) for i in m["invoice_ids"]), m
    assert all(inside(r) for r in mb["unmatched_receipts"])
    assert all(inside(o["invoice_id"]) for o in mb["open_invoices"])
    assert all(v == "none" for rid, v in matched.items() if not inside(rid))
    # rows inside still match as before: every planted payment (answer key) whose receipt and invoices all lie
    # inside the range is matched to exactly its planted invoices
    mine = {m["receipt_id"]: m["invoice_ids"] for m in mb["matches"]}
    clear = {r: inv for r, inv in KEY["matches"].items() if inside(r) and all(inside(i) for i in inv)}
    assert len(clear) >= 10
    assert {r: v for r, v in mine.items() if r in clear} == clear
    assert all(matched[r] == "invoice" for r in clear)
    assert p["contract_version"] == "40"


# ------------------------------------------------------------------------------------------- contract v4

def _job_with(job_dir: Path, dst: Path, invoices: list[tuple], receipts: list[tuple]) -> Path:
    """Copy the fixture job and add test rows. invoices: (record_id, invoice_no, date, amount, party_key);
    receipts: (record_id, date, amount, party_key). Amounts are decimal strings; the new parties never meet the
    sample's own parties, so the sample's matching is untouched."""
    from decimal import Decimal

    import pyarrow as pa
    job = shutil.copytree(job_dir, dst)
    store = next((job / "step6" / "fact_store").glob("v*")) / "records"
    labels_path = job / "step7" / "labels.parquet"
    bank_t, sales_t, lab_t = (pq.read_table(p) for p in (store / "F1.parquet", store / "F2.parquet", labels_path))
    bank, sales = bank_t.to_pylist(), sales_t.to_pylist()
    labels = {r["record_id"]: r for r in lab_t.to_pylist()}
    seq_b, seq_s = max(r["seq"] for r in bank), max(r["seq"] for r in sales)
    for i, (rid, d, amt, pk) in enumerate(receipts, 1):
        prior = [r for r in bank if r["date"] <= d][-1]
        bank.append(dict(prior, record_id=rid, seq=seq_b + i, date=d, description="ACH CREDIT TEST",
                         amount=Decimal(amt), balance=prior["balance"], check_number=None))
        labels[rid] = dict(labels[prior["record_id"]], record_id=rid, party_key=pk,
                           category="customer_receipts", hold="no")
    line0 = sales[0]["lines"][0]
    for i, (rid, no, d, amt, pk) in enumerate(invoices, 1):
        sales.append(dict(sales[0], record_id=rid, seq=seq_s + i, invoice_no=no, date=d, customer=pk,
                          amount=Decimal(amt),
                          lines=[dict(line0, qty=Decimal("1"), rate=Decimal(amt), value=Decimal(amt))]))
        labels[rid] = dict(labels["F2-R0001"], record_id=rid, party_key=pk)
    pq.write_table(pa.Table.from_pylist(bank, schema=bank_t.schema), store / "F1.parquet")
    pq.write_table(pa.Table.from_pylist(sales, schema=sales_t.schema), store / "F2.parquet")
    pq.write_table(pa.Table.from_pylist([labels[k] for k in sorted(labels)], schema=lab_t.schema), labels_path)
    return job


def test_tolerance_pass_reaches_seven_days_before_the_invoice(job_dir, tmp_path, inputs):
    """CONTRACT v4 §4 pass 2: r.date - 120 <= inv.date <= r.date + 7. 7 days early -> tolerance; 8 days -> none."""
    from datetime import date, timedelta
    assert inputs.matching.tolerance_days_before_invoice == 7
    inv_day = date(2022, 6, 15)
    # 999.00 is 0.1% under the 1,000.00 invoice: inside tolerance_share 0.5%, never exact; and never a part payment
    # at 8 days (the pass-1 window also ends 7 days before the invoice)
    job = _job_with(job_dir, tmp_path / "tol_job",
                    invoices=[("F2-T0001", "TST-0001", inv_day, "1000.00", "PK-T-SEVEN"),
                              ("F2-T0002", "TST-0002", inv_day, "1000.00", "PK-T-EIGHT")],
                    receipts=[("F1-T0001", inv_day - timedelta(days=7), "999.00", "PK-T-SEVEN"),
                              ("F1-T0002", inv_day - timedelta(days=8), "999.00", "PK-T-EIGHT")])
    p = sql_engine.run(load_inputs(job))
    mb = p["matching"]
    got = {m["receipt_id"]: m for m in mb["matches"]}
    assert got["F1-T0001"] == {"receipt_id": "F1-T0001", "pass": "tolerance", "invoice_ids": ["F2-T0001"],
                               "difference": "-1.000000", "deduction_ids": [], "source": "code"}
    assert "F1-T0002" not in got and "F1-T0002" in mb["unmatched_receipts"]
    assert {"invoice_id": "F2-T0002", "open_amount": "1000.000000"} in mb["open_invoices"]
    assert "F2-T0001" not in {o["invoice_id"] for o in mb["open_invoices"]}
    assert {r: m["invoice_ids"] for r, m in got.items() if not r.startswith("F1-T")} == KEY["matches"]
    assert p["contract_version"] == "40"


def test_capped_receipts(job_dir, tmp_path, payload, inputs):
    """CONTRACT v4 §4: capped = a pass-1 or pass-2 candidate list longer than max_candidates (12) that the pass
    did not match. Listed whatever happens later; a receipt the cutting pass matched is not capped."""
    from datetime import date, timedelta
    assert inputs.matching.max_candidates == 12
    d0 = date(2022, 5, 1)
    small = [f"{k}.00" for k in range(1, 13)]   # 1..12: any 5 of them add up to at most 50, far from 10,000

    def party(tag, amounts):
        return [(f"F2-{tag}{i:04d}", f"{tag}-{i:04d}", d0 + timedelta(days=i), a, f"PK-T-{tag}")
                for i, a in enumerate(amounts, 1)]
    inv = (party("CAP", small + ["10000.00"])           # 13 open invoices; the receipt equals only the 13th
           + party("TWL", small[1:] + ["10000.00"])     # 12 open invoices; the receipt equals the 12th
           + party("HIT", small + ["10000.00"]))        # 13 open invoices; the receipt equals the 1st (1.00)
    day = d0 + timedelta(days=14)                       # every invoice is inside the pass-1 and pass-2 windows
    rec = [("F1-TCAP", day, "10000.00", "PK-T-CAP"), ("F1-TTWL", day, "10000.00", "PK-T-TWL"),
           ("F1-THIT", day, "1.00", "PK-T-HIT")]
    p = sql_engine.run(load_inputs(_job_with(job_dir, tmp_path / "cap_job", inv, rec)))
    mb = p["matching"]
    got = {m["receipt_id"]: m for m in mb["matches"]}
    assert mb["capped_receipts"] == ["F1-TCAP"]
    # passes 1 and 2 never saw the 13th invoice; pass 3 (no truncation) part-pays it, and it stays listed
    assert got["F1-TCAP"] == {"receipt_id": "F1-TCAP", "pass": "partial", "invoice_ids": ["F2-CAP0013"],
                              "difference": "0.000000", "deduction_ids": [], "source": "code"}
    assert (got["F1-TTWL"]["pass"], got["F1-TTWL"]["invoice_ids"]) == ("exact", ["F2-TWL0012"])
    assert (got["F1-THIT"]["pass"], got["F1-THIT"]["invoice_ids"]) == ("exact", ["F2-HIT0001"])
    assert payload["matching"]["capped_receipts"] == []
    assert p["contract_version"] == "40"


def _signed_groups(job_dir: Path, field: str, keep) -> dict[str, Fraction]:
    """Independent reference from the frozen Parquet and the labels: exact signed sum per group."""
    store = next((job_dir / "step6" / "fact_store").glob("v*")) / "records"
    amounts = {}
    for fid, doc in (("F1", "bank"), ("F2", "sales")):
        for r in pq.read_table(store / f"{fid}.parquet", columns=["record_id", "amount"]).to_pylist():
            amounts[r["record_id"]] = (doc, _fx(str(r["amount"])))
    out: dict[str, Fraction] = {}
    for lab in pq.read_table(job_dir / "step7" / "labels.parquet").to_pylist():
        doc, amt = amounts[lab["record_id"]]
        if keep(doc, amt, lab):
            g = ("in" if amt >= 0 else "out") if field == "direction" else lab[field]
            out[g] = out.get(g, Fraction(0)) + amt
    return out


def _top(groups: dict[str, Fraction], n: int) -> Fraction:
    ranked = sorted(groups.items(), key=lambda kv: (-kv[1], kv[0]))
    return sum((v for _, v in ranked[:n]), Fraction(0))


def _r10(q: Fraction) -> str:
    return _fixed(q, 10)


BANK_POSITIVE_CATS = 8    # bank categories whose net sum over the sample is positive (checked in the test below)


@pytest.fixture(scope="module")
def net_custom(job_dir, tmp_path_factory):
    dst = tmp_path_factory.mktemp("sql_net_registry") / "registry"
    dst.mkdir(parents=True)
    for name in ("labels.yaml", "settings.yaml"):
        shutil.copyfile(ROOT / "registry" / name, dst / name)

    def m(mid, formula):
        return {"id": mid, "display_name": mid.replace("_", " "), "definition": "test", "includes": "test",
                "excludes": "test", "sources_required": [], "if_missing": "test", "polarity": "neutral",
                "type": "money", "display": "money_short", "formula": formula}
    metrics = [
        m("net_cust_1", "top_net_sum(1, party_key)(records where doc_type = sales)"),
        m("net_cust_3", "top_net_sum(3, party_key)(records where doc_type = sales)"),
        m("net_cust_all", "top_net_sum(999, party_key)(records where doc_type = sales)"),
        m("net_cat_1", "top_net_sum(1, category)(records where doc_type = bank)"),
        m("net_cat_all", "top_net_sum(999, category)(records where doc_type = bank)"),
        m("net_cat_pos_plus_1", f"top_net_sum({BANK_POSITIVE_CATS + 1}, category)(records where doc_type = bank)"),
        m("net_out_cat_2", "top_net_sum(2, category)(records where doc_type = bank and direction = out)"),
        m("net_none", "top_net_sum(3, party_key)(records where doc_type = lender)"),
    ]
    doc = {"status": "draft", "version": "test", "metrics": metrics, "tables": []}
    (dst / "metrics.yaml").write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    inp = load_inputs(job_dir, registry_dir=dst)
    return {(x["id"], x["period"]): x for x in sql_engine.run(inp)["metrics"]}


def test_top_net_sum_hand_worked(net_custom, by_key, job_dir):
    """CONTRACT v4 §3: groups sum signed_amount, ranked largest first, the n largest added even when negative.
    Period ALL covers every row of the sample, so the reference needs no date filter."""
    got = net_custom
    sales = _signed_groups(job_dir, "party_key", lambda doc, amt, lab: doc == "sales")
    out_cat = _signed_groups(job_dir, "category", lambda doc, amt, lab: doc == "bank" and amt < 0)
    assert len(sales) >= 4 and len(out_cat) > 2 and all(v < 0 for v in out_cat.values())
    # every customer's net sales together = net revenue (the sample's one credit note, 85.00, is netted)
    assert got[("net_cust_all", "ALL")]["value"] == _fixed(_key("ALL", "revenue_invoiced"), 6)
    assert got[("net_cust_1", "ALL")]["value"] == _fixed(_top(sales, 1), 6)
    assert got[("net_cust_3", "ALL")]["value"] == _fixed(_top(sales, 3), 6)
    # bank categories, both directions: the n largest net sums are added, negative ones included
    bank_cat = _signed_groups(job_dir, "category", lambda doc, amt, lab: doc == "bank")
    pos = sum(1 for v in bank_cat.values() if v > 0)
    assert pos == BANK_POSITIVE_CATS and any(v < 0 for v in bank_cat.values())
    assert got[("net_cat_1", "ALL")]["value"] == _fixed(_top(bank_cat, 1), 6)
    assert got[("net_cat_all", "ALL")]["value"] == _fixed(_key("ALL", "bank_in_total") - _key("ALL", "bank_out_total"), 6)
    plus1 = _top(bank_cat, pos + 1)
    assert plus1 < _top(bank_cat, pos)                  # the extra group is negative and is still added
    assert got[("net_cat_pos_plus_1", "ALL")]["value"] == _fixed(plus1, 6)
    # every group negative: the two least negative are taken
    assert got[("net_out_cat_2", "ALL")]["value"] == _fixed(_top(out_cat, 2), 6)
    assert _fx(got[("net_out_cat_2", "ALL")]["value"]) < 0
    assert got[("net_none", "ALL")]["value"] == "0.000000"
    # the registry's concentration shares use it: net sales of the top 1 / top 3 customers over net revenue
    rev = _key("ALL", "revenue_invoiced")
    assert by_key[("top_customer_share", "ALL")]["value"] == _r10(_top(sales, 1) / rev)
    assert by_key[("top3_customer_share", "ALL")]["value"] == _r10(_top(sales, 3) / rev)
