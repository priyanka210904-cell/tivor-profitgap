"""The real metric registry for tests (Task G3): no test writes a registry of its own.

registry/metrics.yaml is still `status: draft` (owner approval pending, item 101), and the analysis input gate (S08)
only takes an approved registry. `approved_copy()` therefore writes the repo's registry/metrics.yaml and
registry/labels.yaml byte for byte into a temporary folder, changing exactly one line of metrics.yaml
(`status: draft` -> `status: approved`), and checks that drift: any other difference fails. `use_real_registry()`
points the gate (pg.analysis.input_gate.evidence.METRICS_REGISTRY) at that copy.

Negative tests of registry handling itself (an absent, draft or changed registry) still write their own file: they
test what the gate does with a bad registry, not a stand-in for the real one.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REAL = ROOT / "registry" / "metrics.yaml"
LABELS = ROOT / "registry" / "labels.yaml"
KEY_NUMBERS = ROOT / "build" / "registry-drafts" / "key_numbers.yaml"
DRAFT_LINE, APPROVED_LINE = b"status: draft\n", b"status: approved\n"


def _top_level(text: bytes, line: bytes) -> int:
    """How many lines of `text` are exactly `line` (the file's own status, not an indented entry's status)."""
    return sum(1 for row in text.splitlines(keepends=True) if row == line)


def approved_copy(folder: Path) -> Path:
    real = REAL.read_bytes().replace(b"\r\n", b"\n")
    assert _top_level(real, DRAFT_LINE) + _top_level(real, APPROVED_LINE) == 1, \
        "registry/metrics.yaml status line changed"
    rows = real.splitlines(keepends=True)
    copy = b"".join(APPROVED_LINE if row == DRAFT_LINE else row for row in rows)
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / "metrics.yaml"
    out.write_bytes(copy)
    (folder / "labels.yaml").write_bytes(LABELS.read_bytes())
    check_drift(out)
    return out


def check_drift(copy: Path) -> None:
    """The copy differs from the real registry in the status line only."""
    real = REAL.read_bytes().replace(b"\r\n", b"\n").splitlines()
    got = copy.read_bytes().replace(b"\r\n", b"\n").splitlines()
    diff = [(a, b) for a, b in zip(real, got) if a != b]
    assert len(real) == len(got) and all(a == DRAFT_LINE.strip() and b == APPROVED_LINE.strip() for a, b in diff), \
        f"the test registry drifted from registry/metrics.yaml: {diff[:3]}"


def use_real_registry(tmp_path: Path, monkeypatch) -> Path:
    from pg.analysis.input_gate import evidence

    path = approved_copy(tmp_path / "registry")
    monkeypatch.setattr(evidence, "METRICS_REGISTRY", path)
    return path


def use_real_registry_with_key_number_drafts(tmp_path: Path, monkeypatch) -> Path:
    """The approved copy plus the repo's own draft key-number definitions (build/registry-drafts/key_numbers.yaml,
    waiting for the owner), for step-12b tests: no pack has four registered key numbers yet (V-03). Nothing is made up
    here; once the owner approves the drafts they move to registry/metrics.yaml and this helper goes."""
    import yaml

    from pg.analysis.input_gate import evidence

    path = approved_copy(tmp_path / "registry")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data["metrics"] += yaml.safe_load(KEY_NUMBERS.read_text(encoding="utf-8"))["metrics"]
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    monkeypatch.setattr(evidence, "METRICS_REGISTRY", path)
    return path


def registry_ids() -> frozenset[str]:
    """Every id the real registry defines (metrics, aliases, table rows), as the gate reads them."""
    import yaml

    from pg.analysis.input_gate import evidence

    data = yaml.safe_load(REAL.read_text(encoding="utf-8"))
    cats = frozenset((yaml.safe_load(LABELS.read_text(encoding="utf-8")) or {}).get("categories") or {})
    return evidence.registry_ids(data, cats)


def unregistered(ids) -> list[str]:
    from pg.analysis.input_gate import evidence

    known = registry_ids()
    return sorted(i for i in set(ids) if not evidence.is_registered(i, known))


def registry_gap(*ids: str):
    """Mark a test that needs metric ids the real registry does not define (a registry gap for the owner, PROGRESS.md
    D137). The test is skipped as BLOCKED, naming the ids, only while they are missing: once the owner adds them to
    registry/metrics.yaml it runs again by itself. Never a stand-in registry (Task G3)."""
    import pytest

    missing = unregistered(ids)
    return pytest.mark.skipif(bool(missing), reason="BLOCKED: registry gap: " + ", ".join(missing)
                              + " not in registry/metrics.yaml (owner item, PROGRESS.md D137)")


def require_registered(*ids: str) -> None:
    """The same rule as registry_gap, for a fixture: skip every test that uses it as BLOCKED while ids are missing."""
    import pytest

    missing = unregistered(ids)
    if missing:
        pytest.skip("BLOCKED: registry gap: " + ", ".join(missing)
                    + " not in registry/metrics.yaml (owner item, PROGRESS.md D137)")
