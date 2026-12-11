"""Task F: the playbook content code prints itself (02 §12.3; 04 §16 group 10, §17.1; 11 §3.11; 06 W-21, U-REC-10).

Planted defects, each must be caught:
    D-F1  an action whose `playbook_action` recommendation is not confirmed (blocked / missing) -> render refused
    D-F2  a decision that differed from our recommendation is missing from section 11 -> render refused
    D-F3  a radar item that was not tested and shown -> render refused
Plus: the section-2 radar part equals the dashboard block-6 data for the same fixture (block 6's drawing is not built:
apps/dashboard has no block-6 renderer yet, so the comparison is against its data contract, 11 §3.11). Synthetic only.
"""

from __future__ import annotations

import copy
import json
from dataclasses import replace
from pathlib import Path

import pytest

from pg.render import content as C
from pg.render import document as doc
from tests.render import render_world as rw

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "playbook" / "task_f"
BLOCK6 = json.loads((FIX / "block6_radar.json").read_text(encoding="utf-8"))

SECTIONS = {
    "s1": "## The bottom line\n\nSales invoiced was {{m:revenue_invoiced@FY2025}}.\n\n"
          "- Chase late payers. {{block:target_and_date:A1}}\n",
    "s2": "## What went wrong\n\n- Contribution as a share of sales was {{m:contribution_pct@FY2025}}.\n",
    "s3": "Raise prices on the slowest lines.\n", "s4": "Cut waste.\n", "s5": "Chase late payers.\n",
    "s6": "Name the depot.\n", "s7": "Sell more of the best line.\n", "s8": "Train the accounts lead.\n",
    "s9": "The roadmap.\n", "s10": "Never skip the weekly bank check.\n",
    "s11": "Every assumption is listed here.\n",
}
DECISIONS = (
    C.DifferingDecision("The question \"Should the one-off grant count as sales?\"", "leave it out of sales",
                        "count it as sales", "The grant repeats every year for this business."),
    C.DifferingDecision("An item on the sign-off list", "accepting it", "adding a note",
                        "The owner wants the rounding noted."),
)
FILES = (C.FileCheck("Every value was re-read by code, compared with a second reading, and checked by an AI against "
                     "the original pages.", one_source=False, name="bank-2025.pdf"),
         C.FileCheck("Every value was re-read by code and checked against the original cells.", one_source=True,
                     name="sales-2025.xlsx"))


def content(**over):
    kw = dict(radar=copy.deepcopy(BLOCK6), decisions=DECISIONS, file_checks=FILES,
              forecast_assumptions=("Prices rise no faster than last year.",))
    kw.update(over)
    return C.Content(**kw)


def job(**over):
    over.setdefault("content", content())
    return rw.job(**over)


def render(tmp_path, j, *, decisions=DECISIONS, block6=BLOCK6):
    pb = doc.assemble(SECTIONS, j)
    return doc.render(pb, j, tmp_path, title="Turnaround playbook", client_name="Harbor & Pine Provisions LLC",
                      generated_on="2026-11-21", decisions_record=decisions, block6=block6, check_block6=True)


def filled(j):
    return doc.fill(doc.assemble(SECTIONS, j), j).markdown


def section(md, sid, copy_=None):
    return C._section(md, doc.section_title(sid, copy_))


def kinds(problems):
    return [p.kind for p in problems]


# --- the clean fixture renders, with every part --------------------------------------------------------------------

def test_clean_fixture_renders_with_every_part(tmp_path):
    res = render(tmp_path, job())
    assert res.problems == []
    md = Path(res.files["filled_md"]).read_text(encoding="utf-8")
    s2, s11 = section(md, "s2"), section(md, "s11")
    c = rw.job().copy
    assert f"### {c['radar_part_heading']}" in s2
    assert s2.index("Contribution as a share of sales") < s2.index(c["radar_part_heading"])          # after the writer's text
    assert f"### {c['how_checked_heading']}" in s11 and "bank-2025.pdf: Every value" in s11
    assert c["best_practice_two_versions"] in s11                                # sales-2025.xlsx came in one version
    assert f"### {c['decisions_heading']}" in s11
    assert "Reason given: The grant repeats every year for this business." in s11
    assert "Spending stays at the average of the last six months." in s11       # radar forecast assumption
    assert "Prices rise no faster than last year." in s11                      # section 2a impact assumption
    assert s11.rstrip().endswith(c["playbook_disclaimer"])                       # the disclaimer stays last


def test_two_versions_sentence_only_when_a_file_came_in_one_version():
    c = rw.job().copy
    both = (replace(FILES[0]),)
    assert c["best_practice_two_versions"] not in C.how_we_checked(both, c)
    assert c["best_practice_two_versions"] in C.how_we_checked(FILES, c)


def test_no_decisions_prints_the_none_line():
    c = rw.job().copy
    assert c["decisions_none"] in section(filled(job(content=content(decisions=()))), "s11")


# --- D-F1: an unconfirmed action blocks the render (02 §12.3; W-21 step 12) ----------------------------------------

@pytest.mark.parametrize("row", [
    None,                                                                         # no recommendation row at all
    C.PlaybookAction("A1", "blocked", "moderate", 1, (), "A figure behind the recommendation could not be confirmed"),
    C.PlaybookAction("A1", "pending_confirm", "moderate", 1),
], ids=["missing", "blocked", "pending"])
def test_df1_unconfirmed_action_blocks_the_render(tmp_path, row):
    actions = {"A2": C.PlaybookAction("A2", "shown", "weak", 2)} | ({"A1": row} if row else {})
    res = render(tmp_path, job(playbook_actions=actions))
    assert "action_unconfirmed" in kinds(res.problems)
    assert {p.reason for p in res.problems} == {"EVIDENCE_UNCONFIRMED"}
    assert "docx" not in res.files and "filled_md" not in res.files              # nothing delivered


def test_df1_not_loaded_blocks_every_action(tmp_path):
    assert "action_unconfirmed" in kinds(render(tmp_path, job(playbook_actions=None)).problems)


def test_df1_confirmed_action_renders(tmp_path):
    md = Path(render(tmp_path, job()).files["filled_md"]).read_text(encoding="utf-8")
    assert "Target: 35 days (assumption) by 31 Mar 2027 (Owner)." in md.replace("`", "")


def test_u_rec_10_panel_uses_the_same_rows():
    """U-REC-10: the Solution panel prints the same action blocks, from the same confirmed rows."""
    from pg.render.placeholders import RenderContext, fill as fill_section

    text = "{{block:target_and_date:A1}}"
    ok = fill_section(text, RenderContext(job(), "panel", "client"))
    assert ok.problems == [] and ok.text == "Target: 35 days (assumption) by 31 Mar 2027 (Owner)."
    bad = fill_section(text, RenderContext(job(playbook_actions={}), "panel", "client"))
    assert kinds(bad.problems) == ["action_unconfirmed"]


# --- D-F2: a missing differing decision is caught against the answers record ---------------------------------------

def test_df2_missing_differing_decision_is_caught(tmp_path):
    planted = job(content=content(decisions=DECISIONS[:1]))                    # the loader lost the second one
    res = render(tmp_path, planted, decisions=DECISIONS)                         # the answers record has both
    assert kinds(res.problems) == ["differing_decision_missing"]
    assert "An item on the sign-off list" in res.problems[0].message


def test_df2_a_changed_reason_is_caught(tmp_path):
    wrong = (DECISIONS[0], replace(DECISIONS[1], reason="Someone else's reason."))
    res = render(tmp_path, job(content=content(decisions=wrong)), decisions=DECISIONS)
    assert kinds(res.problems) == ["differing_decision_missing"]


# --- D-F3: a radar item that was not tested is refused ------------------------------------------------------------

@pytest.mark.parametrize("status", ["proposed", "tested", None])
def test_df3_untested_radar_item_is_refused(tmp_path, status):
    radar = copy.deepcopy(BLOCK6)
    radar["items"][1]["status"] = status
    res = render(tmp_path, job(content=content(radar=radar)), block6=radar)
    assert "radar_not_tested" in kinds(res.problems)
    assert "filled_md" not in res.files


# --- the radar part equals dashboard block 6 (11 §3.11; step 13 G6) -----------------------------------------------

def test_radar_part_equals_block6_data():
    md = filled(job())
    assert C.radar_problems(md, BLOCK6, rw.job().copy, doc.section_title("s2")) == []
    s2 = section(md, "s2")
    for item in BLOCK6["items"]:
        assert item["headline"] in s2 and item["figure"]["display"] in s2 and item["next"] in s2
        for p in item["proof"]:
            assert f"`{p['display']}` ({p['where']})" in s2
    order = [s2.index(i["headline"]) for i in sorted(BLOCK6["items"], key=lambda i: i["order"])]
    assert order == sorted(order)                                                 # block 6's order


def test_radar_part_differing_from_block6_is_caught(tmp_path):
    other = copy.deepcopy(BLOCK6)
    other["items"][0]["figure"]["display"] = "$8,640"
    assert "radar_item_differs" in kinds(render(tmp_path, job(), block6=other).problems)
    fewer = copy.deepcopy(BLOCK6)
    fewer["items"] = fewer["items"][:1]
    assert "radar_item_differs" in kinds(render(tmp_path, job(), block6=fewer).problems)


def test_radar_off_prints_no_part_and_empty_state_prints_the_line():
    c = rw.job().copy
    off = {"include": False, "reason": "radar_off", "items": []}
    md = filled(job(content=content(radar=off)))
    assert c["radar_part_heading"] not in md
    assert C.radar_problems(md, off, c, doc.section_title("s2")) == []
    empty = {"include": False, "reason": "no_items", "items": [], "checked_count": "22"}
    s2 = section(filled(job(content=content(radar=empty))), "s2")
    assert "We also checked 22 other things you didn't ask about. None needs your attention now." in s2


def test_no_content_leaves_the_playbook_as_before():
    """A job without Task F records (content None) keeps the old text: no part is invented."""
    c = rw.job().copy
    md = filled(rw.job())
    assert c["radar_part_heading"] not in md and c["how_checked_heading"] not in md
