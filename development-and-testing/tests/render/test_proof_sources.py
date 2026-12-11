"""Gap 2 (owner's answer of 2026-11-23): the writer is served each file proof as the exact {{src:<file_id>:<place>}}.

Step 10 cites a place as a frozen record id (`<file_id>-R0042`), which holds the file but not the place. Code turns
each such proof into the placeholder, built from the frozen record's locator with the same `place_text` the Sources
list uses, so the writer copies it as given (write_playbook@v4 / write_panel@v4 "always name the file"). A record with
no usable place is left out of the writer's inputs and listed on the sign-off list. Every served proof must resolve.

Synthetic data only (S6): made-up file ids and places.
"""

from __future__ import annotations

import re
from types import SimpleNamespace

import pg.render as R
from pg.render import sources as SR
from services.orchestrator.write_step import proof_refs, proofs_left_out
from tests.render import render_world as rw

FA = "0b6c1f2e-1111-4a2b-9c3d-00000000000a"
FB = "0b6c1f2e-2222-4a2b-9c3d-00000000000b"
PLACES = [
    {"file_id": FA, "record_id": f"{FA}-R0001", "file_name": "Sales register.xlsx",
     "locator": {"kind": "xlsx", "sheet": "Sales", "cell": "G50"}},
    {"file_id": FB, "record_id": f"{FB}-R0001", "file_name": "Sales copy.xlsx",
     "locator": {"kind": "xlsx", "sheet": "Sales", "cell": "G50"}},                  # same place, second file
    {"file_id": FB, "record_id": f"{FB}-R0002", "file_name": "Sales copy.xlsx",
     "locator": {"kind": "pdf", "page": 3, "line": 12}},
    {"file_id": FB, "record_id": f"{FB}-R0003", "file_name": "Sales copy.xlsx",
     "locator": {"kind": "xml", "path": "/vouchers/7"}},                             # no place a reader can open
]
SRC = re.compile(r"\{\{src:[^{}]*\}\}")


def _world(recommendations):
    links, entries = SR.build(PLACES)
    return SimpleNamespace(proof_sources=SR.proof_sources(PLACES), recommendations=recommendations,
                           job=rw.job(source_links=links, source_entries=entries))


def _rec(rec_id, *evidence):
    return {"rec_id": rec_id, "recommendation": {"evidence": list(evidence)}}


def test_a_proof_is_built_from_the_record_locator_with_the_sources_place_wording():
    got = SR.proof_sources(PLACES)
    assert got[f"{FA}-R0001"] == "{{src:" + FA + ":Sales!G50}}"
    assert got[f"{FB}-R0001"] == "{{src:" + FB + ":Sales!G50}}"
    assert got[f"{FB}-R0002"] == "{{src:" + FB + ":page 3, line 12}}"
    assert got[f"{FB}-R0003"] is None                                     # no usable place: nothing is served


def test_a_place_that_does_not_read_back_through_the_grammar_is_not_served():
    assert SR.src_placeholder(FA, {"kind": "xlsx", "sheet": "A|B", "cell": "C1"}) is None
    assert SR.src_placeholder("not-a-file-id", {"kind": "xlsx", "sheet": "Sales", "cell": "G50"}) is None
    assert SR.src_placeholder(None, {"kind": "xlsx", "sheet": "Sales", "cell": "G50"}) is None


def test_the_writer_is_served_placeholders_for_file_proofs_and_ids_for_metric_proofs():
    world = _world([])
    served, left = proof_refs(world, [{"kind": "metric", "ref": "revenue_invoiced@FY2025"},
                                      {"kind": "file_locator", "ref": f"{FB}-R0001"},
                                      {"kind": "file_locator", "ref": {"kind": "pdf", "file_id": FB, "page": 3,
                                                                       "line": 12}}])
    assert served == ["revenue_invoiced@FY2025", "{{src:" + FB + ":Sales!G50}}", "{{src:" + FB + ":page 3, line 12}}"]
    assert left == []


def test_a_file_proof_with_no_usable_place_is_left_out_never_guessed():
    world = _world([])
    served, left = proof_refs(world, [{"kind": "file_locator", "ref": f"{FB}-R0003"},
                                      {"kind": "file_locator", "ref": f"{FB}-R9999"}])   # not in the frozen store
    assert served == [] and left == [f"{FB}-R0003", f"{FB}-R9999"]


def test_every_served_proof_resolves_to_its_own_file_and_place():
    world = _world([_rec("REC-1", *({"kind": "file_locator", "ref": p["record_id"]} for p in PLACES))])
    served = [x for r in world.recommendations for x in proof_refs(world, r["recommendation"]["evidence"])[0]]
    assert served and all(SRC.fullmatch(x) for x in served)
    for x in served:
        filled = R.fill_section(f"Proof: {x}.", R.RenderContext(world.job, "s3", "client"))
        assert filled.problems == [], x
        place = x[len("{{src:") + 37:-2]                                   # after "<uuid>:"
        assert f"[{place}](#src-" in filled.text, x
    # the two files' Sales!G50 land on two different Sources entries
    hrefs = {R.fill_section(x, R.RenderContext(world.job, "s3", "client")).text for x in served if "G50" in x}
    assert len(hrefs) == 2


def test_proofs_left_out_are_listed_for_sign_off_once_per_recommendation():
    world = _world([_rec("REC-1", {"kind": "file_locator", "ref": f"{FB}-R0003"},
                         {"kind": "file_locator", "ref": f"{FB}-R9999"}, {"kind": "metric", "ref": "x@FY2025"}),
                    _rec("REC-2", {"kind": "file_locator", "ref": f"{FA}-R0001"})])
    items = proofs_left_out(world)
    assert [(i["group"], i["check_id"], i["section"]) for i in items] == [("final_checks", "proof_place", None)]
    assert "REC-1" in items[0]["text"] and " 2 " in items[0]["text"] and "‹" not in items[0]["text"]


def test_the_sign_off_wording_is_the_owners_with_place_or_places_by_count():
    """Owner, 2026-11-24, word for word."""
    words = ("Recommendation {} cites {} in the files that we couldn't pin to a page, cell or line, so the writer didn't "
             "see those proofs. Check whether the recommendation still stands without them.")
    for n, said in ((1, "1 place"), (2, "2 places")):
        world = _world([_rec("REC-1", *({"kind": "file_locator", "ref": f"{FB}-R999{i}"} for i in range(n)))])
        assert [i["text"] for i in proofs_left_out(world)] == [words.format("REC-1", said)]
