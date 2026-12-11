"""KM-08: the AI submission schemas (04 §6.5.1, §6.7; CLAUDE.md §9.2 items 96, 97).

The schema files are the contract the server enforces and the brief shows. These tests check the lint rules
(no `number` type, integers only on the structural allow-list, unknown keys refused), the worked examples of
04 §6.5, and the recipe rules a JSON Schema cannot say (order of row classes, regex limits, field names).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from pg.recipes.grammar import check_recipe
from pg.schemas import bundled, validate

REPO = Path(__file__).resolve().parents[3]
SCHEMAS = REPO / "schemas"
INTEGER_KEYS = set(json.loads((SCHEMAS / "integer_keys.json").read_text(encoding="utf-8"))["keys"])

# 04 §6.5: the full Tally example and the CSV bank download (the other examples are shortened on purpose).
TALLY = {
    "schema": "pg.recipe.v1", "recipe_id": "R-tally-bankbook", "version": 3, "format": "pdf",
    "format_fingerprint": {"producer": "Tally", "doc_type": "account_ledger",
                           "header_regex": "^Date\\s+Particulars\\s+Vch Type\\s+Vch No\\.\\s+Debit\\s+Credit$"},
    "doc_type": "account_ledger",
    "regions": [{"id": "main", "where": {"pages": "all"}, "header_row_regex": "^Date\\s+Particulars",
                 "repeat_header": True}],
    "columns": {"date": {"col": "A", "format": "DD-Mon-YY"}, "party": {"col": "B"}, "voucher_type": {"col": "C"},
                "voucher_no": {"col": "D"}, "debit": {"col": "E"}, "credit": {"col": "F"}},
    "sign": {"convention": "dr_cr_columns", "brackets_negative": True, "trailing_minus": True},
    "scale": {"default": "units", "per_region": {}, "per_line_exceptions": [{"label_regex": "per share", "scale": "units"}]},
    "date_blocks": {"pattern": "statement_period_header",
                    "regex": "^(\\d{1,2}-\\w{3}-\\d{4}) to (\\d{1,2}-\\w{3}-\\d{4})$"},
    "row_classes": [
        {"class": "not_a_record", "when": {"description_regex": "\\(as per details\\)"}},
        {"class": "total", "when": {"description_regex": "^(Carried Over|Brought Forward|Total)"}},
        {"class": "informational", "when": {"region": "interest_table"}},
        {"class": "record", "when": "default"},
    ],
    "foots": [{"total_row_class": "total", "label_regex": "^Carried Over", "sums": "records_since_previous_total",
               "fields": ["debit", "credit"]}],
    "controls": {"opening_balance": {"label_regex": "^Opening Balance"},
                 "closing_balance": {"label_regex": "^Closing Balance", "may_be_in_paragraph": True}},
    "voucher_series": [{"type": "Payment", "expect_contiguous": True}, {"type": "Receipt", "expect_contiguous": True},
                       {"type": "Journal", "expect_contiguous": False}],
    "skip": [{"region": "cover_page", "reason": "title"}],
    "confirmed_by": None, "tester_checklist_ref": None,
}
CSV = {
    "schema": "pg.recipe.v1", "recipe_id": "R-hdfc-csv", "version": 1, "format": "csv", "doc_type": "bank_statement",
    "format_fingerprint": {"producer": "HDFC", "doc_type": "bank_statement",
                           "header_regex": "^Date,Narration,Chq\\./Ref\\.No\\.,Value Dt,Withdrawal Amt\\.,Deposit Amt\\.,Closing Balance$"},
    "regions": [{"id": "main", "where": {"sheet": "csv", "range": "used"}, "header_row_regex": "^Date,Narration"}],
    "columns": {"date": {"col": 1, "format": "DD/MM/YY"}, "description": {"col": 2}, "check_number": {"col": 3},
                "amount_out": {"col": 5}, "amount_in": {"col": 6}, "balance": {"col": 7}},
    "sign": {"convention": "in_out_columns", "brackets_negative": False, "trailing_minus": False, "unicode_minus": False},
    "scale": {"default": "units"}, "date_blocks": {"pattern": "none"},
    "row_classes": [{"class": "record", "when": "default"}], "foots": [],
    "controls": {"closing_balance": {"label_regex": "^Closing Balance"}}, "voucher_series": [], "skip": [],
}
SCOPE = {
    "problem_sentence": "Why does the business make little profit and run short of cash?",
    "areas": [{"area_id": "M1", "fit": "strong", "can_answer": "Which costs grew faster than sales.",
               "cannot_answer": "Profit per product line."},
              {"area_id": "M2", "fit": "weak", "can_answer": "When cash ran short.",
               "cannot_answer": "How long customers take to pay."}],
    "documents_that_would_help": ["Customer ageing report"],
    "basis": "Problem statement and file list only.",
    "model_self_report": "Claude Opus 5.5", "canaries_seen": [],
}


def _all_schema_files() -> list[Path]:
    """The AI submission schemas (04 §6.7) and the recipe grammar. schemas/extraction.v1.json predates this lint
    and does not pass it yet (an integer `minor_per_major`, objects open to unknown keys): PROGRESS.md D20."""
    return sorted([*(SCHEMAS / "ai").rglob("*.json"), SCHEMAS / "recipe.v1.json"])


def _walk(node, key=None, parent_key=None):
    """Yield (key, node, parent_key) for every sub-schema."""
    if isinstance(node, dict):
        yield key, node, parent_key
        for k, v in node.items():
            if k in ("properties", "patternProperties", "$defs"):
                for name, sub in v.items():
                    yield from _walk(sub, name, key)
            elif k in ("items", "additionalProperties", "not", "if", "then", "else", "propertyNames"):
                yield from _walk(v, key if k == "items" else k, key)
            elif k in ("oneOf", "anyOf", "allOf", "prefixItems"):
                for sub in v:
                    yield from _walk(sub, key, parent_key)


# --- lint rules (CLAUDE.md §9.2 item 97) ---------------------------------------------------------------

def test_the_two_step_schemas_exist() -> None:
    for name in ("ai/scoping.v1.json", "ai/recipe.v1.json", "recipe.v1.json", "integer_keys.json"):
        assert (SCHEMAS / name).exists(), name


@pytest.mark.parametrize("path", _all_schema_files(), ids=lambda p: p.relative_to(SCHEMAS).as_posix())
def test_no_number_type_and_integers_only_on_structural_keys(path: Path) -> None:
    schema = json.loads(path.read_text(encoding="utf-8"))
    for key, node, _ in _walk(schema):
        types = node.get("type")
        types = types if isinstance(types, list) else [types]
        assert "number" not in types, f"{path.name}: `number` type at {key}"
        if "integer" in types:
            assert key in INTEGER_KEYS, f"{path.name}: integer on {key!r}, not in schemas/integer_keys.json"
            assert node.get("minimum", -1) >= 0, f"{path.name}: integer {key!r} needs minimum >= 0"


@pytest.mark.parametrize("path", _all_schema_files(), ids=lambda p: p.relative_to(SCHEMAS).as_posix())
def test_every_object_refuses_unknown_keys(path: Path) -> None:
    schema = json.loads(path.read_text(encoding="utf-8"))
    for key, node, _ in _walk(schema):
        if node.get("type") == "object" and "properties" in node:
            assert node.get("additionalProperties") is False, f"{path.name}: {key} allows unknown keys"


@pytest.mark.parametrize("name", ["ai/scoping.v1", "ai/recipe.v1"])
def test_every_ai_schema_has_the_common_fields(name: str) -> None:
    schema = bundled(name)
    for field in ("model_self_report", "canaries_seen", "basis", "notes"):
        assert field in schema["properties"], field
    for field in ("model_self_report", "canaries_seen", "basis"):
        assert field in schema["required"], field
    assert schema["properties"]["notes"]["properties"]["injection_suspect"]["enum"] == ["yes", "no"]


# --- scoping.v1 ----------------------------------------------------------------------------------------

def test_a_good_scope_validates() -> None:
    assert validate("ai/scoping.v1", SCOPE) == []


@pytest.mark.parametrize("change", [
    lambda s: s.update(areas=[]),                                                       # at least 1
    lambda s: s.update(areas=s["areas"] * 2),                                           # at most 3
    lambda s: s["areas"][0].update(area_id="M14"),                                      # fixed list only
    lambda s: s["areas"][0].update(fit="medium"),
    lambda s: s["areas"][0].update(score=7),                                            # no scores
    lambda s: s.update(confidence="0.8"),                                               # unknown key
    lambda s: s.pop("canaries_seen"),
    lambda s: s.update(basis="line one\nline two"),                                     # one line
], ids=["no-areas", "four-areas", "M14", "fit-medium", "score", "unknown-key", "no-canaries", "two-line-basis"])
def test_bad_scopes_are_refused(change) -> None:
    bad = copy.deepcopy(SCOPE)
    change(bad)
    assert validate("ai/scoping.v1", bad)


# --- recipe.v1 -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("recipe", [TALLY, CSV], ids=["tally", "csv"])
def test_worked_examples_validate_and_pass_the_code_checks(recipe: dict) -> None:
    assert validate("recipe.v1", recipe) == []
    assert check_recipe(recipe) == []


def test_recipe_submission_wraps_the_grammar() -> None:
    payload = {"recipe": TALLY, "basis": "Header row and totals on page one.",
               "model_self_report": "Claude Opus 5.5", "canaries_seen": []}
    assert validate("ai/recipe.v1", payload) == []
    payload["recipe"] = {**TALLY, "unknown": True}
    assert validate("ai/recipe.v1", payload)


@pytest.mark.parametrize("change", [
    lambda r: r.pop("scale"),                                             # a guessed scale is the 1,000x error
    lambda r: r.pop("sign"),
    lambda r: r.update(regions=[]),
    lambda r: r.update(version=0),
    lambda r: r.update(format="numbers"),
    lambda r: r.update(text={"delimiter": ","}),                          # text block only for csv / txt_fixed
    lambda r: r.update(confirmed_by="someone"),                           # set by the server, never by the AI
    lambda r: r["row_classes"][0]["when"].update(description_regex=12),
    lambda r: r["row_classes"].insert(0, {"class": "record", "when": {"field": "debit", "op": "eq", "value": 100}}),
    lambda r: r["scale"].update(default="hundreds"),
    lambda r: r["skip"][0].update(reason="looked odd"),
], ids=["no-scale", "no-sign", "no-regions", "version-0", "format", "text-on-pdf", "confirmed_by",
        "regex-not-string", "number-literal", "scale-word", "skip-reason"])
def test_bad_recipes_fail_the_schema(change) -> None:
    bad = copy.deepcopy(TALLY)
    change(bad)
    assert validate("recipe.v1", bad)


@pytest.mark.parametrize("change, expect", [
    (lambda r: r["row_classes"].pop(), "last row class"),
    (lambda r: r["row_classes"][0]["when"].update(description_regex="(a)\\1"), "back-reference"),
    (lambda r: r["row_classes"][0]["when"].update(description_regex="(unclosed"), "regex"),
    (lambda r: r["row_classes"][0]["when"].update(description_regex="a" * 301), "300"),
    (lambda r: r["columns"].update(amount_banana={"col": "G"}), "amount_banana"),
    (lambda r: r["controls"].update(page_total={"label_regex": "^Page"}), "page_total"),
    (lambda r: r.update(regions=r["regions"] * 2), "region id"),
], ids=["last-not-default", "backref", "bad-regex", "long-regex", "unknown-field", "unknown-control", "dup-region"])
def test_code_checks_catch_what_the_schema_cannot(change, expect: str) -> None:
    bad = copy.deepcopy(TALLY)
    change(bad)
    problems = check_recipe(bad)
    assert any(expect in p for p in problems), problems


def test_chars_columns_only_for_fixed_width_text() -> None:
    bad = copy.deepcopy(CSV)
    bad["columns"]["date"] = {"col": {"chars": "1-10"}}
    assert any("chars" in p for p in check_recipe(bad))


# --- what the brief shows is what the server enforces ---------------------------------------------------

def test_bundled_recipe_schema_is_self_contained() -> None:
    text = json.dumps(bundled("ai/recipe.v1"))
    assert '"$ref": "urn:' not in text                 # every reference resolved inside the one document
    assert '"format_fingerprint"' in text


@pytest.mark.parametrize("prompt_id, schema_id, field", [("scope", "scoping", "problem_sentence"),
                                                         ("recipe", "recipe", "format_fingerprint")])
def test_briefs_now_carry_the_exact_contract(prompt_id: str, schema_id: str, field: str) -> None:
    from services.mcp.briefs import render_brief

    served = render_brief(prompt_id=prompt_id, prompt_version="v1", schema_id=schema_id, schema_version="v1",
                          job_id="J-test", file_id=None)
    assert served["output_contract"]["status"] == "schema"
    assert "## Exact output contract" in served["brief"] and f'"{field}"' in served["brief"]
    assert '"$ref": "urn:' not in served["brief"]
    assert len(served["brief"]) // 4 <= 20_000


def test_area_list_matches_the_scoping_enum() -> None:
    from services.orchestrator.areas import AREAS

    enum = bundled("ai/scoping.v1")["properties"]["areas"]["items"]["properties"]["area_id"]["enum"]
    assert [a[0] for a in AREAS] == enum


def test_the_extension_region_keys_are_the_ones_the_reader_accepts() -> None:
    """recipe_extensions.regions lists its keys and refuses others (the rule above); they must stay the keys the
    grammar accepts, so the schema never refuses a region setting the reader runs, nor allows one it refuses."""
    from pg.recipes.grammar import REGION_EXTENSION_KEYS
    ai = json.loads((SCHEMAS / "ai" / "recipe.v1.json").read_text(encoding="utf-8"))
    listed = set(ai["properties"]["recipe_extensions"]["properties"]["regions"]["items"]["properties"])
    core = set(bundled("recipe.v1")["$defs"]["region"]["properties"])
    assert listed == core | REGION_EXTENSION_KEYS
