"""A reader's honest "cannot extract" answer passes the extraction schema, so its reason reaches the person (04 §6.1:
"cannot_extract: empty records and controls, plus a flag saying why"). Before, the schema refused its null doc_type
and step 4 showed "reader failed 3 times" instead of the reason (found 2026-10-31 on a layout with no recipe)."""

import json
from pathlib import Path

import jsonschema
import pytest

from pg.recipes.reader_interpret import cannot_extract

ROOT = Path(__file__).resolve().parents[3]
SCHEMA = json.loads((ROOT / "schemas" / "extraction.v1.json").read_text(encoding="utf-8"))
CTX = {"job_id": "J", "file_id": "F1", "file_sha256": "0" * 64, "doc": "register.xlsx", "format": "xlsx",
       "currency": "INR", "locale": {"country": "IN", "decimal": ".", "grouping": "2-2-3", "date_order": "DMY",
                                     "fy_start": "04-01"}}


def test_a_cannot_extract_answer_with_no_recipe_is_valid_and_keeps_its_reason():
    env = cannot_extract(CTX, "A", "no recipe for this layout yet (step 3)", "test@1")
    jsonschema.validate(env, SCHEMA)
    assert env["doc_type"] is None and env["flags"][0]["detail"] == "no recipe for this layout yet (step 3)"


def test_an_extracted_reading_must_still_name_its_document_type():
    env = cannot_extract(CTX, "A", "x", "test@1")
    env["status"] = "extracted"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(env, SCHEMA)
