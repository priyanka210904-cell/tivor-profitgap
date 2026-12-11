"""06 PR-07 (R-145; CLAUDE.md §9.2 items 18 and 112): no LibreOffice in any image, devcontainer or dependency list.

The playbook PDF is made by WeasyPrint from the same HTML as the DOCX, and legacy .doc files are read directly, so
nothing may install LibreOffice (or its `soffice` / `unoconv` / `uno` parts). This scan runs anywhere; the server
image itself is checked in the CI job `playbook-docs` (test_playbook_documents.py). Comment lines are skipped, so a
file may say "No LibreOffice"."""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
BANNED = re.compile(r"libreoffice|soffice|unoconv|\bpython3?-uno\b|\bunoserver\b", re.IGNORECASE)
SELF = "test_no_libreoffice"                 # this file's own name, where ci.yml lists it
FILES = ["infra/docker/*", ".devcontainer/*", "requirements*.txt", "pyproject.toml", "package.json",
         "apps/*/package.json", "packages/js/*/package.json", "infra/render.yaml", "Makefile", ".github/workflows/*"]


def _files() -> list[Path]:
    out = []
    for pattern in FILES:
        out += [p for p in REPO.glob(pattern) if p.is_file()]
    return sorted(set(out))


def _hits_at(path: Path) -> list[int]:
    """Line numbers of non-comment lines naming LibreOffice or one of its parts."""
    return [n for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1)
            if not line.lstrip().startswith(("#", "//")) and BANNED.search(line.replace(SELF, ""))]


def test_pr_07_no_image_or_dependency_file_installs_libreoffice():
    files = _files()
    assert any(p.name == "Dockerfile.server" for p in files) and any(p.parent.name == ".devcontainer" for p in files)
    assert [f"{p.relative_to(REPO).as_posix()}:{n}" for p in files for n in _hits_at(p)] == []


def test_the_scan_catches_an_install_line(tmp_path):
    f = tmp_path / "Dockerfile"
    f.write_text("# No LibreOffice anywhere\nRUN apt-get install -y libreoffice-writer\n", encoding="utf-8")
    assert _hits_at(f) == [2]

