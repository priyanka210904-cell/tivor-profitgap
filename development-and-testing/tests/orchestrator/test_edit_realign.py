"""Edit the text: claims follow their sentence when a person adds or removes a sentence (PROGRESS D177)."""
from services.orchestrator.edit_text import realign

OLD = "First line here.\n\n- Leave it: no time.\n- Do it (recommended): costs {{m:cost@FY2025}}.\n\nLast line."
CLAIMS = [{"claim_id": f"c{n}", "cites": cites, "sentence_ref": f"markdown_with_placeholders:{n}", "tag": tag}
          for n, cites, tag in [(1, [], "NONE"), (2, [], "NONE"), (3, ["m:cost@FY2025"], "VERIFIED"), (4, ["F01"], "DERIVED")]]


def test_an_added_option_shifts_later_claims_and_gets_its_own():
    new = "First line here.\n\n- Leave it: no time.\n- Check first: catches errors.\n- Do it (recommended): costs {{m:cost@FY2025}}.\n\nLast line."
    claims, _ = realign(OLD, new, CLAIMS, [])
    by_ref = {c["sentence_ref"]: c for c in claims}
    assert by_ref["markdown_with_placeholders:4"]["claim_id"] == "c3"
    assert by_ref["markdown_with_placeholders:5"]["claim_id"] == "c4"
    assert by_ref["markdown_with_placeholders:3"]["cites"] == [] and by_ref["markdown_with_placeholders:3"]["tag"] == "NONE"


def test_a_removed_sentence_drops_its_claim_and_actions_follow():
    new = "First line here.\n\n- Do it (recommended): costs {{m:cost@FY2025}}.\n\nLast line."
    claims, acts = realign(OLD, new, CLAIMS, [{"action_id": "A1", "sentence_ref": "markdown_with_placeholders:3"}])
    assert sorted(c["claim_id"] for c in claims) == ["c1", "c3", "c4"]
    assert acts[0]["sentence_ref"] == "markdown_with_placeholders:2"


def test_a_new_sentence_with_a_figure_cites_it_with_the_known_tag():
    new = OLD.replace("Last line.", "Last line. Also {{m:cost@FY2025}} again.")
    claims, _ = realign(OLD, new, CLAIMS, [])
    added = [c for c in claims if c["claim_id"].startswith("e")]
    assert added and added[0]["cites"] == ["m:cost@FY2025"] and added[0]["tag"] == "VERIFIED"


def test_an_unchanged_text_keeps_exactly_its_claims():
    claims = [c for c in CLAIMS if c["claim_id"] != "c2"]          # a sentence the writer left without a claim
    out, _ = realign(OLD, OLD, claims, [])
    assert sorted(c["claim_id"] for c in out) == sorted(c["claim_id"] for c in claims)
