"""Numeral scan, 04-PIPELINE.md §14.3 (the only definition): tests U-RND-02 and U-RND-06 (06-TESTING.md) plus one
test per rule of the allow-list and exception list. Synthetic text only (CLAUDE.md §9.2 items 56, 81)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pg.render import numeral_scan as ns

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "render"
SAMPLE = (FIX / "sample_playbook.md").read_text(encoding="utf-8")
INPUTS = (FIX / "sample_inputs.txt").read_text(encoding="utf-8")
_CORPUS = json.loads((FIX / "quote_corpus.json").read_text(encoding="utf-8"))
CORPUS = _CORPUS["frozen_printed"] + _CORPUS["model_display"] + _CORPUS["client_statements"]
VIOLATIONS = json.loads((FIX / "planted_violations.json").read_text(encoding="utf-8"))["violations"]


def scan(text: str, **kw):
    kw.setdefault("inputs_text", INPUTS)
    kw.setdefault("quote_corpus", CORPUS)
    return ns.scan(text, **kw)


# --- U-RND-02 -------------------------------------------------------------------------------------------------

def test_u_rnd_02_sample_playbook_has_no_false_alarm():
    hits = scan(SAMPLE)
    assert hits == [], [h.as_dict() for h in hits]


def test_u_rnd_02_thirty_planted_violations_all_caught():
    assert len(VIOLATIONS) == 30
    missed = [v for v in VIOLATIONS if not scan(v)]
    assert missed == []


def test_u_rnd_02_violations_caught_inside_the_sample_too():
    for v in VIOLATIONS:
        hits = scan(SAMPLE + "\n" + v + "\n")
        assert hits, v
        offset = len(SAMPLE) + 1
        assert all(h.start >= offset for h in hits), (v, [h.as_dict() for h in hits])


def test_u_rnd_02_pseudonym_never_trips_the_scan():
    assert scan("Supplier AF and Customer BC were paid late; Payee QX too.") == []


# --- U-RND-06: quote corpus -----------------------------------------------------------------------------------

def test_u_rnd_06_number_from_an_earlier_ai_submission_never_passes_as_a_quote():
    analyst_text = "The supplier was paid 7300 in March."     # an earlier AI submission: NOT in the corpus
    draft = 'The ledger says "paid 7300 in March".'
    hits = scan(draft, quote_corpus=CORPUS)                  # the corpus holds no AI text
    assert any(h.token == "7300" for h in hits)
    # even if a caller wrongly mixed AI text into the inputs, a quote passes only through the corpus
    assert scan(draft, quote_corpus=[], inputs_text=analyst_text)


def test_u_rnd_06_same_phrase_from_a_frozen_record_passes():
    draft = 'The ledger line reads "Advance paid 4500 on account".'
    assert scan(draft) == []


def test_quote_must_be_copied_byte_for_byte():
    assert scan('The ledger line reads "Advance paid 4,500 on account".')     # one comma changes it
    assert scan('The total was "1,204.50".')                                   # a bare number must be a whole entry


def test_quote_may_be_a_word_aligned_part_of_a_client_statement():
    assert scan("The owner said “the two biggest buyers to a cheaper mill” left.") == []


# --- hit structure ---------------------------------------------------------------------------------------------

def test_hits_say_what_and_where():
    hits = scan("All good here.\nRevenue fell 12% and doubled.")
    assert [(h.rule, h.token, h.line) for h in hits] == [("digit", "12%", 2), ("number_word", "doubled", 2)]
    assert all(h.reason == "NUMERAL_SCAN" for h in hits)
    h = hits[0]
    assert "Revenue fell 12% and doubled."[h.column - 1:].startswith("12%")
    assert set(h.as_dict()) >= {"reason", "rule", "token", "start", "end", "line", "column"}


# --- step 1: placeholders ------------------------------------------------------------------------------------

@pytest.mark.parametrize("ph", [
    "{{m:revenue_invoiced@FY24-25|fmt=money_lakh}}", "{{t:sources_uses@FY25-26}}", "{{f:F-0042}}",
    "{{x:X-06@FY25-26}}", "{{d:F3-p33}}", "{{tg:T-07.by}}", "{{src:Sheet1!G50}}", "{{p:PK-0031}}",
    "{{block:target_and_date:A1}}", "{{pj:sol_cash.cost_of_waiting|sc=cautious}}",
    "{{t:projection_sol_cash@FY2025}}", "{{fc:fc_cash.middle@M2026-05}}", "{{fi:imp_1.when}}",
    "{{fa:act_2.gain|sc=ambitious}}", "{{rp:fa_claim_pending_money.window_weeks}}",
])
def test_every_placeholder_kind_is_removed(ph):
    assert scan(f"The figure is {ph} here.") == []


def test_unknown_placeholder_kind_is_not_removed():
    assert scan("The total is {{z:1234}}.")


def test_fixed_text_inserted_by_code_is_removed_before_the_scan():
    fixed = "Best results: send two versions of the same records."
    assert scan(f"Hello. {fixed}", fixed_texts=[fixed]) == []
    assert scan(f"Hello. {fixed}")


# --- step 2: allow-list ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "See §14.3 and §17.1a.", "Section 12, Fix 3, Step 9, Problem 2, Area 11.", "Area M3 and M12.",
    "Q1 to Q4.", "Year 1 and Year 3.", "FY24-25 and FY26-27Q1.", "FY2025 and FY2025Q3.", "FY 2025 and FY 2024-25.",
    "M2026-04.",
])
def test_unconditional_allow_list(text):
    assert ns.scan(text) == []


@pytest.mark.parametrize("text", ["Section 123.", "Year 4 of the plan.", "Q5 results.", "W2026-46 week."])
def test_outside_the_allow_list_fails(text):
    assert ns.scan(text)


def test_week_ids_only_in_live():
    assert ns.scan("In W2026-46 the risk peaks.")
    assert ns.scan("In W2026-46 the risk peaks.", live=True) == []


@pytest.mark.parametrize("token", ["F-12", "Q-7", "FND-3", "T-2", "X-06", "PK-4", "Receipt 4471", "G50", "p. 14",
                                   "2026-03-31", "15 Mar 2026", "Apr 2026"])
def test_conditional_tokens_pass_only_when_in_the_inputs(token):
    text = f"See {token} for this."
    assert ns.scan(text, inputs_text=INPUTS) == []
    assert ns.scan(text, inputs_text="nothing relevant here")


def test_cell_ref_must_match_whole_token_in_inputs():
    assert ns.scan("See G5 for this.", inputs_text=INPUTS)       # inputs hold G50, not G5


# --- step 3: any Unicode digit ----------------------------------------------------------------------------------

@pytest.mark.parametrize("digit", ["٣", "३", "௩", "３"])
def test_any_unicode_digit_fails(digit):
    assert ns.scan(f"The count is {digit} now.")


# --- step 4: number words and their exceptions --------------------------------------------------------------------

@pytest.mark.parametrize("word", ["zero", "one", "Twelve", "ninety", "hundred", "thousand", "million", "billion",
                                  "lakh", "lakhs", "crore", "crores", "dozen", "percent", "per cent", "half",
                                  "halved", "double", "doubled", "triple", "tripled", "twice", "thrice"])
def test_number_words_fail(word):
    assert ns.scan(f"It was {word} in the end.")


@pytest.mark.parametrize("text", ["a third of sales", "a quarter of the cost", "two thirds of the stock",
                                  "three quarters of buyers"])
def test_third_and_quarter_fail_before_of(text):
    assert ns.scan(f"It was {text}.")


@pytest.mark.parametrize("text", [
    "One of the buyers left.", "No one noticed.", "Anyone can see it.", "Someone booked it.", "A one-off refund.",
    "A one-time fee.", "We read it quarter by quarter.", "The quarter-on-quarter change.",
    "In the first quarter of {{m:revenue_invoiced@FY2025Q1}} sales fell.",
    "The fourth quarter {{m:revenue_invoiced@FY2025Q4}} was the best.", "The third finding.", "First, the rate rose.",
    "The second quarter was flat.", "Each quarter is shown.",
])
def test_exceptions_pass(text):
    assert ns.scan(text) == []


def test_first_quarter_of_without_a_period_placeholder_fails():
    assert ns.scan("The first quarter of the year was weak.")


def test_context_dependent_phrases_only_in_their_context():
    email = (FIX / "sample_checklist_email.md").read_text(encoding="utf-8")
    from pg.core.registry import load_yaml
    best = load_yaml("copy.yaml")["best_practice_two_versions"]      # code-inserted fixed block: removed first
    assert ns.scan(email, context="step0_email", fixed_texts=[best]) == []
    assert ns.scan(email, context="step0_email")                     # without removing it, "the two" fails
    assert ns.scan(email, context="prose", fixed_texts=[best])
    assert ns.scan("Send two versions; a second version helps.", context="registry_copy") == []
    assert ns.scan("Records for the last three years.", context="registry_copy")      # step-0 email only
    with pytest.raises(ValueError):
        ns.scan("text", context="anything")


def test_the_one_regex_is_the_spec_regex():
    assert ns.NUMBER_WORDS_RE.pattern == (
        r"\b(zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|"
        r"sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|"
        r"thousand|million|billion|lakh|lakhs|crore|crores|dozen|percent|per cent|half|halved|double|doubled|"
        r"triple|tripled|twice|thrice)\b")


# --- AT-6.1: the two examples the acceptance test names (08-BUILD-PLAN.md) ------------------------------------

@pytest.mark.parametrize("text", ["Sales reached ₹95 L last year.", "The loan stands at $1.2M.",
                                  "Sales reached ₹95 L", "Costs: $1.2M."])
def test_at_6_1_a_figure_typed_in_lakh_or_millions_fails(text):
    hits = scan(text)
    assert hits and any(c.isdigit() for h in hits for c in h.token)
