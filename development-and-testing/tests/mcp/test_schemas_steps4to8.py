"""The AI submission schemas of steps 4 to 8 (04 §6.7): reading.v1 (read_b, records mode), resolution.v1
(resolve_third), classify.v1 (label_vote_1..3) and recompute.v1 (compute_test).

One realistic synthetic submission per schema must validate; each planted fault (a JSON number for a printed
amount, an unknown key, a missing required field, a value outside a closed list) must be refused. The lint rules
themselves (no `number` type, integers only on structural keys, closed objects) run over every file in
development-and-testing/tests/mcp/test_schemas.py. All names and figures here are made up.
"""

from __future__ import annotations

import copy

import pytest

from pg.schemas import bundled, validate

COMMON = {"basis": "Page images of the served file only.", "model_self_report": "Claude Opus 5.5",
          "canaries_seen": []}

PDF_LINE = {"kind": "pdf", "page": 2, "line": 14, "bbox": ["72.1", "410.2", "540.0", "421.9"]}

READING = {
    "status": "extracted",
    "doc_type": "bank_statement",
    "currency": "USD",
    "scale_printed": "units",
    "locale_used": {"country": "US", "decimal": ".", "grouping": "3", "date_order": "MDY", "fy_start": "01-01"},
    "records": [
        {"record_id": "R-0001", "seq": 1, "locator": PDF_LINE, "inventory_ids": [],
         "printed": {"date": "04/10/2025", "description": "ACH DEPOSIT NORTHWIND SUPPLY", "amount": "4,504.90",
                     "balance": "12,880.15"},
         "flags": [],
         "date": "2025-04-10", "description": "ACH DEPOSIT NORTHWIND SUPPLY", "amount": "4504.90",
         "balance": "12880.15", "group": "Deposits", "check_number": None},
        {"record_id": "R-0002", "seq": 2, "locator": {"kind": "pdf", "page": 2, "line": 15}, "inventory_ids": [],
         "printed": {"date": "04/11/2025", "description": "CHECK 1043", "amount": "(1,200.00)",
                     "balance": "11,680.15"},
         "flags": [{"code": "date_order_ambiguous", "detail": "04/11 could be read as 4 November"}],
         "date": "2025-04-11", "description": "CHECK 1043", "amount": "-1200.00", "balance": "11680.15",
         "group": "Checks", "check_number": "1043"},
    ],
    "controls": {
        "opening_balance": {"locator": {"kind": "pdf", "page": 1, "line": 9},
                            "printed": {"opening_balance": "8,375.25"}, "opening_balance": "8375.25"},
        "closing_balance": {"locator": {"kind": "pdf", "page": 2, "line": 30},
                            "printed": {"closing_balance": "11,680.15"}, "closing_balance": "11680.15"},
    },
    "coverage": {"skipped": [{"locator": {"kind": "pdf", "page": 1, "line": 1}, "reason": "title"}]},
    "flags": [],
    **COMMON,
}

RESOLUTION = {
    "items": [
        {"diff_id": "D-7", "locator": {"kind": "xlsx", "sheet": "Sales", "cell": "G12", "row": 12},
         "printed_text_at_source": "45,049.00", "legible": "yes",
         "recommendation": {
             "recommended_option_key": "reading_1", "strength": "strong",
             "reasoning_tpl": "Every character in the cell is sharp and matches Reading 1.",
             "evidence": [{"kind": "file_locator", "ref": {"kind": "xlsx", "sheet": "Sales", "cell": "G12", "row": 12}}],
             "counter_evidence_tpl": "No smudge or overprint near the cell.",
             "would_change_if_tpl": "The client's other version of the same sheet shows different characters."}},
        {"diff_id": "D-8", "locator": PDF_LINE, "printed_text_at_source": "CANNOT_DETERMINE", "legible": "no",
         "recommendation": None},
    ],
    **COMMON,
}

CLASSIFY = {
    "votes": [
        {"party_key": "PK-0031", "category": "customer_receipts", "reason_quote": "NEFT CR NORTHWIND SUPPLY INV 2231"},
        {"party_key": "PK-0032", "category": "CANNOT_DETERMINE", "reason_quote": "TRF TO SELF"},
    ],
    **COMMON,
}

RECOMPUTE = {
    "recomputations": [
        {"metric_id": "revenue_invoiced", "period_id": "FY2025", "query_ids": ["VQ-0012", "VQ-0013"],
         "matches_definition": "yes", "note": ""},
        {"metric_id": "customer_collections", "period_id": "FY24-25Q1", "query_ids": ["VQ-0020"],
         "matches_definition": "no", "note": "A government grant receipt is summed with customer receipts."},
    ],
    **COMMON,
}

CASES = {"ai/reading.v1": READING, "ai/resolution.v1": RESOLUTION, "ai/classify.v1": CLASSIFY,
         "ai/recompute.v1": RECOMPUTE}


@pytest.mark.parametrize("name", list(CASES))
def test_good_submission_validates(name: str) -> None:
    assert validate(name, CASES[name]) == []


@pytest.mark.parametrize("name", list(CASES))
def test_common_fields_present(name: str) -> None:
    schema = bundled(name)
    for field in ("model_self_report", "canaries_seen", "basis"):
        assert field in schema["required"], field
    assert schema["properties"]["notes"]["properties"]["injection_suspect"]["enum"] == ["yes", "no"]


def _bad(name: str, change) -> list[str]:
    payload = copy.deepcopy(CASES[name])
    change(payload)
    return validate(name, payload)


# --- reading.v1 -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("change", [
    lambda p: p["records"][0].update(amount=4504.90),                              # JSON number, not a string
    lambda p: p["records"][0]["printed"].update(amount=4504.9),
    lambda p: p["records"][0].update(amount="4,504.90"),                           # parsed value is a plain decimal
    lambda p: p["records"][0].update(date="10-04-2025"),                           # ISO date or null
    lambda p: p.update(confidence="high"),                                         # unknown key
    lambda p: p.update(job_id="J-2026-0001"),                                      # code fills the envelope ids
    lambda p: p["records"][0]["locator"].update(page_label="ii"),                  # closed locator
    lambda p: p["records"][0].pop("locator"),                                      # every value has a locator
    lambda p: p["records"][0].pop("printed"),
    lambda p: p["records"][0].update(printed={}),
    lambda p: p.pop("canaries_seen"),
    lambda p: p["records"][1]["flags"][0].update(code="corrected_value"),          # closed flag list (04 §6.4)
    lambda p: p.update(scale_printed="hundreds"),
    lambda p: p.update(doc_type="bank_book"),
    lambda p: p["records"][0].update(seq=-1),
    lambda p: p["records"][0].update(seq="1"),
    lambda p: p["controls"]["closing_balance"].pop("locator"),                     # controls carry locators
    lambda p: p["coverage"]["skipped"][0].update(reason="looked odd"),
    lambda p: p["coverage"].update(money_tokens=1312),                             # counts are digit strings
    lambda p: p["records"][0]["flags"].append({"code": "excluded_row"}),           # excluded_row names a reason
    lambda p: p.update(status="cannot_extract"),                                   # records must then be empty
    lambda p: p.update(currency=None),                                             # null only when cannot_extract
], ids=["number-amount", "number-printed", "grouped-value", "non-iso-date", "unknown-key", "job_id",
        "locator-key", "no-locator", "no-printed", "empty-printed", "no-canaries", "flag-code", "scale-word",
        "doc-type", "seq-negative", "seq-string", "control-no-locator", "skip-reason", "count-number",
        "excluded-row-no-detail", "cannot-extract-with-records", "currency-null"])
def test_bad_readings_are_refused(change) -> None:
    assert _bad("ai/reading.v1", change)


def test_cannot_extract_reading_validates() -> None:
    payload = {**copy.deepcopy(READING), "status": "cannot_extract", "doc_type": None, "currency": None,
               "scale_printed": None, "locale_used": None, "records": [], "controls": {},
               "coverage": {"skipped": []},
               "flags": [{"code": "cannot_extract_no_text_layer", "detail": "Scanned pages with no text layer."}]}
    assert validate("ai/reading.v1", payload) == []
    payload["flags"] = []
    assert validate("ai/reading.v1", payload)                                       # a flag must say why


# --- resolution.v1 --------------------------------------------------------------------------------------

@pytest.mark.parametrize("change", [
    lambda p: p["items"][0].update(legible=True),
    lambda p: p["items"][0].update(legible="maybe"),                                # closed list
    lambda p: p["items"][0].update(printed_text_at_source=45049.00),               # number, not printed text
    lambda p: p["items"][0].update(winner="reading_1"),                             # unknown key
    lambda p: p["items"][0].pop("recommendation"),                                  # required (may be null)
    lambda p: p["items"][0].update(recommendation=None),                            # legible yes needs the block
    lambda p: p["items"][0]["recommendation"].update(recommended_option_key="reader_a"),
    lambda p: p["items"][0]["recommendation"].update(strength="certain"),
    lambda p: p["items"][0]["recommendation"]["evidence"][0].update(kind="metric"),  # evidence = the locator
    lambda p: p["items"][0]["recommendation"]["evidence"].append(
        {"kind": "file_locator", "ref": {"kind": "pdf", "page": 1}}),               # one item only
    lambda p: p["items"][1].update(recommendation=copy.deepcopy(RESOLUTION["items"][0]["recommendation"])),
    lambda p: p["items"][1].update(printed_text_at_source="45,O49.00"),             # not legible -> CANNOT_DETERMINE
    lambda p: p.update(items=[]),
    lambda p: p.pop("basis"),
], ids=["legible-bool", "legible-maybe", "number-text", "unknown-key", "no-recommendation", "null-when-legible",
        "option-key", "strength", "evidence-kind", "two-evidence", "rec-when-illegible", "text-when-illegible",
        "no-items", "no-basis"])
def test_bad_resolutions_are_refused(change) -> None:
    assert _bad("ai/resolution.v1", change)


def test_resolution_uses_the_one_recommendation_definition() -> None:
    import json
    from pathlib import Path

    raw = json.loads((Path(__file__).resolve().parents[3] / "schemas/ai/resolution.v1.json").read_text("utf-8"))
    assert "urn:tivor:schema:ai/defs/recommendation.v1" in json.dumps(raw)
    assert '"$ref": "urn:' not in json.dumps(bundled("ai/resolution.v1"))


# --- classify.v1 ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("change", [
    lambda p: p["votes"][0].update(category="Customer Receipts"),                   # not a labels.yaml key shape
    lambda p: p["votes"][0].update(category="cannot_determine"),
    lambda p: p["votes"][0].update(category="unsorted_assumed"),                    # set by code, never voted
    lambda p: p["votes"][0].update(amount=1200),                                    # unknown key and a number
    lambda p: p["votes"][0].pop("reason_quote"),
    lambda p: p.update(votes=[]),
    lambda p: p.update(model_self_report=""),
], ids=["display-name", "lower-cannot", "unsorted-assumed", "amount", "no-quote", "no-votes", "empty-model"])
def test_bad_votes_are_refused(change) -> None:
    assert _bad("ai/classify.v1", change)


# --- recompute.v1 ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("change", [
    lambda p: p["recomputations"][0].update(value="1250000.00"),                    # no values typed
    lambda p: p["recomputations"][0].update(matches_definition="partly"),
    lambda p: p["recomputations"][0].update(period_id="2025"),                      # period grammar
    lambda p: p["recomputations"][0].update(period_id="W2026-46"),                  # week ids are Live only
    lambda p: p["recomputations"][0].update(query_ids=[]),
    lambda p: p["recomputations"][0].update(query_ids=[12]),
    lambda p: p["recomputations"][1].update(note=""),                               # a "no" says what does not fit
    lambda p: p["recomputations"][0].pop("note"),
], ids=["typed-value", "matches-partly", "bad-period", "week-period", "no-queries", "number-query",
        "no-without-note", "no-note"])
def test_bad_recomputations_are_refused(change) -> None:
    assert _bad("ai/recompute.v1", change)
