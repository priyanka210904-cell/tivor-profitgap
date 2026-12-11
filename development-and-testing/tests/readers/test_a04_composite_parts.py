"""A-04 (layer a): the parts of a composite voucher (Tally "(as per details)") carry their parent's voucher number by
definition; they are one voucher, not duplicates. Found 2026-11-30: A-04 refused the answer key's own reading of the
synthetic Indian bank book (proved/F1: Payment V141 = parent R0141 + parts R0142, R0143). Owner OK 2026-11-30."""

import json
from pathlib import Path

from pg.checks.layer_a import _sequence

PROVED = Path(__file__).resolve().parents[2] / "testdata" / "sample_in" / "proved" / "F1.extraction.json"


def _rec(rid, no, parent=None, vtype="Payment"):
    return {"record_id": rid, "voucher_no": no, "voucher_type": vtype, "parent_record_id": parent,
            "is_composite": False}


def test_the_answer_keys_composite_vouchers_are_not_duplicates():
    env = json.loads(PROVED.read_text(encoding="utf-8"))
    out = _sequence(env["records"], env["controls"])
    assert out["passed"] is True, out["evidence"]["duplicates"]


def test_a_parent_and_its_parts_count_once():
    recs = [_rec("R1", "V1"), _rec("R2", "V2"), _rec("R3", "V2", parent="R2"), _rec("R4", "V2", parent="R2"),
            _rec("R5", "V3")]
    out = _sequence(recs)
    assert out["passed"] is True and out["evidence"]["duplicates"] == {}


def test_two_vouchers_with_one_number_still_block():
    out = _sequence([_rec("R1", "V1"), _rec("R2", "V2"), _rec("R3", "V2")])
    assert out["passed"] is False and out["evidence"]["duplicates"] == {"Payment V2": ["R2", "R3"]}


def test_a_part_with_another_vouchers_number_still_blocks():
    # a part read under the wrong parent: its own number repeats a different voucher's
    recs = [_rec("R1", "V1"), _rec("R2", "V2"), _rec("R3", "V1", parent="R2")]
    out = _sequence(recs)
    assert out["passed"] is False and out["evidence"]["duplicates"] == {"Payment V1": ["R1", "R3"]}


def test_a_repeated_composite_voucher_still_blocks():
    recs = [_rec("R1", "V1"), _rec("R2", "V1", parent="R1"), _rec("R3", "V1"), _rec("R4", "V1", parent="R3")]
    out = _sequence(recs)
    assert out["passed"] is False and out["evidence"]["duplicates"] == {"Payment V1": ["R1", "R3"]}
