"""pg.standins.xlsx_exact: the exact Excel reader (04 §5.1, §5.2, §5.5) producing the layer-0 cell inventory (§6.6).

Truth = the planted fixtures of the design prototype and their independent expectations
(development-and-testing/prototypes/exact/excel/fixtures/expected.json). Every expectation that maps to the inventory is asserted:
  - values exact (Decimal of the 15-significant-digit value), printed text, ISO dates, text-number values;
  - every planted finding present, as its 04 §6.4 flag code on the cell (or file) and as the raw finding.
"""

from __future__ import annotations

import builtins
import json
import re
from decimal import Decimal
from pathlib import Path

import pytest

from pg.standins.inventory import Inventory, cell_id, read_inventory
from pg.standins.xlsx_exact import read

ROOT = Path(__file__).resolve().parents[3]
FIX = ROOT / "development-and-testing" / "prototypes" / "exact" / "excel" / "fixtures"
EXPECTED = json.loads((FIX / "expected.json").read_text(encoding="utf-8"))
XLSX_FIXTURES = sorted(n for n in EXPECTED if n.endswith(".xlsx"))  # f01..f20; f21 is legacy .xls (out of scope)

# 04 §6.4 closed list (A-11 rejects anything else)
CLOSED_LIST = set(
    "encoding_uncertain delimiter_uncertain decimal_style_ambiguous grouping_ambiguous number_as_text year_inferred "
    "date_order_ambiguous date_impossible date_out_of_range date_outside_block scale_uncertain scale_mixed "
    "grouping_invalid unknown_with_money digit_spill_suspect number_outside_table row_line_mismatch stale_formula "
    "unsupported_formula stored_vs_printed_mismatch possible_truncated_id pre_upload_damage hidden_cell merged_cell "
    "hidden_text tracked_change field_result_stale text_box_duplicate subtotal_as_record_suspect stray_value_in_total "
    "double_count_suspect sum_range_short content_outside_table voucher_gap voucher_duplicate composite_sublines "
    "not_a_record_line cancelled_voucher ocr_only_value parser_disagreement render_mismatch text_layer_lie "
    "sign_mismatch total_mismatch footing_mismatch footing_rounded no_printed_total cannot_extract_no_text_layer "
    "ocr_layer_only char_accounting_failed embedded_object field_code excluded_row possibly_copied".split()
)

# prototype finding kind -> (04 §6.4 code on the cell named by `where`, or None for file/column/structure-level)
CELL_CODE = {
    "stale_cached_value": "stale_formula",
    "formula_without_cache": "stale_formula",
    "volatile_formula": "stale_formula",
    "circular_reference": "unsupported_formula",
    "external_reference": "unsupported_formula",
    "phantom_date": "date_impossible",
    "hidden_cell": "hidden_cell",
    "value_hidden_under_merge": "merged_cell",
    "number_stored_as_text": "number_as_text",
    "text_number_ignored_by_sum": "sum_range_short",
    "number_outside_sum_range": "sum_range_short",
    "double_count": "double_count_suspect",
    "lonely_value_row": "stray_value_in_total",
    "cell_outside_table": "content_outside_table",
    "format_scales_display": "stored_vs_printed_mismatch",
    "stored_more_precise_than_printed": "stored_vs_printed_mismatch",
    "possible_truncated_id": "possible_truncated_id",
    "error_value": "pre_upload_damage",
    "strikethrough_number": "cancelled_voucher",
}
STRUCTURE = {"lonely_value_row", "double_count", "cell_outside_table", "number_outside_sum_range",
             "text_number_ignored_by_sum", "scale_header", "scale_exception_line",
             "ambiguous_date_order", "conflicting_date_order"}


def _inv(name: str, locale: dict | None = None) -> Inventory:
    return read((FIX / name).read_bytes(), locale or {})


def _cell(inv: Inventory, where: str):
    sheet, ref = where.split("!")
    for c in inv.cells:
        if c.sheet == sheet and c.locator["cell"] == ref:
            return c
    return None


# ---------------------------------------------------------------- shape of the inventory

def test_shape_ids_locators_and_closed_flag_list():
    for name in XLSX_FIXTURES:
        inv = _inv(name)
        assert inv.format == "xlsx" and len(inv.sha256) == 64 and inv.sheets
        seen = set()
        for c in inv.cells:
            si = inv.sheets.index(c.sheet)
            assert c.inventory_id == cell_id(si, c.row, c.col)
            assert c.locator == {"kind": "xlsx", "sheet": c.sheet, "cell": c.locator["cell"], "row": c.row}
            assert re.fullmatch(r"[A-Z]{1,3}\d+", c.locator["cell"])
            assert c.kind in ("money", "number", "date", "text")
            assert set(c.flags) <= CLOSED_LIST, (name, c.inventory_id, c.flags)
            assert c.value is None or isinstance(c.value, Decimal)
            if c.kind in ("date", "text"):
                assert c.value is None
            assert c.inventory_id not in seen
            seen.add(c.inventory_id)
        for f in inv.flags:
            assert set(f) >= {"code", "detail"} and f["code"] in CLOSED_LIST, (name, f)
        assert set(inv.meta) >= {"date1904", "sheets_hidden", "structure_findings"}
        for s in inv.meta["structure_findings"]:
            assert set(s) >= {"detector", "sheet", "cell", "detail"}


def test_dispatch_through_read_inventory():
    data = (FIX / "f01_stale_cache.xlsx").read_bytes()
    assert read_inventory(data, "xlsx").by_id().keys() == read(data, {}).by_id().keys()


# ---------------------------------------------------------------- every expectation of expected.json

@pytest.mark.parametrize("name", XLSX_FIXTURES)
def test_planted_findings(name):
    inv = _inv(name)
    raw = {(f["kind"], f["where"]) for f in inv.meta["findings"]}
    for kind, where in EXPECTED[name]["expect"]:
        assert (kind, where) in raw, f"{name}: finding {kind} @ {where} missing"
        code = CELL_CODE.get(kind)
        if code:
            c = _cell(inv, where)
            assert c is not None and code in c.flags, f"{name}: {where} lacks {code} ({c and c.flags})"
            assert any(f["code"] == code and where in f["detail"] for f in inv.flags), f"{name}: file flag {code} {where}"
        if kind in STRUCTURE:
            sheet, _, cell = where.partition("!")
            assert any(s["detector"] == kind and s["sheet"] == sheet and s["cell"] == cell
                       for s in inv.meta["structure_findings"]), f"{name}: structure finding {kind} @ {where}"
        if kind in ("ambiguous_date_order", "conflicting_date_order"):
            sheet, _, col = where.partition("!")
            col_cells = [c for c in inv.cells if c.sheet == sheet and re.fullmatch(col + r"\d+", c.locator["cell"]) and c.row > 1]
            assert col_cells and all("date_order_ambiguous" in c.flags and c.date is None for c in col_cells)
        if kind == "hidden_sheet":
            assert where in inv.meta["sheets_hidden"]
            assert all("hidden_cell" in c.flags for c in inv.cells if c.sheet == where)
        if kind == "date1904":
            assert inv.meta["date1904"] is True
        if kind == "precision_as_displayed":
            assert any(f["code"] == "pre_upload_damage" and "precision_as_displayed" in f["detail"] for f in inv.flags)


@pytest.mark.parametrize("name", XLSX_FIXTURES)
def test_expected_values(name):
    inv = _inv(name)
    for where, want in EXPECTED[name]["values"].items():
        c = _cell(inv, where)
        for key, v in want.items():
            if key == "text_number":
                tn = inv.meta["text_numbers"]
                if v is None:
                    assert c is None or c.inventory_id not in tn, f"{name} {where}: should not be a text number"
                else:
                    assert Decimal(tn[c.inventory_id]) == Decimal(v) and c.value is None and c.kind == "text"
                continue
            assert c is not None, f"{name}: {where} missing"
            if key == "value15":
                assert c.value == Decimal(v), f"{name} {where}: value {c.value} != {v}"
            elif key == "printed":
                assert c.printed == v, f"{name} {where}: printed {c.printed!r} != {v!r}"
            elif key in ("date", "date_parsed"):
                assert c.kind == "date" and c.date == v, f"{name} {where}: date {c.date} != {v}"
            elif key == "recomputed":
                if "stale_formula" in c.flags and c.value != Decimal(v):   # stale: recomputed shown beside, not replacing
                    assert any(where in f["detail"] and v in f["detail"] for f in inv.flags if f["code"] == "stale_formula")
                else:                                                       # missing cache: filled from recompute
                    assert c.value == Decimal(v)
            else:
                pytest.fail(f"unmapped expectation key {key}")


def test_clean_fixture_has_no_warnings():
    inv = _inv("f18_clean_ledger.xlsx")
    assert inv.flags == [] and all(not c.flags for c in inv.cells)


# ---------------------------------------------------------------- the specific rules

def test_values_never_come_from_float(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("float() called while reading")
    data12 = (FIX / "f12_precision.xlsx").read_bytes()
    data15 = (FIX / "f15_precision_as_displayed.xlsx").read_bytes()
    monkeypatch.setattr(builtins, "float", boom)
    inv12, inv15 = read(data12, {}), read(data15, {})
    monkeypatch.undo()
    by = {c.locator["cell"]: c for c in inv12.cells}
    # <v>22982.400000000001</v>: a float round-trip gives 22982.400000000001; the 15-digit rule gives the typed value
    assert by["B4"].value == Decimal("22982.4") and str(by["B4"].value) == "22982.4"
    assert by["B5"].value == Decimal("-8900.06") and by["B5"].printed == "(8,900.06)"
    assert by["B3"].value == Decimal("0.3") and by["B3"].formula == "=0.1+0.2"
    assert by["B2"].value == Decimal("1234.567") and by["B2"].printed == "1,234.57"
    assert "stored_vs_printed_mismatch" in by["B2"].flags
    assert "possible_truncated_id" in by["B1"].flags and by["B1"].kind == "number"
    assert {c.locator["cell"]: c.value for c in inv15.cells}["B1"] == Decimal("1.25")
    src = (ROOT / "packages" / "py" / "pg" / "parsers" / "xlsx_exact")
    for p in src.glob("*.py"):
        assert not re.search(r"\bfloat\s*\(", p.read_text(encoding="utf-8")), p.name


def test_date1904():
    inv = _inv("f03_date1904.xlsx")
    assert inv.meta["date1904"] is True
    by = {c.locator["cell"]: c for c in inv.cells}
    assert by["A2"].kind == "date" and by["A2"].date == "2024-03-31" and by["A2"].printed == "31/03/2024"
    assert by["A3"].date == "1904-01-01" and by["A3"].printed == "1904-01-01"
    assert by["B2"].kind == "number" and by["B2"].value == Decimal("5")


def test_stale_cache_flagged_with_recomputed_value():
    inv = _inv("f01_stale_cache.xlsx")
    b5 = _cell(inv, "S!B5")
    assert b5.formula == "=SUM(B2:B4)" and b5.value == Decimal("501.5") and "stale_formula" in b5.flags
    det = [f["detail"] for f in inv.flags if f["code"] == "stale_formula"]
    assert any("S!B5" in d and "601.5" in d and "501.5" in d for d in det), det
    assert _cell(inv, "S!C3").flags == ()   # a formula whose cache is right is not flagged


def test_missing_cache_filled_from_recompute():
    b3 = _cell(_inv("f02_no_cache.xlsx"), "S!B3")
    assert b3.value == Decimal("1234.6") and "stale_formula" in b3.flags


def test_phantom_date_is_blank_and_flagged():
    inv = _inv("f04_phantom_date.xlsx")
    a3 = _cell(inv, "S!A3")
    assert a3.kind == "date" and a3.date is None and "date_impossible" in a3.flags
    assert _cell(inv, "S!A2").date == "1900-02-28" and _cell(inv, "S!A4").date == "1900-03-01"


def test_hidden_rows_cols_sheets():
    inv = _inv("f05_hidden.xlsx")
    assert inv.sheets == ["Main", "Workings", "Calc"]
    assert sorted(inv.meta["sheets_hidden"]) == ["Calc", "Workings"]
    assert "hidden_cell" in _cell(inv, "Main!A4").flags and "hidden_cell" in _cell(inv, "Main!D2").flags
    assert _cell(inv, "Main!B2").flags == ()
    assert _cell(inv, "Calc!A1").inventory_id == "C-2-1-1"


def test_kinds():
    inv = _inv("f13_formats.xlsx")
    by = {c.locator["cell"]: c for c in inv.cells}
    assert by["A1"].kind == "text"
    assert by["B10"].kind == "money" and by["B1"].kind == "money" and by["B14"].kind == "money"
    assert by["B13"].kind == "number" and by["B13"].value == Decimal("7")   # "000" code format, integer
    assert by["B5"].kind == "number" and by["B5"].value == Decimal("0.125")  # percent is not money
    inv = _inv("f10_lonely_stray.xlsx")
    assert _cell(inv, "S!A2").kind == "number"   # General integer id
    assert _cell(inv, "S!B2").kind == "date" and _cell(inv, "S!B2").date == "2024-04-01"  # dotted text date, column decides


def test_text_numbers_are_flagged_not_valued():
    inv = _inv("f07_text_numbers.xlsx")
    b4 = _cell(inv, "S!B4")
    assert b4.kind == "text" and b4.value is None and b4.printed == "(312.40)"
    assert "number_as_text" in b4.flags and "sum_range_short" in b4.flags
    assert inv.meta["text_numbers"][b4.inventory_id] == "-312.40"
    assert _cell(inv, "S!C2").flags == ()   # zero-padded code stays text


def test_locale_settles_day_month_tie():
    a2 = lambda loc: _cell(_inv("f17_date_order.xlsx", loc), "S!A2")
    assert a2({"country": "IN"}).date == "2024-04-05" and a2({"country": "IN"}).flags == ()
    assert a2({"country": "US"}).date == "2024-05-04"
    assert a2({}).date is None and "date_order_ambiguous" in a2({}).flags


def test_merged_and_strike_and_errors():
    assert "merged_cell" in _cell(_inv("f06_merge_hides_value.xlsx"), "S!C1").flags
    b1 = _cell(_inv("f16_strike.xlsx"), "S!B1")
    assert "cancelled_voucher" in b1.flags and b1.value == Decimal("4500")
    inv = _inv("f14_errors_volatile.xlsx")
    b5 = _cell(inv, "S!B5")
    assert b5.printed == "#REF!" and b5.kind == "text" and b5.value is None
    assert "unsupported_formula" in _cell(inv, "S!B4").flags   # external workbook reference


def test_structure_findings_feed_layer_a():
    sf = _inv("f10_lonely_stray.xlsx").meta["structure_findings"]
    assert {"detector": "lonely_value_row", "sheet": "S", "cell": "E6"}.items() <= next(
        s for s in sf if s["detector"] == "lonely_value_row").items()
    sf = _inv("f09_double_count.xlsx").meta["structure_findings"]
    assert {(s["detector"], s["cell"]) for s in sf} >= {("double_count", "B5"), ("double_count", "H4")}
    sf = _inv("f19_outside_table.xlsx").meta["structure_findings"]
    assert ("cell_outside_table", "L3") in {(s["detector"], s["cell"]) for s in sf}


def test_rejects_non_xlsx():
    with pytest.raises(ValueError):
        read(b"not a zip", {})
