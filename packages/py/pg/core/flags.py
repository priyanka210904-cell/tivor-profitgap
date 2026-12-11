"""The closed list of flag codes (04-PIPELINE §6.4). Readers and checks may use only these.

A flag never changes a number. There is no "corrected value" flag.
"""

from __future__ import annotations

CODES = frozenset({
    "encoding_uncertain", "delimiter_uncertain", "decimal_style_ambiguous", "grouping_ambiguous", "number_as_text",
    "year_inferred", "value_unmapped", "date_order_ambiguous", "date_impossible", "date_out_of_range", "date_outside_block",
    "scale_uncertain", "scale_mixed", "grouping_invalid", "unknown_with_money", "digit_spill_suspect",
    "number_outside_table", "row_line_mismatch", "stale_formula", "unsupported_formula", "stored_vs_printed_mismatch",
    "possible_truncated_id", "pre_upload_damage", "hidden_cell", "merged_cell", "hidden_text", "tracked_change",
    "field_result_stale", "text_box_duplicate", "subtotal_as_record_suspect", "stray_value_in_total",
    "double_count_suspect", "sum_range_short", "content_outside_table", "voucher_gap", "voucher_duplicate",
    "composite_sublines", "not_a_record_line", "cancelled_voucher", "ocr_only_value", "parser_disagreement",
    "render_mismatch", "text_layer_lie", "sign_mismatch", "total_mismatch", "footing_mismatch", "footing_rounded",
    "no_printed_total", "cannot_extract_no_text_layer", "ocr_layer_only", "char_accounting_failed",
    "embedded_object", "field_code", "excluded_row", "possibly_copied",
    "date_carried_down",   # a blank date taken from the record above (recipe `carry_down`); listed in PROGRESS for the owner
    "balance_from_running_column",   # owner 2026-12-01: opening/closing taken from a running balance column
})

# Flags that put a value in doubt: a record carrying one blocks the file (A-13) until it is resolved. The others only
# describe the file (a dropped hidden line, a number stored as text that was still read exactly, a year taken from
# the statement period).
BLOCKING = frozenset({
    "decimal_style_ambiguous", "grouping_ambiguous", "date_order_ambiguous", "date_impossible", "date_out_of_range",
    "date_outside_block", "scale_uncertain", "scale_mixed", "grouping_invalid", "unknown_with_money",
    "digit_spill_suspect", "row_line_mismatch", "stale_formula", "unsupported_formula", "stored_vs_printed_mismatch",
    "possible_truncated_id", "pre_upload_damage", "tracked_change", "field_result_stale", "subtotal_as_record_suspect",
    "stray_value_in_total", "double_count_suspect", "sum_range_short", "voucher_duplicate", "ocr_only_value",
    "parser_disagreement", "render_mismatch", "text_layer_lie", "sign_mismatch", "total_mismatch", "footing_mismatch",
    "footing_rounded", "char_accounting_failed",
})


def check(code: str) -> str:
    """Return the code if it is on the closed list; raise otherwise."""
    if code not in CODES:
        raise ValueError(f"flag code {code!r} is not on the closed list (04 §6.4)")
    return code


def flag(code: str, detail: str, locator: dict | None = None, record_id: str | None = None) -> dict:
    """A file-level flag in the extraction envelope."""
    out = {"code": check(code), "detail": detail}
    if locator:
        out["locator"] = locator
    if record_id:
        out["record_id"] = record_id
    return out
