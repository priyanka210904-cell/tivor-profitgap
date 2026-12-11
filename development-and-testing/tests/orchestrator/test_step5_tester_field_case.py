"""Step 5's page tester answers in test_findings.v1, whose `field` must be lower case. A multi-currency register serves
value ids such as `controls.printed_grand_total.EUR`; the answer `field: "eur"` must count for that served id, or a
tester who follows the schema could never cover it (found on a real export register, 2026-11-18)."""

from services.orchestrator.gate_step import _submission


def _payload(field: str, agrees: str = "yes") -> dict:
    return {"checklist": {}, "findings": [],
            "verifications": [{"record_id": "controls.printed_grand_total", "field": field, "agrees": agrees,
                               "printed_value_seen": "32,544"}]}


def test_a_lower_case_field_names_the_served_upper_case_id() -> None:
    sub, unseen = _submission([_payload("eur")], {}, {}, ["controls.printed_grand_total.EUR", "R-0001.amount"])
    assert [v["value_id"] for v in sub["verified"]] == ["controls.printed_grand_total.EUR"] and unseen == []


def test_cannot_see_also_keeps_the_served_id() -> None:
    _, unseen = _submission([_payload("eur", "cannot_see")], {}, {}, ["controls.printed_grand_total.EUR"])
    assert unseen == ["controls.printed_grand_total.EUR"]


def test_an_id_that_was_never_served_is_left_as_written() -> None:
    sub, _ = _submission([_payload("gbp")], {}, {}, ["controls.printed_grand_total.EUR"])
    assert [v["value_id"] for v in sub["verified"]] == ["controls.printed_grand_total.gbp"]
