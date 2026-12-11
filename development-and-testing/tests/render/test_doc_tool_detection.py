"""D163 (owner decision 8 of 2026-12-01): whether this machine can make the playbook PDF is decided by WeasyPrint
loading, not by the package being installed. WeasyPrint installed without its system libraries (GTK/Pango; for
example a Windows .venv) raised OSError inside step 12's gate, so the gate never ran ("could not run its gate") and
the job stayed at step 12. With the detection fixed, such a machine reports the PDF as not made, as it does when
WeasyPrint is missing. No database needed."""

from __future__ import annotations

import builtins
import sys

import pytest

from pg.render import document


@pytest.fixture(autouse=True)
def _fresh_detection():
    clear = getattr(document.have_weasyprint, "cache_clear", lambda: None)   # the answer is kept per process
    clear()
    yield
    clear()


def _import_raising(monkeypatch, exc: BaseException) -> None:
    real = builtins.__import__

    def fake(name, *a, **k):
        if name == "weasyprint":
            raise exc
        return real(name, *a, **k)

    monkeypatch.delitem(sys.modules, "weasyprint", raising=False)
    monkeypatch.setattr(document, "find_spec", lambda name: object())          # "installed"
    monkeypatch.setattr(builtins, "__import__", fake)


def test_installed_but_its_system_libraries_missing_counts_as_no_pdf(monkeypatch):
    _import_raising(monkeypatch, OSError("cannot load library 'libgobject-2.0-0': error 0x7e"))
    assert document.have_weasyprint() is False


def test_installed_and_loading_counts_as_pdf(monkeypatch):
    monkeypatch.delitem(sys.modules, "weasyprint", raising=False)
    monkeypatch.setattr(document, "find_spec", lambda name: object())
    monkeypatch.setitem(sys.modules, "weasyprint", type(sys)("weasyprint"))
    assert document.have_weasyprint() is True


def test_not_installed_counts_as_no_pdf(monkeypatch):
    monkeypatch.setattr(document, "find_spec", lambda name: None)
    assert document.have_weasyprint() is False


def test_render_reports_the_pdf_as_not_made_when_weasyprint_cannot_load(monkeypatch, tmp_path):
    """The path step 12 takes: no exception escapes, and the PDF is listed as not made with the usual reason."""
    from tests.render.test_document import build, job

    _import_raising(monkeypatch, OSError("cannot load library 'libgobject-2.0-0'"))
    monkeypatch.setattr(document, "have_pandoc", lambda: False)
    result = document.render(build(), job(), tmp_path, title="Turnaround playbook", client_name="Northwind Mills",
                             generated_on="1 Dec 2026")
    assert result.problems == []
    assert result.not_rendered["pdf"] == document.NOT_RENDERED["pdf"]
    assert "pdf" not in result.files


def test_render_with_pandoc_but_no_weasyprint_and_no_reference_reports_the_docx_as_not_made(monkeypatch, tmp_path):
    """J-2026-41D95A (2026-12-03): pandoc on the PATH, WeasyPrint missing and no reference.docx built by the server
    image. Building the reference needs WeasyPrint, which raised ModuleNotFoundError inside step 12's gate; now the
    Word file is listed as not made, with its reason, like the PDF."""
    from pg.render import docx_reference
    from tests.render.test_document import build, job

    monkeypatch.setattr(document, "have_pandoc", lambda: True)
    monkeypatch.setattr(document, "find_spec", lambda name: None)
    monkeypatch.setattr(docx_reference, "REFERENCE_DOCX", tmp_path / "no-reference.docx")
    result = document.render(build(), job(), tmp_path / "out", title="Turnaround playbook",
                             client_name="Northwind Mills", generated_on="1 Dec 2026")
    assert result.problems == []
    assert result.not_rendered == {"docx": document.NOT_RENDERED["docx_reference"], "pdf": document.NOT_RENDERED["pdf"]}
    assert "docx" not in result.files and "pdf" not in result.files
