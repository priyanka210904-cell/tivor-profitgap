"""U-CONF-04 (06; R-011; owner 2026-12-02, Q1 option a): the New job cards' confidence statements come only from
`evidence/confidence.yaml`, and each names what backs it: a design-phase result document (`design_result`: the
quoted words must appear in that document) or a result file of this build's own runners (`test_result`: 06 §2.4
shape, `"passed": true`). A statement whose backing is missing or failing reverts to its "Not yet tested" text.

The check runs here (CI): the committed file's `shown` must equal what the check gives, so the server, which reads
only `evidence/confidence.yaml` (it holds neither the documents nor the result files), shows what was proved.
`development-and-testing/scripts/confidence_check.py --write` brings `shown` up to date."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from pg import confidence as C

ROOT = Path(__file__).resolve().parents[3]
KEYS = ["direct", "bankfeed", "export", "document", "scan"]


@pytest.fixture(scope="module")
def doc():
    return C.load()


def test_every_data_type_has_a_statement_a_fallback_and_what_is_shown(doc):
    assert [s["key"] for s in doc["sources"]] == KEYS                      # the 01 §3.2 order
    for s in doc["sources"]:
        for part in ("statement", "not_yet_tested"):
            assert s[part]["short"].strip() and s[part]["why"].strip(), (s["key"], part)
        assert s["shown"] in ("statement", "not_yet_tested")
        assert "not yet tested" in s["not_yet_tested"]["short"].lower(), s["key"]


def test_the_committed_file_shows_exactly_what_its_backing_proves(doc):
    assert C.check(doc, ROOT) == {s["key"]: s["shown"] for s in doc["sources"]}, \
        "run development-and-testing/scripts/confidence_check.py --write"


def test_a_statement_without_backing_must_be_its_not_yet_tested_text(doc):
    for s in doc["sources"]:
        if not s.get("backing"):
            assert s["statement"] == s["not_yet_tested"], s["key"]


def test_today_the_measured_types_keep_their_wording_and_the_connections_say_not_yet_tested(doc):
    shown = C.check(doc, ROOT)
    assert shown == {"direct": "not_yet_tested", "bankfeed": "not_yet_tested", "export": "statement",
                     "document": "statement", "scan": "statement"}
    cards = C.cards(doc)
    assert "Not yet tested" in cards["direct"]["short"] and "Not yet tested" in cards["bankfeed"]["short"]
    assert "No wrong values in our tests" in cards["export"]["short"]


def _with(doc, key, backing):
    d = copy.deepcopy(doc)
    next(s for s in d["sources"] if s["key"] == key)["backing"] = backing
    return d


def test_a_quote_the_document_does_not_hold_reverts_the_statement(doc):
    bad = _with(doc, "export", [{"kind": "design_result", "path": "documentation/reference/72-exact-extraction.md",
                                 "quote": "a sentence that is not in the document"}])
    assert C.check(bad, ROOT)["export"] == "not_yet_tested"


def test_a_missing_backing_file_reverts_the_statement(doc):
    bad = _with(doc, "document", [{"kind": "design_result", "path": "documentation/reference/nowhere.md",
                                   "quote": "1,987"}])
    assert C.check(bad, ROOT)["document"] == "not_yet_tested"


def test_a_test_result_counts_only_when_it_passed(doc, tmp_path):
    res = tmp_path / "development-and-testing" / "test-results"
    res.mkdir(parents=True)
    (tmp_path / "evidence").mkdir()
    back = [{"kind": "test_result", "path": "development-and-testing/test-results/types.json"}]
    d = _with(doc, "export", back)
    assert C.check(d, tmp_path)["export"] == "not_yet_tested"            # missing
    (res / "types.json").write_text(json.dumps({"suite": "types", "passed": False}), encoding="utf-8")
    assert C.check(d, tmp_path)["export"] == "not_yet_tested"            # failing
    (res / "types.json").write_text("not json", encoding="utf-8")
    assert C.check(d, tmp_path)["export"] == "not_yet_tested"            # unreadable
    (res / "types.json").write_text(json.dumps({"suite": "types", "passed": True}), encoding="utf-8")
    assert C.check(d, tmp_path)["export"] == "statement"


def test_an_unknown_backing_kind_is_refused(doc):
    with pytest.raises(ValueError):
        C.check(_with(doc, "export", [{"kind": "hearsay", "path": "x"}]), ROOT)


def test_write_shown_reverts_a_failing_statement_and_cards_follow(doc):
    bad = _with(doc, "export", [{"kind": "design_result", "path": "documentation/reference/72-exact-extraction.md",
                                 "quote": "not in the document"}])
    fixed = C.write_shown(bad, ROOT)
    s = next(s for s in fixed["sources"] if s["key"] == "export")
    assert s["shown"] == "not_yet_tested"
    assert C.cards(fixed)["export"] == s["not_yet_tested"]


def test_the_api_serves_the_cards_from_the_evidence_file(doc):
    from services.api.routes import jobs

    cards = C.cards(doc)
    for t in jobs.sources_catalog():
        assert {"short": t["short"], "why": t["why"]} == cards[t["key"]], t["key"]
