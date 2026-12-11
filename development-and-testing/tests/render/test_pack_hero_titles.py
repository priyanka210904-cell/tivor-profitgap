"""Each pack's first-question hero title is a valid section title (owner, 2026-12-02: fix the six design-spec hero
titles that held digits, so the packs can be approved). A section title is 3 to 80 characters with no digit (SELF-45,
the dashboard's own self-test); the figures and the period stay in the section's subtitle. With a valid title the
pack's sample page shows the design's own title, not the registered default or "<pack>: the main picture"."""

from __future__ import annotations

import re

import pytest

from tests.render import pack_samples as P

pytestmark = pytest.mark.skipif(P.node_missing() is not None, reason=P.node_missing() or "")


def test_every_packs_first_hero_title_is_a_valid_section_title():
    bad = {}
    for pid, design in P.design_specs().items():
        title = design["sections"][design["questions"][0]["hero"]].get("title") or ""
        if re.search(r"[0-9]", title) or not 3 <= len(title) <= 80:
            bad[pid] = title
    assert bad == {}


def test_the_sample_page_then_uses_the_designs_own_title():
    for pid, design in P.design_specs().items():
        title = design["sections"][design["questions"][0]["hero"]]["title"]
        assert P._title(title, {"label": pid}, {}) == title, pid
