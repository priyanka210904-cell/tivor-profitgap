"""The pinned fonts cover every character the playbook prints (Task FU3; 04-PIPELINE.md §14.5, CLAUDE.md U4, §9.2
item 24).

IBM Plex Mono prints every figure (readback.figures_in_mono), so its character table must hold every character
pg.core.format can emit for every format id, currency and sign, plus what figure cells add (the projection table's
"→" and "="). Inter prints the body, so its table must hold printable ASCII, every character of code's fixed texts
(registry/copy.yaml), the synthetic playbook's text, and the typographic punctuation a writer may use. A character
missing from a font would print in a fallback font, or as a blank box: this test names it.

The fonts are read with fontTools from the files the server image installs (infra/docker/install_fonts.py), which
the image build has checked against their pinned SHA-256. Directory: PG_FONT_DIR, default /usr/local/share/fonts/tivor.
Where the fonts or fontTools are missing the test skips; with PG_REQUIRE_DOC_TOOLS=1 (CI job playbook-docs) it fails.
Synthetic data only (CLAUDE.md S6).
"""

from __future__ import annotations

import os
import sys
from decimal import Decimal
from pathlib import Path

import pytest

from pg.core.format import SYMBOLS, fmt

REPO = Path(__file__).resolve().parents[3]
FONT_DIR = Path(os.environ.get("PG_FONT_DIR", "/usr/local/share/fonts/tivor"))
REQUIRE = os.environ.get("PG_REQUIRE_DOC_TOOLS") == "1"

# Every format id of 04 §14.5 / pg.core.format.fmt with the currencies it accepts.
MONEY = {"money": ("INR", "USD"), "money_full": ("INR", "USD"), "money_short": ("INR", "USD"),
         "money_lakh": ("INR",), "money_cr": ("INR",), "money_k": ("USD",), "money_m": ("USD",)}
OTHER = (("pct", {"precision": 0}), ("pct", {"precision": 1, "sign": True}), ("points", {"precision": 2}),
         ("count", {"currency": "INR"}), ("count", {"currency": "USD"}), ("days", {}), ("ratio", {}))
VALUES = ("0", "1", "-1", "0.5", "-0.07", "12.345", "-987654.321", "3078720", "-123456789.99", "1000000000",
          "0.0049", "99999.95")
# What figure cells add around formatted values (pg.render.placeholders.projection_table; prescribe projections).
FIGURE_EXTRAS = "→ ="
# Punctuation an English writer may type in body text (beyond ASCII); the numeral scan keeps digits out of AI text.
WRITER_PUNCTUATION = "‘’“”–—…•· "


def figure_chars() -> set[str]:
    out: list[str] = []
    for value in VALUES:
        v = Decimal(value)
        for fid, currencies in MONEY.items():
            out += [fmt(v, fid, currency=c) for c in currencies]
        for fid, kw in OTHER:
            out.append(fmt(v, fid, **kw))
    out += list(SYMBOLS.values()) + [FIGURE_EXTRAS]
    sys.path.insert(0, str(REPO / "development-and-testing" / "scripts"))
    import render_synthetic_playbook as R
    from pg.render import document as doc
    from pg.render import readback as rb

    sections, job = R.synthetic()
    out += rb.figure_texts(doc.fill(doc.assemble(sections, job), job, mode="client").render_map)
    return set("".join(out)) - {"\n", "\r", "\t"}


def body_chars() -> set[str]:
    from pg.render import document as doc
    from pg.render import readback as rb
    from pg.render.placeholders import registry_copy

    sys.path.insert(0, str(REPO / "development-and-testing" / "scripts"))
    import render_synthetic_playbook as R

    sections, job = R.synthetic()
    filled = doc.fill(doc.assemble(sections, job), job, mode="client")
    page = doc.to_html(filled.markdown, efm_sha256="0" * 64, title=R.TITLE, client_name=R.CLIENT,
                       generated_on=R.DATE, copy=job.copy)
    text = "".join(chr(c) for c in range(0x20, 0x7F)) + WRITER_PUNCTUATION
    text += "".join(str(v) for v in registry_copy().values()) + rb.html_text(page)
    return set(text) - {"\n", "\r", "\t", "‹", "›"}      # ‹slot› marks are filled by code, never printed


def _fonts(prefix: str) -> list[Path]:
    files = sorted(FONT_DIR.glob(f"{prefix}-*.ttf")) if FONT_DIR.is_dir() else []
    msg = f"fonts not here: needs {FONT_DIR}/{prefix}-*.ttf (server image / CI)"
    try:
        import fontTools  # noqa: F401
    except ImportError:
        files, msg = [], "fontTools not here (server image / CI)"
    if not files:
        if REQUIRE:
            pytest.fail(msg)
        pytest.skip(msg)
    return files


def missing(files: list[Path], chars: set[str]) -> dict[str, list[str]]:
    """Per font file, the characters its cmap lacks (as 'U+XXXX c')."""
    from fontTools.ttLib import TTFont

    out = {}
    for f in files:
        cmap = TTFont(str(f), lazy=True).getBestCmap()
        gaps = sorted(c for c in chars if ord(c) not in cmap)
        if gaps:
            out[f.name] = [f"U+{ord(c):04X} {c}" for c in gaps]
    return out


def test_figure_characters_cover_what_the_formatter_emits():
    chars = figure_chars()
    for c in "0123456789,.₹$−+%×→=":
        assert c in chars, c
    assert "-" not in "".join(fmt(Decimal("-1"), f, currency="USD") for f in ("money", "money_k"))  # true minus only


def test_ibm_plex_mono_has_every_figure_character():
    assert missing(_fonts("IBMPlexMono"), figure_chars()) == {}


def test_inter_has_every_body_character():
    assert missing(_fonts("Inter"), body_chars()) == {}


def test_the_check_names_a_character_a_font_lacks(tmp_path):
    """Negative test: a font whose table holds only "A" lacks "₹" and "−", and missing() names both."""
    try:
        from fontTools.fontBuilder import FontBuilder
        from fontTools.pens.ttGlyphPen import TTGlyphPen
    except ImportError:
        if REQUIRE:
            pytest.fail("fontTools not here (server image / CI)")
        pytest.skip("fontTools not here (server image / CI)")
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder([".notdef", "A"])
    fb.setupCharacterMap({ord("A"): "A"})
    empty = TTGlyphPen(None).glyph()
    fb.setupGlyf({".notdef": empty, "A": empty})
    fb.setupHorizontalMetrics({".notdef": (500, 0), "A": (500, 0)})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({"familyName": "Test", "styleName": "Regular"})
    fb.setupOS2()
    fb.setupPost()
    path = tmp_path / "Test-Regular.ttf"
    fb.save(str(path))
    assert missing([path], {"A", "₹", "−"}) == {"Test-Regular.ttf": ["U+20B9 ₹", "U+2212 −"]}
