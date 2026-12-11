"""The rule checks flag real problems only (merge of Integrate-I2, 2026-10-28): a "#" inside a name is not a colour,
and a docstring that names a float SQL type is prose, not SQL."""

from __future__ import annotations

from scripts import rules


def test_a_hex_colour_is_found_but_a_name_with_a_hash_is_not():
    assert rules.COLOUR.search("color: #add;") and rules.COLOUR.search('fill="#1a2b3c"')
    assert not rules.COLOUR.search('quietBtn({ "data-action": "job#add-known-event" })')


def test_docstring_lines_cover_only_docstrings():
    text = '"""Engine B.\n\nDECIMAL division returns DOUBLE, so it is never used.\n"""\n\nSQL = "SELECT x::DOUBLE"\n'
    assert rules.docstring_lines(text) == {1, 2, 3, 4}
    assert 6 not in rules.docstring_lines(text)
