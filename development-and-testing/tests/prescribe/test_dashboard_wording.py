"""Dashboard wording fixes found by J-2026-41D95A's step-12b tester (2026-12-04): plan cards headed by the action,
proof items named in plain words, a proved branch's gap line not saying "not measurable", and category labels
without the team's note in brackets."""
from pg.prescribe import dashspec
from pg.render.placeholders import category_labels

PANEL = {"markdown_with_placeholders": "### The plan\n\n#### The owner shares the sales register\n\n"
                                       "- Owner: the owner.\n"}


def test_action_sentence_is_the_actions_own_heading():
    assert dashspec.action_sentence(PANEL, {"sentence_ref": "markdown_with_placeholders:2"}) == \
        "The owner shares the sales register"


def test_action_sentence_none_when_ref_points_nowhere():
    assert dashspec.action_sentence(PANEL, {"sentence_ref": "markdown_with_placeholders:99"}) is None
    assert dashspec.action_sentence(PANEL, {"sentence_ref": "nonsense"}) is None


def test_metric_proof_names_the_figure_never_the_raw_id():
    name = dashspec.metric_name("owner_draws")
    assert name and "_" not in name and "@" not in name
    assert dashspec.metric_name("no_such_metric") is None


def test_category_labels_drop_the_team_note():
    assert category_labels()["unsorted_assumed"] == "Unsorted, assumed"
    assert all("timed out" not in v for v in category_labels().values())


def test_partly_line_differs_from_not_measurable():
    assert dashspec.PARTLY != dashspec.NOT_MEASURABLE
    assert "not measurable" not in dashspec.PARTLY.lower()


def test_period_words_follow_the_display_labels():
    w = dashspec.period_words
    assert [w("FY25-26"), w("FY24-25Q3"), w("FY2025"), w("M2025-04"), w("ALL"), w("odd")] == \
        ["FY 2025-26", "Q3 FY 2024-25", "FY 2025", "Apr 2025", "All years", "odd"]


def test_voucher_prints_a_reference_never_narration():
    from pg.prescribe.chartdata import _voucher
    assert _voucher("CHQ-0042") == "CHQ-0042" and _voucher("123456") == "123456"
    assert _voucher("CT00AB2 X TO 52208386902 Y. Z K /") == ""          # words and an account number
    assert _voucher("522083869021") == "" and _voucher("/") == "" and _voucher(None) == ""


def test_panel_parts_leave_the_plan_to_the_cards_and_take_block_text_from_the_filled_panel():
    panel = {"markdown_with_placeholders": "### The bottom line\n\nCash is short.\n\n### The plan\n\n"
                                           "#### Do this\n\n- Owner: the owner.\n\n### Turnaround maths\n\n"
                                           "{{block:turnaround}}\n\nOnly if records come.\n",
             "filled": "### The bottom line\n\nCash is short.\n\n### The plan\n\n#### Do this\n\n- Owner: the owner."
                       "\n\n### Turnaround maths\n\nWe can't work it out yet.\n\nOnly if records come.\n"}
    parts = dashspec.panel_parts(panel, lambda t: [{"text": t}])
    assert [p["title"] for p in parts] == ["The bottom line", "Turnaround maths"]
    assert [b["text"][0]["text"] for b in parts[1]["blocks"]] == ["We can't work it out yet.", "Only if records come."]


class _Figs:
    by_ref = {("unsorted_out", "FY25-26"): {}, ("unsorted_out", "FY25-26Q1"): {}, ("money_in", "FY25-26"): {}}

    def ref_status(self, ref):
        return "assumption" if ref.startswith("unsorted_out") else "proved"


class _Ctx:
    figs = _Figs()


def test_an_assumption_leaves_a_sections_proof_only_when_other_proof_stays():
    from pg.prescribe.dashboard_spec import drop_assumption_proof
    spec = {"modules": [{"proof": [{"kind": "metric", "ref": "money_in@FY25-26"},
                                   {"kind": "metric", "ref": "unsorted_out@FY25-26"}]},
                        {"proof": [{"kind": "metric", "ref": "unsorted_out@FY25-26"}]}]}
    assert drop_assumption_proof(spec, _Ctx()) == ["unsorted_out@FY25-26"]
    assert spec["modules"][0]["proof"] == [{"kind": "metric", "ref": "money_in@FY25-26"}]
    assert spec["modules"][1]["proof"] == [{"kind": "metric", "ref": "unsorted_out@FY25-26"}]   # V-15 still refuses


def test_the_composer_is_told_which_full_year_figures_are_assumptions():
    from pg.prescribe.dashboard_spec import assumption_refs
    assert assumption_refs(_Ctx()) == {"unsorted_out": ["FY25-26"]}


def test_a_money_group_carries_its_own_categorys_tag_not_the_whole_sides():
    from pg.prescribe.chartdata import _group_metrics
    assert _group_metrics("related_party_out", "use") == ("related_party_out",)
    assert _group_metrics("owner_drawings", "use") == ("owner_draws",)
    assert _group_metrics("unsorted_assumed", "use") == ("bank_out_total",)      # an assumed label stays A
    assert _group_metrics("bank_charges", "use") == ("bank_in_total",)          # confirmed, no metric of its own


def test_a_proved_branch_with_a_gap_reads_in_part_on_chip_and_gap_line():
    assert dashspec.CHIP_PART_WORDS["proved"] == "Proved in part"
    assert dashspec.PARTLY.startswith("Answered only in part")


def test_the_card_does_not_repeat_target_and_date():
    assert dashspec._target_words("Target and date set by owner at review") == "set by owner at review"
    assert dashspec._target_words("Cut repeats to nil by the end of March") == "Cut repeats to nil by the end of March"


def test_chip_words_follow_the_evidence_of_the_whole_branch():
    tags = {"F01": "VERIFIED+m", "F02": "ASSUMPTION+m", "F09": "VERIFIED"}
    st = dashspec.chip_state
    whole = {"operating_spend": "proved", "power_cost": "proved"}
    holed = {"operating_spend": "proved", "payroll_cost": "not_measurable"}
    assert st({"status": "proved", "finding_ids": ["F01"]}, tags, False, whole) == ("proved", "Proved")
    assert st({"status": "proved", "finding_ids": ["F01"]}, tags, False, holed) == ("proved", "Proved in part")
    assert st({"status": "proved", "finding_ids": ["F01", "F02"]}, tags, False, whole)[1] == "Proved in part"
    assert st({"status": "cant_tell", "finding_ids": ["F01"], "missing_tpl": "x"}, tags, False, whole) ==         ("proved", "Proved in part")                               # measured, with records missing
    assert st({"status": "cant_tell", "finding_ids": ["F09"]}, tags, True, {}) ==         ("cant_tell", "Can't tell from this data")                 # nothing measured, composer said can't tell
    # a branch answered in words, every cited finding verified (what the files cannot show; try 15): Proved
    assert st({"status": "proved", "finding_ids": ["F09"]}, tags, True, {})[1] == "Proved"
    assert st({"status": "proved", "finding_ids": ["F09", "F02"]}, tags, True, {})[1] == "Proved in part"
    assert st({"status": "disproved", "finding_ids": ["F09"]}, tags, True, {})[1] == "Disproved in part"
    assert st({"status": "proved", "finding_ids": ["F01"]}, tags, True, whole)[1] == "Proved in part"   # a gap
    assert st({"status": "proved", "finding_ids": ["F01"]}, {}, False) == ("proved", "Proved")   # no tags served


def test_client_words_and_proof_names():
    """J-2026-41D95A try 15: internal words swapped for plain words; proof labels say own transfers are left out."""
    from pg.prescribe.dashspec import client_words, metric_name
    assert client_words("Why: code shows these are transfers") == "Why: our checks show these are transfers"
    assert client_words(["no code-run figure shows it", {"a": "Code shows x"}]) ==         ["no worked-out figure shows it", {"a": "Our checks show x"}]
    assert client_words("the barcode shows") == "the barcode shows"           # never inside a word
    assert metric_name("money_out") == "Money out (bank, own transfers left out)"
