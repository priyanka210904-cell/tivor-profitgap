"""Step 13's visual tester on the playbook PDF pages (Task VT; 04 §15 visual tester, S-2, S-3, §16 group 8; brief
final_visual_test@v1; routes "13").

The world is step 12's (tests/orchestrator/test_write_step.py) carried to a delivered playbook, with step 12b marked
passed by the test (STUB, TEST ONLY, as in that file). The machine here has no WeasyPrint, so the test plants a small
fixture playbook.pdf (written below, synthetic text) as step 12's PDF. Step 13 then posts one final_visual_test task
whose inputs are page images of that PDF (route page_image, a fresh session that is not a writer's). A fake tester
stands in for the AI session: for each page image it was served it reads that page of the delivered PDF and reports
every dollar figure that is not one code filled (render map), and any colour word. Then:
- a planted wrong value on the page of section 4 is a blocking flag: the gate fails with section key s4 and step 12
  re-queues section 4 only (the flag reaches step 12);
- a planted colour word is a cosmetic flag: it does not fail the gate and appears on the sign-off list (group 8);
- the dashboard-screenshot part is listed as pending in the final-check report.

Needs DATABASE_URL. Synthetic data only (CLAUDE.md S6).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator

import pytest

from pg.db.connect import connect
from tests.analysis.conftest import storage_dir  # noqa: F401  (fixture)
from tests.orchestrator.test_attack_step import step10_registry  # noqa: F401  (fixture)
from tests.orchestrator.test_write_step import (_accept, _claim, _deliver_and_open_13, _final_report,  # noqa: F401
                                                _open_section, _person, _settle, _sql, _step, _tasks, job,
                                                pre)

COLOUR_WORDS = ("red", "green", "amber")


# --- a fixture PDF (synthetic text; Helvetica, WinAnsi; no PDF library needed) -------------------------------------

def _esc(text: str) -> bytes:
    return text.encode("cp1252").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def tiny_pdf(pages: list[list[str]], keywords: str = "") -> bytes:
    """A valid PDF with one text line per list item, top to bottom, on A4 pages."""
    objs: list[bytes] = []
    n_pages = len(pages)
    font_no, first_page = 3, 4
    kids = " ".join(f"{first_page + 2 * i} 0 R" for i in range(n_pages))
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {n_pages} >>".encode())
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    for i, lines in enumerate(pages):
        body = b"BT /F1 14 Tf 72 760 Td 20 TL " + b" ".join(b"(" + _esc(ln) + b") '" for ln in lines) + b" ET"
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 {font_no} "
                    f"0 R >> >> /Contents {first_page + 2 * i + 1} 0 R >>".encode())
        objs.append(f"<< /Length {len(body)} >>\nstream\n".encode() + body + b"\nendstream")
    objs.append(b"<< /Keywords (" + _esc(keywords) + b") >>")
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for k, obj in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{k} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R /Info {len(objs)} 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def _plant_pdf(w, pages: list[list[str]], copy_pages: list[list[str]] | None = None) -> None:
    """Step 12's delivered PDF for version 1 is the fixture (render.json lists it as made), and so is its copy's."""
    from pg.storage import get_bytes, put_bytes
    from services.orchestrator.write_step import VISUAL_COPY, out_prefix

    prefix = out_prefix(w.job_id, 1)
    put_bytes(f"{prefix}/playbook.pdf", tiny_pdf(pages))
    copy = f"{prefix}/{VISUAL_COPY}"                       # and the copy with aliases the tester is served (D147)
    put_bytes(f"{copy}/playbook.pdf", tiny_pdf(copy_pages or pages))
    meta = json.loads(get_bytes(f"{copy}/copy.json"))      # step 12 really made it; only its PDF is planted
    assert meta["problem"] is None
    meta["pdf_sha256"] = hashlib.sha256(tiny_pdf(copy_pages or pages)).hexdigest()
    put_bytes(f"{copy}/copy.json", json.dumps(meta).encode())
    render = json.loads(get_bytes(f"{prefix}/render.json"))
    render["files"] = sorted(set(render["files"]) | {"playbook.pdf"})
    render.get("not_rendered", {}).pop("pdf", None)
    put_bytes(f"{prefix}/render.json", json.dumps(render).encode())


def _pages(planted_value: str, planted_colour: str | None) -> list[list[str]]:
    from pg.render.document import section_titles

    t = section_titles()
    page_2 = [t["s3"], "Rent is $650 a month."] + ([f"The overdue line is shown in {planted_colour}."]
                                                     if planted_colour else [])
    return [["Turnaround playbook", "Synthetic client"], page_2, [t["s4"], f"Rent rose to {planted_value} a month."]]


# --- the fake tester ------------------------------------------------------------------------------------------------

def _visual_task(w) -> dict:
    rows = _sql("""SELECT id::text, status::text, input_slice_ids::text[], route_required::text[],
                          route_forbidden::text[], differ_session_from::text[], efm_version, prompt_id, schema_id
                   FROM tasks WHERE job_id = %s AND kind = 'final_visual_test' ORDER BY created_at DESC""",
                (w.job_id,))
    assert rows, "no final_visual_test task was posted"
    keys = ("id", "status", "slices", "required", "forbidden", "differ", "v", "prompt", "schema")
    return dict(zip(keys, rows[0]))


def fake_visual_tester(w, task: dict) -> dict:
    """Looks at every page image it was served; reads that page of the copy with aliases in its place (a stand-in for
    an AI reading the picture) and flags a dollar figure code did not fill (blocking) or a colour word (cosmetic)."""
    import pypdfium2 as pdfium

    from pg.render import readback
    from pg.storage import get_bytes
    from services.orchestrator.queue.slices import read_slice
    from services.orchestrator.write_step import VISUAL_COPY, out_prefix

    prefix = out_prefix(w.job_id, task["v"])
    rm = json.loads(get_bytes(f"{prefix}/render_map.json"))
    figures = set(readback.figure_texts(rm.get("entries", rm) if isinstance(rm, dict) else rm))
    pdf = pdfium.PdfDocument(get_bytes(f"{prefix}/{VISUAL_COPY}/playbook.pdf"))
    findings = []
    with connect() as conn:
        for sid in task["slices"]:
            meta, content = read_slice(conn, sid)
            assert meta["route"] == "page_image" and meta["image"] and isinstance(content, bytes)
            if meta["locator_range"].get("dashboard"):                 # a dashboard image: no PDF page to read
                continue
            n = meta["locator_range"]["page"]
            text = pdf[n - 1].get_textpage().get_text_range()
            for amount in re.findall(r"\$[\d,]+(?:\.\d+)?", text):
                if amount not in figures:
                    findings.append({"finding_id": f"V{len(findings) + 1}", "severity": "blocking",
                                     "kind": "same_value_mismatch", "locator": {"kind": "pdf", "page": n},
                                     "printed_value": amount, "extracted_value": None, "record_ids": [],
                                     "rule": None, "text": "This page prints a value the other copies do not."})
            for word in COLOUR_WORDS:
                if re.search(rf"\b{word}\b", text):
                    findings.append({"finding_id": f"V{len(findings) + 1}", "severity": "cosmetic",
                                     "kind": "wording", "locator": {"kind": "pdf", "page": n},
                                     "printed_value": None, "extracted_value": None, "record_ids": [],
                                     "rule": None, "text": "A line refers to a colour; the page is monochrome."})
    pdf.close()
    return {"checklist": {"same_values": {"verdict": "problem" if any(f["severity"] == "blocking" for f in findings)
                                          else "ok", "note": "Compared every page."},
                          "wording": {"verdict": "ok", "note": "Read every page."}},
            "findings": findings, "verifications": [], "verdict": "fail" if findings else "pass",
            "basis": "Every PDF page image.", "model_self_report": "fake-visual-tester", "canaries_seen": []}


@pytest.fixture()
def vjob(job) -> Iterator:
    yield job
    _sql("DELETE FROM findings WHERE job_id = %s", (job.job_id,))


def _run_visual(w, pages: list[list[str]]) -> dict:
    _deliver_and_open_13(w)
    _plant_pdf(w, pages)
    _settle(w)
    task = _visual_task(w)
    assert task["status"] == "queued" and len(task["slices"]) == len(pages)
    assert task["prompt"] == "final_visual_test" and task["schema"] == "test_findings"
    assert "page_image" in task["required"] and task["forbidden"] == ["rendered_text"]
    writers = {r[0] for r in _sql("""SELECT id::text FROM tasks WHERE job_id = %s AND step_no = 12
                                      AND kind IN ('write_playbook', 'write_panel')""", (w.job_id,))}
    assert writers and set(task["differ"]) == writers                       # a fresh session, never a writer's
    _claim(w, _person(w, "reviewer"), task["id"])                          # the queue's real claim rules accept it
    _accept(w, task["id"], fake_visual_tester(w, task))
    _settle(w)
    return task


def _gate_checks_13(w) -> list[dict]:
    rows = _sql("""SELECT g.checks FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                   WHERE s.job_id = %s AND s.step_no = 13 AND s.sub_step IS NULL ORDER BY g.decided_at""",
                (w.job_id,))
    return rows[-1][0] if rows else []


def test_a_planted_wrong_value_on_a_pdf_page_goes_back_to_step_12_for_that_section(vjob):
    _run_visual(vjob, _pages("$651", None))
    report = _final_report(vjob)
    [flag] = report["visual_test"]["flags"]
    assert flag["severity"] == "blocking" and flag["page"] == 3 and flag["sections"] == ["s4"]
    failed = [c for c in _gate_checks_13(vjob) if not c["pass"]]
    assert {"check_id": "visual:s4:same_value_mismatch", "pass": False, "section": "s4",
            "note": "Visual check, PDF page 3: This page prints a value the other copies do not."} in failed
    assert _step(vjob, 13)["status"] == "locked"                          # sent back to step 12
    assert _open_section(vjob)["section"] == "s4"                          # only section 4 is written again
    pending = {p["check_id"] for p in report["pending"]}
    assert "final_visual_test (dashboard screenshots)" in pending and {"S-2", "S-3"} <= pending
    assert _sql("SELECT severity, category, locator FROM findings WHERE job_id = %s", (vjob.job_id,)) == [
        ("blocking", "same_value_mismatch", {"kind": "pdf", "page": 3})]


def test_a_cosmetic_flag_goes_onto_the_sign_off_list_and_never_back_to_step_12(vjob):
    from services.mcp.tools.signoff import look_list

    _run_visual(vjob, _pages("$650", "red"))
    report = _final_report(vjob)
    [flag] = report["visual_test"]["flags"]
    assert flag["severity"] == "cosmetic" and flag["page"] == 2
    assert not [c for c in _gate_checks_13(vjob) if c["check_id"].startswith("visual:")]   # no visual send-back
    with connect() as conn:
        items = [i for i in look_list(conn, vjob.job_id, _person(vjob, "reviewer"))
                 if i["group"] == "final_check_flags"]
    assert [i["text"] for i in items] == [
        "Final visual check, PDF page 2 (small): A line refers to a colour; the page is monochrome."]
    assert "final_visual_test (dashboard screenshots)" in {p["check_id"] for p in report["pending"]}


def test_without_a_rendered_pdf_no_visual_task_is_posted_and_both_parts_are_pending(vjob):
    _deliver_and_open_13(vjob)
    _settle(vjob)
    assert not _sql("SELECT 1 FROM tasks WHERE job_id = %s AND kind = 'final_visual_test'", (vjob.job_id,))
    pending = {p["check_id"]: p["why"] for p in _final_report(vjob)["pending"]}
    assert pending["final_visual_test (PDF pages)"].startswith("playbook.pdf was not rendered here")
    assert pending["final_visual_test (dashboard screenshots)"].startswith(
        "the visual tester compares the dashboard with the PDF pages and is posted only with them: playbook.pdf was "
        "not rendered here")


# --- D145: step 13 with some checks not run; failures the dashboard caused -----------------------------------------

def _fake_report(monkeypatch, *, failed=(), pending=()) -> None:
    """The code checks' outcome, planted: what these tests check is the gate's own decision."""
    from pg.prescribe import dashdata
    from pg.render import crosscheck
    from pg.render.crosscheck.checks import Report
    from services.orchestrator import final_step

    rep = [{"check_id": "O1", "pass": True, "note": "ok"}, *failed]
    monkeypatch.setattr(crosscheck, "run", lambda inp: Report(list(rep), [dict(p) for p in pending]))
    monkeypatch.setattr(dashdata, "read", lambda conn, j, v: {
        "data.json": b'{"metrics": [], "efm_sha256": "x"}', "provenance.json": b"{}", "spec.json": b"{}"})
    monkeypatch.setattr(final_step, "record_renders", lambda *a: RECORDED.append(a))
    RECORDED.clear()


RECORDED: list = []
ONLY_DRAWN = [{"check_id": "O5", "why": "not drawn"}, {"check_id": "S-2", "why": "not drawn"}]


def _with_playbook_files(w) -> None:
    from pg.storage import put_bytes
    from services.orchestrator.write_step import out_prefix

    put_bytes(f"{out_prefix(w.job_id, 1)}/playbook.docx", b"word")
    put_bytes(f"{out_prefix(w.job_id, 1)}/playbook.pdf", b"pdf")


def test_step_13_passes_with_only_closed_list_checks_missing_and_lists_each(vjob, monkeypatch):
    from services.orchestrator import final_step

    _deliver_and_open_13(vjob)
    _with_playbook_files(vjob)
    _fake_report(monkeypatch, pending=ONLY_DRAWN)
    monkeypatch.setattr(final_step, "MAY_BE_MISSING",
                        final_step.MAY_BE_MISSING | {"final_visual_test (PDF pages)"})   # no WeasyPrint here
    _settle(vjob)
    assert _step(vjob, 13)["status"] == "passed" and len(RECORDED) == 1
    missing = {c["check_id"] for c in _gate_checks_13(vjob) if c.get("not_run")}
    assert {"O5", "S-2", "final_visual_test (dashboard screenshots)"} <= missing
    with connect() as conn:
        items = final_step.final_check_flags(conn, vjob.job_id)
    assert {f"Final check {p['check_id']} did not run: not drawn." for p in ONLY_DRAWN} <= {i["text"] for i in items}


def test_step_13_never_passes_with_any_other_check_missing(vjob, monkeypatch):
    from services.orchestrator import final_step

    _deliver_and_open_13(vjob)
    _with_playbook_files(vjob)
    monkeypatch.setattr(final_step, "MAY_BE_MISSING",                    # so the held check is the only reason
                        final_step.MAY_BE_MISSING | {"final_visual_test (PDF pages)"})
    for held in ("O1", "N-1", "G6-1 (DOCX)", "G6-2 (dashboard)", "G6-4", "O8", "O9", "S-6"):
        _fake_report(monkeypatch, pending=[*ONLY_DRAWN, {"check_id": held, "why": "cannot run"}])
        engine_13_only(vjob)
        status, note = _sql("""SELECT status::text, escalation_note FROM job_steps WHERE job_id = %s AND step_no = 13
                               AND sub_step IS NULL""", (vjob.job_id,))[0]
        assert status == "working" and note.endswith(f"waiting for: {held} (cannot run)") and RECORDED == []


def test_the_closed_list_never_holds_what_the_owner_excluded():
    from services.orchestrator.final_step import MAY_BE_MISSING

    for never in ("O1", "N-1", "G6-1", "G6-2", "G6-4", "O8", "O9", "S-6"):
        assert not [m for m in MAY_BE_MISSING if m == never or m.startswith(never + " ")]


def test_a_failure_the_dashboard_caused_goes_back_to_12b_not_to_the_writer(vjob, monkeypatch):
    _deliver_and_open_13(vjob)
    _fake_report(monkeypatch, failed=[{"check_id": "G6-3", "pass": False, "note": "dashboard: a@FY2025 is labelled A"}])
    engine_13_only(vjob)
    s12b = _sql("""SELECT status::text FROM job_steps WHERE job_id = %s AND step_no = 12 AND sub_step = 'b'""",
                (vjob.job_id,))[0][0]
    assert _step(vjob)["attempt"] == 1                                    # step 12's tries are untouched
    assert s12b == "retrying" and _step(vjob, 13)["status"] == "locked" and _step(vjob)["status"] == "passed"


def test_step_13_stays_locked_while_12b_has_not_passed(vjob):
    _deliver_and_open_13(vjob)
    _sql("UPDATE job_steps SET status = 'working' WHERE job_id = %s AND step_no = 12 AND sub_step = 'b'", (vjob.job_id,))
    engine_13_only(vjob)
    assert _step(vjob, 13)["status"] == "locked"
    _sql("UPDATE job_steps SET status = 'passed' WHERE job_id = %s AND step_no = 12 AND sub_step = 'b'", (vjob.job_id,))
    engine_13_only(vjob)
    assert _step(vjob, 13)["status"] != "locked"


def test_a_visual_result_that_is_missing_or_not_confirmed_never_passes():
    from services.orchestrator.final_step import visual_problems

    fails, _ = visual_problems(None, {})
    assert [f["check_id"] for f in fails] == ["visual:tester_result"]
    said = {"same_values": {"verdict": "problem", "note": "differs"}}                  # and wording not answered
    fails, flags = visual_problems({"checklist": said, "findings": []}, {})
    assert [f["check_id"] for f in fails] == ["visual:same_values", "visual:wording"] and len(flags) == 2
    assert not any(f["pass"] for f in fails)


def test_a_finding_on_a_dashboard_image_goes_back_to_12b_and_a_small_one_to_the_sign_off_list():
    """Images after the PDF pages are the dashboard's: a blocking finding there is 12b's to fix (send_to "12b", no
    playbook section); a cosmetic one is only listed; a finding on a PDF page still goes to its section."""
    from services.orchestrator.final_step import visual_problems

    def finding(page, severity):
        return {"severity": severity, "kind": "same_value_mismatch", "locator": {"kind": "pdf", "page": page},
                "record_ids": [], "text": f"on image {page}"}

    ok = {"same_values": {"verdict": "problem"}, "wording": {"verdict": "ok"}}
    shown = {3: "desktop, 1440 wide, light, part 1 of 1", 4: "phone, 390 wide, light, part 1 of 1"}
    fails, flags = visual_problems({"checklist": ok, "findings": [finding(3, "blocking"), finding(4, "cosmetic"),
                                                                  finding(2, "blocking")]}, {2: ["s4"]}, shown)
    assert fails == [
        {"check_id": "visual:dashboard:same_value_mismatch", "pass": False, "send_to": "12b",
         "note": "Visual check, dashboard image 3 (desktop, 1440 wide, light, part 1 of 1): on image 3"},
        {"check_id": "visual:s4:same_value_mismatch", "pass": False, "section": "s4",
         "note": "Visual check, PDF page 2: on image 2"}]
    assert [(f["page"], f.get("dashboard"), f["severity"]) for f in flags] == [
        (3, shown[3], "blocking"), (4, shown[4], "cosmetic"), (2, None, "blocking")]


@pytest.mark.parametrize("check", ["O8", "O9"])
def test_an_open_issue_or_question_makes_step_13_wait_without_a_try_and_says_why(vjob, monkeypatch, check):
    _deliver_and_open_13(vjob)
    _fake_report(monkeypatch, failed=[{"check_id": check, "pass": False, "note": "I-3 is still open"},
                                      {"check_id": "N-1", "pass": False, "note": "typed", "section": "s4"}])
    engine_13_only(vjob)
    status, note = _sql("""SELECT status::text, escalation_note FROM job_steps WHERE job_id = %s AND step_no = 13
                           AND sub_step IS NULL""", (vjob.job_id,))[0]
    assert status == "working" and f"{check}: I-3 is still open" in note and "no try is used" in note
    assert _step(vjob)["status"] == "passed" and _step(vjob)["attempt"] == 1 and _gate_checks_13(vjob) == []
    _fake_report(monkeypatch, failed=[{"check_id": "N-1", "pass": False, "note": "typed", "section": "s4"}])
    engine_13_only(vjob)                                                   # closed: the other failure now goes back
    assert _step(vjob, 13)["status"] == "locked"


def test_a_code_failure_in_one_section_rewrites_only_that_section(vjob, monkeypatch):
    _deliver_and_open_13(vjob)
    _fake_report(monkeypatch, failed=[{"check_id": "S-7", "pass": False, "note": "sells", "section": "s4"}])
    engine_13_only(vjob)
    assert _open_section(vjob)["section"] == "s4" and _step(vjob)["attempt"] == 2
    assert [t["kind"] for t in _tasks(vjob) if t["status"] == "queued"] == ["write_playbook"]


def test_a_failure_about_whole_files_rewrites_no_section(vjob, monkeypatch):
    _deliver_and_open_13(vjob)
    _fake_report(monkeypatch, failed=[{"check_id": "G6-4", "pass": False, "note": "Word and PDF differ"}])
    engine_13_only(vjob)
    assert [t["kind"] for t in _tasks(vjob) if t["status"] == "queued"] == ["write_test"]      # then the render


def test_a_section_code_writes_is_never_sent_to_a_writer():
    from services.orchestrator.final_step import _section_rows

    writers = ["s4", "s12_intro", "s12_a", "panel"]
    row = {"check_id": "N-1", "pass": False, "note": "x"}
    assert _section_rows(dict(row, section="s4"), writers) == [dict(row, section="s4")]
    assert _section_rows(dict(row, section="s2a"), writers) == [row] and _section_rows(row, writers) == [row]
    assert [r["section"] for r in _section_rows(dict(row, section="s12"), writers)] == ["s12_intro", "s12_a"]


def engine_13_only(w) -> None:
    from services.orchestrator import engine
    from tests.orchestrator.test_write_step import _defs

    for _ in range(4):
        with connect() as conn:
            engine.tick(conn, w.job_id, _defs())


def _party_job(w, monkeypatch) -> str:
    from services.orchestrator.write_step import out_prefix
    from tests.orchestrator.test_write_step import _with_a_party, _write_with_party

    _with_a_party(monkeypatch)
    _write_with_party(w)
    _sql("""UPDATE job_steps SET status = 'passed' WHERE job_id = %s AND step_no = 12 AND sub_step = 'b'""",
         (w.job_id,))
    return out_prefix(w.job_id, 1)


def _named(name: str) -> list[list[str]]:
    from pg.render.document import section_titles

    return [["Turnaround playbook"], [section_titles()["s3"], f"Rent to {name} was $650."]]


def test_the_visual_tester_is_served_the_copy_with_aliases_and_code_checks_read_the_delivered_files(vjob, monkeypatch):
    from pg.render import crosscheck
    from pg.storage import get_bytes
    from services.orchestrator.queue.slices import read_slice
    from services.orchestrator.write_step import VISUAL_COPY
    from tests.orchestrator.test_write_step import MADE_UP_NAME

    prefix = _party_job(vjob, monkeypatch)
    delivered = get_bytes(f"{prefix}/playbook.filled.md").decode()
    copy = get_bytes(f"{prefix}/{VISUAL_COPY}/playbook.filled.md").decode()      # step 12's own, not planted
    assert MADE_UP_NAME in delivered and "Supplier AF" not in delivered
    assert copy == delivered.replace(MADE_UP_NAME, "Supplier AF")                # only the name is swapped
    assert VISUAL_COPY not in get_bytes(f"{prefix}/render.json").decode()        # never a delivered file
    _plant_pdf(vjob, _named(MADE_UP_NAME), _named("Supplier AF"))
    read, real = {}, crosscheck.run

    def spy(inp):
        read["text"], read["pdf"] = inp.filled_md, inp.pdf_path.read_bytes()
        return real(inp)
    monkeypatch.setattr(crosscheck, "run", spy)
    _settle(vjob)
    task = _visual_task(vjob)
    from pg.parsers_b.images import page_images

    with connect() as conn:
        served = [read_slice(conn, s)[1] for s in task["slices"]]
    assert served == [png for _, png in page_images(tiny_pdf(_named("Supplier AF")), "pdf")]
    assert served != [png for _, png in page_images(tiny_pdf(_named(MADE_UP_NAME)), "pdf")]
    _claim(vjob, _person(vjob, "reviewer"), task["id"])
    _accept(vjob, task["id"], fake_visual_tester(vjob, task))
    _settle(vjob)
    assert read == {"text": delivered, "pdf": tiny_pdf(_named(MADE_UP_NAME))}


@pytest.mark.parametrize("plant", ["name_on_a_page", "name_in_the_text", "not_this_playbook", "no_copy", "more_than_names"])
def test_a_copy_that_is_not_clean_is_never_served(vjob, monkeypatch, plant):
    from pg.render import alias_copy
    from pg.storage import get_bytes, put_bytes
    from services.orchestrator import final_step
    from services.orchestrator.write_step import VISUAL_COPY
    from tests.orchestrator.test_write_step import MADE_UP_NAME

    if plant == "more_than_names":                                    # code's own comparison refuses to store it
        real = alias_copy.aliased

        def wrong(delivered, ai, files, client_name):
            job, swaps = real(delivered, ai, files, client_name)
            return job, [s for s in swaps if s[0] != MADE_UP_NAME]
        monkeypatch.setattr(alias_copy, "aliased", wrong)
    prefix = _party_job(vjob, monkeypatch)
    base = f"{prefix}/{VISUAL_COPY}"
    if plant == "more_than_names":
        meta = json.loads(get_bytes(f"{base}/copy.json"))
        assert "more than names" in meta["problem"]
        render = json.loads(get_bytes(f"{prefix}/render.json"))
        render["files"] = render["files"] + ["playbook.pdf"]
        put_bytes(f"{prefix}/playbook.pdf", tiny_pdf(_named(MADE_UP_NAME)))
        put_bytes(f"{prefix}/render.json", json.dumps(render).encode())
        want = meta["problem"]
    else:
        _plant_pdf(vjob, _named(MADE_UP_NAME), _named(MADE_UP_NAME.upper() if plant == "name_on_a_page" else "Supplier AF"))
        want = final_step.NAMES_IN_PDF if plant.startswith("name") else final_step.NO_COPY
        if plant == "name_in_the_text":
            put_bytes(f"{base}/playbook.filled.md", f"Rent to {MADE_UP_NAME}.".encode())
        elif plant != "name_on_a_page":
            meta = json.loads(get_bytes(f"{base}/copy.json"))
            meta["of_sha256" if plant == "not_this_playbook" else "pdf_sha256"] = "0" * 64
            put_bytes(f"{base}/copy.json", json.dumps(meta).encode())
    _settle(vjob)
    assert _sql("SELECT 1 FROM tasks WHERE job_id = %s AND kind = 'final_visual_test'", (vjob.job_id,)) == []
    assert _step(vjob, 13)["status"] != "passed"
    pending = {p["check_id"]: p["why"] for p in _final_report(vjob)["pending"]}
    assert pending["final_visual_test (PDF pages)"] == want


def test_every_drawn_page_check_may_be_missing_without_a_browser():
    """Owner answer U1 (approval pack 2026-12-02): every check step 13 runs on the page drawn in headless Chromium
    (pg.render.crosscheck.DRAWN) is on the closed list, so with no browser step 13 never holds on one of them alone;
    each is still listed for sign-off."""
    from pg.render.crosscheck import DRAWN
    from services.orchestrator.final_step import MAY_BE_MISSING

    assert set(DRAWN) <= MAY_BE_MISSING, sorted(set(DRAWN) - MAY_BE_MISSING)
    assert "UI-D02 (dashboard drawing)" in MAY_BE_MISSING
