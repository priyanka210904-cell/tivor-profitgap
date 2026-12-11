"""Task C (2026-11-20): party names, provenance links, the quote corpus and account-number redaction in step 12.

Spec: 02 §5 (pseudonyms DDL), §5.2, §12.2 (account numbers masked); CLAUDE.md §9.2 item 77; D-63; 04 §14.2
({{p:}}, {{src:}}), §14.3 step 1, §14.4 and §15 S-5 (account numbers redacted), §14.5 (anchors resolve to the
cited locator); 06 U-RND-06, U-RND-07, U-RND-08. Owner's answers of 2026-11-20 (Task C): mask = a fixed word plus
the last four characters; {{src:}} = an in-document anchor into a code-built Sources list; a grouped person prints
the payee's category label (the named_people.biggest_payments rule).

Synthetic data only (S6): made-up names, files and account numbers.
"""

from __future__ import annotations

import re

import pytest

import pg.render as R
from pg.render import document as doc
from pg.render import parties as PT
from pg.render import redact as RD
from pg.render import sources as SR
from tests.render import render_world as rw

ACCOUNT = "004512345678"            # made up
KNOWN = frozenset({ACCOUNT, "12345678"})   # the job's own accounts (frozen `account` controls; made up)


# --- account numbers (04 §14.4, §15 S-5; owner's answer: last 4 only; Task C2: known numbers first) --------------

def test_a_known_account_number_is_masked_to_its_last_four_whatever_its_grouping():
    for printed in (ACCOUNT, "0045 1234 5678", "0045-1234-5678"):
        text = f'A receipt reads "NEFT to account {printed}".'
        assert [(m.digits, m.known) for m in RD.find(text, KNOWN)] == [(ACCOUNT, True)], printed
        assert RD.mask(text, KNOWN) == 'A receipt reads "NEFT to account ending 5678".', printed
    assert RD.mask(f"Paid {ACCOUNT} on time.", KNOWN) == "Paid account ending 5678 on time."


def test_a_short_known_account_is_masked_and_an_unknown_run_is_reported_not_masked():
    assert RD.mask("Paid from account 12345678.", KNOWN) == "Paid from account ending 5678."   # 8 digits, known
    mobile = "Call the depot on 9876543210."
    assert RD.mask(mobile, KNOWN) == mobile                                   # never masked silently
    assert [f.digits for f in RD.backstop(mobile, KNOWN)] == ["9876543210"]   # a sign-off item instead (Task C3)
    assert RD.backstop("Invoice 20250401 was paid.", KNOWN) == []             # 8 digits, not known: not a hit


def test_short_digit_runs_and_formatted_figures_are_not_account_numbers():
    for text in ("Invoice 20250401 was paid.", "$3,078,720", "₹30,78,720", "FY 2024-25", "page 12, line 40",
                 "{{m:revenue_invoiced@FY2025}}"):
        assert RD.find(text, KNOWN) == [], text


def test_the_threshold_and_the_mask_word_come_from_the_registry():
    from pg.core.registry import load_yaml

    rules = load_yaml("writer_rules.yaml")
    assert int(rules["account_numbers"]["min_digits"]) == RD.min_digits()
    assert "‹last4›" in load_yaml("copy.yaml")["account_number_masked"]


def test_the_writer_gate_refuses_an_unmasked_account_number_even_when_quoted_from_a_record():
    from pg.render.lints import writer_rules

    md = f'The caveats rest on a single file. A receipt reads "NEFT to account {ACCOUNT}".\n'
    sub = {"section_id": "s11", "markdown_with_placeholders": md, "claims": [], "actions": []}
    problems = R.check_submission(sub, rw.ctx("s11", "ai", account_numbers=KNOWN), carried={},
                                  quote_corpus=[f"NEFT to account {ACCOUNT}"])
    kinds = {p.kind: p for p in problems}
    assert "account_number" in kinds and kinds["account_number"].reason == writer_rules()["reasons"]["account_number"]
    assert ACCOUNT not in (kinds["account_number"].message + (kinds["account_number"].excerpt or ""))
    assert not [p for p in problems if p.reason == "NUMERAL_SCAN"]        # the quote is in the corpus


def test_a_quoted_account_number_is_redacted_in_the_rendered_output():
    text = f'A receipt reads "NEFT to account {ACCOUNT}" ({{{{p:PK-0031}}}}).'
    for mode in ("client", "ai"):
        filled = R.fill_section(text, rw.ctx("s11", mode, account_numbers=KNOWN))
        assert ACCOUNT not in filled.text and "ending 5678" in filled.text, mode
        assert filled.problems == []


def test_an_unknown_account_like_number_is_a_sign_off_item_not_a_failure():
    """Task C3 (default, owner can change: writer_rules `account_numbers.unknown_run`): a run of 9+ digits the job
    does not know is left as printed, is not an S-5 failure, and becomes a "Things to look at" item."""
    from pg.core.registry import load_yaml

    assert load_yaml("writer_rules.yaml")["account_numbers"]["unknown_run"] == "signoff"
    text = 'The depot note reads "call the depot on 9876543210".'
    filled = R.fill_section(text, rw.ctx("s11", "client", account_numbers=KNOWN))
    assert "9876543210" in filled.text and filled.problems == []             # not masked, not a failure
    sub = {"section_id": "s11", "markdown_with_placeholders": text + "\n", "claims": [], "actions": []}
    assert R.check_submission(sub, rw.ctx("s11", "ai", account_numbers=KNOWN), carried={},
                              quote_corpus=["call the depot on 9876543210"]) == []
    items = RD.signoff_items(filled.text, "s11", KNOWN)
    assert [(i["check_id"], i["section"]) for i in items] == [("S-5", "s11")]
    assert "9876543210" not in items[0]["text"] and "3210" in items[0]["text"]     # last four only
    assert RD.signoff_items(f"Paid from account {ACCOUNT}.", "s11", KNOWN) == []    # known: masked, never an item


def test_an_unmasked_known_account_in_output_is_a_hard_s5_failure():
    """Task C3: output that still holds a known account number (in any grouping) fails S-5."""
    problems = RD.output_problems("Paid from account 0045 1234 5678.", "s11", KNOWN)
    assert [(p.kind, p.reason) for p in problems] == [("account_number", "SCHEMA")]
    assert ACCOUNT not in problems[0].message + (problems[0].excerpt or "")
    assert RD.output_problems("Call the depot on 9876543210.", "s11", KNOWN) == []


# --- {{p:}} (§9.2 item 77, D-63; owner's answer: grouped people print their category label) -------------------

LABELS = {"PK-0001": {"payee_kind": "not_person", "category": "raw_material"},
          "PK-0002": {"payee_kind": "person", "category": "raw_material"},
          "PK-0003": {"payee_kind": "unconfirmed", "category": "freight_out"}}
CATEGORY = {"raw_material": "Raw material and stock purchases", "freight_out": "Freight and logistics"}
REAL = {"PK-0001": "Acme Drums Ltd", "PK-0002": "Jane Example", "PK-0003": "Sam Sample"}
ALIASES = {"PK-0001": "Payee QF", "PK-0002": "Payee LM"}          # as read from the pseudonyms table


def test_step_12_makes_no_alias():
    """Task C2: the step-12 party code reads aliases; it has no function that makes, changes or repairs one."""
    import inspect

    from pg.render import load

    assert not hasattr(PT, "pseudonyms")
    for mod in (PT, load):
        src = inspect.getsource(mod)
        assert not re.search(r"(?i)(insert|update|delete)\s+(into\s+)?pseudonyms", src), mod.__name__
        assert "diagnose.placeholders import pseudonym" not in src, mod.__name__


def test_client_names_follow_d63_grouped_unless_approved():
    out = PT.client_names(REAL, LABELS, CATEGORY, show_names=False)
    assert out == {"PK-0001": "Acme Drums Ltd", "PK-0002": "Raw material and stock purchases",
                   "PK-0003": "Freight and logistics"}
    shown = PT.client_names(REAL, LABELS, CATEGORY, show_names=True)
    assert shown["PK-0002"] == "Jane Example"
    assert shown["PK-0003"] == "Freight and logistics"      # an unconfirmed payee is never named


def test_parties_hold_no_real_name_for_an_ai_task():
    entries = PT.entries(ALIASES, real=None, labels=LABELS, category_label=CATEGORY, show_names=False)
    assert all(e["real_name"] == "" for e in entries.values())
    job = rw.job(parties=entries)
    assert R.fill_section("{{p:PK-0002}}", R.RenderContext(job, "s1", "ai")).text == "Payee LM"
    client = PT.entries(ALIASES, real=REAL, labels=LABELS, category_label=CATEGORY, show_names=False)
    assert R.fill_section("{{p:PK-0002}}", R.RenderContext(rw.job(parties=client), "s1", "client")).text \
        == "Raw material and stock purchases"


def test_a_party_with_no_alias_is_refused_never_given_one():
    entries = PT.entries(ALIASES, real=None, labels=LABELS, category_label=CATEGORY, show_names=False,
                         missing=["PK-0003"])
    for mode in ("ai", "client"):
        filled = R.fill_section("{{p:PK-0003}}", R.RenderContext(rw.job(parties=entries), "s1", mode))
        # Task C3: refused as the resolver refuses any id it cannot resolve (writer_rules reasons.party_alias_missing)
        assert [(p.reason, p.kind) for p in filled.problems] == [("SCHEMA", "unknown_id")]
        assert filled.text == "{{p:PK-0003}}"


# --- {{src:}} and the Sources list (U-RND-07; owner's answer: in-document anchors) ------------------------------

RECORDS = [{"file_id": "F1", "file_name": "Sales register.xlsx", "locator": {"kind": "xlsx", "sheet": "Sales", "cell": "G50"}},
           {"file_id": "F1", "file_name": "Sales register.xlsx", "locator": {"kind": "xlsx", "sheet": "Sales", "cell": "G51"}},
           {"file_id": "F2", "file_name": "Bank March.pdf", "locator": {"kind": "pdf", "page": 3, "line": 12}},
           {"file_id": "F3", "file_name": "Ledger.csv", "locator": {"kind": "csv", "line": 428, "field": 3}}]


def test_source_links_are_built_from_the_frozen_locators():
    links, entries = SR.build(RECORDS)
    plain = {"Sales!G50", "Sales!G51", "page 3, line 12", "line 428, field 3"}
    assert set(links) == plain | {"F1:Sales!G50", "F1:Sales!G51", "F2:page 3, line 12", "F3:line 428, field 3"}
    href = links["Sales!G50"]
    assert href.startswith("#src-") and not re.search(r"\d", href)          # never mistaken for an account number
    assert entries[href[1:]] == "Sales register.xlsx · Sales!G50"
    assert links["Sales!G50"] != links["Sales!G51"]


def test_a_locator_printed_in_two_files_gets_no_link():
    twice = RECORDS + [{"file_id": "F9", "file_name": "Other.xlsx",
                        "locator": {"kind": "xlsx", "sheet": "Sales", "cell": "G50"}}]
    links, _ = SR.build(twice)
    assert "Sales!G50" not in links                                     # ambiguous: refused when cited, never guessed


# --- {{src:<file_id>:<place>}}: a reference that carries its file (owner's answer of 2026-11-23, D129) ------------

FA = "0b6c1f2e-1111-4a2b-9c3d-00000000000a"          # made-up file ids, in the uuid form files.id has
FB = "0b6c1f2e-2222-4a2b-9c3d-00000000000b"
TWO_FILES = [{"file_id": FA, "file_name": "Sales register.xlsx", "locator": {"kind": "xlsx", "sheet": "Sales", "cell": "G50"}},
             {"file_id": FB, "file_name": "Sales copy.xlsx", "locator": {"kind": "xlsx", "sheet": "Sales", "cell": "G50"}},
             {"file_id": FB, "file_name": "Sales copy.xlsx", "locator": {"kind": "xlsx", "sheet": "Sales", "cell": "G51"}}]


def test_the_grammar_reads_a_file_carrying_source_reference():
    phs, problems = R.placeholders.parse(f"{{{{src:{FB}:Sales!G50}}}} and {{{{src:Sales!G51}}}}")
    assert problems == []
    assert [(p.kind, p.id, p.arg) for p in phs] == [("src", "Sales!G50", FB), ("src", "Sales!G51", None)]


def test_every_place_gets_a_file_carrying_link_even_when_printed_in_two_files():
    links, entries = SR.build(TWO_FILES)
    assert "Sales!G50" not in links                                     # the plain form stays refused for it
    a, b = links[f"{FA}:Sales!G50"], links[f"{FB}:Sales!G50"]
    assert a != b
    assert entries[a[1:]] == "Sales register.xlsx · Sales!G50" and entries[b[1:]] == "Sales copy.xlsx · Sales!G50"
    assert links[f"{FB}:Sales!G51"] == links["Sales!G51"]             # one file: both forms land on one entry


def test_a_file_carrying_reference_resolves_to_its_own_file():
    links, entries = SR.build(TWO_FILES)
    job = rw.job(source_links=links, source_entries=entries)
    filled = _client_playbook(_sections(f" Proof: {{{{src:{FB}:Sales!G50}}}}."), job)
    assert filled.problems == []
    href = links[f"{FB}:Sales!G50"]
    assert f"[Sales!G50]({href})" in filled.markdown                   # the reader sees the place, never the file id
    assert FB not in filled.markdown                                   # the Sources entry names the file, not its id
    assert f"[Sales copy.xlsx · Sales!G50]{{#{href[1:]}}}" in filled.markdown
    assert SR.anchor_problems(filled.markdown) == []


def test_a_file_carrying_reference_to_an_unknown_file_or_place_is_refused():
    links, entries = SR.build(TWO_FILES)
    job = rw.job(source_links=links, source_entries=entries)
    other = "0b6c1f2e-9999-4a2b-9c3d-00000000000f"
    for text in (f"{{{{src:{other}:Sales!G50}}}}", f"{{{{src:{FA}:Sales!G51}}}}", "{{src:Sales!G50}}"):
        kinds = [p.kind for p in R.fill_section(text, R.RenderContext(job, "s1")).problems]
        assert kinds == ["unknown_id"], text


def _client_playbook(sections, job):
    return doc.fill(doc.assemble(sections, job), job, mode="client", wrap="plain")


def _sections(extra: str):
    return {f"s{n}": ("Done." + (extra if n == 3 else "")) for n in range(1, 12)}


def test_every_provenance_anchor_resolves_to_the_cited_locator():
    links, entries = SR.build(RECORDS)
    job = rw.job(source_links=links, source_entries=entries)
    filled = _client_playbook(_sections(" Proof: {{src:Sales!G50}}."), job)
    assert filled.problems == []
    assert f"[Sales!G50]({links['Sales!G50']})" in filled.markdown
    assert f"[Sales register.xlsx · Sales!G50]{{#{links['Sales!G50'][1:]}}}" in filled.markdown   # the Sources list
    assert SR.anchor_problems(filled.markdown) == []


def test_a_link_to_any_other_cell_fails():
    links, entries = SR.build(RECORDS)
    job = rw.job(source_links=links, source_entries=entries)
    filled = _client_playbook(_sections(" Proof: {{src:Sales!G50}}."), job)
    tampered = filled.markdown.replace(f"[Sales!G50]({links['Sales!G50']})", f"[Sales!G50]({links['Sales!G51']})")
    assert SR.anchor_problems(tampered)
    assert SR.anchor_problems(filled.markdown.replace(f"]({links['Sales!G50']})", "](#src-nowhere)"))
    assert "unknown_id" in [p.kind for p in R.fill_section("{{src:Sheet9!Z1}}", R.RenderContext(job, "s1")).problems]


def test_the_sources_list_renders_with_its_anchors_in_html():
    links, entries = SR.build(RECORDS)
    job = rw.job(source_links=links, source_entries=entries)
    filled = _client_playbook(_sections(" Proof: {{src:Sales!G50}}."), job)
    html = doc.markdown_to_html(filled.markdown)
    anchor = links["Sales!G50"][1:]
    assert f'id="{anchor}"' in html and f'href="#{anchor}"' in html


# --- quote corpus (U-RND-06, 04 §14.3 step 1) --------------------------------------------------------------------

def test_the_quote_corpus_holds_records_model_strings_and_client_statements_never_ai_text():
    model = {"metrics": [{"id": "revenue_invoiced", "period": "FY2025", "display": "$3,078,720",
                          "displayShort": "$3.08M"}]}
    corpus = SR.quote_corpus(printed=["NEFT to account 004512345678", "Invoice 77 for drums"], model=model,
                             statements=["We sell 40 drums a week."])
    assert {"NEFT to account 004512345678", "Invoice 77 for drums", "$3,078,720", "$3.08M",
            "We sell 40 drums a week."} <= set(corpus)
    analyst = 'Sales fell after "the 14 lost accounts".'
    sub = {"section_id": "s1", "markdown_with_placeholders": analyst, "claims": [], "actions": []}
    ctx = rw.ctx("s1", "ai")
    assert [p for p in R.check_submission(sub, ctx, carried={}, quote_corpus=corpus) if p.reason == "NUMERAL_SCAN"]
    sub["markdown_with_placeholders"] = 'The file says "Invoice 77 for drums".'
    assert not [p for p in R.check_submission(sub, ctx, carried={}, quote_corpus=corpus)
                if p.reason == "NUMERAL_SCAN"]


# --- the fixture job with parties, sources and quoted figures renders without refusals -------------------------

def test_a_job_with_parties_sources_and_quotes_renders_without_refusals():
    links, entries = SR.build(RECORDS)
    parties = PT.entries(ALIASES, real=REAL, labels=LABELS, category_label=CATEGORY, show_names=False)
    job = rw.job(source_links=links, source_entries=entries, parties=parties)
    s3 = ('Every drum came from {{p:PK-0001}} ({{src:Sales!G50}}); payments to {{p:PK-0002}} are grouped. '
          'The register reads "Invoice 77 for drums".')
    corpus = SR.quote_corpus(printed=["Invoice 77 for drums"], model={"metrics": []}, statements=[])
    sub = {"section_id": "s3", "markdown_with_placeholders": s3, "claims": [], "actions": []}
    problems = R.check_submission(sub, R.RenderContext(job, "s3", "ai"), carried={}, quote_corpus=corpus)
    assert problems == [], [p.as_dict() for p in problems]
    filled = _client_playbook({**_sections(""), "s3": s3}, job)
    assert filled.problems == []
    assert "Acme Drums Ltd" in filled.markdown and "Jane Example" not in filled.markdown
    assert SR.anchor_problems(filled.markdown) == []


# --- U-RND-08: a withdrawn claim appears in no rendered check text ----------------------------------------------

def test_a_claim_withdrawn_in_step_11_appears_in_no_rendered_check_text():
    from tests.render import playbook_defects as P

    base = P.load(P.manifest()["baseline"])
    gone = base["served_world"]["withdrawn_findings"][0]["claim_template_with_placeholders"]
    served = [text for sid in P.ORDER for _kind, text in P.served_inputs(sid, base)]
    assert all(gone not in text for text in served)
    _fails, preview = P.gate_with_preview(base)
    assert gone not in preview.markdown
