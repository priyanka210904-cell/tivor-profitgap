"""The industry motif (CLAUDE.md §9.2 item 115 (5); 09 §8, §4.8; owner 2026-11-28 "build it now"): every one of the 13
packs names a pattern and a glyph the dashboard can draw (apps/dashboard/src/motif.ts, generated from the design
engine), no two packs share a pattern or a glyph, and step 12b's spec carries them in `pack.motif` and `header.glyph`
with the names the page draws. The page itself is checked in a real browser by tests/orchestrator/
test_rehearsal_10_to_13.py (each pack's own glyph and pattern drawn; SELF-47). Made-up data only."""

from __future__ import annotations

import json
import re
from pathlib import Path

from pg.prescribe import dashboard_spec as DS
from tests.prescribe.test_dashspec import _built

MOTIF_TS = Path(__file__).resolve().parents[3] / "apps" / "dashboard" / "src" / "motif.ts"


def drawable(name: str) -> set[str]:
    """The names the bundle can draw: the keys of GLYPHS or PATTERNS in motif.ts."""
    text = MOTIF_TS.read_text(encoding="utf-8")
    m = re.search(rf"export const {name}: [^=]+= (\{{.*?\n\}});", text, re.S)
    assert m, f"{name} not found in motif.ts"
    return set(json.loads(m.group(1)))


def looks() -> dict[str, dict]:
    return {pid: (DS.load_pack(pid)[0].get("look") or {}).get("motif") or {} for pid in DS.pack_ids()}


def test_every_pack_names_a_pattern_and_glyph_the_page_can_draw() -> None:
    packs = looks()
    assert len(packs) == 13
    patterns, glyphs = drawable("PATTERNS"), drawable("GLYPHS")
    assert len(patterns) == 13 and len(glyphs) == 13
    bad = {pid: m for pid, m in packs.items()
           if m.get("pattern_drawn_as") not in patterns or m.get("glyph_drawn_as") not in glyphs}
    assert bad == {}


def test_no_two_packs_share_a_pattern_or_a_glyph() -> None:
    packs = looks()
    assert len({m["pattern_drawn_as"] for m in packs.values()}) == 13
    assert len({m["glyph_drawn_as"] for m in packs.values()}) == 13


def test_the_spec_carries_the_drawn_names() -> None:
    built, ctx = _built()
    motif = looks()[ctx.pack_id]
    assert built["pack"]["motif"] == {"pattern": motif["pattern_drawn_as"], "glyph": motif["glyph_drawn_as"]}
    assert built["header"]["glyph"] == built["pack"]["glyph"] == motif["glyph_drawn_as"]
