"""Step 4: both readers against the answer keys, and each engine on the planted trap fixtures (synthetic only)."""

import io
import json
import shutil
from decimal import Decimal

import pytest

from readers_support import PAIRS, ROOT, compare, read, truth
from pg.core import money
from pg.parsers import inventory_a
from pg.parsers.docx_a import inventory_docx
from pg.parsers.xlsx_a import Workbook, audit, inventory_xlsx
from pg.parsers_b import inventory_b
from pg.parsers_b.xlsx_b import inventory_xlsx as inventory_xlsx_b


# ---- Step 4: both readers on every synthetic corpus file (and the variants, unchanged recipes) against the answer keys. ----

KNOWN = {  # file -> the only differences allowed: the traps the readers refuse to guess
    "sales_register_2023.xlsx": {"record 63 date"},           # printed 11/10/2203: refused, flagged date_out_of_range
    "ap_ledger_coastal_packaging_2023.docx": {"record 19 debit", "record 27 credit", "record 28 credit"},
    # record 19 prints the amount in both columns (sign_mismatch); 27/28 share one table row (row_line_mismatch)
}
FLAGS = {"sales_register_2023.xlsx": {"date_out_of_range", "date_impossible"},
         "ap_ledger_coastal_packaging_2023.docx": {"sign_mismatch", "row_line_mismatch"}}


@pytest.mark.parametrize("folder", ["corpus", "variants"])
@pytest.mark.parametrize("name", sorted(PAIRS))
def test_both_readers_match_the_answer_key(name, folder):
    r, key = read(name, folder), truth(name, folder)
    for role in ("ext_a", "ext_b"):
        problems = compare(r[role], key)
        fields = {" ".join(p.split()[:3]).rstrip(":") for p in problems}
        assert fields <= KNOWN.get(name, set()), f"{role}: {problems[:5]}"
        flagged = {c for rec in r[role]["records"] for c in rec["flags"]}
        assert FLAGS.get(name, set()) <= flagged


@pytest.mark.parametrize("folder", ["corpus", "variants"])
def test_a_scan_is_never_guessed(folder):
    r = read("scanned_statement_apr2024.pdf", folder)
    for role in ("ext_a", "ext_b"):
        assert r[role]["status"] == "cannot_extract" and not r[role]["records"]
        assert r[role]["flags"][0]["code"] == "cannot_extract_no_text_layer"


def test_a_scan_reading_passes_the_schema_step4_checks_with():
    """Step 4 validates every reading against schemas/extraction.v1.json; a scan has no recipe, so no doc type.
    Before the schema allowed null there, the honest "cannot extract" was refused and step 4 crashed."""
    import jsonschema
    from pg.parsers.reading import SCHEMA

    r = read("scanned_statement_apr2024.pdf")
    for role in ("ext_a", "ext_b"):
        assert r[role]["doc_type"] is None
        jsonschema.validate(r[role], SCHEMA)


def test_a_reading_with_records_must_name_its_doc_type():
    import jsonschema
    from pg.parsers.reading import SCHEMA

    ext = dict(read("trial_balance_2023.xlsx")["ext_a"], doc_type=None)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(ext, SCHEMA)


def test_output_that_breaks_the_schema_is_not_retried_and_says_where():
    from pg.parsers.reading import _retry

    ext = dict(read("trial_balance_2023.xlsx")["ext_a"], doc_type=None)
    calls = []

    def reader():
        calls.append(1)
        return None, ext
    with pytest.raises(RuntimeError, match=r"breaks schemas/extraction.v1.json at status"):
        _retry(reader)
    assert len(calls) == 1                                    # same bytes, same output: no second try


@pytest.mark.parametrize("name", sorted(PAIRS))
def test_every_money_value_is_used_or_skipped_with_a_reason(name):
    r = read(name)
    for role in ("ext_a", "ext_b"):
        cov = r[role]["coverage"]
        assert cov["money_tokens"] == cov["money_tokens_assigned"] > 0


def test_recipes_hold_no_numbers_and_no_unknown_keys():
    from pg.recipes import RecipeError, validate
    from readers_support import recipes
    a, _ = recipes("synthetic_trial_balance")
    with pytest.raises(RecipeError):
        validate({**a, "columns": {**a["columns"], "debit": {"col": 3, "x": 5.5}}})
    with pytest.raises(RecipeError):
        validate({**a, "invented_key": True})


def test_readers_are_deterministic():
    from readers_support import _read
    _read.cache_clear()
    first = read("pacific_business_checking_apr2024.pdf")
    _read.cache_clear()
    assert read("pacific_business_checking_apr2024.pdf") == first


# ---- The two PDF engines on the PDF trap fixtures (development-and-testing/prototypes/exact/pdf/fixtures, synthetic): every value is read ----

FIXTURES = ROOT / "development-and-testing" / "prototypes" / "exact" / "pdf" / "fixtures"
needs_pdf = pytest.mark.skipif(not FIXTURES.exists(), reason="PDF fixtures not in this checkout")


def values(inv):
    out = set()
    for c in inv["cells"].values():
        p = money.parse(c["printed_text"], "dot")  # the fixtures are printed US style
        if c["kind"] == "money" and p is not None and p.value is not None:
            out.add(abs(p.value))
    return out


def flags(inv):
    return {f["code"] for f in inv["flags"]} | {fl for c in inv["cells"].values() for fl in c["flags"]}


def both(name):
    data = (FIXTURES / name).read_bytes()
    return inventory_a(data, "pdf", "x"), inventory_b(data, "pdf", "x")


@needs_pdf
@pytest.mark.parametrize("name, expected", [
    ("fx02_ligatures.pdf", {"12345.67", "8001.10", "4500.00", "1000.01"}),
    ("fx03b_no_tounicode.pdf", {"13250.00", "4830.25", "2315.40", "15764.85"}),
    ("fx05_rotated.pdf", {"1204550.10", "803112.00", "56789.01"}),
    ("fx08_fake_bold.pdf", {"45120.00", "1120.00", "44000.00"}),          # the same glyph drawn twice is kept once
    ("fx11_letterspacing.pdf", {"12345.67", "98765.43", "4321.09", "555.55"}),  # tracked digits stay one number
    ("fx01_superscript_markers.pdf", {"523461", "484545", "58103"}),        # raised markers are not digits
])
@needs_pdf
def test_values_are_read_exactly_by_both_engines(name, expected):
    for inv in both(name):
        assert {Decimal(v) for v in expected} <= values(inv)


@needs_pdf
def test_hidden_and_double_text_is_dropped_and_said():
    for name in ("fx10_hidden_text.pdf", "fx14_double_text_layer.pdf"):
        for inv in both(name):
            assert "hidden_text" in flags(inv)
    a, b = both("fx10_hidden_text.pdf")
    assert values(a) == values(b) == {Decimal("9876.54"), Decimal("777.77"), Decimal("45.00")}


@needs_pdf
def test_an_image_page_with_an_invisible_ocr_layer_is_not_read():
    a, b = both("fx04_ocr_layer.pdf")
    assert not a["rows"] and not b["rows"]
    assert "ocr_layer_only" in flags(a) and "cannot_extract_no_text_layer" in flags(b)


@needs_pdf
def test_a_wrapped_value_is_flagged():
    for inv in both("fx12_ruled_wrapped.pdf"):
        assert "digit_spill_suspect" in flags(inv)


@needs_pdf
def test_headers_and_footers_are_marked():
    for inv in both("fx06_multiline_headfoot.pdf"):
        assert "content_outside_table" in flags(inv)


@pytest.mark.skipif(not shutil.which("tesseract"), reason="Tesseract is not installed")
@needs_pdf
def test_render_check_catches_a_lying_text_layer_and_a_value_drawn_as_a_picture(monkeypatch):
    monkeypatch.setenv("RENDER_CHECK", "on")
    a, _ = both("fx03_tounicode_lies.pdf")
    assert "text_layer_lie" in flags(a)
    a, _ = both("fx13_value_as_image.pdf")
    assert "ocr_only_value" in flags(a)


@needs_pdf
def test_engines_disagree_where_a_glyph_cannot_be_mapped():
    a, b = both("fx09_number_formats.pdf")
    assert values(a) != values(b) or "text_layer_lie" in flags(a)  # layer (b) then sends it to the third method


# ---- Engine A for Excel (xlexact) and Word (docxexact) on the planted trap fixtures (development-and-testing/prototypes/exact, synthetic). ----

EXCEL = ROOT / "development-and-testing" / "prototypes" / "exact" / "excel" / "fixtures"
WORD = ROOT / "development-and-testing" / "prototypes" / "exact" / "word" / "fixtures"
EXPECTED = json.loads((EXCEL / "expected.json").read_text("utf-8")) if EXCEL.exists() else {}
ACCOUNTING_PADDING = {("f13_formats.xlsx", "S!B4", "printed")}  # Excel's fill-to-width spaces: same text, other widths


@pytest.mark.skipif(not EXCEL.exists(), reason="Excel fixtures not in this checkout")
@pytest.mark.parametrize("name", sorted(n for n in EXPECTED if n.endswith(".xlsx")))
def test_excel_engine_a_finds_every_planted_problem_and_reads_exactly(name):
    wb, findings, _, _ = audit(Workbook(io.BytesIO((EXCEL / name).read_bytes())))
    got = {(f["kind"], f["where"]) for f in findings}
    assert {tuple(x) for x in EXPECTED[name]["expect"]} <= got
    for ref, want in EXPECTED[name]["values"].items():
        cell = wb.get(*ref.split("!")) or {}
        for key, value in want.items():
            if (name, ref, key) in ACCOUNTING_PADDING:
                continue
            mine = cell.get("exact_recomputed") if key == "value15" and cell.get("formula") and cell.get("exact_recomputed") \
                else cell.get(key)
            if key in ("value15", "recomputed", "text_number") and value is not None and mine is not None:
                assert Decimal(str(mine)) == Decimal(str(value)), (ref, key)
            else:
                assert mine == value, (ref, key)


@pytest.mark.skipif(not EXCEL.exists(), reason="Excel fixtures not in this checkout")
def test_excel_engines_agree_on_a_clean_ledger_and_flag_traps():
    data = (EXCEL / "f18_clean_ledger.xlsx").read_bytes()
    a, b = inventory_xlsx(data, "x"), inventory_xlsx_b(data, "x")
    money = lambda inv: sorted(Decimal(c["value"]) for c in inv["cells"].values() if c["kind"] == "money" and c["value"])
    assert money(a) == money(b) and money(a)
    flags = {fl for c in inventory_xlsx((EXCEL / "f01_stale_cache.xlsx").read_bytes(), "x")["cells"].values() for fl in c["flags"]}
    assert "stale_formula" in flags


@pytest.mark.skipif(not WORD.exists(), reason="Word fixtures not in this checkout")
@pytest.mark.parametrize("name", sorted(p.name for p in WORD.glob("*.docx")) if WORD.exists() else [])
def test_word_engine_a_keeps_what_is_printed_and_only_that(name):
    key = json.loads((WORD / name.replace(".docx", ".truth.json")).read_text("utf-8"))
    inv = inventory_docx((WORD / name).read_bytes(), "x")
    texts = [c["printed_text"] for c in inv["cells"].values()]
    joined = "\n".join(texts)
    assert all(p in texts or p in joined for p in key["printed"])
    assert not [p for p in key.get("not_printed", []) if p in texts]
    assert all(d in joined for d in key.get("dates", []))


def test_a_file_with_no_reading_plan_is_cannot_extract_not_a_crash(tmp_path):
    """A layout with no saved recipe pair is read as "cannot extract" with a reason (step 3 writes its recipe);
    the schema must accept that answer, which has no document type yet."""
    from pg.parsers.reading import read_file
    from pg.pipeline.runs import US_LOCALE
    path = tmp_path / "unknown_layout.csv"
    path.write_text("Colour,Shape\nred,round\n", encoding="utf-8")
    job = {"id": "J-UNKNOWN", "readings_root": str(tmp_path / "readings"),
           "client": {"currency": "USD", "locale": dict(US_LOCALE)}}
    out = read_file(job, {"id": "F1", "name": path.name, "format": "csv", "path": str(path)})
    for role in ("extraction_a", "extraction_b"):
        assert out[role]["status"] == "cannot_extract" and out[role]["doc_type"] is None
        assert out[role]["records"] == [] and out[role]["flags"][0]["detail"]
    import jsonschema
    from pg.parsers.reading import SCHEMA
    claimed = {**out["extraction_a"], "status": "extracted"}     # an extracted reading must name its document type
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(claimed, SCHEMA)


def _carry_recipe(carry: bool) -> dict:
    date = {"col": 1, "format": "DD/MM/YYYY", **({"carry_down": True} if carry else {})}
    return {"schema": "pg.recipe.v1", "recipe_id": "R-carry-test", "version": 1, "format": "csv",
            "doc_type": "bank_statement",
            "format_fingerprint": {"producer": "carry-down test (synthetic)", "doc_type": "bank_statement",
                                   "header_regex": "^Date,Particulars,Amount$"},
            "text": {"delimiter": ",", "quote_char": "\""},
            "regions": [{"id": "main", "where": {"sheet": "csv", "range": "used"}, "header_row_regex": "^Date,Particulars"}],
            "columns": {"date": date, "description": {"col": 2}, "amount": {"col": 3}},
            "sign": {"convention": "signed_amount"}, "scale": {"default": "units"}, "date_blocks": {"pattern": "none"},
            "row_classes": [{"class": "record", "when": "default"}], "foots": [], "controls": {},
            "voucher_series": [], "skip": [], "confirmed_by": None, "tester_checklist_ref": None}


@pytest.mark.parametrize("carry", [True, False])
def test_a_date_printed_once_per_day_is_carried_down_only_when_the_recipe_says_and_is_flagged(tmp_path, carry):
    """Tally prints a day's date once; with `carry_down` the blank-date rows below take it, each one flagged
    `date_carried_down`. A blank date at the top of a region has nothing to carry and stays blank. Without
    `carry_down` nothing is filled in."""
    from pg.core.flags import BLOCKING, CODES
    from pg.parsers.reading import read_file
    from pg.pipeline.runs import IN_LOCALE
    path = tmp_path / "day_book.csv"
    path.write_text("Date,Particulars,Amount\n,Opening note,1.00\n03/04/2023,Fees,2.00\n,Charges,3.00\n,Interest,4.00\n"
                    "05/04/2023,Receipt,5.00\n", encoding="utf-8")
    job = {"id": "J-CARRY", "readings_root": str(tmp_path / "r"), "client": {"currency": "INR", "locale": dict(IN_LOCALE)}}
    recipe = _carry_recipe(carry)
    out = read_file(job, {"id": "F1", "name": path.name, "format": "csv", "path": str(path)}, recipe, recipe)
    for role in ("extraction_a", "extraction_b"):
        recs = out[role]["records"]
        assert [r["date"] for r in recs] == ([None, "2023-04-03", "2023-04-03", "2023-04-03", "2023-04-05"] if carry
                                             else [None, "2023-04-03", None, None, "2023-04-05"])
        carried = [r["seq"] for r in recs if "date_carried_down" in r["flags"]]
        assert carried == ([3, 4] if carry else [])
        assert all("date" not in r["printed"] for r in recs if r["seq"] in carried)   # nothing printed is invented
    assert "date_carried_down" in CODES and "date_carried_down" not in BLOCKING
