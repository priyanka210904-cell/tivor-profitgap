"""Task E1: what claims cite, direction and comparison words, section-9 targets (04 §6.8 rule 1, §14.3, §14.4 first
bullet, §17.1 section 9; reasons from registry/writer_rules.yaml, the Q-B3-1..3 defaults, owner can change).
Synthetic job of tests/render/render_world.py only.
"""

from __future__ import annotations

import pytest

import pg.render as R
from pg.render import lints as L
from pg.render.problems import REASONS
from tests.render import render_world as rw

SCOPE = L.CiteScope(finding_ids=frozenset({"F1"}), withdrawn_ids=frozenset({"F2"}),
                    fact_codes=frozenset({"F-0042"}),
                    finding_cites={"F1": ("m:revenue_invoiced@FY2024", "m:revenue_invoiced@FY2025")})
CITE = L.writer_rules()["reasons"]["claim_cite"]
DIRECTION = L.writer_rules()["reasons"]["direction"]
TARGET = L.writer_rules()["reasons"]["section9_target"]


def _sub(md: str, claims=(), actions=(), sid="s3"):
    return {"section_id": sid, "markdown_with_placeholders": md, "claims": list(claims), "actions": list(actions)}


def _claim(n: int, cites, tag="DERIVED", cid="c1"):
    return {"claim_id": cid, "sentence_ref": f"markdown_with_placeholders:{n}", "cites": list(cites), "tag": tag}


def _problems(sub, scope=SCOPE, sid=None):
    sid = sid or sub["section_id"]
    return R.check_submission(sub, rw.ctx(sid, "ai"), carried={}, cite_scope=scope)


def _kinds(problems):
    return {(p.reason, p.kind) for p in problems}


# --------------------------------------------------------------------------- the registry (one configurable place)

def test_writer_rules_reasons_are_in_the_closed_list():
    rules = L.writer_rules()
    assert set(rules["reasons"]) == {"claim_cite", "direction", "section9_target", "account_number",   # S-5: Task C
                                     "party_alias_missing",                                           # Task C3
                                     "owner_formula", "target_action",                                # Task E2
                                     "unknown_id", "part8_name"}                                      # 2026-11-23
    assert set(rules["reasons"].values()) <= REASONS
    assert rules["status"] == "approved"                       # owner, 2026-11-23 (B6)


def test_reason_is_read_from_the_registry(monkeypatch):
    rules = L.writer_rules()
    changed = dict(rules, reasons=dict(rules["reasons"], claim_cite="SCHEMA"))
    monkeypatch.setattr(L, "writer_rules", lambda: changed)
    probs = _problems(_sub("## Prices\n\nPrices for the largest customer group were set below cost.\n",
                           [_claim(2, ["F9"])]))
    assert ("SCHEMA", "cite_unknown") in _kinds(probs)


# --------------------------------------------------------------------------- cites: findings, metrics, facts

MD = "## Prices\n\nPrices for the largest customer group were set below cost.\n"


def test_served_finding_cite_passes():
    assert _problems(_sub(MD, [_claim(2, ["F1"])])) == []


def test_unknown_finding_cite_is_refused():
    assert (CITE, "cite_unknown") in _kinds(_problems(_sub(MD, [_claim(2, ["F9"])])))


def test_withdrawn_finding_cite_is_refused():
    assert (CITE, "cite_withdrawn") in _kinds(_problems(_sub(MD, [_claim(2, ["F2"])])))


def _finding(*cites):
    from dataclasses import replace

    return replace(SCOPE, finding_cites={"F1": cites})


def _lost_ref():
    """A figure the made-up job could not measure."""
    return next(f"m:{m['id']}@{m['period']}" for m in rw.ctx("s3", "ai").job.model["metrics"]
                if m["status"] == "not_measurable")


def test_a_finding_whose_own_figure_is_not_measurable_is_refused():                # Q-E1-1, owner 2026-11-25
    sub = _sub(MD, [_claim(2, ["F1"])])
    kind = (CITE, "cite_finding_not_measurable")
    assert kind in _kinds(_problems(sub, _finding(_lost_ref())))
    assert kind in _kinds(_problems(sub, _finding("m:revenue_invoiced@FY2025", _lost_ref())))
    assert kind not in _kinds(_problems(sub, _finding("m:revenue_invoiced@FY2025")))
    assert kind not in _kinds(_problems(sub, _finding(_lost_ref(), "nr:payroll_register")))   # it says what is missing


def test_unknown_metric_cite_is_refused():
    assert (CITE, "cite_unknown") in _kinds(_problems(_sub(MD, [_claim(2, ["m:no_such_metric@FY2025"])])))


def test_metric_period_not_in_the_model_is_refused():
    assert (CITE, "cite_unknown") in _kinds(_problems(_sub(MD, [_claim(2, ["m:pl_net_result@FY2024"])])))


def test_not_measurable_metric_cite_is_refused():
    probs = _problems(_sub(MD, [_claim(2, ["m:rm_pct_of_sales@FY2025"])]))
    assert (CITE, "cite_not_measurable") in _kinds(probs)


def test_bare_metric_cite_without_prefix_is_checked_too():
    assert (CITE, "cite_not_measurable") in _kinds(_problems(_sub(MD, [_claim(2, ["rm_pct_of_sales@FY2025"])])))
    assert _problems(_sub(MD, [_claim(2, ["days_receivable@FY2025"])])) == []


def test_metric_leaf_without_period_needs_one_measurable_period():
    assert _problems(_sub(MD, [_claim(2, ["m:days_receivable"])])) == []
    assert (CITE, "cite_not_measurable") in _kinds(_problems(_sub(MD, [_claim(2, ["m:rm_pct_of_sales"])])))


def test_active_fact_cite_passes_and_other_fact_is_refused():
    assert _problems(_sub(MD, [_claim(2, ["f:F-0042"], tag="ASSUMPTION")])) == []
    assert (CITE, "cite_fact_not_active") in _kinds(_problems(_sub(MD, [_claim(2, ["f:F-0099"])])))


def test_without_a_scope_finding_and_fact_cites_are_not_judged_but_metrics_are():
    assert _problems(_sub(MD, [_claim(2, ["F9", "f:F-0099"])]), scope=None) == []
    assert (CITE, "cite_not_measurable") in _kinds(_problems(_sub(MD, [_claim(2, ["m:rm_pct_of_sales@FY2025"])]),
                                                             scope=None))


def test_action_proof_ref_not_measurable_is_refused():
    md = ("## The plan\n\n- Owner: chase every invoice past its due date.\n- {{block:target_and_date:A1}}\n"
          "- Why: days to get paid stood at {{m:days_receivable@FY2025}}, which ties up cash.\n"
          "- Against this: some customers may have agreed longer terms by phone.\n"
          "- What would change this: a list of the agreed terms for each customer.\n")
    action = {"action_id": "A1", "rec_id": "R-1", "sentence_ref": "markdown_with_placeholders:2",
              "why_sentence_ref": "markdown_with_placeholders:4", "proof_refs": ["rm_pct_of_sales@FY2025"],
              "strength": "moderate", "counter_evidence_sentence_ref": "markdown_with_placeholders:5",
              "would_change_sentence_ref": "markdown_with_placeholders:6", "order": "1"}
    probs = R.check_submission(_sub(md, [_claim(4, ["m:days_receivable@FY2025"])], [action], sid="s1"),
                               rw.ctx("s1", "ai"), carried={}, cite_scope=SCOPE)
    assert (CITE, "proof_not_measurable") in _kinds(probs)


def test_finding_refs_refuses_unknown_and_withdrawn_ids_instead_of_dropping_them():
    from pg.core.errors import TivorError
    from pg.render.load import finding_refs

    class W:
        findings = [{"finding_id": "F1", "cites": ["m:revenue_invoiced@FY2025"]}]
        withdrawn_finding_ids = {"F2"}
        job = rw.job()

        def finding_ids(self):
            return {"F1"}

    assert finding_refs(W(), [{"cites": ["F1"]}]) == ["F1"]
    for bad in ("F9", "F2"):
        with pytest.raises(TivorError) as err:
            finding_refs(W(), [{"cites": [bad]}])
        assert err.value.reason == CITE


# --------------------------------------------------------------------------- direction and comparison words

def _dir(md, cites, scope=SCOPE):
    return _problems(_sub("## Money\n\n" + md + "\n", [_claim(2, cites)]), scope)


def test_rose_with_rising_numbers_passes():
    assert _dir("Sales invoiced rose from {{m:revenue_invoiced@FY2024}} to {{m:revenue_invoiced@FY2025}}.",
                ["m:revenue_invoiced@FY2024", "m:revenue_invoiced@FY2025"]) == []


def test_fell_with_rising_numbers_is_refused():
    probs = _dir("Sales invoiced fell from {{m:revenue_invoiced@FY2024}} to {{m:revenue_invoiced@FY2025}}.",
                 ["m:revenue_invoiced@FY2024", "m:revenue_invoiced@FY2025"])
    assert (DIRECTION, "direction_contradicts") in _kinds(probs)


def test_direction_is_judged_by_period_order_not_text_order():
    probs = _dir("Sales invoiced fell to {{m:revenue_invoiced@FY2025}} from {{m:revenue_invoiced@FY2024}}.",
                 ["m:revenue_invoiced@FY2025", "m:revenue_invoiced@FY2024"])
    assert (DIRECTION, "direction_contradicts") in _kinds(probs)


def test_comparison_word_with_no_cites_is_refused():
    probs = _dir("Sales invoiced reached a record high.", [])
    assert (DIRECTION, "direction_unproven") in _kinds(probs)


def test_first_ever_needs_a_proving_metric():
    assert (DIRECTION, "direction_unproven") in _kinds(_dir("This was the first-ever loss.", []))
    assert _dir("This was the first-ever loss.", ["m:pl_net_result@FY2025"]) == []


def test_direction_with_a_single_figure_is_unproven():
    probs = _dir("Sales invoiced rose to {{m:revenue_invoiced@FY2025}}.", ["m:revenue_invoiced@FY2025"])
    assert (DIRECTION, "direction_unproven") in _kinds(probs)


def test_direction_proved_through_a_cited_finding():
    assert _dir("Sales invoiced rose.", ["F1"]) == []
    assert (DIRECTION, "direction_contradicts") in _kinds(_dir("Sales invoiced fell.", ["F1"]))


def test_more_than_compares_the_first_figure_with_the_second():
    ok = _dir("Sales invoiced in the fourth quarter was more than in the third quarter: "
              "{{m:revenue_invoiced@FY2025Q4}} against {{m:revenue_invoiced@FY2025Q3}}.",
              ["m:revenue_invoiced@FY2025Q4", "m:revenue_invoiced@FY2025Q3"])
    assert ok == []
    bad = _dir("Sales invoiced in the third quarter was more than in the fourth quarter: "
               "{{m:revenue_invoiced@FY2025Q3}} against {{m:revenue_invoiced@FY2025Q4}}.",
               ["m:revenue_invoiced@FY2025Q3", "m:revenue_invoiced@FY2025Q4"])
    assert (DIRECTION, "direction_contradicts") in _kinds(bad)


def test_highest_needs_the_latest_cited_period_to_be_the_highest():
    assert _dir("Sales invoiced was the highest in {{m:revenue_invoiced@FY2025Q4}}.",
                ["m:revenue_invoiced@FY2025Q3", "m:revenue_invoiced@FY2025Q4"]) == []
    bad = _dir("Sales invoiced was the lowest in {{m:revenue_invoiced@FY2025Q4}}.",
               ["m:revenue_invoiced@FY2025Q3", "m:revenue_invoiced@FY2025Q4"])
    assert (DIRECTION, "direction_contradicts") in _kinds(bad)


def test_record_as_a_noun_is_not_a_comparison_word():
    assert _problems(_sub("## Money\n\nWe kept a record of every payment.\n")) == []


# --------------------------------------------------------------------------- section-9 targets

def test_section9_target_from_a_plain_metric_is_refused():
    md = ("## The roadmap\n\nThe owner chases every invoice, with a target of {{m:days_receivable@FY2025}} for days "
          "to get paid by {{tg:T-07.by}}.\n")
    probs = _problems(_sub(md, [_claim(2, ["m:days_receivable@FY2025"])], sid="s9"))
    assert (TARGET, "target_not_from_code") in _kinds(probs)


def test_section9_target_from_code_passes():
    md = ("## The roadmap\n\nThe owner chases every invoice, with a target of {{tg:T-07.to}} for days to get paid "
          "by {{tg:T-07.by}}.\n")
    assert not [p for p in _problems(_sub(md, [_claim(2, [], tag="ASSUMPTION")], sid="s9"))
                if p.kind == "target_not_from_code"]


def test_target_rule_applies_only_to_its_sections():
    md = ("## Money\n\nThe owner chases every invoice, with a target of {{m:days_receivable@FY2025}} for days to "
          "get paid.\n")
    assert not [p for p in _problems(_sub(md, [_claim(2, ["m:days_receivable@FY2025"])], sid="s5"))
                if p.kind == "target_not_from_code"]


# =========================================================================== Task E1b
# Absence claims (04 §12.3, SCHEMAS §11.5 cite forms), t:/x: cites, period kinds, number words.

ABS = L.CiteScope(finding_ids=frozenset({"F1"}), not_received=frozenset({"payroll_register"}),
                  record_schema={"bank_statement": ["amount", "balance", "date", "description"]})
ABS_MD = "## People\n\nThe files cannot show what each person was paid.\n"


def test_absence_claim_citing_an_item_not_received_passes():
    assert _problems(_sub(ABS_MD, [_claim(2, ["nr:payroll_register"], tag="VERIFIED")]), scope=ABS) == []


def test_absence_claim_citing_a_received_item_is_refused():
    probs = _problems(_sub(ABS_MD, [_claim(2, ["nr:bank_statement"], tag="VERIFIED")]), scope=ABS)
    assert ("ABSENCE_CLAIM_FALSE", "absence_received") in _kinds(probs)


def test_absence_claim_citing_a_field_the_schema_carries_is_refused():
    probs = _problems(_sub(ABS_MD, [_claim(2, ["schema:bank_statement.balance"], tag="VERIFIED")]), scope=ABS)
    assert ("ABSENCE_CLAIM_FALSE", "absence_field_present") in _kinds(probs)


def test_absence_claim_citing_a_field_the_schema_lacks_passes():
    assert _problems(_sub(ABS_MD, [_claim(2, ["schema:bank_statement.check_number"], tag="VERIFIED")]),
                     scope=ABS) == []


def test_absence_claim_without_an_absence_cite_is_refused():
    probs = _problems(_sub(ABS_MD, [_claim(2, ["F1"], tag="VERIFIED")]), scope=ABS)
    assert ("ABSENCE_CLAIM_FALSE", "absence_uncited") in _kinds(probs)


def test_table_and_check_cites_must_exist_in_the_model():
    assert _problems(_sub(MD, [_claim(2, ["t:top_customers@FY2025"])])) == []
    assert _problems(_sub(MD, [_claim(2, ["x:X-06@FY2025"])])) == []
    assert (CITE, "cite_unknown") in _kinds(_problems(_sub(MD, [_claim(2, ["t:top_customers@FY2024"])])))
    assert (CITE, "cite_unknown") in _kinds(_problems(_sub(MD, [_claim(2, ["t:no_such_table@FY2025"])])))
    assert (CITE, "cite_unknown") in _kinds(_problems(_sub(MD, [_claim(2, ["x:X-99@FY2025"])])))


def test_rose_compares_only_periods_of_the_same_kind():
    # a year against a quarter of the same metric is not a direction code can check
    probs = _dir("Sales invoiced rose from {{m:revenue_invoiced@FY2025Q4}} to {{m:revenue_invoiced@FY2025}}.",
                 ["m:revenue_invoiced@FY2025Q4", "m:revenue_invoiced@FY2025"])
    assert (DIRECTION, "direction_mixed_periods") in _kinds(probs)
    # two quarters are
    assert _dir("Sales invoiced rose from {{m:revenue_invoiced@FY2025Q3}} to {{m:revenue_invoiced@FY2025Q4}}.",
                ["m:revenue_invoiced@FY2025Q3", "m:revenue_invoiced@FY2025Q4"]) == []


def test_equal_values_count_as_a_mismatch_by_default(monkeypatch):
    rules = L.writer_rules()
    assert rules["equal_values"] == "mismatch"
    model = rw.us_model()
    for row in model["metrics"]:
        if row["id"] == "revenue_invoiced" and row["period"] == "FY2025Q4":
            row["value"] = "455000.000000"                      # same as FY2025Q3
    sub = _sub("## Money\n\nSales invoiced rose from {{m:revenue_invoiced@FY2025Q3}} to "
               "{{m:revenue_invoiced@FY2025Q4}}.\n",
               [_claim(2, ["m:revenue_invoiced@FY2025Q3", "m:revenue_invoiced@FY2025Q4"])])
    probs = R.check_submission(sub, rw.ctx("s3", "ai", model=model), carried={}, cite_scope=SCOPE)
    assert (DIRECTION, "direction_contradicts") in _kinds(probs)


def test_number_words_are_not_direction_words():
    """doubled / halved / tripled are number words (04 §14.3 step 4): refused by the numeral scan, never passed by
    the direction rule."""
    words = {w for ws in L.writer_rules()["direction_words"].values() for w in ws}
    assert not words & {"doubled", "halved", "tripled", "double", "half", "twice"}
    probs = _dir("Sales invoiced doubled from {{m:revenue_invoiced@FY2024}} to {{m:revenue_invoiced@FY2025}}.",
                 ["m:revenue_invoiced@FY2024", "m:revenue_invoiced@FY2025"])
    assert ("NUMERAL_SCAN", "number_word") in _kinds(probs)


def test_target_figure_before_the_word_is_refused():
    md = "## The roadmap\n\n{{m:days_receivable@FY2025}} is the target for days to get paid by {{tg:T-07.by}}.\n"
    probs = _problems(_sub(md, [_claim(2, ["m:days_receivable@FY2025"])], sid="s9"))
    assert (TARGET, "target_not_from_code") in _kinds(probs)


def test_target_with_two_figures_judges_the_one_nearest_the_word():
    ok = ("## The roadmap\n\nDays to get paid stand at {{m:days_receivable@FY2025}}, against a target of "
          "{{tg:T-07.to}} by {{tg:T-07.by}}.\n")
    assert not [p for p in _problems(_sub(ok, [_claim(2, ["m:days_receivable@FY2025"])], sid="s9"))
                if p.kind == "target_not_from_code"]


def test_target_as_a_verb_without_a_figure_passes():
    md = "## The roadmap\n\nThe owner will target the slowest payers first.\n"
    assert not [p for p in _problems(_sub(md, sid="s9")) if p.kind == "target_not_from_code"]


@pytest.mark.xfail(strict=True, reason="KNOWN FALSE ALARM: \"target\" used as a verb next to a plain figure is refused "
                   "as a section-9 target (the rule matches the word, not its sense); owner question Q-E1b-3")
def test_target_as_a_verb_next_to_a_figure_passes():
    md = ("## The roadmap\n\nThe owner will target customers who take longer than {{m:days_receivable@FY2025}} "
          "to pay.\n")
    assert not [p for p in _problems(_sub(md, [_claim(2, ["m:days_receivable@FY2025"])], sid="s9"))
                if p.kind == "target_not_from_code"]


# =========================================================================== Task E1c

def test_rose_is_judged_in_the_order_the_sentence_names_the_periods():
    """From → to as written: "rose from ‹FY2025› to ‹FY2024›" contradicts the numbers (FY2025 is the higher)."""
    probs = _dir("Sales invoiced rose from {{m:revenue_invoiced@FY2025}} to {{m:revenue_invoiced@FY2024}}.",
                 ["m:revenue_invoiced@FY2025", "m:revenue_invoiced@FY2024"])
    assert (DIRECTION, "direction_contradicts") in _kinds(probs)
    assert _dir("Sales invoiced fell from {{m:revenue_invoiced@FY2025Q4}} to {{m:revenue_invoiced@FY2025Q3}}.",
                ["m:revenue_invoiced@FY2025Q4", "m:revenue_invoiced@FY2025Q3"]) == []


@pytest.mark.parametrize("word", ["jumped", "surged", "peak", "best ever", "all-time high", "slumped", "worst ever"])
def test_the_approved_draft_direction_words_are_checked(word):
    """Task E1c's draft words, approved by the owner on 2026-11-23 (PROGRESS §6.5): in their groups, no longer
    pending."""
    rules = L.writer_rules()
    assert word in {w for ws in rules["direction_words"].values() for w in ws}
    assert "pending_owner_approval" not in rules
    probs = _problems(_sub(f"## Sales\n\nThe {word} came this year for repeat customers.\n"))
    assert (DIRECTION, "direction_unproven") in _kinds(probs)


S12_SID = "sol_cash"


def _part8(token):
    md = "## Next step\n\n{{block:" + token + "}}\n"
    return R.check_submission(_sub(md, sid=f"s12_{S12_SID}"), rw.ctx(f"s12_{S12_SID}", "ai"), carried={},
                              cite_scope=SCOPE)


def test_part8_block_uses_the_one_registered_name():
    rules = L.writer_rules()["part8_block"]
    assert rules["use"] == "request_quote"                   # owner 2026-11-23 (D152): renamed from talk_to_us
    assert set(rules["names"]) == {"talk_to_us", "request_quote"}
    assert ("SCHEMA", "part8_name") in _kinds(_part8("talk_to_us"))      # the old name is refused with a reason
    assert ("SCHEMA", "part8_name") not in _kinds(_part8("request_quote"))


def test_unknown_id_and_part8_name_go_back_with_a_closed_reason_and_their_name_as_detail(monkeypatch):
    """02 §19.4: the envelope's reason is a closed code set in registry/writer_rules.yaml; the rule's own name travels
    in details.problems[].kind (owner check of 2026-11-23)."""
    from pg.render.problems import REASONS
    from pg.render.submit import refusal

    reasons = L.writer_rules()["reasons"]
    assert reasons["unknown_id"] in REASONS and reasons["part8_name"] in REASONS
    problems = _part8("talk_to_us") + list(R.fill_section("{{src:Sheet9!Z1}}", rw.ctx("s1", "ai")).problems)
    err = refusal(problems)
    assert err.reason in REASONS and err.reason not in ("unknown_id", "part8_name")
    assert {p["kind"] for p in err.details["problems"]} >= {"unknown_id", "part8_name"}
    assert all(p["reason"] in REASONS for p in err.details["problems"])
    # the registry is the one place the mapping is set: change it there and the reason follows
    changed = dict(L.writer_rules(), reasons=dict(reasons, unknown_id="EVIDENCE_UNCONFIRMED"))
    monkeypatch.setattr(L, "writer_rules", lambda: changed)
    got = R.fill_section("{{src:Sheet9!Z1}}", rw.ctx("s1", "ai")).problems
    assert [(p.reason, p.kind) for p in got] == [("EVIDENCE_UNCONFIRMED", "unknown_id")]


def test_part8_name_follows_the_registry_setting(monkeypatch):
    rules = L.writer_rules()
    changed = dict(rules, part8_block=dict(rules["part8_block"], use="talk_to_us"))
    monkeypatch.setattr(L, "writer_rules", lambda: changed)
    import pg.render.placeholders as PH
    monkeypatch.setattr(PH, "part8_block", lambda: changed["part8_block"])
    assert ("SCHEMA", "part8_name") in _kinds(_part8("request_quote"))
    assert ("SCHEMA", "part8_name") not in _kinds(_part8("talk_to_us"))


def test_the_approved_playbook_rule_files_no_longer_stop_real_jobs():
    """B6 (owner, 2026-11-23, PROGRESS §6.5: approved as drafted): writer_rules.yaml and final_checks.yaml are
    approved, so the production preflight (CLAUDE.md §9.2 item 101, `jobs.check_paperwork`) no longer lists them."""
    from pg.render.crosscheck import r096
    from services.api.routes.jobs import draft_registries

    assert L.writer_rules()["status"] == "approved" and r096.rules()["status"] == "approved"
    drafts = draft_registries()
    assert "registry/writer_rules.yaml" not in drafts and "registry/final_checks.yaml" not in drafts


def test_copy_yaml_is_approved_with_no_key_waiting_for_the_owner():
    """The owner approved `proof_place_signoff`'s wording on 2026-11-24: copy.yaml no longer stops real jobs."""
    from pg.core.registry import load_yaml
    from services.api.routes.jobs import draft_registries

    copy = load_yaml("copy.yaml")
    assert copy["playbook_copy_status"] == "approved" and not copy["pending_owner_approval"]
    assert "registry/copy.yaml" not in draft_registries()


def test_a_key_listed_as_pending_would_still_stop_real_jobs():
    from services.api.routes.jobs import _pending

    assert _pending({"keys": ["some_new_key"]}) and not _pending({}) and not _pending({"keys": []})


def test_at_6_7_first_ever_profitable_quarter_without_evidence_is_refused():          # 08 AT-6.7, R-101
    md = "This was the first-ever profitable quarter."
    assert (DIRECTION, "direction_unproven") in _kinds(_dir(md, []))


def test_at_6_7_the_same_claim_written_as_a_heading_is_refused():          # 08 AT-6.7; owner answer W2-Q1 2026-11-26
    sub = _sub("## Money\n\n### The first-ever profitable quarter\n\nSales were steady.\n")
    assert (DIRECTION, "direction_unproven") in _kinds(_problems(sub, SCOPE))
    sub = _sub("## Money\n\n### Sales fell\n\nSales were steady.\n")
    assert (DIRECTION, "direction_unproven") in _kinds(_problems(sub, SCOPE))


def test_a_heading_with_its_proving_figures_passes():
    sub = _sub("## Money\n\n### Sales rose from {{m:revenue_invoiced@FY2024}} to {{m:revenue_invoiced@FY2025}}\n\n"
               "Sales were steady.\n")
    assert not [p for p in _problems(sub, SCOPE) if p.reason == DIRECTION]


def test_d184_a_direction_said_to_be_unknown_is_not_a_claim():
    """J-2026-41D95A 2026-12-08: "Whether profit fell is not known …" states no direction, so nothing to prove."""
    assert _dir("Whether profit fell is not known until a profit and loss statement is shared.", []) == []
    assert _dir("Whether sales rose cannot be shown from bank records.", []) == []
    assert (DIRECTION, "direction_unproven") in _kinds(_dir("Profit fell, and why is not known.", []))
