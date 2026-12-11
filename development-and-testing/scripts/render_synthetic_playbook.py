"""Render the synthetic playbook to Word and PDF and read both back (Task D; CI job `playbook-docs`).

    python development-and-testing/scripts/render_synthetic_playbook.py <out_dir>

Runs in the server image only (pandoc 3, WeasyPrint, python-docx): never on anyone's laptop (CLAUDE.md §5, D-67).
Writes playbook.md, playbook.filled.md, playbook.html, playbook.docx, playbook.pdf and checks.json into <out_dir>
(CI keeps the folder as an artifact for review) and exits 1 when a check fails:

    O6      DOCX and PDF open; heading tree intact; tables render; disclaimer on page one (04 §15)
    G6-1    the model hash in the DOCX properties and footer, the PDF metadata and footers, the HTML: all equal (04 §15)
    G6-4    DOCX text == PDF text, apart from pagination (04 §15)
    AT-7.6  every number came from a placeholder; no typed numbers (08 Phase 7)

The playbook is synthetic: the writer-gate baseline draft (development-and-testing/tests/render/defects/baseline.json)
on the made-up US world of tests/render/render_world.py, plus a customer table and section 12 with one confirmed
solution and its projection table. No real client name or figure (CLAUDE.md S6).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
for p in (REPO / "packages" / "py", REPO / "development-and-testing", REPO):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from pg.render import document as doc  # noqa: E402
from pg.render import readback as rb  # noqa: E402
from tests.render import playbook_defects as H  # noqa: E402
from tests.render import render_world as rw  # noqa: E402

TITLE, CLIENT, DATE = "Turnaround playbook", "Northwind Mills", "3 Nov 2026"     # made up
S12 = {
    "s12_intro": "The plan above works on its own. This part shows how software could make it stick.\n",
    "s12_sol_cash": ("## Late invoices are noticed late\n\nWaiting costs {{pj:sol_cash.cost_of_waiting}}.\n\n"
                     "{{t:projection_sol_cash@FY2025}}\n\n{{block:fair_note}}\n"),
}
TABLE_IN = "s5"
TABLE = "\n\n{{t:top_customers@FY2025}}\n"


def synthetic() -> tuple[dict[str, str], object]:
    """The writer's accepted texts (with placeholders) and the synthetic job."""
    base = H.load("baseline.json")
    sections = {sid: s["markdown_with_placeholders"] for sid, s in base["sections"].items() if sid != "panel"}
    sections[TABLE_IN] = sections[TABLE_IN].rstrip("\n") + TABLE
    sections.update(S12)
    world = H._world(base)
    job = rw.job(model=world.job.model, solutions={"sol_cash": rw.solution("sol_cash", True)})
    return sections, job


def run(out_dir: Path) -> dict:
    sections, job = synthetic()
    playbook = doc.assemble(sections, job)
    result = doc.render(playbook, job, out_dir, title=TITLE, client_name=CLIENT, generated_on=DATE)
    checks: dict[str, list[str]] = {}
    if result.problems:
        checks["fill"] = [f"{p.reason}: {p.message}" for p in result.problems]
        return checks
    missing = [f"{k}: {v}" for k, v in result.not_rendered.items()]
    if missing:
        checks["render"] = missing
        return checks
    docx, pdf = result.files["docx"], result.files["pdf"]
    page = result.files["html"].read_text(encoding="utf-8")
    filled = doc.fill(playbook, job, mode="client")
    efm = str(job.model["efm_sha256"])
    checks["O6"] = rb.o6(docx, pdf, section_titles=doc.contents_titles(filled.markdown), page=page,
                         disclaimer=job.copy["playbook_disclaimer"])
    checks["G6-1"] = rb.g6_1(docx, pdf, page=page, efm_sha256=efm)
    checks["G6-4"] = rb.g6_4(docx, pdf)
    checks["AT-7.6"] = rb.at_7_6(docx, pdf, writer_texts=sections, page=page)
    return checks


def main(argv: list[str]) -> int:
    out = Path(argv[1] if len(argv) > 1 else "playbook-out").resolve()
    out.mkdir(parents=True, exist_ok=True)
    checks = run(out)
    (out / "checks.json").write_text(json.dumps(checks, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for name, problems in checks.items():
        print(f"{name}: {'pass' if not problems else 'FAIL'}")
        for p in problems:
            print(f"  - {p}")
    return 0 if checks and all(not v for v in checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
