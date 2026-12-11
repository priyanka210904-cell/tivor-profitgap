"""A register whose conversion rates exist only inside its formulas (D115, owner-approved 2026-11-19).

Real export registers print "VALUE IN INR" with no rate in the label; the EUR and USD cells of that row are
`=E89*89.35` and `=F89*82.65`. The rate is in the file, as the number written in the formula. Both engines read the
formula text themselves (engine A from its own workbook reader, engine B with the standard library's zip and XML
readers); the plan says {"from": "formula"}; code takes the number only from `=<total above>*<number>` in the same
column, keeps its cell and the span of its characters in the formula, and A-07 proves it: printed total x rate =
the printed converted value, to the paisa. Every other shape gives no rate (negative tests).

Truth: the synthetic register's answer key (its rates are the ones written into the formulas below).
"""

import copy
import hashlib
import io
import re
import zipfile
from decimal import Decimal

import pytest

from readers_support import SYNTHETIC
from pg.checks import layer_a, layer_b
from pg.checks.layer_d import control_ids

DOC = "export_sales_register_fy2023-24.xlsx"
SHEET = "xl/worksheets/sheet1.xml"
FORMULA_RULE = {"from": "formula", "to_regex": "^VALUE IN (?P<to>[A-Z]{3})\\b"}


def _truth() -> dict:
    import json
    return json.loads((SYNTHETIC / "truth" / f"{DOC}.json").read_text("utf-8"))["controls"]


def _rewrite(e_formula: str, f_formula: str) -> bytes:
    """The synthetic register with its rate label shortened to "VALUE IN INR" and formulas written into the EUR and
    USD conversion cells; every stored value stays byte-equal."""
    data = (SYNTHETIC / "corpus" / DOC).read_bytes()
    zin = zipfile.ZipFile(io.BytesIO(data))
    sheet = zin.read(SHEET).decode()
    row = re.search(r'<row r="(\d+)">(?:(?!</row>).)*VALUE IN INR \(.*?</row>', sheet, re.S)
    n, old = row.group(1), row.group(0)
    new = re.sub(r"<t>VALUE IN INR \([^<]*\)</t>", "<t>VALUE IN INR</t>", old)
    for col, f in (("E", e_formula), ("F", f_formula)):
        new = re.sub(rf'(<c r="{col}{n}"[^>]*>)(<v>)', lambda m: f"{m.group(1)}<f>{f}</f>{m.group(2)}", new)
    assert new.count("<f>") == 2
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            zout.writestr(item, sheet.replace(old, new) if item.filename == SHEET else zin.read(item.filename))
    return out.getvalue()


def _total_row() -> str:
    sheet = zipfile.ZipFile(io.BytesIO((SYNTHETIC / "corpus" / DOC).read_bytes())).read(SHEET).decode()
    return re.search(r'<row r="(\d+)"><c r="D\d+"[^>]*><is><t>TOTAL</t>', sheet).group(1)


def _with_rule(recipe: dict, rule: dict) -> dict:
    recipe = copy.deepcopy(recipe)
    for r in recipe.get("control_rows", []):
        if r.get("rates"):
            r["rates"] = dict(rule)
    return recipe


def _read(data: bytes, rule: dict = FORMULA_RULE) -> dict:
    from pg.parsers import inventory_a, read_a
    from pg.parsers_b import inventory_b, read_b
    from pg.pipeline.runs import IN_LOCALE
    from pg.recipes import templates
    sha = hashlib.sha256(data).hexdigest()
    ctx = {"job_id": "t", "file_id": "F1", "file_sha256": sha, "doc": DOC, "format": "xlsx", "currency": "INR",
           "locale": dict(IN_LOCALE)}
    ra, rb = templates()["synthetic_export_sales_register"]
    ia, ib = inventory_a(data, "xlsx", sha), inventory_b(data, "xlsx", sha)
    return {"ext_a": read_a(ia, _with_rule(ra, rule), ctx), "inv_a": ia,
            "ext_b": read_b(ib, _with_rule(rb, rule), ctx), "inv_b": ib}


def _a07(ext: dict, inv: dict) -> dict:
    la = layer_a.run(ext, inv)
    return la, next(c for c in la["checks"] if c["check_id"] == "A-07")


@pytest.fixture(scope="module")
def good() -> dict:
    t = _total_row()
    return _read(_rewrite(f"E{t}*89.35", f"F{t}*82.65"))


@pytest.mark.parametrize("role", ["ext_a", "ext_b"])
def test_both_engines_take_each_rate_from_its_formula_with_cell_and_span(good, role):
    key, inv = _truth(), good["inv_a" if role == "ext_a" else "inv_b"]
    conv = good[role]["controls"]["conversion"]
    assert conv["to"] == "INR"
    assert conv["rates"] == {"EUR": key["rate_eur"], "USD": key["rate_usd"]}
    assert conv["rates_printed"] == {"EUR": key["rate_eur"], "USD": key["rate_usd"]}
    for cur in ("EUR", "USD"):
        where = good[role]["controls"]["_cells"][f"conversion.rates.{cur}"]
        formula = inv["cells"][where["cell"]]["formula"]
        assert conv["rates_from_formula"][cur] == formula
        assert formula[where["formula_span"][0]:where["formula_span"][1]] == key[f"rate_{cur.lower()}"]


@pytest.mark.parametrize("role", ["ext_a", "ext_b"])
def test_a07_proves_the_formula_rates_against_the_printed_values(good, role):
    la, a07 = _a07(good[role], good["inv_a" if role == "ext_a" else "inv_b"])
    assert la["result"] == "pass", [c for c in la["checks"] if c["passed"] is False]
    assert a07["passed"] is True
    assert {i["identity"]: i["passed"] for i in a07["evidence"]["identities"]} == {
        "EUR total x printed rate = printed value in INR": True, "USD total x printed rate = printed value in INR": True,
        "INR total = printed value in INR": True, "printed values in INR add up to the printed total": True}


def test_the_two_readings_agree_on_the_formula_rates(good):
    assert layer_b.run(good["ext_a"], good["ext_b"], good["inv_a"], good["inv_b"])["result"] == "pass"


def test_the_page_check_is_not_asked_for_a_rate_that_is_not_on_the_page(good):
    ids = control_ids(good["ext_a"])
    assert "controls.conversion.rates.EUR" not in ids and "controls.conversion.rates.USD" not in ids
    assert "controls.conversion.converted.EUR" in ids          # the printed value it is proved against still is


def test_to_field_names_the_target_currency_when_the_row_prints_none(good):
    t = _total_row()
    r = _read(_rewrite(f"E{t}*89.35", f"F{t}*82.65"), {"from": "formula", "to_field": "amount_inr"})
    for role in ("ext_a", "ext_b"):
        conv = r[role]["controls"]["conversion"]
        assert conv["to"] == "INR" and set(conv["rates"]) == {"EUR", "USD"}


@pytest.mark.parametrize("bad", [
    "{t}*89.35+1",          # more than one cell times one number
    "ROUND({t}*89.35,2)",   # a function
    "F{n}*89.35",           # another column's total
    "Sheet2!E{n}*89.35",    # another sheet
    "E{n}*E{n}",            # no number at all
])
def test_any_other_formula_gives_no_rate_and_the_check_fails(bad):
    t = _total_row()
    e = bad.format(t=f"E{t}", n=t)
    r = _read(_rewrite(e, f"F{t}*82.65"))
    for role in ("ext_a", "ext_b"):
        conv = r[role]["controls"]["conversion"]
        assert "EUR" not in conv.get("rates", {}), (bad, role)
        assert "USD" in conv["rates"]
        _, a07 = _a07(r[role], r["inv_a" if role == "ext_a" else "inv_b"])
        assert a07["passed"] is False
        failed = [i for i in a07["evidence"]["identities"] if not i["passed"]]
        assert [i["problem"] for i in failed] == ["no printed rate for EUR"], (bad, role)


def test_a_formula_rate_that_does_not_give_the_printed_value_fails():
    t = _total_row()
    r = _read(_rewrite(f"E{t}*89.36", f"F{t}*82.65"))   # the stored converted value was worked out at 89.35
    _, a07 = _a07(r["ext_a"], r["inv_a"])
    assert a07["passed"] is False
    assert [i["identity"] for i in a07["evidence"]["identities"] if not i["passed"]] == \
        ["EUR total x printed rate = printed value in INR"]


def test_engine_b_never_expands_an_entity_in_the_workbook_xml():
    from pg.parsers_b.xlsx_b import _formulas
    t = _total_row()
    data = _rewrite(f"E{t}*89.35", f"F{t}*82.65")
    zin = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zout:
        for item in zin.infolist():
            body = zin.read(item.filename)
            if item.filename == SHEET:
                body = body.replace(b"<worksheet", b'<!DOCTYPE x [<!ENTITY a "aaaa">]><worksheet', 1)
            zout.writestr(item, body)
    assert _formulas(out.getvalue()) == {}
    assert _formulas(data)                                    # the clean copy does give its formulas
