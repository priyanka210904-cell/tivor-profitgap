"""Static UI checks from pytest (Part E). The same rules as development-and-testing/tests/ui/static.test.mjs, so `pytest` covers them:

- banned words of build/05-UI.md §3.2 (parsed from the spec) in the console's one copy module
  (apps/web/src/copy.en.ts, minus its @technical block), the dev sample data and the built HTML;
- colour (06 §13.3, source level): every colour in the CSS, SVG and sources is a neutral grey (R = G = B);
- the item-106 sentence verbatim (read from CLAUDE.md) and every data type of item 103.

Checks on the build output skip with a clear reason when apps/web/dist is missing (run `npm run build`).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
WEB = ROOT / "apps" / "web"
KIT = ROOT / "packages" / "js" / "ui-kit"
DIST = WEB / "dist"
HERE = Path(__file__).resolve().parent
NEEDS_DIST = pytest.mark.skipif(
    not (DIST / "index.html").exists(), reason="apps/web/dist is missing: run `npm run build` in apps/web"
)


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _files(base: Path, exts: tuple[str, ...]) -> list[Path]:
    if not base.exists():
        return []
    return [p for p in base.rglob("*") if p.is_file() and p.suffix in exts and "node_modules" not in p.parts]


def banned_words() -> list[str]:
    md = _read(ROOT / "build" / "05-UI.md")
    start = md.index("### 3.2 Banned words on main screens")
    section = md[start : md.index("### 3.3", start)]
    words: list[str] = []
    for line in section.splitlines():
        m = re.match(r"^\|\s*([^|]+?)\s*\|\s*[^|]*\|\s*$", line)
        if not m or re.match(r"^(Banned|-+)$", m.group(1)):
            continue
        for part in re.sub(r"\([^)]*\)", "", m.group(1)).split(","):
            part = part.strip()
            if not part or '"' in part or "%" in part or re.match(r"^(any|a)\s", part, re.I):
                continue
            if part.lower() not in words:
                words.append(part.lower())
    return words


def find_banned(text: str, words: list[str]) -> list[str]:
    hits = []
    for w in words:
        m = re.search(r"(?<![\w-])" + re.escape(w) + r"(?![\w-])", text, re.I)
        if m:
            hits.append(f"{w}: ...{text[max(0, m.start() - 30) : m.end() + 30]!r}")
    return hits


LITERAL = re.compile(r'"((?:[^"\\\n]|\\.)*)"|\'((?:[^\'\\\n]|\\.)*)\'|`((?:[^`\\]|\\.)*)`')


def string_literals(src: str) -> list[str]:
    src = re.sub(r"/\*[\s\S]*?\*/", "", src)
    src = re.sub(r"(^|[^:\"'`])//.*$", r"\1", src, flags=re.M)
    return [next(g for g in m.groups() if g is not None) for m in LITERAL.finditer(src)]


def copy_main() -> str:
    src = _read(WEB / "src" / "copy.en.ts")
    src = re.sub(r"// @technical-start[\s\S]*?// @technical-end", "", src)
    return re.sub(r"// @dev-start[\s\S]*?// @dev-end", "", src)          # developer pages only (src/dev/)


CHROMATIC = set(json.loads(_read(HERE / "css_named_colours.json"))["chromatic"])
DECL = re.compile(
    r"(?:^|[;{\s])((?:-webkit-)?(?:color|background(?:-color)?|border(?:-[a-z]+)*|outline(?:-color)?|fill|stroke|"
    r"accent-color|caret-color|text-decoration(?:-color)?|box-shadow|column-rule(?:-color)?|stop-color|flood-color|"
    r"lighting-color))\s*[:=]\s*[\"']?([^;}\"']+)",
    re.I,
)


def colour_problems(text: str, label: str) -> list[str]:
    bad = []
    css = re.sub(r"/\*[\s\S]*?\*/", "", text)
    for m in re.finditer(r"#([0-9a-fA-F]{3,8})(?![0-9a-zA-Z_-])", css):
        h = m.group(1)
        if len(h) not in (3, 4, 6, 8):
            continue
        full = "".join(c * 2 for c in h[:3]) if len(h) <= 4 else h[:6]
        r, g, b = (int(full[i : i + 2], 16) for i in (0, 2, 4))
        if not (r == g == b):
            bad.append(f"{label}: #{h}")
    for m in re.finditer(r"rgba?\(\s*([\d.]+)[\s,]+([\d.]+)[\s,]+([\d.]+)", css, re.I):
        if not (m.group(1) == m.group(2) == m.group(3)):
            bad.append(f"{label}: {m.group(0)}")
    for m in re.finditer(r"hsla?\(\s*[\d.]+(?:deg)?[\s,]+([\d.]+)%", css, re.I):
        if float(m.group(1)) != 0:
            bad.append(f"{label}: {m.group(0)}")
    for m in re.finditer(r"\b(oklch|oklab|lch|lab|color)\(", css, re.I):
        bad.append(f"{label}: {m.group(0)}")
    for m in DECL.finditer(css):
        for word in re.findall(r"[a-z]+", m.group(2).lower()):
            if word in CHROMATIC:
                bad.append(f"{label}: {m.group(1)}: {m.group(2).strip()}")
    return bad


BANNED = banned_words()


def test_banned_list_parsed_from_spec() -> None:
    assert len(BANNED) >= 50
    for w in ("gate", "tester", "route", "model", "recipe", "provenance", "agent", "hash", "freeze", "template"):
        assert w in BANNED


def test_banned_words_absent_from_copy_module() -> None:
    assert find_banned("\n".join(string_literals(copy_main())), BANNED) == []


def test_banned_words_absent_from_sample_data() -> None:
    lits = [s for s in string_literals(_read(WEB / "src" / "api" / "mock.ts")) if re.search(r"\s", s)]
    assert find_banned("\n".join(lits), BANNED) == []


@NEEDS_DIST
def test_banned_words_absent_from_built_html() -> None:
    for f in _files(DIST, (".html",)):
        html = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", _read(f), flags=re.I)
        assert find_banned(re.sub(r"<[^>]+>", " ", html), BANNED) == [], f


def test_banned_scan_catches_jargon() -> None:
    """Negative test: the scanner finds banned words and leaves plain sentences alone."""
    assert find_banned("The tester passed the gate.", BANNED)
    assert find_banned("We checked every number against the original pages.", BANNED) == []


def test_colour_sources_are_grey() -> None:
    files = [ROOT / "packages" / "js" / "tokens" / "tokens.css", WEB / "index.html"]
    files += _files(KIT, (".css", ".svg", ".ts")) + _files(WEB / "src", (".css", ".ts")) + _files(WEB / "public", (".svg",))
    assert [p for f in files for p in colour_problems(_read(f), str(f.relative_to(ROOT)))] == []


@NEEDS_DIST
def test_colour_built_css_is_grey() -> None:
    css = _files(DIST / "assets", (".css",))
    assert css
    assert [p for f in css for p in colour_problems(_read(f), str(f.relative_to(ROOT)))] == []


def test_colour_check_catches_hue() -> None:
    """Negative test: the scanner refuses a coloured value in every notation and accepts greys."""
    for sample in (
        "a{color:#ff0000}",
        "a{background:rgb(10, 20, 30)}",
        "a{color:hsl(200, 50%, 50%)}",
        "a{border-color:teal}",
        "a{fill:oklch(0.7 0.1 200)}",
    ):
        assert colour_problems(sample, "sample"), sample
    assert colour_problems("a{color:#171717;background:rgba(0,0,0,.4);border:1px solid #FFF}", "grey") == []


def test_two_versions_sentence_verbatim() -> None:
    md = _read(ROOT / "CLAUDE.md")
    m = re.search(r'\| 106 \|[^|]*\|\s*The fixed sentence, verbatim everywhere: \*\*"([^"]+)"\*\*', md)
    assert m
    assert f'"{m.group(1)}"' in _read(WEB / "src" / "copy.en.ts")


def test_every_data_type_is_an_option() -> None:
    src = _read(WEB / "src" / "copy.en.ts")
    block = src[src.index("export const DATA_TYPES") : src.index("] as const;")]
    names = re.findall(r'name: "([^"]+)"', block)
    assert names == ["Connect their accounting software", "Connect their bank", "Export files", "Documents", "Scans and photos"]
    for x in (
        "QuickBooks Online", "Xero", "Zoho Books", "NetSuite", "Sage Intacct", "FreshBooks", "Tally Prime", "Plaid",
        "MX/Finicity", "India Account Aggregator", "CSV", "TSV", "TXT", "XLSX", "XLSM", "XLS", "Tally XML", "XBRL",
        "OFX", "QFX", ".qbo", "PDF with text", "DOCX", "DOC", "scanned PDF", "JPG", "JPEG", "PNG", "HEIC", "TIFF",
    ):
        assert x in block, x
