"""Panel C20 "What's coming", checked as the MCP server serves it (B-5; 15 §13.2; 03 §9.3, §9.6; 05 §3.2; 06 §13.3).

The panel is built from apps/panels into a temporary folder (never into the repo), then:
- it is one self-contained page: our script and styles inline, nothing else of ours loaded from anywhere;
- its only outside script is Chart.js 4.4.1 from cdnjs with SRI, and every outside address (scripts, and the Google
  Fonts import of tokens.css: U4, 03 allows that font service only) is in the CSP the MCP server declares for it
  (services/mcp/panels.py);
- its styles are greyscale (U4; the 06 §13.3 colour check), and the chart never falls back to Chart.js colours;
- the words people see (the copy module minus its technical block) carry no banned word (05 §3.2), and no figure:
  every figure on the panel is a display string served by code;
- the technical block explains each technical word in the registry's own plain words (05 §6.4.7).
Each check has a negative test that plants the failure it exists to catch.

Reads files only (no database). Skips, with the reason, where Node or apps/panels/node_modules is missing.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from tests.ui.test_ui_static import BANNED, colour_problems, find_banned

ROOT = Path(__file__).resolve().parents[3]
PANELS = ROOT / "apps" / "panels"
CHART_SRC = "https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js"
CHART_SRI = "sha512-CQBWl4fJHWbryGE+Pc7UAxWMUMNMWzWxF4SQo9CgkJIN1kx6djDQZjh3Y8SZ1d+6I+1zze6Z7kHXO7q3UyZAWw=="
NODE = shutil.which("node")
VITE = PANELS / "node_modules" / "vite" / "bin" / "vite.js"
NEEDS_NODE = pytest.mark.skipif(NODE is None or not VITE.exists(),
                                reason="Node or apps/panels/node_modules is missing: run pnpm install (runs in CI)")


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("panels")
    done = subprocess.run([NODE, str(VITE), "build", "--outDir", str(out), "--emptyOutDir", "--logLevel", "error"],
                          cwd=PANELS, capture_output=True, text=True, timeout=180)
    assert done.returncode == 0, done.stderr[-2000:]
    return out


@pytest.fixture(scope="module")
def copy() -> dict:
    """The panel's copy module as data (Node strips the types)."""
    src = (PANELS / "src" / "copy.ts").resolve().as_uri()
    done = subprocess.run([NODE, "--input-type=module", "-e",
                           f"const m = await import({json.dumps(src)}); "
                           "console.log(JSON.stringify({copy: m.copy, technical: m.technical}))"],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


def strings(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in strings(v)]
    return []


TAG = re.compile(r"<(script|link|img|iframe|source|video|audio|object|embed)\b[^>]*>", re.I)
ADDR = re.compile(r"""\b(?:src|href|data)\s*=\s*["']([^"']+)["']""", re.I)


def outside_refs(html: str) -> list[str]:
    """Every address a tag of the page loads (scripts' own code excluded: it is inline)."""
    page = re.sub(r"(<script\b[^>]*>)[\s\S]*?</script>", r"\1</script>", html, flags=re.I)
    page = re.sub(r"<style\b[^>]*>[\s\S]*?</style>", "", page, flags=re.I)
    return [a for t in TAG.finditer(page) for a in ADDR.findall(t.group(0))]


def styles(html: str) -> str:
    return "\n".join(re.findall(r"<style\b[^>]*>([\s\S]*?)</style>", html, flags=re.I))


def page_problems(html: str, allowed_domains: list[str]) -> list[str]:
    bad = []
    refs = outside_refs(html)
    for a in refs:
        if not any(a.startswith(d + "/") for d in allowed_domains):
            bad.append(f"loads {a!r}, which is not in the panel's CSP")
    scripts = re.findall(r"<script\b[^>]*\bsrc=[^>]*>", html, flags=re.I)
    if [s for s in scripts if CHART_SRC not in s] or len(scripts) != 1:
        bad.append(f"outside scripts other than Chart.js 4.4.1: {scripts}")
    for s in scripts:
        if f'integrity="{CHART_SRI}"' not in s or 'crossorigin="anonymous"' not in s:
            bad.append(f"Chart.js without its SRI hash: {s}")
    if re.search(r"<link\b[^>]*rel=[\"']?stylesheet", html, re.I):
        bad.append("a stylesheet linked from outside the page")
    for url in re.findall(r"@import\s*(?:url\()?\s*[\"']?([^\"')\s;]+)", styles(html)):
        if not any(url.startswith(d + "/") for d in allowed_domains):
            bad.append(f"imports {url!r}, which is not in the panel's CSP")
    if not re.search(r"<script type=\"module\">[\s\S]{1000,}?</script>", html):
        bad.append("the panel's own script is not inside the page")
    return bad


# ---------- the built page ----------

@NEEDS_NODE
def test_built_panel_is_one_self_contained_page(built: Path) -> None:
    assert sorted(p.name for p in built.rglob("*") if p.is_file()) == ["whats-coming.html"]
    from services.mcp import panels

    csp = panels.ui_meta()["ui"]["csp"]
    assert page_problems((built / "whats-coming.html").read_text(encoding="utf-8"), csp["resourceDomains"]) == []


@NEEDS_NODE
def test_built_panel_styles_are_greyscale(built: Path) -> None:
    css = styles((built / "whats-coming.html").read_text(encoding="utf-8"))
    assert "--series-line" in css                     # the token file is inside the page
    assert colour_problems(css, "whats-coming.html <style>") == []


@NEEDS_NODE
def test_built_panel_static_text_has_no_banned_word(built: Path) -> None:
    html = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", (built / "whats-coming.html").read_text(encoding="utf-8"),
                  flags=re.I)
    assert find_banned(re.sub(r"<[^>]+>", " ", html), BANNED) == []


def test_chart_never_falls_back_to_chartjs_colours() -> None:
    """Chart.js 4's colours plugin paints datasets blue and red when they name no colour: it is switched off, and
    every dataset names its border and fill from the tokens."""
    src = (PANELS / "src" / "whats-coming" / "chart.ts").read_text(encoding="utf-8")
    assert re.search(r"colors:\s*\{\s*enabled:\s*false\s*\}", src)
    datasets = [d for d in re.findall(r"\{\s*label:(?:[^{}]|\$\{[^{}]*\})*\}", src) if "data:" in d]   # history, middle, low, range,
    #                                                                                     floor, markers
    assert len(datasets) == 6
    for d in datasets:
        assert "borderColor:" in d and "backgroundColor:" in d, d
    assert colour_problems(src, "chart.ts") == []


# ---------- words and figures ----------

@NEEDS_NODE
def test_words_people_see_have_no_banned_word_and_no_figure(copy: dict) -> None:
    shown = strings(copy["copy"])
    assert len(shown) > 40
    assert find_banned("\n".join(shown), BANNED) == []
    assert [s for s in shown if re.search(r"\d", s)] == []      # figures come only from code's display strings


@NEEDS_NODE
def test_technical_words_carry_the_registrys_plain_words(copy: dict) -> None:
    measures = yaml.safe_load((ROOT / "registry" / "forecast_rules.yaml").read_text(encoding="utf-8"))
    found = {}

    def walk(node):
        if isinstance(node, dict):
            if "measures" in node and isinstance(node["measures"], dict):
                found.update(node["measures"])
            for v in node.values():
                walk(v)

    walk(measures)
    words = copy["technical"]["words"]
    assert {w["word"] for w in words} >= {"MASE", "Miss share", "Range held", "Interval score"}
    for w in words:
        assert w["plain"] == found[w["measure"]]["plain"], w["word"]
    heads = set(copy["technical"]["heads"].values())
    unexplained = [h for h in heads if find_banned(h, BANNED) or (h.isupper() and h not in {w["word"] for w in words})]
    assert unexplained == []


# ---------- negative tests: each check catches what it exists to catch ----------

def test_page_check_catches_outside_loads_and_missing_sri() -> None:
    good = (f'<script src="{CHART_SRC}" integrity="{CHART_SRI}" crossorigin="anonymous"></script>'
            f'<script type="module">{"x" * 1200}</script>')
    assert page_problems(good, ["https://cdnjs.cloudflare.com"]) == []
    assert page_problems(good.replace(CHART_SRI, "sha512-other"), ["https://cdnjs.cloudflare.com"])
    assert page_problems(good + '<script src="https://evil.example/x.js"></script>', ["https://cdnjs.cloudflare.com"])
    assert page_problems(good + '<link rel="stylesheet" href="https://fonts.example/a.css">',
                         ["https://cdnjs.cloudflare.com"])
    assert page_problems(good.replace("x" * 1200, ""), ["https://cdnjs.cloudflare.com"])   # our code not inside
    assert page_problems(good + '<img src="https://track.example/p.gif">', ["https://cdnjs.cloudflare.com"])
    fonts = '<style>@import url("https://fonts.googleapis.com/css2?family=Inter");</style>'
    assert page_problems(good + fonts, ["https://cdnjs.cloudflare.com", "https://fonts.googleapis.com"]) == []
    assert page_problems(good + fonts, ["https://cdnjs.cloudflare.com"])       # not declared: refused
    assert page_problems(good + '<style>@import "https://evil.example/a.css";</style>', ["https://cdnjs.cloudflare.com"])


def test_style_and_word_checks_catch_planted_failures() -> None:
    assert colour_problems(":root { --x: #1f6feb; }", "planted")
    assert colour_problems(".a { color: crimson; }", "planted")
    assert find_banned("Open the recipe", BANNED)
    assert [s for s in ["Act in 14 days"] if re.search(r"\d", s)]
