"""The questions page's decision card (04 §3.18): at step 7 the person can sort the card's names themselves, so
`label_by_hand` is offered there; at step 1 the "what is this file" card gives the label and at step 3 the
reading-plan card maps the columns, so those choices stay off this card."""

from types import SimpleNamespace

from services.api.routes.escalations import escalation_cards


class _Conn:
    def __init__(self, rows):
        self._rows = rows

    def execute(self, sql, params=None):           # the cards, then each card's latest failed try (none here)
        return SimpleNamespace(fetchall=lambda: self._rows, fetchone=lambda: None)


OWNER = "u-owner"


def _cards(step_no, choices):
    conn = _Conn([("e-1", step_no, None, None, "retry_limit", choices, OWNER, "s-1")])
    return escalation_cards(conn, "j-1", SimpleNamespace(user_id=OWNER, roles=["analyst"]))


def test_step7_offers_sort_these_names_yourself():
    card = _cards(7, ["label_by_hand", "send_back"])[0]
    assert [c["id"] for c in card["choices"]] == ["label_by_hand", "send_back"]
    assert card["choices"][0]["label"] == "Sort these names yourself"


def test_step1_label_stays_on_the_what_is_this_file_card():
    card = _cards(1, ["send_back", "label_by_hand", "exclude_file"])[0]
    assert [c["id"] for c in card["choices"]] == ["send_back", "exclude_file"]


def test_step3_column_map_stays_on_the_reading_plan_card():
    card = _cards(3, ["send_back", "map_columns", "exclude_file", "mark_unproven"])[0]
    assert "map_columns" not in [c["id"] for c in card["choices"]]
