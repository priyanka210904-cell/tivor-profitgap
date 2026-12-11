"""The independent source of every step-13 check (06 X-11; R-043, X-17; CLAUDE.md N9: no circular checks).

Each check step 13 runs or holds pending names what it checks and what it compares that with. The comparison must be
independent of the thing checked: a printed total, another document (the locked model, the render map, another copy,
a stored record of an earlier step), the original cell, or a fixed rule (a registry list or a brief rule that the
output never writes). A check whose source is its own output fails registration (Source raises), and a check id with
no source here cannot be recorded (checks.Report.add / wait call require()).

A part of a check ("O1 (data.json)") takes its check's source ("O1") unless it has its own entry. `visual:*` ids are
the visual tester's findings on the PDF page images.

Scope: step 13 (the playbook's final checks). Other steps' gates are their owners'. The kind "fixed_rule" and the
wording of each entry are this build's reading of X-11 (default, owner can change; PROGRESS §7).
"""

from __future__ import annotations

from dataclasses import dataclass

KINDS = ("printed_total", "other_document", "original_cell", "fixed_rule")


@dataclass(frozen=True)
class Source:
    kind: str
    checks: str
    against: str

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"unknown source kind {self.kind!r}; one of {', '.join(KINDS)}")
        if not self.checks.strip() or not self.against.strip():
            raise ValueError("a check names what it checks and what it compares it with")
        if self.against.strip().lower() == self.checks.strip().lower():
            raise ValueError(f"circular check: {self.checks!r} compared with itself")


def _s(kind: str, checks: str, against: str) -> Source:
    return Source(kind, checks, against)


MODEL = "the locked model (EFM), worked out again by code from its stored figures"
SOURCES: dict[str, Source] = {
    "O1": _s("other_document", "every figure the playbook and the Solution panel print", MODEL),
    "O1 (data.json)": _s("other_document", "every model figure of the dashboard's data.json", MODEL),
    "N-1": _s("fixed_rule", "the writer's and the panel's text",
              "the numeral rule (04 §14.3): digits only from placeholders, the copy and the quote corpus"),
    "O2": _s("other_document", "the locked model",
             "the metric registry and the model contract, and step 8's identities run again by step 8's own code"),
    "O2 (fingerprint and registry)": _s("other_document", "the locked model's fingerprint and registry",
                                        "the job's stored version row of the locked model"),
    "O3": _s("other_document", "the V, D or A tag each printed figure carries",
             "the figure's status in the locked model"),
    "O3 (data.json)": _s("fixed_rule", "the dashboard's data.json",
                         "04 §19.4: every figure has a known tag and an entry in provenance.json"),
    "O3 (dashboard)": _s("other_document", "the badges and links on the drawn page", "provenance.json"),
    "UI-D02 (dashboard drawing)": _s("other_document", "the figures drawn on the page",
                                     "the locked model's rows (a table cell: data.json's string for it)"),
    "O4": _s("fixed_rule", "the playbook's headlines", "04 §14.4: no assumption in a headline without its caveat"),
    "O5": _s("fixed_rule", "the dashboard drawn in the browser",
             "04 §15 O5: no console error, failed load, colour pixel or sideways scroll; the year switch works"),
    "O6": _s("other_document", "the Word and PDF files", "the filled playbook text's headings and tables"),
    "O7": _s("fixed_rule", "the dashboard drawn in the browser", "the page's self-test rules (04 §19.4)"),
    "O8": _s("other_document", "the step-11 result", "the red-team issue ledger stored by step 11"),
    "O9": _s("other_document", "the job's questions", "the stored questions and their recorded answers"),
    "O10": _s("fixed_rule", "the playbook, the panel and the page files",
              "the preview-only word list (registry copy)"),
    "R-096": _s("fixed_rule", "the playbook text and the metric registry", "registry/final_checks.yaml (R-096)"),
    "R-096 (stale deploy)": _s("other_document", "the deployed dashboard bundle", "the latest render's hash"),
    "S-1": _s("fixed_rule", "the status words printed with each figure", "the registry copy's words for its tag"),
    "S-2": _s("other_document", "the dashboard's look", "the PDF page images, read by a separate visual tester"),
    "S-3": _s("other_document", "the dashboard's look", "the PDF page images, read by a separate visual tester"),
    "S-4": _s("fixed_rule", "the playbook's actions", "04 §14.4: every action has an owner, a target and a date"),
    "S-5": _s("fixed_rule", "the playbook's copies",
              "the disclaimer copy and the account numbers in the job's own files"),
    "S-6": _s("other_document", "the playbook's actions",
              "the confirmed recommendation rows stored for the job, strongest first"),
    "S-7": _s("fixed_rule", "the text outside section 12 and the panel", "the selling-terms list (registry copy)"),
    "S-8": _s("other_document", "section 12 and the radar part",
              "the builders' stored answers and the G10a / G10b results"),
    "G6-1": _s("other_document", "the fingerprint each output carries", "the locked model's own fingerprint"),
    "G6-2": _s("other_document", "the numbers in the html, the playbook text, the copies and the page data",
               "the render map recorded at step 12 from the locked model"),
    "G6-3": _s("other_document", "the labels in the dashboard data", "the playbook's render map"),
    "X-16 (storyline)": _s("other_document", "the playbook's storyline",
                           "step 8's X-16 rows of the locked model: each period with a net loan repayment and a tied "
                           "sources-and-uses table"),
    "G6-4": _s("other_document", "the Word file's text", "the PDF file's text, made separately"),
    "G6-5": _s("other_document", "section 12's projection tables", "block 7's projection on the page at the presets"),
    "G6-6": _s("other_document", "block 5b of the dashboard", "the playbook's printed section 2a"),
    "Block 6": _s("other_document", "block 6 of the dashboard", "the playbook's printed radar part"),
    "U-REC-10 (drawer)": _s("other_document", "the Solution panel's proof items on the drawn page",
                            "provenance.json's entries"),
    "U-REC-10 (panel plan)": _s("other_document", "the panel's plan on the page",
                                "the playbook's confirmed action blocks stored for the job"),
    "page solutions": _s("other_document", "block 7 of spec.json", "the builders' stored answers (confirmed solutions)"),
    "AT-7.6": _s("fixed_rule", "the Word and PDF files", "08 AT-7.6: both made from the same html in the server image"),
    "final_visual_test": _s("other_document", "the playbook and the dashboard as people see them",
                            "the PDF page images, read in a separate fresh session"),
    "visual": _s("other_document", "the playbook and the dashboard as people see them",
                 "the PDF page images, read in a separate fresh session"),
}


def source_of(check_id: str) -> Source | None:
    if check_id in SOURCES:
        return SOURCES[check_id]
    base = check_id.split(" (", 1)[0].split(":", 1)[0]
    return SOURCES.get(base)


def require(check_id: str) -> Source:
    s = source_of(check_id)
    if s is None:
        raise ValueError(f"step-13 check {check_id!r} has no declared independent source "
                         "(pg.render.crosscheck.sources, 06 X-11)")
    return s
