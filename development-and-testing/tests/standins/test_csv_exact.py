"""Exact CSV / TSV / TXT reader (04 §5.1-§5.3, §6.6): pg.standins.csv_exact.read -> Inventory.

Truth is independent of the reader: the prototype's hand-made answer keys
(development-and-testing/prototypes/exact/csv-xml/fixtures_key/*.json) for the trap fixtures, and hand-written expected values for the
unit cases. Scoring follows development-and-testing/prototypes/exact/csv-xml/run_fixtures.py (score_csv): every keyed value must be exact,
or blank and flagged (abstained); a wrong value or a missed record fails the test.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from decimal import Decimal
from pathlib import Path

import pytest

from pg.standins.csv_exact import read
from pg.standins.inventory import Inventory, read_inventory

REPO = Path(__file__).resolve().parents[3]
PROTO = REPO / "development-and-testing" / "prototypes" / "exact" / "csv-xml"
FIX = PROTO / "fixtures"
KEY = PROTO / "fixtures_key"

# 04 §6.4, the closed list (A-11 rejects anything else)
CLOSED_CODES = set("""encoding_uncertain delimiter_uncertain decimal_style_ambiguous grouping_ambiguous number_as_text
year_inferred date_order_ambiguous date_impossible date_out_of_range date_outside_block scale_uncertain scale_mixed
grouping_invalid unknown_with_money digit_spill_suspect number_outside_table row_line_mismatch stale_formula
unsupported_formula stored_vs_printed_mismatch possible_truncated_id pre_upload_damage hidden_cell merged_cell
hidden_text tracked_change field_result_stale text_box_duplicate subtotal_as_record_suspect stray_value_in_total
double_count_suspect sum_range_short content_outside_table voucher_gap voucher_duplicate composite_sublines
not_a_record_line cancelled_voucher ocr_only_value parser_disagreement render_mismatch text_layer_lie sign_mismatch
total_mismatch footing_mismatch footing_rounded no_printed_total cannot_extract_no_text_layer ocr_layer_only
char_accounting_failed embedded_object field_code excluded_row possibly_copied""".split())

# the prototype's flag names -> (04 §6.4 code, text the detail must contain)
PROTO_FLAG_MAP = {
    "AMBIGUOUS_DATE_FORMAT": ("date_order_ambiguous", ""),
    "SCIENTIFIC_NOTATION": ("pre_upload_damage", "scientific_notation"),
    "BEYOND_15_DIGITS": ("pre_upload_damage", "beyond_15_digits"),
    "EXCEL_AUTODATE_SUSPECTED": ("pre_upload_damage", "autodate"),
    "FLOAT_ARTIFACT": ("pre_upload_damage", "float_noise"),
    "id_lengths_vary": ("possible_truncated_id", ""),
    "EXCEL_HASH_OVERFLOW": ("pre_upload_damage", "hash_overflow"),
    "MIXED_DECIMAL_CONVENTIONS_IN_COLUMN": ("decimal_style_ambiguous", ""),
}

# The prototype was measured on 22 fixtures; the generated ones are git-ignored and absent from this checkout.
PROTO_RESULTS = json.loads((PROTO / "results_fixtures.json").read_text(encoding="utf-8"))
TEXT_FIXTURES = sorted(n for n in PROTO_RESULTS if n.endswith((".csv", ".txt")))


def _locale(hints: dict) -> dict:
    """Fixture hints -> the reader's locale. `fixed_width` is not passed: the reader must detect it itself."""
    return {k: v for k, v in hints.items() if k in ("country", "decimal", "grouping", "date_order")}


def _norm(v):
    if v is None:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        return ("date", v)
    if re.fullmatch(r"-?\d+(\.\d+)?", v):
        return Decimal(v)
    return v


def score(inv: Inventory, key: dict) -> dict:
    headers = inv.meta["headers"]
    col_of = {h: j + 1 for j, h in enumerate(headers)}
    cells = {(c.row, c.col): c for c in inv.cells}
    kinds = {int(k): v for k, v in inv.meta["row_kinds"].items()}
    c: Counter = Counter()
    wrong: list = []
    key_lines = set()
    for kr in key["records"]:
        line = kr["line"]
        key_lines.add(line)
        fields = {k: v for k, v in kr.items() if k != "line" and not k.startswith("_")}
        kind = kinds.get(line)
        if kind not in ("data", "partial", "malformed"):
            c["missed"] += len(fields)
            wrong.append(("missed_row", line, kind))
            continue
        if kind == "malformed":
            # every non-empty cell of the line must be blank and flagged
            line_cells = [x for x in inv.cells if x.row == line]
            assert all(x.value is None and "row_line_mismatch" in x.flags for x in line_cells), line
            c["abstained"] += len(fields)
            continue
        for k, v in fields.items():
            if k not in col_of:
                c["missing_column"] += 1
                wrong.append(("no_column", k))
                continue
            cell = cells.get((line, col_of[k]))
            exp = _norm(v)
            if cell is not None and cell.value is None and cell.date is None and cell.flags:
                c["abstained"] += 1
                continue
            if k in key.get("id_columns", []) or isinstance(exp, str):
                got = cell.printed.strip() if cell is not None else ""
                ok = got == (v or "")
            elif exp is None:
                ok = cell is None or (cell.value is None and cell.date is None)
            elif isinstance(exp, tuple):
                ok = cell is not None and cell.kind == "date" and cell.date == exp[1]
            else:
                ok = cell is not None and isinstance(cell.value, Decimal) and cell.value == exp \
                    and cell.kind in ("money", "number")
            if ok:
                c["correct"] += 1
            else:
                c["WRONG"] += 1
                wrong.append((line, k, None if cell is None else (cell.printed, cell.value, cell.date), v))
    extra = sorted(ln for ln, k in kinds.items() if k == "data" and ln not in key_lines)
    missing_flags = []
    for pf in key.get("expect_flags", []):
        code, needle = PROTO_FLAG_MAP[pf]
        if not any(f["code"] == code and needle in f["detail"] for f in inv.flags):
            missing_flags.append(pf)
    return {"cells": dict(c), "wrong": wrong, "extra_records": extra, "missing_flags": missing_flags}


def _assert_contract(inv: Inventory) -> None:
    ids = [c.inventory_id for c in inv.cells]
    assert len(ids) == len(set(ids)), "inventory ids must be unique"
    for c in inv.cells:
        assert c.kind in ("money", "number", "date", "text")
        assert c.value is None or isinstance(c.value, Decimal), "never a float"
        assert c.inventory_id == f"C-0-{c.row}-{c.col}"
        assert c.locator == {"kind": "csv", "line": c.row, "field": c.col} and c.sheet is None
        assert c.printed.strip(), "only non-empty cells"
        assert set(c.flags) <= CLOSED_CODES, c.flags
        if c.kind == "date":
            assert c.value is None
        if c.date is not None:
            assert c.kind == "date"
    for f in inv.flags:
        assert set(f) == {"code", "detail"} and f["code"] in CLOSED_CODES, f
    for k in ("encoding", "delimiter", "fixed_width", "header_line", "date_order"):
        assert k in inv.meta


# ---------------------------------------------------------------- prototype trap fixtures

TOTALS: Counter = Counter()


@pytest.mark.parametrize("name", TEXT_FIXTURES)
def test_prototype_fixture(name: str) -> None:
    kp = KEY / f"{name}.json"
    fp = FIX / name
    if not fp.exists() or not kp.exists():
        pytest.skip(f"{name}: fixture or key not in this checkout (generated, git-ignored)")
    key = json.loads(kp.read_text(encoding="utf-8"))
    inv = read(fp.read_bytes(), _locale(key.get("hints", {})))
    _assert_contract(inv)
    r = score(inv, key)
    assert r["cells"].get("WRONG", 0) == 0, r["wrong"]
    assert r["cells"].get("missed", 0) == 0 and r["cells"].get("missing_column", 0) == 0, r["wrong"]
    assert r["extra_records"] == [], r["extra_records"]
    assert r["missing_flags"] == [], r["missing_flags"]
    # parity with the measured prototype: at least as many exact values, every keyed value accounted for
    proto = PROTO_RESULTS[name]["cells"]
    assert r["cells"].get("correct", 0) >= proto.get("correct", 0), (r["cells"], proto)
    assert sum(r["cells"].values()) == sum(proto.values())
    TOTALS.update(r["cells"])
    if "hints_for_value_check" in key:  # the client's locale settles what the file alone cannot
        r2 = score(read(fp.read_bytes(), _locale(key["hints_for_value_check"])), key)
        assert r2["cells"].get("WRONG", 0) == 0 and r2["cells"].get("abstained", 0) == 0, r2
    print(f"\n{name}: {r['cells']}")


def test_flagged_on_purpose_cells_are_blank() -> None:
    """Fixture 04 without a locale: all 20 dates ambiguous -> kind date, no date, date_order_ambiguous."""
    fp = FIX / "04_ambiguous_dates_mdy.csv"
    if not fp.exists():
        pytest.skip("fixture not in this checkout")
    inv = read(fp.read_bytes(), {})
    dates = [c for c in inv.cells if c.col == 1 and c.row > 1]
    assert len(dates) == 20
    assert all(c.kind == "date" and c.date is None and "date_order_ambiguous" in c.flags for c in dates)
    us = read(fp.read_bytes(), {"country": "US"})       # US -> month first
    assert {c.date for c in us.cells if (c.row, c.col) == (2, 1)} == {"2024-01-03"}


# ---------------------------------------------------------------- unit cases

def _cell(inv: Inventory, line: int, field: int):
    return {(c.row, c.col): c for c in inv.cells}.get((line, field))


def _csv(text: str, locale: dict | None = None, enc: str = "utf-8") -> Inventory:
    inv = read(text.encode(enc), locale or {})
    _assert_contract(inv)
    return inv


US_HEAD = "Date,Description,Amount\n"


def test_brackets_negative_money() -> None:
    inv = _csv(US_HEAD + '01/15/2024,Fee,"(1,234.00)"\n01/16/2024,Sale,"2,500.00"\n', {"country": "US"})
    c = _cell(inv, 2, 3)
    assert c.printed == "(1,234.00)" and c.kind == "money" and c.value == Decimal("-1234.00")
    assert str(c.value) == "-1234.00"
    assert _cell(inv, 2, 1).date == "2024-01-15"


def test_trailing_minus() -> None:
    inv = _csv(US_HEAD + '01/15/2024,Fee,"1,234.56-"\n01/16/2024,Sale,"2,500.00"\n', {"country": "US"})
    assert _cell(inv, 2, 3).value == Decimal("-1234.56") and _cell(inv, 2, 3).kind == "money"


def test_unicode_minus() -> None:
    inv = _csv(US_HEAD + "01/15/2024,Fee,\"−1,234.50\"\n01/16/2024,Sale,\"2,500.00\"\n", {"country": "US"})
    assert _cell(inv, 2, 3).value == Decimal("-1234.50")
    assert _cell(inv, 2, 3).printed == "−1,234.50"


def test_indian_grouping_with_locale_in() -> None:
    text = "Date,Narration,Amount\n02/04/2024,Sale,\"12,34,567.00\"\n03/04/2024,Fee,\"1,250.00\"\n"
    inv = _csv(text, {"country": "IN", "grouping": "2-2-3"})
    c = _cell(inv, 2, 3)
    assert c.kind == "money" and c.value == Decimal("1234567.00")
    assert _cell(inv, 2, 1).date == "2024-04-02"         # IN -> day first
    assert _cell(inv, 3, 3).value == Decimal("1250.00")  # 1,250 is valid Indian grouping too


def test_western_grouping_rejected_under_indian_locale() -> None:
    inv = _csv("Date,Narration,Amount\n02/04/2024,Sale,\"12,345,678.00\"\n03/04/2024,Fee,\"1,250.00\"\n",
               {"country": "IN", "grouping": "2-2-3"})
    c = _cell(inv, 2, 3)
    assert c.value is None and "grouping_invalid" in c.flags


def test_invalid_grouping_rejected() -> None:
    inv = _csv(US_HEAD + '01/15/2024,Fee,"1,2.00"\n01/16/2024,Sale,"2,500.00"\n', {"country": "US"})
    c = _cell(inv, 2, 3)
    assert c.value is None and c.kind != "money" and "grouping_invalid" in c.flags
    assert "unknown_with_money" in c.flags


def test_voucher_glued_to_amount_never_one_number() -> None:
    # quoted: one field, strict grammar rejects it
    inv = _csv("Date,Particulars,Amount\n10/04/2023,Sales,\"5015,45,049.00\"\n11/04/2023,Fee,\"1,250.00\"\n",
               {"country": "IN"})
    c = _cell(inv, 2, 3)
    assert c.value is None and "grouping_invalid" in c.flags
    # unquoted: the comma splits it; the line is wider than the header -> blank + row_line_mismatch
    inv = _csv("Date,Particulars,Amount\n10/04/2023,Sales,5015,45,049.00\n11/04/2023,Fee,\"1,250.00\"\n",
               {"country": "IN"})
    line2 = [x for x in inv.cells if x.row == 2]
    assert line2 and all(x.value is None and "row_line_mismatch" in x.flags for x in line2)
    assert not any(x.value == Decimal("501545049.00") for x in inv.cells)
    assert any(f["code"] == "row_line_mismatch" for f in inv.flags)


def test_drcr_recorded_not_applied() -> None:
    inv = _csv("Date,Particulars,Amount\n10/04/2023,Sales,\"1,234.00 Cr\"\n11/04/2023,Fee,\"250.00 Dr\"\n",
               {"country": "IN"})
    cr = _cell(inv, 2, 3)
    assert cr.value == Decimal("1234.00") and cr.kind == "money"
    assert inv.meta["drcr_cells"] == {cr.inventory_id: "Cr", _cell(inv, 3, 3).inventory_id: "Dr"}


def test_float_noise_rounded_to_15_significant_digits_and_flagged() -> None:
    inv = _csv(US_HEAD + "01/15/2024,Fee,37712.160000000105\n01/16/2024,Sale,562.0400000001\n"
                         "01/17/2024,Sale,0.30000000000000004\n01/18/2024,Sale,12.50\n", {"country": "US"})
    a, b, c = _cell(inv, 2, 3), _cell(inv, 3, 3), _cell(inv, 4, 3)
    # 17 significant digits -> 15 (04 §5.3); the rounding is flagged, never silent
    assert a.value == Decimal("37712.1600000001") and "pre_upload_damage" in a.flags
    assert c.value == Decimal("0.3") and "pre_upload_damage" in c.flags
    assert b.value is None and "pre_upload_damage" in b.flags   # 13 significant digits: not recoverable
    assert _cell(inv, 5, 3).value == Decimal("12.50") and not _cell(inv, 5, 3).flags


def test_scientific_notation_flagged_never_undone() -> None:
    inv = _csv("Date,Account Number,Amount\n01/15/2024,8.62813E+11,12.00\n01/16/2024,1.05767E+11,13.00\n",
               {"country": "US"})
    c = _cell(inv, 2, 2)
    assert c.value is None and "pre_upload_damage" in c.flags
    assert any(f["code"] == "pre_upload_damage" and "scientific" in f["detail"] for f in inv.flags)


def test_bare_integer_is_number_kind() -> None:
    inv = _csv("Date,Voucher No,Amount\n01/15/2024,5015,\"45,049.00\"\n01/16/2024,5016,\"1,000.00\"\n",
               {"country": "US"})
    v = _cell(inv, 2, 2)
    assert v.kind == "number" and v.value == Decimal("5015")
    assert _cell(inv, 2, 3).kind == "money" and _cell(inv, 2, 3).value == Decimal("45049.00")


def test_tsv() -> None:
    inv = _csv("Date\tReference\tAmount\n2024-03-01\tINV-1\t1,234.50\n2024-03-02\tINV-2\t99.00\n")
    assert inv.format == "tsv" and inv.meta["delimiter"] == "\t"
    assert _cell(inv, 2, 3).value == Decimal("1234.50")
    assert _cell(inv, 2, 1).date == "2024-03-01"
    assert _cell(inv, 2, 2).kind == "text" and _cell(inv, 2, 2).printed == "INV-1"


def test_semicolon_with_locale_decimal_comma() -> None:
    text = "Datum;Text;Betrag\n01.03.2024;Pos A;1.234\n02.03.2024;Pos B;12\n03.03.2024;Pos C;\"5.678\"\n"
    inv = _csv(text, {"decimal": ",", "date_order": "DMY"})
    assert inv.meta["delimiter"] == ";"
    assert _cell(inv, 2, 3).value == Decimal("1234")        # '.' is grouping when the locale says ','
    assert _cell(inv, 4, 3).value == Decimal("5678")
    assert _cell(inv, 2, 1).date == "2024-03-01"
    # without a locale the same tokens cannot be decided: blank + flagged, never guessed
    bare = _csv(text, {})
    c = _cell(bare, 2, 3)
    assert c.value is None and "decimal_style_ambiguous" in c.flags
    # a token that proves its own style is read under any locale
    eu = _csv("Datum;Text;Betrag\n01.03.2024;Pos A;1.234,50\n02.03.2024;Pos B;12,00-\n", {"decimal": ","})
    assert _cell(eu, 2, 3).value == Decimal("1234.50") and _cell(eu, 3, 3).value == Decimal("-12.00")


FIXED = (
    "                ACME BANK  ACCOUNT STATEMENT\n"
    "\n"
    "Date        Description              Check No       Debit         Credit        Balance\n"
    "01/02/2024  OPENING DEPOSIT                                     12,000.00      12,000.00\n"
    "01/05/2024  RENT JANUARY             1043        2,500.00                       9,500.00\n"
    "01/09/2024  CARD PAYMENT                           120.35                       9,379.65\n"
    "01/15/2024  CUSTOMER RECEIPT                                     1,234.56      10,614.21\n"
)


def test_fixed_width() -> None:
    inv = _csv(FIXED, {"country": "US"})
    assert inv.format == "txt" and inv.meta["fixed_width"] is True and inv.meta["delimiter"] == "fixed_width"
    assert inv.meta["header_line"] == 3
    hdr = inv.meta["headers"]
    assert hdr == ["Date", "Description", "Check No", "Debit", "Credit", "Balance"]
    row5 = {c.col: c for c in inv.cells if c.row == 5}
    assert row5[1].date == "2024-01-05" and row5[2].printed == "RENT JANUARY"
    assert row5[3].kind == "number" and row5[3].value == Decimal("1043")
    assert row5[4].value == Decimal("2500.00") and row5[6].value == Decimal("9500.00")
    assert 5 not in row5                                   # the empty Credit column has no cell
    assert _cell(inv, 7, 5).value == Decimal("1234.56")
    # every non-space character of the file is in exactly one cell
    printed = "".join(c.printed for c in inv.cells).replace(" ", "")
    assert sorted(printed) == sorted(FIXED.replace(" ", "").replace("\n", ""))


def test_fixed_width_text_outside_columns_is_blanked() -> None:
    bad = FIXED + "01/20/2024  WIRE OUT                            9,999.99999,999,999.00      614.22\n"
    inv = _csv(bad, {"country": "US"})
    line8 = [c for c in inv.cells if c.row == 8]
    assert line8 and all(c.value is None and c.date is None and "row_line_mismatch" in c.flags for c in line8)


def test_read_inventory_dispatch_and_hash() -> None:
    data = (US_HEAD + '01/15/2024,Fee,"(1,234.00)"\n').encode()
    inv = read_inventory(data, "csv", {"country": "US"})
    assert inv.sha256 and len(inv.sha256) == 64
    assert read(data, {"country": "US"}).cells == inv.cells     # same bytes -> same inventory


def test_legacy_encoding_is_flagged_not_replaced() -> None:
    text = "Date;Payee;Amount\n05.01.2024;Café Müller;\"1.234,50\"\n06.01.2024;Bäcker;\"12,00\"\n"
    inv = read(text.encode("cp1252"), {"decimal": ","})
    _assert_contract(inv)
    assert inv.meta["encoding"] == "cp1252"
    assert any(f["code"] == "encoding_uncertain" for f in inv.flags)
    assert _cell(inv, 2, 2).printed == "Café Müller"
    assert _cell(inv, 2, 3).value == Decimal("1234.50")


def test_impossible_and_out_of_range_dates() -> None:
    inv = _csv("Date,Description,Amount\n15/01/2024,A,1.00\n31/02/2024,B,2.00\n22/03/3035,C,3.00\n", {})
    assert _cell(inv, 2, 1).date == "2024-01-15"
    assert _cell(inv, 3, 1).date is None and "date_impossible" in _cell(inv, 3, 1).flags
    assert _cell(inv, 4, 1).date is None and "date_out_of_range" in _cell(inv, 4, 1).flags
