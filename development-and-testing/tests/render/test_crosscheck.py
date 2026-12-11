"""Step 13 for the playbook (Task G; 04 §15; 02 §12.3; 06 W-13, AT-6.2, X-14, X-15): pg.render.crosscheck on the
shared render map, read by step 13's own readers. Synthetic job only (tests/render/render_world.py).

Step 12b is not built: with no dashboard data, every dashboard part is pending. AT-6.2 runs against the labelled
STUB in tests/stubs/dashboard_stub.py (tests only; tests/stubs/test_stub_isolation.py keeps runtime code from it).
Word/PDF parts need pandoc and WeasyPrint (server image / CI): here they must be listed as pending, never passed.

Task G2 adds O2, O3, O8, O9 and the R-096 checks, each with its planted defect (PLANTED below).
"""

from __future__ import annotations

import copy
import json
import zipfile
from dataclasses import replace
from pathlib import Path

import pytest

from pg.render import crosscheck as X
from pg.render.crosscheck import checks as C
from pg.render.crosscheck import r096, readers
from pg.render.crosscheck import values as V
from tests.stubs import dashboard_stub
from tests.render import playbook_defects as P
from tests.render import render_world as rw
from tests.render import test_playbook_content as T

WORD_PDF = {"G6-1 (DOCX)", "G6-1 (PDF)", "G6-2 (DOCX/PDF copies)", "G6-4", "O6", "AT-7.6"}
DASHBOARD = {"G6-1 (dashboard)", "G6-2 (dashboard)", "G6-3", "O3 (dashboard)", "R-096 (stale deploy)",
             "R-096 (dashboard drawing)", "O5", "O7", "O10", "G6-6"}
CLEAN_RED_TEAM = {"step": {"status": "passed", "efm_sha256": rw.EFM_SHA},
                  "issues": [{"id": "I-1", "severity": "minor", "kind": "evidence", "finding_kind": "wording",
                              "status": "open"},
                             {"id": "I-2", "severity": "major", "kind": "evidence", "finding_kind": "direction",
                              "status": "fixed_verified"},
                             {"id": "I-3", "severity": "blocker", "kind": "judgment", "finding_kind": "label",
                              "status": "judged"}]}
CLEAN_QUESTIONS = [{"id": "q1", "ordinal": 1, "kind": "fork", "status": "answered"},
                   {"id": "q2", "ordinal": 2, "kind": "label", "status": "assumed"}]


@pytest.fixture()
def rendered(tmp_path):
    j = T.job()
    model = copy.deepcopy(j.model)                  # purchase_bill_count (a count stored as 12.5) is a render-test plant: O2
    model["metrics"] = [m for m in model["metrics"] if m["id"] != "purchase_bill_count"]     # refuses it (see O2 below)
    j = replace(j, model=model)
    res = T.render(tmp_path, j)
    assert res.problems == []
    f = res.files
    return j, {"md": Path(f["md"]).read_text(encoding="utf-8"),
               "filled": Path(f["filled_md"]).read_text(encoding="utf-8"),
               "html": Path(f["html"]).read_text(encoding="utf-8"),
               "map": json.loads(Path(f["render_map"]).read_text(encoding="utf-8"))}


def run(j, r, **over):
    kw = dict(playbook_md=r["md"], filled_md=r["filled"], render_map=r["map"], job=j, html=r["html"],
              red_team=CLEAN_RED_TEAM, questions=CLEAN_QUESTIONS, registry_defs=j.metric_defs)
    kw.update(over)
    return X.run(X.Inputs(**kw))


def failed_ids(rep):
    return {c["check_id"] for c in rep.failed}


# --- the clean job passes every code check that can run here ----------------------------------------------------

def test_w13_clean_job_passes_every_local_code_check(rendered):
    j, r = rendered
    rep = run(j, r)
    assert rep.failed == []
    ran = {c["check_id"] for c in rep.checks}
    assert {"O1", "O2", "O3", "O4", "O8", "O9", "N-1", "S-1", "S-4", "S-5", "S-6", "S-7", "S-8", "R-096", "G6-1",
            "G6-2"} <= ran
    o1 = next(c for c in rep.checks if c["check_id"] == "O1")
    assert o1["note"].startswith("2 figures worked out again")             # m: figures + the action target


def test_word_pdf_parts_are_pending_never_passed(rendered):
    j, r = rendered
    rep = run(j, r)
    pending = {p["check_id"] for p in rep.pending}
    assert WORD_PDF <= pending
    assert {"S-2", "S-3"} | DASHBOARD <= pending                  # the visual tester; no dashboard at runtime
    assert not {c["check_id"] for c in rep.checks} & (WORD_PDF | DASHBOARD)
    assert all("unproven until CI runs" in p["why"] for p in rep.pending if p["check_id"] in WORD_PDF)


def test_render_map_records_every_substitution_and_code_part(rendered):
    _, r = rendered
    entries = r["map"]["entries"]
    raws = [e["raw"] for e in entries]
    assert "{{m:revenue_invoiced@FY2025}}" in raws and "{{m:contribution_pct@FY2025}}" in raws
    assert {e["section"] for e in entries if e["raw"] == "code"} >= {"s2", "s2a", "s11", "s12_none"}
    assert r["map"]["efm_sha256"] == rw.EFM_SHA


# --- AT-6.2: a planted contradiction between dashboard and playbook fails G6 (against the STUB) -------------------

def test_at_6_2_planted_dashboard_difference_fails_g6(rendered):
    j, r = rendered
    dash = dashboard_stub.build(r["map"], j.model, j.metric_defs, j.currency)
    assert dash["_stub"].startswith("STUB")
    planted = copy.deepcopy(dash)
    planted["figures"]["revenue_invoiced@FY2025"]["display"] = "$1,843,350"
    clean = run(j, r, dashboard=dash)
    assert clean.failed == [] and "G6-3" in {c["check_id"] for c in clean.checks}
    assert not {p["check_id"] for p in clean.pending} & {"G6-1 (dashboard)", "G6-2 (dashboard)", "G6-3"}
    rep = run(j, r, dashboard=planted)
    assert "G6-2" in failed_ids(rep)
    assert any("revenue_invoiced@FY2025" in c["note"] and "dashboard" in c["note"] for c in rep.failed)
    relabelled = copy.deepcopy(dash)
    relabelled["figures"]["revenue_invoiced@FY2025"]["tag"] = "A"
    assert "G6-3" in failed_ids(run(j, r, dashboard=relabelled))
    other_hash = copy.deepcopy(dash)
    other_hash["manifest"]["efm_sha256"] = "6" * 64
    assert "G6-1" in failed_ids(run(j, r, dashboard=other_hash))


@pytest.mark.parametrize("text, refused", [("The total is made up of two parts.", False), ("made up figures", True)])
def test_step_13_reads_o10s_words_and_exceptions_from_the_registry(rendered, text, refused):
    j, r = rendered
    dash = dict(dashboard_stub.build(r["map"], j.model, j.metric_defs, j.currency),
                page={"t": text, "whats_coming": {"state": "off", "block": None}}, data={}, provenance={"entries": {}})
    assert ("O10 (page data)" in failed_ids(run(j, r, dashboard=dash))) is refused


def test_a_dashboard_of_another_shape_never_passes_by_comparing_nothing(rendered):
    j, r = rendered
    sha = r["map"]["efm_sha256"]
    rep = run(j, r, dashboard={"metrics": [], "manifest": {"efm_sha256": sha}})
    assert any(c["check_id"] == "G6-2" and "is in the playbook but not in data.json" in c["note"] for c in rep.failed)


def test_latestq_is_compared_with_the_metrics_quarters():
    from pg.render.crosscheck import checks as C

    figs = {"a@FY2025Q1": {"id": "a", "period": "FY2025Q1"}, "a@FY2025": {"id": "a", "period": "FY2025"}}
    assert C.dashboard_twins(figs, {"id": "a", "period": "LATESTQ"}) == [figs["a@FY2025Q1"]]
    assert C.dashboard_twins(figs, {"id": "a", "period": "FY2024"}) == []


def test_o3_data_needs_a_tag_and_a_provenance_entry():
    from pg.render.crosscheck import checks as C

    fig = {"id": "a", "period": "FY2025", "amount": "1", "tag": "V", "prov": "a@FY2025"}
    ok = {"figures": {"a@FY2025": fig}, "provenance": {"entries": {"a@FY2025": {}}}}
    assert C.o3_data(ok) == []
    assert C.o3_data(dict(ok, provenance={"entries": {"b": {}}})) == ["dashboard: a@FY2025 has no entry in provenance.json"]
    assert C.o3_data(dict(ok, figures={"a@FY2025": dict(fig, tag=None)}))
    assert C.o3_data({"figures": {}, "provenance": {}})


# --- G6-2 on the planted defects d05a and d05b -------------------------------------------------------------------

def test_g6_2_clean_copies_pass_and_d05a_d05b_are_caught():
    result = P.run()
    assert result["baseline_clean"]
    base = P.load(P.manifest()["baseline"])
    _fails, preview = P.gate_with_preview(base)
    copies = {"docx": preview.markdown, "pdf": preview.markdown}
    assert C.g6_2(copies, {"entries": preview.render_map}) == []              # no false alarm on the clean copies
    by_id = {d["id"]: d for d in result["defects"]}
    for did in ("d05a_same_figure_two_strings", "d05b_money_token_no_placeholder"):
        assert by_id[did]["outcome"] == P.CAUGHT and by_id[did]["checks"] == ["G6-2"], by_id[did]
    assert any("pdf:" in n for n in by_id["d05a_same_figure_two_strings"]["notes"])
    assert any("$4,250" in n for n in by_id["d05b_money_token_no_placeholder"]["notes"])


# --- O1, N-1, O4, S-1, S-4…S-8 negative cases -----------------------------------------------------------------------

def test_o1_a_recorded_string_the_model_does_not_give_fails(rendered):
    j, r = rendered
    m = copy.deepcopy(r["map"])
    e = next(e for e in m["entries"] if e["raw"] == "{{m:revenue_invoiced@FY2025}}")
    e["text"] = "$1,843,251"
    assert "O1" in failed_ids(run(j, r, render_map=m))


def test_n1_a_typed_number_in_the_writer_text_fails(rendered):
    j, r = rendered
    md = r["md"].replace("Raise prices on the slowest lines.", "Raise prices on the 4 slowest lines.")
    assert "N-1" in failed_ids(run(j, r, playbook_md=md))


def test_o4_and_s1_an_assumption_without_its_words_fails(rendered):
    j, r = rendered
    note = j.copy["figure_note_assumption"]
    target = next(e for e in r["map"]["entries"] if e.get("tag") == "A")
    filled = r["filled"].replace(f"`{target['text']}` {note}", f"`{target['text']}`", 1)
    assert filled != r["filled"]
    assert "S-1" in failed_ids(run(j, r, filled_md=filled))
    head = f"## A headline\n\n**Target {target['text']} by spring**\n"
    assert "O4" in failed_ids(run(j, r, filled_md=filled + head))


def test_s4_s5_s6_s7_s8_negative_cases(rendered):
    j, r = rendered
    no_target = r["filled"].replace("Target:", "Goal:")
    assert "S-4" in failed_ids(run(j, r, filled_md=no_target))
    no_disclaimer = r["filled"].replace(j.copy["playbook_disclaimer"], "")
    assert "S-5" in failed_ids(run(j, r, filled_md=no_disclaimer, html=None))
    acc = replace(j, account_numbers=frozenset({"4410093321"}))
    assert "S-5" in failed_ids(run(acc, r, filled_md=r["filled"] + "\nPaid from 4410 0933 21.\n"))
    blocked = replace(j, playbook_actions={"A1": T.C.PlaybookAction("A1", "blocked", "moderate", 1)})
    assert "S-6" in failed_ids(run(blocked, r))
    selling = r["filled"].replace("Cut waste.", "Cut waste with our software.")
    assert "S-7" in failed_ids(run(j, r, filled_md=selling))
    radar = copy.deepcopy(T.BLOCK6)
    radar["items"][0]["status"] = "proposed"
    untested = replace(j, content=T.content(radar=radar))
    assert "S-8" in failed_ids(run(untested, r))


# --- step 13's own readers and G6-4 (pure parts; the real Word/PDF run in CI) -------------------------------------

def _tiny_docx(path: Path, body: list[str], keywords: str) -> Path:
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    paras = "".join(f'<w:p><w:r><w:t xml:space="preserve">{t}</w:t></w:r></w:p>' for t in body)
    core = ('<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Playbook</dc:title>'
            f'<cp:keywords>{keywords}</cp:keywords></cp:coreProperties>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="{w}"><w:body>{paras}</w:body></w:document>')
        z.writestr("docProps/core.xml", core)
    return path


def test_own_docx_reader_and_g6_4(tmp_path):
    p = _tiny_docx(tmp_path / "t.docx", ["Revenue was $1,843,250.", "Margin rose."], "efm_sha256:" + "5" * 64)
    assert readers.docx_text(p) == "Revenue was $1,843,250.\nMargin rose."
    assert readers.docx_properties(p)["keywords"] == "efm_sha256:" + "5" * 64
    pdf_like = "Revenue was\n$1,843,250.\n3\nMargin rose.\nFOOTER"
    assert C.g6_4(readers.docx_text(p), pdf_like, ["FOOTER"]) == []
    assert C.g6_4(readers.docx_text(p), pdf_like.replace("250", "350"), ["FOOTER"])


FOOT = "Data fingerprint: " + "0d" * 32 + " · This playbook is not an audit. It is based only on the files."


def test_g6_4_leaves_out_pagination_wherever_the_pdf_breaks_its_lines():
    """The running footer wrapped onto two lines, the page numbers and the contents page's dot leaders are pagination:
    Word holds the contents titles only, and its footer is not in the body text."""
    docx = "Playbook\nThe client\nContents\n1. Summary\n2. Cash\n1. Summary\nRevenue was $1,250.\n2. Cash\nCash fell."
    half = len(FOOT) // 2
    pdf = ("Playbook\r\nThe client\r\n" + FOOT[:half] + "\r\n" + FOOT[half:] + "\r\n1"
           "\n\f\nContents\r\n1. Summary ........ 3\r\n2. Cash .......... 4\r\n" + FOOT + " 2"
           "\n\f\n1. Summary\r\nRevenue was\r\n$1,250.\r\n" + FOOT + "\r\n3"
           "\n\f\n2. Cash\r\nCash fell.\r\n" + FOOT + "\r\n4")
    assert C.g6_4(docx, pdf, [FOOT]) == []
    assert C.g6_4(docx, pdf.replace("$1,250", "$1,350"), [FOOT])                  # a changed figure still fails
    assert C.g6_4(docx, pdf.replace("Cash fell.", "Cash fell ........ 5"), [FOOT])  # a body page is not a contents page
    assert C.g6_4(docx, pdf.replace(FOOT[:half], FOOT[:half - 3], 1), [FOOT])     # part of a footer is not a footer


def test_money_tokens_and_values_are_step_13s_own():
    assert V.money_tokens("A $1,843,250 and ₹30.8 L and −$4,250.00, 41%") == ["$1,843,250", "₹30.8 L", "−$4,250.00"]
    import pg.render.crosscheck.values as mod
    src = Path(mod.__file__).read_text(encoding="utf-8") + Path(C.__file__).read_text(encoding="utf-8") \
        + Path(readers.__file__).read_text(encoding="utf-8")
    for mod_name in ("pg.render.placeholders", "pg.render.readback", "pg.render.document"):   # independent of step 12
        assert f"from {mod_name} import" not in src and f"import {mod_name}" not in src, mod_name


# --- Task G2: O2, O3, O8, O9 and R-096, each against its planted defect --------------------------------------------
# PLANTED: check -> the defect planted below. Every one must be caught; the clean job above passes all of them.
PLANTED = {
    "O2": "a model figure not in the registry; a wrong tag for its status; a money value not at scale 6; a type that "
          "differs from the registry; a count stored as 12.5",
    "O3": "a printed figure whose render-map tag differs from its model status; a figure with no tag",
    "O8": "a major issue still open; a judgment issue not judged; step 11 on another model; step 11 not passed",
    "O9": "a question still open",
    "R-096": "rising debt called good; owner transfers called profit (sentence and registry name); an operating net "
             "that subtracts loan repayments (sentence and registry formula); a debt metric not up_bad; zeros where "
             "data exists",
}

R096_DEFS = {
    "revenue_invoiced": {"display_name": "Revenue invoiced", "type": "money"},
    "financing_out": {"display_name": "Loan principal repaid", "type": "money", "polarity": "neutral",
                      "formula": "sum(records where doc_type = bank and direction = out and "
                                 "category = loan_principal_repaid)"},
    "financing_in": {"display_name": "Loans drawn", "type": "money", "polarity": "neutral",
                     "formula": "sum(records where doc_type = bank and direction = in and category = loan_drawn)"},
    "net_borrowing_flow": {"display_name": "Drawn minus repaid", "type": "money", "polarity": "up_bad",
                           "formula": "metric(financing_in) - metric(financing_out)"},
    "debt_outstanding": {"display_name": "Debt outstanding", "type": "money", "polarity": "up_bad",
                         "formula": "balance_owed()"},
    "related_party_out": {"display_name": "Paid to related parties", "type": "money",
                          "formula": "sum(records where doc_type in [bank, card] and direction = out and "
                                     "category = related_party_out)"},
    "operating_spend": {"display_name": "Operating spend", "type": "money", "polarity": "up_bad",
                        "formula": "sum(records where doc_type in [bank, card] and direction = out and "
                                   "label_flag:operating = yes and not category in [loan_principal_repaid])"},
    "operating_net": {"display_name": "Operating net", "type": "money", "polarity": "up_good",
                      "formula": "metric(revenue_invoiced) - metric(operating_spend)"},
    "invoice_count": {"display_name": "Invoices issued", "type": "count"},
    "rm_pct_of_sales": {"display_name": "Raw material as a share of sales", "type": "pct"},
}


def _row(mid, pid, value, mtype="money", status="verified", **extra):
    tag = {"verified": "V", "derived": "D", "assumption": "A", "not_measurable": None}[status]
    return dict({"id": mid, "period": pid, "value": value, "type": mtype, "status": status, "tag": tag,
                 "provenance": None, "depends_on": []}, **extra)


def _r096_model():
    return {"efm_sha256": rw.EFM_SHA, "metrics": [
        _row("net_borrowing_flow", "FY2025", "250000.000000"),
        _row("net_borrowing_flow", "FY2024", "-90000.000000"),
        _row("debt_outstanding", "FY2024", "800000.000000"), _row("debt_outstanding", "FY2025", "950000.000000"),
        _row("related_party_out", "FY2025", "120000.000000"), _row("financing_out", "FY2025", "60000.000000"),
        _row("operating_net", "FY2025", "40000.000000", status="derived"),
        _row("invoice_count", "FY2025", "0", mtype="count", provenance={"query_id": "q", "record_count": "31",
                                                                        "locators_ref": "p"}),
        _row("rm_pct_of_sales", "FY2025", None, mtype="pct", status="not_measurable"),
        _row("revenue_invoiced", "FY2025", "1843250.000000")]}


def test_o2_registry_declarations_catch_each_planted_model_defect(rendered):
    j, r = rendered
    assert C.o2(j.model, j.metric_defs) == []
    plants = {
        "not a metric in the registry": _row("made_up_metric", "FY2025", "1.000000"),
        "tagged 'V'": dict(_row("contribution_pct", "FY2025", "0.3125000000", mtype="pct", status="derived"),
                           tag="V"),
        "exactly 6 decimal places": _row("revenue_invoiced", "FY2025", "1843250.00"),
        "the registry 'money'": _row("raw_material_spend", "FY2025", "96500.0000000000", mtype="ratio"),
        "exactly 0 decimal places": _row("purchase_bill_count", "FY2025", "12.5", mtype="count"),
    }
    for want, row in plants.items():
        model = copy.deepcopy(j.model)
        model["metrics"].append(row)
        fails = C.o2(model, j.metric_defs)
        assert any(want in f for f in fails), (want, fails)
        assert "O2" in failed_ids(run(replace(j, model=model), r))


def test_o3_every_printed_figure_carries_its_tag(rendered):
    j, r = rendered
    assert C.o3(r["map"], j.model) == []
    m = copy.deepcopy(r["map"])
    e = next(e for e in m["entries"] if e["raw"] == "{{m:revenue_invoiced@FY2025}}")
    e["tag"] = "D"                                                        # the model says verified -> V
    assert "O3" in failed_ids(run(j, r, render_map=m))
    m2 = copy.deepcopy(r["map"])
    t = next(e for e in m2["entries"] if e["raw"].startswith("{{block:target_and_date:"))
    t["tag"] = None
    assert any("without a V, D or A tag" in f for f in C.o3(m2, j.model))


def test_o8_red_team_must_be_clear_on_this_model(rendered):
    j, r = rendered
    assert C.o8(CLEAN_RED_TEAM, rw.EFM_SHA) == []
    open_major = copy.deepcopy(CLEAN_RED_TEAM)
    open_major["issues"][1]["status"] = "replied"
    unjudged = copy.deepcopy(CLEAN_RED_TEAM)
    unjudged["issues"].append({"id": "I-4", "severity": "minor", "kind": "judgment", "finding_kind": "label",
                               "status": "open"})
    other_model = copy.deepcopy(CLEAN_RED_TEAM)
    other_model["step"]["efm_sha256"] = "6" * 64
    not_passed = copy.deepcopy(CLEAN_RED_TEAM)
    not_passed["step"]["status"] = "replying"
    for plant, want in ((open_major, "is still replied"), (unjudged, "no person has judged"),
                        (other_model, "another version"), (not_passed, "not passed")):
        assert any(want in f for f in C.o8(plant, rw.EFM_SHA)), want
        assert "O8" in failed_ids(run(j, r, red_team=plant))
    assert C.o8({"step": None, "issues": []}, rw.EFM_SHA)                 # step 11 never ran


def test_o9_an_open_question_fails_and_unread_state_is_pending(rendered):
    j, r = rendered
    plant = CLEAN_QUESTIONS + [{"id": "q3", "ordinal": 3, "kind": "gap", "status": "open"}]
    assert "O9" in failed_ids(run(j, r, questions=plant))
    rep = run(j, r, questions=None, red_team=None)                        # not read -> pending, never passed
    assert {"O8", "O9"} <= {p["check_id"] for p in rep.pending}
    assert not {"O8", "O9"} & {c["check_id"] for c in rep.checks}


def test_r096_each_planted_defect_is_caught():
    model = _r096_model()
    clean = ("## The bottom line\n\nBorrowing rose to {{m:net_borrowing_flow@FY2025}}, which adds to the debt.\n\n"
             "Operating net was {{m:operating_net@FY2025}} before any loan payment.\n")
    assert r096.playbook_problems(clean, model, R096_DEFS) == []
    assert r096.registry_problems(R096_DEFS) == []
    sentences = {
        "debt_good": "Borrowing rose to {{m:net_borrowing_flow@FY2025}}, a healthy sign.",
        "debt_good ": "Debt went from {{m:debt_outstanding@FY2024}} to {{m:debt_outstanding@FY2025}}: an improvement.",
        "owner_profit": "The owners took {{m:related_party_out@FY2025}} of profit.",
        "op_net_loans": "Op. Net after loans was {{m:financing_out@FY2025}} lower.",
    }
    for kind, s in sentences.items():
        fails = r096.playbook_problems(f"## Part\n\n{s}\n", model, R096_DEFS)
        assert any(f.startswith(kind.strip()) for f in fails), (kind, fails)
    # repaying debt (net borrowing below zero) may be called good
    assert r096.playbook_problems("Net borrowing was {{m:net_borrowing_flow@FY2024}}, a good result.", model,
                                  R096_DEFS) == []
    regs = {
        "op_net_loans": {"operating_net": dict(R096_DEFS["operating_net"],
                                               formula="metric(revenue_invoiced) - metric(operating_spend) - "
                                                       "metric(financing_out)")},
        "owner_profit": {"related_party_out": dict(R096_DEFS["related_party_out"], display_name="Owner profit")},
        "debt_good": {"net_borrowing_flow": dict(R096_DEFS["net_borrowing_flow"], polarity="up_good")},
    }
    for kind, change in regs.items():
        fails = r096.registry_problems(R096_DEFS | change)
        assert any(f.startswith(kind) for f in fails), (kind, fails)


def test_r096_zero_where_data_exists_is_caught():
    model = _r096_model()
    entries = [{"section": "s3", "raw": "{{m:rm_pct_of_sales@FY2025}}", "text": "0%", "tag": None},
               {"section": "s3", "raw": "{{m:revenue_invoiced@FY2025}}", "text": "$0", "tag": "V"},
               {"section": "s3", "raw": "{{m:invoice_count@FY2025}}", "text": "0", "tag": "V"},
               {"section": "s3", "raw": "{{m:related_party_out@FY2025}}", "text": "$120,000", "tag": "V"}]
    fails = r096.zero_problems({"entries": entries}, model)
    assert len(fails) == 3 and all(f.startswith("zero_with_data") for f in fails), fails
    assert any("not measurable" in f for f in fails) and any("31 records" in f for f in fails)


def test_r096_runs_inside_step13_and_the_real_registry_is_clean(rendered):
    from pg.render.placeholders import registry_metric_defs

    real = registry_metric_defs()
    tables = X.registry_tables()
    assert any(c["id"] == "operating_net" for t in tables for c in t.get("columns") or [])
    assert r096.registry_problems(real, tables) == []
    cl = r096.classes(real)
    assert "operating_margin" in cl["op_net"] and "net_borrowing_flow" in cl["loan"]
    assert "financing_out" in cl["loan"] and "related_party_out" in cl["owner"]
    assert "operating_margin" not in cl["loan"] and "money_out" not in cl["owner"]
    planted = copy.deepcopy(tables)
    col = next(c for t in planted for c in t.get("columns") or [] if c["id"] == "operating_net")
    col["formula"] = "metric(revenue_invoiced) - metric(operating_spend) - metric(financing_out)"   # loans taken off
    assert any("month_wise" in f for f in r096.registry_problems(real, planted))
    j, r = rendered
    md = r["md"].replace("Cut waste.", "Cut waste. Op. Net fell by {{m:net_borrowing_flow@FY2025}}.")
    assert md != r["md"]
    model = copy.deepcopy(j.model)
    model["metrics"].append(_row("net_borrowing_flow", "FY2025", "250000.000000"))
    defs = dict(j.metric_defs, net_borrowing_flow=R096_DEFS["net_borrowing_flow"])
    assert "R-096" in failed_ids(run(replace(j, model=model), r, playbook_md=md, registry_defs=defs))


def test_every_planted_defect_has_a_test():
    names = {n.replace("_", "") for n in globals() if n.startswith("test_")}
    for check in PLANTED:
        key = check.lower().replace("-", "")
        assert any(key in n for n in names), check


# --- Task G3: O2 re-runs the blocking X-tests and step 8's identities on the final model --------------------------
PLANTED["O2-xtests"] = ("categories that no longer add up to money out (X-01); a closing balance that is not next "
                           "year's opening (X-05); sources that do not equal uses (X-04); a blocking X-test step 8 "
                           "recorded as failed")


def _m8(mid, pid, value):
    return {"id": mid, "period": pid, "value": value, "type": "money", "status": "verified", "tag": "V",
            "provenance": None, "depends_on": []}


def _step8_model():
    """A final model in step 8's shape: bank figures and the category_out / category_in / month_wise tables, every
    identity holding. FY2024: 1000 + 900 - 700 = 1200; FY2025: 1200 + 1000 - 700 = 1500."""
    figs = {"FY2024": {"money_in": "900", "money_out": "700", "operating_spend": "600", "opening_cash": "1000",
                       "closing_cash": "1200", "bank_in_total": "900", "bank_out_total": "700",
                       "revenue_invoiced": "800"},
            "FY2025": {"money_in": "1000", "money_out": "700", "operating_spend": "650", "opening_cash": "1200",
                       "closing_cash": "1500", "bank_in_total": "1000", "bank_out_total": "700",
                       "revenue_invoiced": "950"},
            "ALL": {"money_in": "1900", "money_out": "1400", "operating_spend": "1250", "opening_cash": "1000",
                    "closing_cash": "1500", "bank_in_total": "1900", "bank_out_total": "1400",
                    "revenue_invoiced": "1750"}}
    out = {"FY2024": [("rent", "600"), ("loan_principal_repaid", "100")],
           "FY2025": [("rent", "650"), ("loan_principal_repaid", "50")],
           "ALL": [("rent", "1250"), ("loan_principal_repaid", "150")]}
    months = {"FY2024": ["500", "300"], "FY2025": ["450", "500"], "ALL": ["500", "300", "450", "500"]}
    return {"efm_sha256": rw.EFM_SHA, "job_id": "J-TEST-0012", "periods": ["FY2024", "FY2025"],
            "metrics": [_m8(mid, p, f"{v}.000000") for p, row in figs.items() for mid, v in row.items()],
            "tables": {"category_out": {p: [{"key": k, "amount": f"{v}.000000"} for k, v in rows]
                                        for p, rows in out.items()},
                       "category_in": {p: [{"key": "customer_receipts", "amount": figs[p]["money_in"] + ".000000"}]
                                       for p in figs},
                       "month_wise": {p: [{"revenue_invoiced": f"{v}.000000"} for v in vs]
                                      for p, vs in months.items()}},
            "xtests": [{"id": "X-01", "period": "FY2025", "type": "block", "result": "pass", "detail": {}},
                       {"id": "X-06", "period": "FY2025", "type": "question", "result": "question", "detail": {}}]}


def test_o2_xtests_the_identities_hold_on_a_clean_final_model():
    fails, pending, rows = C.o2_xtests(_step8_model())
    assert fails == [] and pending is None
    assert rows == 13                         # X-01 … X-04 for two years and ALL, and one cash X-05


def test_o2_xtests_each_planted_failing_blocking_xtest_fails_o2_at_step_13(rendered):
    j, r = rendered
    plants = {}
    m = _step8_model()
    m["tables"]["category_out"]["FY2025"][0]["amount"] = "640.000000"           # categories != money out
    plants["X-01@FY2025"] = m
    m = _step8_model()
    next(x for x in m["metrics"] if x["id"] == "opening_cash" and x["period"] == "FY2025")["value"] = "1190.000000"
    plants["X-05@FY2024->FY2025"] = m                                          # and sources != uses in FY2025
    m = _step8_model()
    next(x for x in m["metrics"] if x["id"] == "closing_cash" and x["period"] == "ALL")["value"] = "1400.000000"
    plants["X-04@ALL"] = m
    m = _step8_model()
    m["xtests"].append({"id": "X-08", "period": "FY2025", "type": "block", "result": "fail", "detail": {}})
    plants["X-08@FY2025"] = m
    for want, model in plants.items():
        fails, _pending, _rows = C.o2_xtests(model)
        assert any(want in f for f in fails), (want, fails)
        rep = run(replace(j, model=model), r, registry_defs=X.registry_defs())
        assert any(c["check_id"] == "O2" and want in c["note"] for c in rep.failed), want


def test_o2_xtests_without_step8_tables_is_pending_never_passed(rendered):
    j, r = rendered
    rep = run(j, r)                                      # the render world's model has no step-8 tables
    assert "O2 (step-8 identities)" in {p["check_id"] for p in rep.pending}
    assert "O2" in {c["check_id"] for c in rep.checks}  # the registry part still runs


def test_o2_reads_registry_table_rows_and_aliases_as_the_input_gate_does(tmp_path, monkeypatch):
    from tests.registry_copy import use_real_registry

    use_real_registry(tmp_path, monkeypatch)
    rows = X.registry_rows()
    assert rows["category_out[rent]"]["type"] == "money" and "category_out[made_up]" not in rows
    assert rows["operating_net"]["alias_of"] == "operating_margin"
    model = {"metrics": [_m8("category_out[rent]", "FY2024", "600.000000"),
                         _m8("category_out[made_up]", "FY2024", "1.000000")]}
    fails = C.o2(model, X.registry_defs(), rows)
    assert fails == ["category_out[made_up]@FY2024: not a metric in the registry"]


# --- checks taken over from testing-mvp's step 13 (D146): each with the defect it must catch -------------------------

def test_o1_a_percentage_or_count_code_did_not_fill_is_caught(rendered):
    j, r = rendered
    assert C.o1_stray({"playbook text": r["filled"], "html": readers.html_text(r["html"])}, r["filled"], r["md"],
                      r["map"]) == []
    for planted, want in (("Cut waste by 12.5%.", "'12.5%'"), ("Cut waste by `48`.", "'48'"),
                          ("Cut waste by `35 days`.", "'35 days'"), ("Cut waste, 31.3% of it.", "'31.3%'")):
        rep = run(j, r, filled_md=r["filled"].replace("Cut waste.", planted))
        assert any(c["check_id"] == "O1" and want in c["note"] for c in rep.failed), planted
    html = r["html"].replace("Cut waste.", "Cut waste by 12.5%.")              # in one copy only
    assert any(c["check_id"] == "O1" and c["note"].startswith("html: ") for c in run(j, r, html=html).failed)


PANEL_MD = "Sales were {{m:revenue_invoiced@FY2025}}."


def _panel(j, **over):
    import pg.render as R

    now = R.fill_section(PANEL_MD, R.RenderContext(j, "panel", "client"), wrap="plain")
    assert now.problems == []
    p = {"stored": now.text, "stored_markdown": PANEL_MD, "accepted": PANEL_MD, "fresh": now.text, "problems": [],
         "efm_sha256": rw.EFM_SHA,
         "figures": [{"section": "panel", "raw": f.raw, "text": f.text, "tag": f.tag} for f in now.figures]}
    return dict(p, **over)


def test_o1_the_stored_panel_is_what_its_accepted_text_gives_now(rendered):
    j, r = rendered
    clean = run(j, r, panel=_panel(j))
    assert clean.failed == [] and "O1 (Solution panel)" not in {p["check_id"] for p in clean.pending}
    good = _panel(j)
    wrong = [dict(f, text="$1.85M") for f in good["figures"]]
    for over, want in (({"stored": good["stored"].replace("$1.84M", "$1.85M")}, "not what the locked model gives"),
                       ({"stored_markdown": "Other text."}, "not the accepted panel text"),
                       ({"problems": ["the party has no name to print."]}, "panel: the party has no name"),
                       ({"figures": wrong}, "printed '$1.85M'")):
        rep = run(j, r, panel=_panel(j, **over))
        assert any(c["check_id"] == "O1" and want in c["note"] for c in rep.failed), want
    assert "G6-1" in failed_ids(run(j, r, panel=_panel(j, efm_sha256="6" * 64)))
    assert "G6-1" in failed_ids(run(j, r, panel=_panel(j, efm_sha256=None)))
    assert "O1 (Solution panel)" in {p["check_id"] for p in run(j, r).pending}          # unread is never a pass


def test_o2_the_model_is_the_locked_one_built_with_the_jobs_registry(rendered):
    from pg.analysis.input_gate.contract import model_sha256

    j, r = rendered
    model = dict(j.model, built_from={"registry": "reg-1:aa"})
    model["efm_sha256"] = sha = model_sha256(model)
    rec = {"efm_sha256": sha, "registry_sha": "aa", "job_registry_sha": "aa"}
    assert C.o2_record(model, rec) == []
    changed = copy.deepcopy(model)
    changed["metrics"][0]["value"] = "1.000000"
    for m, c in ((changed, rec), (model, dict(rec, efm_sha256="0" * 64)), (dict(model, efm_sha256="0" * 64), rec)):
        assert any("fingerprint does not match" in f for f in C.o2_record(m, c))
    for over in ({"job_registry_sha": "bb"}, {"registry_sha": "bb"}):
        assert any("another metric registry" in f for f in C.o2_record(model, dict(rec, **over)))
    other = dict(model, built_from={"registry": "reg-1:bb"})
    other["efm_sha256"] = model_sha256(other)
    assert any("another metric registry" in f
               for f in C.o2_record(other, dict(rec, efm_sha256=other["efm_sha256"])))
    assert any("does not record" in f for f in C.o2_record(model, dict(rec, job_registry_sha=None)))
    assert "O2" in failed_ids(run(j, r, model_record=rec))                        # wired: this job's hash is made up
    assert "O2 (fingerprint and registry)" in {p["check_id"] for p in run(j, r).pending}


def _word(path: Path, heads: list[str], tables: int = 1, footer: str | None = "Data fingerprint: " + rw.EFM_SHA) -> Path:
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    body = '<w:p><w:pPr><w:pStyle w:val="TOC2"/></w:pPr><w:r><w:t>B</w:t></w:r></w:p>'      # the contents list
    body += "".join(f'<w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>{h}</w:t></w:r></w:p>' for h in heads)
    body += "<w:tbl/>" * tables
    body += f'<w:sectPr xmlns:r="{rel}"><w:footerReference r:id="rF"/></w:sectPr>' if footer is not None else ""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", f"<w:document {w}><w:body>{body}</w:body></w:document>")
        z.writestr("word/_rels/document.xml.rels",
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rF" Target="tivor_footer.xml"/></Relationships>')
        z.writestr("word/tivor_footer.xml", f"<w:ftr {w}><w:p><w:r><w:t>{footer}</w:t></w:r></w:p></w:ftr>")
        z.writestr("docProps/core.xml", '<c:coreProperties xmlns:c="http://schemas.openxmlformats.org/package/2006/'
                   f'metadata/core-properties"><c:keywords>efm_sha256:{rw.EFM_SHA}</c:keywords></c:coreProperties>')
    return path


def test_o6_word_headings_in_order_and_every_table(tmp_path):
    md = "## A\n\n### B `x`\n\n| a | b |\n|---|---|\n| c | d |\n"
    assert C.o6_docx(_word(tmp_path / "ok.docx", ["A", "B x"]), md) == []
    for n, (heads, tables, want) in enumerate(((["B x", "A"], 1, "out of order"), (["A"], 1, "B x"),
                                               (["A", "B x"], 0, "0 table(s), the playbook 1"))):
        assert any(want in f for f in C.o6_docx(_word(tmp_path / f"{n}.docx", heads, tables), md)), want


def test_g6_1_the_word_footer_carries_the_fingerprint(rendered, tmp_path):
    j, r = rendered

    def notes(footer):
        rep = run(j, r, docx_path=_word(tmp_path / "f.docx", ["A"], footer=footer))
        return [c["note"] for c in rep.failed if c["check_id"] == "G6-1"]
    assert notes("Data fingerprint: " + rw.EFM_SHA) == []
    assert any("docx footer word/tivor_footer.xml" in n for n in notes("TIVOR-FOOTER-TEXT"))
    assert any("differ" in n for n in notes("Data fingerprint: " + "6" * 64))
    assert any("docx footer" in n for n in notes(None))                                   # no footer at all


# --- taken over from dev's old step-13 tests before they are retired (owner, 2026-11-25) ---------------------------

def test_o1_every_amount_in_data_json_is_the_models(rendered):
    j, r = rendered
    dash = dashboard_stub.build(r["map"], j.model, j.metric_defs, j.currency)
    assert C.o1_data(dash, j.model) == []
    for amount in ("1843251.000000", None, "not a number"):
        wrong = copy.deepcopy(dash)
        wrong["figures"]["revenue_invoiced@FY2025"]["amount"] = amount
        fails = C.o1_data(wrong, j.model)
        assert fails and all(f.startswith(C.DASHBOARD) for f in fails), amount              # goes back to 12b
    wrong["figures"]["revenue_invoiced@FY2025"]["amount"] = "1843251.000000"
    assert "O1 (data.json)" in failed_ids(run(j, r, dashboard=wrong))


@pytest.mark.parametrize("word", ["DESIGN PREVIEW", "SAMPLE DATA", "made up", "sample client"])
def test_o10_preview_text_in_the_playbook_its_copies_or_the_panel_fails(rendered, word):
    j, r = rendered
    assert "O10 (playbook)" not in failed_ids(run(j, r, panel=_panel(j)))
    planted = r["filled"].replace("Cut waste.", f"Cut waste. {word}.")
    assert "O10 (playbook)" in failed_ids(run(j, r, filled_md=planted))
    assert "O10 (playbook)" in failed_ids(run(j, r, html=r["html"].replace("Cut waste.", f"{word}.")))
    assert "O10 (playbook)" in failed_ids(run(j, r, panel=_panel(j, stored=f"{word}: sales.")))
    assert C.o10_texts({"t": "It is made up of two parts."}, ["made up"], ["made up of"]) == []
    assert C.o10_texts({"t": "x"}, [])                                                      # no list never passes


def test_s7_the_panel_sells_nothing_and_holds_only_codes_link(rendered):
    from pg.prescribe.handoff import QUIET_LINK

    j, r = rendered
    assert "S-7" not in failed_ids(run(j, r, panel=_panel(j)))
    shown = {"sol": rw.solution("sol", True)}
    terms = X.selling_terms()
    assert C.s7_panel({"stored": "Sales.", "quiet_link": QUIET_LINK}, terms, shown) == []
    for panel, sols in (({"stored": "Buy our software."}, shown), ({"stored": "x", "quiet_link": "Talk to us"}, shown),
                        ({"stored": "x", "quiet_link": QUIET_LINK}, {"sol": rw.solution("sol", False)})):
        assert C.s7_panel(panel, terms, sols), panel
    assert "S-7" in failed_ids(run(j, r, panel=_panel(j, quiet_link="Talk to us")))


def test_s6_actions_out_of_order_fail():
    md = "{{block:target_and_date:A1}} {{block:target_and_date:A2}}"
    act = T.C.PlaybookAction
    assert C.s6(md, {"A1": act("A1", "shown", "strong", 1), "A2": act("A2", "shown", "weak", 2)}) == []
    assert C.s6(md, {"A1": act("A1", "shown", "strong", 2), "A2": act("A2", "shown", "weak", 1)})
    assert C.s6(md, {"A1": act("A1", "shown", "weak", 1), "A2": act("A2", "shown", "strong", 2)})
    assert C.s6(md, {"A1": act("A1", "shown", "strong", None), "A2": act("A2", "shown", "weak", 2)})


@pytest.mark.parametrize("solutions", [{}, {"ghost": rw.solution("ghost", False)},
                                       {"ghost": replace(rw.solution("ghost", True), test_verdict="fail")}])
def test_s8_a_solution_nobody_confirmed_fails(rendered, solutions):
    j, r = rendered
    m = copy.deepcopy(r["map"])
    m["entries"].append({"section": "s12_ghost", "raw": "code", "text": "A solution."})
    assert any("ghost" in c["note"] for c in run(replace(j, solutions=solutions), r, render_map=m).failed
               if c["check_id"] == "S-8")


def test_g6_the_html_copy_has_the_fingerprint_and_the_same_money(rendered):
    j, r = rendered
    other = r["html"].replace(rw.EFM_SHA, "9" * 64)
    assert other != r["html"] and "G6-1" in failed_ids(run(j, r, html=other))
    shown = next(e["text"] for e in r["map"]["entries"] if e["raw"] == "{{m:revenue_invoiced@FY2025}}")
    other = r["html"].replace(shown, "$1,843,000")
    assert other != r["html"]
    assert any(c["check_id"] == "G6-2" and c["note"].startswith("html: ") for c in run(j, r, html=other).failed)


def test_g6_5_is_pending_while_a_solution_is_shown_and_never_passed(rendered):
    j, r = rendered
    m = copy.deepcopy(r["map"])
    m["entries"].append({"section": "s12_sol_cash", "raw": "code", "text": "A solution."})
    rep = run(j, r, render_map=m)
    assert "G6-5" in {p["check_id"] for p in rep.pending} and "G6-5" not in {c["check_id"] for c in rep.checks}


def test_a_failure_in_one_section_names_it_and_one_about_whole_files_does_not(rendered):
    j, r = rendered

    def rows(check, **over):
        return {c.get("section") for c in run(j, r, **over).failed if c["check_id"] == check}
    md = r["md"].replace("Raise prices on the slowest lines.", "Raise prices on the 4 slowest lines.")
    assert md != r["md"] and rows("N-1", playbook_md=md) == {"s3"}
    assert len(rows("S-7", filled_md=r["filled"].replace("Cut waste.", "Cut waste with our software."))
               - {None}) == 1
    m = copy.deepcopy(r["map"])
    e = next(e for e in m["entries"] if e["raw"] == "{{m:revenue_invoiced@FY2025}}")
    e["tag"], e["text"] = "D", "$1"
    assert rows("O3", render_map=m) == {e["section"]} and rows("O1", render_map=m) >= {e["section"]}
    assert rows("N-1", panel=_panel(j, accepted="Sales were 5 times higher.")) == {"panel"}
    assert rows("S-7", panel=_panel(j, stored="Buy our software.")) == {"panel"}
    assert rows("G6-1", html=r["html"].replace(rw.EFM_SHA, "9" * 64)) == {None}             # whole files: no section
    assert rows("G6-2", html=r["html"].replace("$", "")) == {None}
    assert rows("O9", questions=[{"id": "q", "ordinal": 1, "kind": "gap", "status": "open"}]) == {None}


def test_the_limit_on_notes_never_loses_a_section():
    rep = C.Report()
    rep.add("N-1", [C.placed("s3", "x")] * 25 + [C.placed("s4", "y"), "whole"], "ok")
    assert {c.get("section") for c in rep.failed} == {"s3", "s4"} and len(rep.failed) == 21
