"""The client dashboard shell (apps/dashboard) holds no client figures, secrets, server code or environment reads
(CLAUDE.md S7; 04 §18.1, §19.5 D-T02, D-T07, D-T08; 02 §13.3), and none of the client-mode strings step 13's O10
looks for. Uses the step-15 outside probe's own bundle scan (pg.publish.probe.scan_bundle) on the shell's source
files, and on the built bundle when one exists (DASHBOARD_BUNDLE_DIR or apps/dashboard/dist). DB-free.

The rendered checks (figures printed as served, block order, "Not measurable" lines, the page self-test) are in
development-and-testing/tests/ui/dashboard.test.mjs (node --test, jsdom).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from pg.final_checks.core import PREVIEW_ONLY_MINIMUM
from pg.final_checks.dashboard import EDIT_CONTROLS
from pg.publish.probe import REPO, figure_strings, load_bundle, scan_bundle

SHELL = REPO / "apps" / "dashboard"
SRC = SHELL / "src"
PROJECTION = REPO / "packages" / "js" / "projection"

# A made-up job's figures (synthetic, S6): what scan_bundle would look for after a real publish.
FIGURES = [
    {"id": "revenue_invoiced", "period": "FY24-25", "amount": "4523100.00", "currency": "INR", "display": "₹45,23,100",
     "displayShort": "₹45.2 L", "tag": "V", "status": "verified", "prov": "revenue_invoiced@FY24-25"},
    {"id": "operating_spend", "period": "FY24-25", "amount": "3911877.50", "currency": "INR", "display": "₹39,11,877.50",
     "displayShort": "₹39.1 L", "tag": "D", "status": "derived", "prov": "operating_spend@FY24-25"},
]


def _sources() -> dict[str, str]:
    return {p.relative_to(REPO).as_posix(): p.read_text(encoding="utf-8")
            for p in sorted(SRC.rglob("*")) if p.is_file() and p.suffix in (".ts", ".css", ".html")}


def _literals(text: str) -> list[str]:
    text = re.sub(r"/\*[\s\S]*?\*/", "", text)
    text = re.sub(r"(^|[^:\"'`])//.*$", r"\1", text, flags=re.M)
    return [next(g for g in m.groups() if g is not None)
            for m in re.finditer(r'"((?:[^"\\\n]|\\.)*)"|\'((?:[^\'\\\n]|\\.)*)\'|`((?:[^`\\]|\\.)*)`', text)]


def test_the_shell_sources_pass_the_outside_bundle_checks() -> None:
    figures = figure_strings(json.dumps({"metrics": FIGURES}).encode())
    assert {"₹45,23,100", "4523100"} <= figures
    checks = scan_bundle(load_bundle(SHELL, False), figures)
    assert [c for c in checks if not c["pass"]] == [], checks
    assert len(checks) == 4


def test_the_built_bundle_passes_too_when_there_is_one() -> None:
    bundle = load_bundle()
    if not bundle.built:
        pytest.skip("no built dashboard bundle here (run `pnpm --filter @tivor/dashboard build`)")
    checks = scan_bundle(bundle, figure_strings(json.dumps({"metrics": FIGURES}).encode()))
    assert [c for c in checks if not c["pass"]] == [], checks


def test_the_shell_reads_only_the_dashboard_addresses() -> None:
    """After sign-in the page reads /v1/dashboards/<code> and its three files, nothing else (09 §7.2)."""
    text = "\n".join(_sources().values())
    assert re.findall(r"\bfetch\(", text) == ["fetch("]                       # one network door (load.ts)
    addresses = {s.split("?")[0] for s in _literals(text) if s.startswith("/") and not s.startswith("//")}
    assert addresses <= {"/v1/dashboards/", "/login", "/login/", "/"}, addresses
    for name in ("data.json", "provenance.json", "spec.json"):
        assert f'"{name}"' in _sources()["apps/dashboard/src/load.ts"]


def test_no_client_mode_strings_or_edit_controls_in_the_shell() -> None:
    """O10 (04 §15; 09 §7.9): the client page carries no preview string and no edit control. None is in the
    shell's sources, so none can be drawn."""
    for name, text in _sources().items():
        low = "\n".join(_literals(text)).lower() if name.endswith(".ts") else text.lower()
        hits = [s for s in PREVIEW_ONLY_MINIMUM if s.lower() in low]
        hits += [c for c in EDIT_CONTROLS if c.lower() in low]
        assert hits == [], f"{name}: {hits}"


def test_no_dynamic_code_and_no_numbers_typed_into_the_shell() -> None:
    """D-T07: no eval and no Function (the projection evaluator walks a parsed tree). D-T08 / S7: no money string
    and no long digit run (a typed figure) in the shell's sources."""
    texts = _sources() | {p.relative_to(REPO).as_posix(): p.read_text(encoding="utf-8") for p in PROJECTION.glob("*.ts")}
    for name, text in texts.items():
        code = re.sub(r"/\*[\s\S]*?\*/|//.*$", "", text, flags=re.M)
        assert not re.search(r"\beval\s*\(|new\s+Function\s*\(|\bFunction\s*\(", code), name
    for name, text in _sources().items():
        for s in _literals(text):
            assert not re.search(r"[₹$€£]\s?\d[\d,.]*\d", s), f"{name}: a money string {s!r}"   # "$1" is a regex group
            assert not re.search(r"\d{5,}", s), f"{name}: a long digit run {s!r}"


def test_the_shell_passes_the_colour_and_banned_word_rules() -> None:
    import importlib.util
    import sys

    path = REPO / "development-and-testing" / "scripts" / "rules.py"
    sys.path.insert(0, str(path.parent))
    try:
        spec = importlib.util.spec_from_file_location("tivor_rules_for_shell", path)
        rules = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rules)
    finally:
        sys.path.remove(str(path.parent))
    mine = [h for h in rules.colour() + rules.banned_words() if h.startswith("apps/dashboard/")]
    assert mine == []


@pytest.mark.parametrize("module", ["header", "solutions_panel", "question", "key_numbers", "money_basics", "evidence",
                                    "whats_coming", "radar", "fixes", "notes", "footer"])
def test_every_frame_block_has_a_drawer(module: str) -> None:
    """04 §19.2b: the shell draws every block of the base frame (block H and F by name, the rest from BLOCKS)."""
    frame = _sources()["apps/dashboard/src/frame/index.ts"]
    if module in ("header", "footer"):
        assert f'key === "{module}"' in frame
    else:
        start = frame.index("export const BLOCKS")
        blocks = frame[start:frame.index("};", start)]
        assert re.search(rf"\b{module}\b", blocks), module
