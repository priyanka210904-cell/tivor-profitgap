"""The Excel twin of the before-and-after report (add-on D-14 §4; change request A-10; D-05 rules): the same numbers
as the PDF, exact locked values never through float, no formulas, the same bytes every time, and a read-back with
both reading engines that catches a changed cell. Synthetic figures."""

from __future__ import annotations

import io
import zipfile
from decimal import Decimal

from pg.rediagnosis import report_xlsx as X

META = {"client_name": "Copperleaf Sample Studio (synthetic)", "job_code": "J-2026-0007", "generated_on": "2026-12-02"}


def view(name: str = "Sales invoiced") -> dict:
    return {
        "what_not_why": "What changed, never why.",
        "projection_line": "A projection is not a promise; this is a record, not a fee.",
        "fingerprints": {"before": "aa" * 32, "after": "bb" * 32},
        "views": [{"view": "quarter", "title": "Quarter on quarter", "rows": [
            {"metric_id": "revenue_invoiced", "name": name, "comparable": True, "period_before": "Q1 FY 2026-27",
             "period_after": "Q2 FY 2026-27", "display_before": "$1,000,000", "display_after": "$1,040,000.50",
             "change_kind": "change", "change": "40000.5", "pct_change": "0.0400005", "pct_note": None,
             "wording": "rose", "direction": "up", "tag_before": "V", "tag_after": "V", "reason": None},
            {"metric_id": "contribution_pct", "name": "Contribution", "comparable": False,
             "period_before": "Q1 FY 2026-27", "period_after": "Q2 FY 2026-27", "display_before": None,
             "display_after": None, "wording": "not comparable", "direction": None,
             "reason": "the category mapping changed between the two quarters"}]}],
        "fixes": [{"action_id": "a1", "owner_role": "Finance lead", "done_on": "2026-11-10",
                   "projected": {"to": "$1,100,000"}, "measured": {"before": "$1,000,000", "after": "$1,040,000.50",
                                                                   "change": "+$40,000.50", "wording": "rose"}}],
    }


EXACT = {("revenue_invoiced", "quarter", "Q2 FY 2026-27"):
         {"before": "1000000.000000", "after": "1040000.500000", "change": "40000.500000"}}


def _sheet_xml(data: bytes, n: int) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.read(f"xl/worksheets/sheet{n}.xml").decode()


def test_the_twin_reads_back_exactly_with_both_engines():
    data = X.build_xlsx(view(), EXACT, **META)
    assert X.check_xlsx(data, view(), EXACT, **META) == []
    key = _sheet_xml(data, 2)
    assert "<v>1040000.5</v>" in key and "<v>1000000</v>" in key        # the locked decimal, not a float's digits
    assert "$1,040,000.50" in key and "[assumption]" in _sheet_xml(data, 3)
    assert "the category mapping changed" in _sheet_xml(data, 4)


def test_the_same_view_gives_the_same_bytes_and_no_formula():
    a, b = X.build_xlsx(view(), EXACT, **META), X.build_xlsx(view(), EXACT, **META)
    assert a == b
    assert b"<f>" not in a and b"<f " not in a


def test_a_label_that_looks_like_a_formula_stays_text():
    v = view(name="=HYPERLINK(\"http://example.invalid\")")
    data = X.build_xlsx(v, EXACT, **META)
    assert X.check_xlsx(data, v, EXACT, **META) == []
    assert 't="inlineStr"' in _sheet_xml(data, 2) and "<f" not in _sheet_xml(data, 2)


def test_more_than_fifteen_digits_is_kept_as_text_and_says_so():
    exact = {k: dict(e, after="12345678901234567.890000") for k, e in EXACT.items()}
    value, note = X._number("12345678901234567.890000")
    assert not isinstance(value, X._Num) and note.startswith("more than 15 digits")
    data = X.build_xlsx(view(), exact, **META)
    assert "12345678901234567.89" in _sheet_xml(data, 2) and X.check_xlsx(data, view(), exact, **META) == []


def test_a_changed_cell_is_caught_by_the_read_back():
    data = X.build_xlsx(view(), EXACT, **META)
    tampered = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(tampered, "w", zipfile.ZIP_DEFLATED) as out:
        for info in src.infolist():
            body = src.read(info.filename)
            if info.filename == "xl/worksheets/sheet2.xml":
                body = body.replace(b"<v>1040000.5</v>", b"<v>1040000.4</v>")
            out.writestr(info, body)
    problems = X.check_xlsx(tampered.getvalue(), view(), EXACT, **META)
    assert problems and any("the locked value is 1040000.5" in p for p in problems)
    assert {p.split(":")[0] for p in problems} == {"engine A", "engine B"}      # both engines catch it


def test_exact_values_never_pass_through_float():
    value, note = X._number("0.1000000000")
    assert value == "0.1" and note is None and Decimal(value) == Decimal("0.1")
