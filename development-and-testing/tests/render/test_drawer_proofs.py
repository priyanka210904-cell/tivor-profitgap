"""06 U-REC-10 on the drawn page (plan 2026-11-27 gap 3.5, owner's choice (a)): every Solution panel proof item opens
"where this number came from". A file-place proof item gets its own provenance.json entry (the file's name, the place,
the printed characters), the file id never reaches spec.json, and step 13 compares what each drawer showed with
provenance.json. Synthetic values only."""

from __future__ import annotations

import json

from pg.prescribe import dashdata
from pg.prescribe.dashspec import PLACE_KEYS, panel_plan, place_prov
from pg.render import pageshot
from pg.render.content_db import action_subject_id

JOB = "00000000-0000-4000-8000-000000000001"
FILE = "00000000-0000-4000-8000-0000000000f1"
LINK = {"file_id": FILE, "sheet": "Ledger", "cell": "F22"}


def _hand(proof):
    return {"job_id": JOB, "playbook_actions": [{
        "subject_id": action_subject_id(JOB, "A1"), "rec_id": "r1", "recommendation": {"strength": "strong"},
        "why": "w", "proof": proof, "what_would_change_our_mind": {}}]}


def _plan(proof, places):
    problems: list[str] = []
    panel = {"actions": [{"action_id": "A1", "order": "1"}], "targets": {}}
    fig = lambda mid, per: {"id": mid, "period": per, "prov": f"m:{mid}@{per}", "display": "$1.0M", "tag": "V"}
    return panel_plan(panel, _hand(proof), lambda x: x, fig, problems, places), problems


def test_place_prov_is_made_from_the_place_and_names_no_file() -> None:
    a = place_prov(LINK)
    assert a == place_prov(dict(LINK)) and a.startswith("place:") and FILE not in a
    assert place_prov(dict(LINK, cell="F23")) != a
    assert place_prov(dict(LINK, extra="x")) == a                # only the place keys make the id
    assert set(PLACE_KEYS) >= {"file_id", "page", "line", "sheet", "cell"}


def test_a_file_place_proof_item_gets_a_prov_and_a_team_only_place() -> None:
    places: dict = {}
    plan, problems = _plan([
        {"kind": "file_locator", "printed_value": "1,250.00", "link": LINK},
        {"kind": "metric", "link": {"metric_id": "revenue", "period_id": "FY2025"}}], places)
    assert problems == []
    item, metric = plan[0]["proof"]
    assert item["prov"] == place_prov(LINK) and item["where"] == "from your files" and FILE not in json.dumps(item)
    assert metric["figure"]["prov"] == "m:revenue@FY2025"
    assert places == {item["prov"]: {"link": {k: str(v) for k, v in LINK.items()}, "printed": "1,250.00"}}


def test_a_proof_item_without_a_file_id_gets_no_prov() -> None:
    places: dict = {}
    plan, _ = _plan([{"kind": "file_locator", "printed_value": "9.00", "link": {"sheet": "S"}}], places)
    assert "prov" not in plan[0]["proof"][0] and places == {}


def test_spec_json_never_holds_the_places_or_the_file_id() -> None:
    built = {"solutions_panel": {}, "places": {"place:x": {"link": LINK, "printed": "1"}}, "build_problems": []}
    out = json.dumps(dashdata.spec_json(built))
    assert "places" not in out and FILE not in out


def test_place_entries_name_the_file_and_the_printed_characters() -> None:
    prov = place_prov(LINK)
    entries, problems = dashdata.place_entries({prov: {"link": LINK, "printed": "1,250.00"}},
                                               lambda fid: {FILE: "ledger.xlsx"}[fid])
    assert problems == []
    assert entries[prov] == {"definition": dashdata.PRINTED_HERE, "check": dashdata.READ_AGAIN,
                             "records": [{"file": "ledger.xlsx", "sheet": "Ledger", "cell": "F22",
                                          "printed": "1,250.00"}]}
    assert FILE not in json.dumps(entries)


def test_a_file_not_of_this_job_is_a_problem_never_an_entry() -> None:
    def name_of(fid):
        raise KeyError(fid)
    entries, problems = dashdata.place_entries({"place:x": {"link": LINK, "printed": "1"}}, name_of)
    assert entries == {} and len(problems) == 1 and "could not be named" in problems[0]


# --- step 13: what the drawer showed against provenance.json ---------------------------------------------------

PLACE = place_prov(LINK)
SPEC = {"solutions_panel": {"actions": [{"proof": [
    {"kind": "file_locator", "printed_value": "1,250.00", "prov": PLACE},
    {"kind": "metric", "figure": {"prov": "m:revenue@FY2025"}},
    {"kind": "file_locator", "printed_value": "3.00"}]}]}}
PROV = {"entries": {
    PLACE: {"definition": dashdata.PRINTED_HERE, "check": dashdata.READ_AGAIN,
            "records": [{"file": "ledger.xlsx", "sheet": "Ledger", "cell": "F22", "printed": "1,250.00"}]},
    "m:revenue@FY2025": {"definition": "Money invoiced to customers.", "check": "Worked out twice."}}}


def _seen(**plant):
    good = [
        {"prov": PLACE, "kind": "place", "open": True, "errors": 0, "definition": dashdata.PRINTED_HERE,
         "check": dashdata.READ_AGAIN, "places": ["ledger.xlsx › Ledger › cell F22 › “1,250.00”"]},
        {"prov": "m:revenue@FY2025", "kind": "1", "open": True, "errors": 0,
         "definition": "Money invoiced to customers.", "check": "Worked out twice.", "places": []}]
    for k, v in plant.items():
        good[0][k] = v
    return good


def _drawn(proofs, done=True):
    d = pageshot.Drawn()
    for key in ((1440, "light"), (390, "dark")):
        d.probe[key] = {"done": done, "proofs": proofs}
    return d


def test_drawers_that_show_their_entries_pass() -> None:
    assert pageshot.drawer_problems(_drawn(_seen()), SPEC, PROV) == []


def test_a_drawer_that_did_not_open_fails() -> None:
    fails = pageshot.drawer_problems(_drawn(_seen(open=False)), SPEC, PROV)
    assert any("opened no drawer" in f for f in fails)


def test_a_console_error_on_opening_fails() -> None:
    assert any("console error" in f for f in pageshot.drawer_problems(_drawn(_seen(errors=1)), SPEC, PROV))


def test_a_drawer_with_the_wrong_definition_or_check_fails() -> None:
    assert any("definition" in f for f in pageshot.drawer_problems(_drawn(_seen(definition="x")), SPEC, PROV))
    assert any("its check" in f for f in pageshot.drawer_problems(_drawn(_seen(check=None)), SPEC, PROV))


def test_a_drawer_missing_the_file_or_the_printed_value_fails() -> None:
    for places in (["Ledger › cell F22 › “1,250.00”"], ["ledger.xlsx › Ledger › cell F22"], []):
        fails = pageshot.drawer_problems(_drawn(_seen(places=places)), SPEC, PROV)
        assert fails, places


def test_a_proof_item_with_no_entry_fails() -> None:
    prov = {"entries": {k: v for k, v in PROV["entries"].items() if k != PLACE}}
    assert any("no entry in provenance.json" in f for f in pageshot.drawer_problems(_drawn(_seen()), SPEC, prov))


def test_a_proof_item_not_clickable_on_the_page_fails() -> None:
    fails = pageshot.drawer_problems(_drawn(_seen()[1:]), SPEC, PROV)
    assert any("1 proof item(s) open a drawer on the page, the spec has 2" in f for f in fails)


def test_proofs_not_clicked_fail_and_an_unfinished_page_is_left_to_o5() -> None:
    d = pageshot.Drawn()
    d.probe[(1440, "light")] = {"done": True}
    assert pageshot.drawer_problems(d, SPEC, PROV) == ["1440 wide, light: the proof items were not clicked"]
    assert pageshot.drawer_problems(_drawn([], done=False), SPEC, PROV) == []
    assert pageshot.drawer_problems(pageshot.Drawn(not_run="no chromium"), SPEC, PROV) == []


def test_the_probe_clicks_every_proof_item_and_closes_the_drawer() -> None:
    assert "querySelectorAll('.pgd-action .pgd-proof__list [data-prov]')" in pageshot.PROBE
    assert "button[data-close]" in pageshot.PROBE and "proofs();" in pageshot.PROBE
