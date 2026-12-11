"""A sales register whose invoices are billed in several currencies, read with printed rates only (D115).

The synthetic export register (generator g7) prints each invoice in one of three currency columns (Value Euro,
Value USD, INR), a TOTAL per currency column, a "VALUE IN INR (EUR @ r1, USD @ r2)" row converting each column total
at the rate printed in its label, and "TOTAL VALUE IN RS." (the sum of that row). Truth: its answer key.

- every invoice is a record with its own currency and its amount exactly as printed in that currency's column;
- each currency's printed TOTAL foots against that currency's records only (A-03, zero tolerance);
- the printed rates and converted values are kept as controls (printed characters + cell); A-07 checks with Decimal
  that TOTAL x printed rate gives the printed converted value and that the converted values add up to the printed
  grand total in rupees. No outside rate is ever used, and no record is converted by the reader;
- a planted wrong figure fails step 5 with its reason (negative tests);
- the Excel reader's own footing check does not cry wolf on a total that adds across its row above.
"""

import hashlib
import io
import json
import re
import zipfile
from collections import Counter
from decimal import Decimal

import pytest

from readers_support import ROOT, SYNTHETIC
from pg.checks import layer_a, layer_b

DOC = "export_sales_register_fy2023-24.xlsx"
SHEET = "xl/worksheets/sheet1.xml"


def _truth() -> dict:
    return json.loads((SYNTHETIC / "truth" / f"{DOC}.json").read_text("utf-8"))


def _original() -> bytes:
    return (SYNTHETIC / "corpus" / DOC).read_bytes()


def _read(data: bytes) -> dict:
    from pg.parsers import inventory_a, read_a
    from pg.parsers_b import inventory_b, read_b
    from pg.pipeline.runs import IN_LOCALE
    from pg.recipes import templates
    sha = hashlib.sha256(data).hexdigest()
    ctx = {"job_id": "t", "file_id": "F1", "file_sha256": sha, "doc": DOC, "format": "xlsx", "currency": "INR",
           "locale": dict(IN_LOCALE)}
    ra, rb = templates()["synthetic_export_sales_register"]
    ia, ib = inventory_a(data, "xlsx", sha), inventory_b(data, "xlsx", sha)
    return {"ext_a": read_a(ia, ra, ctx), "inv_a": ia, "ext_b": read_b(ib, rb, ctx), "inv_b": ib}


@pytest.fixture(scope="module")
def clean() -> dict:
    return _read(_original())


def _cell_xml(data: bytes, ref: str) -> str:
    return re.search(rf'<c r="{ref}"[^>]*>.*?</c>', zipfile.ZipFile(io.BytesIO(data)).read(SHEET).decode()).group(0)


def _plant(data: bytes, ref: str, new_value: str | None = None, new_text: str | None = None) -> bytes:
    """A copy of the workbook with one cell's stored number (or inline text) changed; everything else byte-equal."""
    zin = zipfile.ZipFile(io.BytesIO(data))
    sheet = zin.read(SHEET).decode()
    old = _cell_xml(data, ref)
    new = re.sub(r"<v>[^<]*</v>", f"<v>{new_value}</v>", old) if new_value is not None else \
        re.sub(r"<t>[^<]*</t>", f"<t>{new_text}</t>", old)
    assert new != old
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            zout.writestr(item, sheet.replace(old, new) if item.filename == SHEET else zin.read(item.filename))
    return out.getvalue()


def _first_eur_amount_cell(data: bytes) -> tuple[str, str]:
    sheet = zipfile.ZipFile(io.BytesIO(data)).read(SHEET).decode()
    m = re.search(r'<c r="(E(\d+))"[^>]*><v>([^<]+)</v></c>', sheet)
    return m.group(1), m.group(3)


def _check(la: dict, check_id: str) -> dict:
    return next(c for c in la["checks"] if c["check_id"] == check_id)


# ---- step 4: every invoice is a record, in its own currency ----

@pytest.mark.parametrize("role", ["ext_a", "ext_b"])
def test_every_invoice_is_a_record_with_its_own_currency_and_printed_amount(clean, role):
    ext, key = clean[role], _truth()
    recs = ext["records"]
    assert len(recs) == len(key["records"])
    for rec, want in zip(recs, key["records"]):
        assert (rec["invoice_no"], rec["date"], rec["customer"]) == (want["invoice_no"], want["date"], want["customer"])
        assert rec["currency"] == want["currency"], rec["record_id"]
        assert Decimal(rec["amount"]) == Decimal(want["amount"]), rec["record_id"]
        assert rec["printed"]["amount"], rec["record_id"]          # the characters of its own currency column (N4)
    assert Counter(r["currency"] for r in recs) == Counter(r["currency"] for r in key["records"])
    assert not [f for f in ext["flags"] if f["code"] == "not_a_record_line"]
    assert ext["currency"] == "INR"                               # the file's (client's) currency is unchanged


@pytest.mark.parametrize("role", ["ext_a", "ext_b"])
def test_printed_totals_rates_and_conversions_are_controls(clean, role):
    c, key = clean[role]["controls"], _truth()["controls"]
    assert {k: Decimal(v) for k, v in c["printed_grand_total"].items()} == \
        {"EUR": Decimal(key["total_eur"]), "USD": Decimal(key["total_usd"]), "INR": Decimal(key["total_inr"])}
    conv = c["conversion"]
    assert conv["to"] == "INR"
    assert conv["rates"] == {"EUR": key["rate_eur"], "USD": key["rate_usd"]}
    assert conv["rates_printed"] == {"EUR": key["rate_eur"], "USD": key["rate_usd"]}   # as printed in the label
    assert {k: Decimal(v) for k, v in conv["converted"].items()} == \
        {"EUR": Decimal(key["value_in_inr_eur"]), "USD": Decimal(key["value_in_inr_usd"]),
         "INR": Decimal(key["value_in_inr_inr"])}
    assert Decimal(conv["converted_total"]) == Decimal(key["total_value_in_rs"])
    cells = c["_cells"]
    for cur in ("EUR", "USD"):        # a rate is cut out of the label cell: its cell and its characters' span
        where = cells[f"conversion.rates.{cur}"]
        label = clean["inv_a" if role == "ext_a" else "inv_b"]["cells"][where["cell"]]["printed_text"]
        assert label[where["span"][0]:where["span"][1]] == key[f"rate_{cur.lower()}"]
    for name in ("printed_grand_total.EUR", "printed_grand_total.USD", "printed_grand_total.INR",
                 "conversion.converted.EUR", "conversion.converted.USD", "conversion.converted.INR",
                 "conversion.converted_total"):
        assert name in cells, name


# ---- step 5: footing per currency and the printed-rate arithmetic ----

@pytest.mark.parametrize("role", ["ext_a", "ext_b"])
def test_step5_layer_a_passes_and_checks_each_currency_and_the_conversion(clean, role):
    la = layer_a.run(clean[role], clean["inv_a" if role == "ext_a" else "inv_b"])
    assert la["result"] == "pass", [c for c in la["checks"] if c["passed"] is False]
    foot = _check(la, "A-03")["evidence"]
    assert foot["totals"] == 3 and foot["footed"] == 3          # one printed TOTAL per currency column
    ids = [i["identity"] for i in _check(la, "A-07")["evidence"]["identities"]]
    assert ids == ["EUR total x printed rate = printed value in INR", "USD total x printed rate = printed value in INR",
                   "INR total = printed value in INR", "printed values in INR add up to the printed total"]


def test_step5_layer_b_compares_currency_and_conversion_controls(clean):
    assert layer_b.run(clean["ext_a"], clean["ext_b"], clean["inv_a"], clean["inv_b"])["result"] == "pass"
    ext_b = json.loads(json.dumps(clean["ext_b"]))
    ext_b["records"][0]["currency"] = "USD" if ext_b["records"][0]["currency"] != "USD" else "EUR"
    ext_b["controls"]["conversion"]["rates"]["EUR"] = "89.36"
    diffs = layer_b.run(clean["ext_a"], ext_b, clean["inv_a"], clean["inv_b"])["differences"]
    assert {d.get("field") for d in diffs} >= {"currency", "conversion"}


def test_a_planted_wrong_eur_invoice_amount_fails_the_eur_footing():
    ref, value = _first_eur_amount_cell(_original())
    planted = _plant(_original(), ref, str(Decimal(value) + Decimal("100")))
    r = _read(planted)
    for role, inv in (("ext_a", "inv_a"), ("ext_b", "inv_b")):
        la = layer_a.run(r[role], r[inv])
        assert la["result"] == "fail"
        problems = _check(la, "A-03")["evidence"]["problems"]
        assert [(p["total"], p["field"], p["difference"]) for p in problems] == [("TOTAL EUR", "amount", "-100.00")]


def test_a_planted_wrong_converted_value_fails_the_rate_check():
    planted = _plant(_original(), "E90", "47847689.94")    # one rupee more than the EUR total x the printed rate
    r = _read(planted)
    la = layer_a.run(r["ext_a"], r["inv_a"])
    assert la["result"] == "fail"
    bad = [i for i in _check(la, "A-07")["evidence"]["identities"] if not i["passed"]]
    assert [i["identity"] for i in bad] == ["EUR total x printed rate = printed value in INR",
                                            "printed values in INR add up to the printed total"]
    assert bad[0]["exact_product"] == "47847688.9425" and bad[0]["printed"] == "47847689.94"


def test_a_planted_wrong_printed_rate_fails_and_no_outside_rate_is_used():
    planted = _plant(_original(), "D90", new_text="VALUE IN INR (EUR @ 89.36, USD @ 82.65)")
    r = _read(planted)
    la = layer_a.run(r["ext_a"], r["inv_a"])
    assert r["ext_a"]["controls"]["conversion"]["rates"]["EUR"] == "89.36"
    assert la["result"] == "fail"
    assert [i["identity"] for i in _check(la, "A-07")["evidence"]["identities"] if not i["passed"]] == \
        ["EUR total x printed rate = printed value in INR"]
    unrated = json.loads(json.dumps(_read(_original())["ext_a"]))   # no printed rate: never filled from outside
    del unrated["controls"]["conversion"]["rates"]["USD"]
    la = layer_a.run(unrated, _read(_original())["inv_a"])
    bad = [i for i in _check(la, "A-07")["evidence"]["identities"] if not i["passed"]]
    assert bad and bad[0]["identity"] == "USD total x printed rate = printed value in INR"
    assert "no printed rate" in bad[0]["problem"]


# ---- the Excel reader's own footing check ----

def test_a_total_that_adds_across_the_row_above_is_not_a_footing_mismatch(clean):
    flagged = [f for f in clean["ext_a"]["flags"] if f["code"] == "footing_mismatch"]
    assert flagged == []
    planted = _read(_plant(_original(), "G91", "106757394.33"))      # one rupee off: still caught
    assert [f["locator"].get("cell") for f in planted["ext_a"]["flags"] if f["code"] == "footing_mismatch"] == ["G91"]


# ---- step 6: the lock keeps each record's currency ----

def test_the_lock_keeps_each_records_currency_and_rechecks_each_currency_total(tmp_path, clean):
    from pg.freeze.handoff import for_freeze
    from pg.freeze.store import freeze, read_records
    from pg.freeze.trace import controls_problems
    env = for_freeze(clean["ext_a"], clean["inv_a"])      # reader A's reading, as step 6 takes it
    manifest = freeze(tmp_path / "v1", [env], job_id="J", trust={"F1": "full"})
    rows = read_records(tmp_path / "v1" / "records" / "F1.parquet")
    assert [r["currency"] for r in rows] == [r["currency"] for r in _truth()["records"]]
    totals = manifest["files"][0]["totals"]
    key = _truth()["controls"]
    assert "sum_amount" not in totals                    # never one sum across currencies
    assert {k: Decimal(totals[f"sum_amount_{k}"]) for k in ("EUR", "USD", "INR")} == \
        {"EUR": Decimal(key["total_eur"]), "USD": Decimal(key["total_usd"]), "INR": Decimal(key["total_inr"])}
    problems, _ = controls_problems(tmp_path / "v1", {})
    assert problems == []
    wrong = json.loads(json.dumps(env))
    wrong["controls"]["printed_grand_total"]["USD"] = "1.00"
    freeze(tmp_path / "v2", [wrong], job_id="J", trust={"F1": "full"})
    problems, _ = controls_problems(tmp_path / "v2", {})
    assert problems and "USD" in problems[0]


def test_a_single_currency_file_keeps_its_one_currency_in_the_lock(tmp_path):
    from pg.freeze.store import freeze, read_records
    rec = {"record_id": "R-0001", "seq": 1, "locator": {"kind": "csv", "line": 2, "field": 1}, "inventory_ids": [],
           "printed": {"amount": "10.00"}, "flags": [], "invoice_no": "1", "date": "2024-01-02", "customer": "X",
           "amount": "10.00", "units_from_text": None, "lines": None}
    env = {"file_id": "F1", "doc": "s.csv", "doc_type": "sales_register", "file_sha256": "0" * 64,
           "status": "extracted", "currency": "USD", "controls": {"printed_grand_total": "10.00"}, "records": [rec]}
    manifest = freeze(tmp_path / "v1", [env], job_id="J", trust={"F1": "single"})
    assert read_records(tmp_path / "v1" / "records" / "F1.parquet")[0]["currency"] == "USD"
    assert manifest["files"][0]["totals"]["sum_amount"] == "10.000000"
