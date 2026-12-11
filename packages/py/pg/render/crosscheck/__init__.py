"""Step 13 (final checks) for the playbook: the code checks of 04 §15 on the shared render map (Task G).

    report = crosscheck.run(crosscheck.Inputs(playbook_md=..., filled_md=..., render_map=..., job=..., html=...,
                                              docx_path=..., pdf_path=..., dashboard=None))
    report.checks    [{check_id, pass, note}]: O1, O2, O3, O4, O8, O9, N-1, S-1, S-4…S-8, R-096, G6-1…G6-4 (the
                     parts that can run)
    report.pending   [{check_id, why}]: what cannot run here and why (never counted as a pass)

Independence (N9): the render map is what the renderer recorded; every comparison is made by this package's own
readers (crosscheck.readers) and its own way from the locked model to a display string (crosscheck.values); the
step-12 resolver and pg.render.readback are not used.

The dashboard side is passed in `dashboard` (pg.prescribe.dashdata.crosscheck_input, from the files step 12b stored).
When it is None every dashboard part is listed as pending, never passed; the parts that need the drawn page are always
pending. A playbook figure data.json does not hold is a failure (G6-2), so a wrong shape can never pass by comparing
nothing. No stand-in dashboard exists in runtime code: the tests' stand-in lives in
development-and-testing/tests/stubs/ (Task G2; a test fails if runtime code imports it).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from pg.render.crosscheck import checks as C
from pg.render.crosscheck import r096, readers
from pg.render.crosscheck.checks import Report

WORD_PDF_TOOLS = "Word/PDF part: needs pandoc and WeasyPrint (server image / CI); unproven until CI runs"
VISUAL_DASHBOARD = ("visual tester (final_visual_test): it looks at the PDF pages and, where the server can draw it, "
                    "the dashboard screenshots at step 13; its flags go to the reviewer")
PENDING_ALWAYS = (
    ("S-2", VISUAL_DASHBOARD),
    ("S-3", VISUAL_DASHBOARD),
    ("O5", "the dashboard is not drawn yet (12b, render.dashboard)"),
    ("O7", "the dashboard self-test needs the drawn dashboard (12b)"),
    ("O10", "client-mode scan of the rendered dashboard needs the drawn dashboard (12b)"),
    ("O3 (dashboard)", "V/D/A tag and provenance link in the DOM of the rendered dashboard: the dashboard is not drawn "
                       "yet (12b)"),
    ("UI-D02 (dashboard drawing)", "every drawn figure equals the locked model's value: needs the drawn dashboard (12b)"),
    ("R-096 (stale deploy)", "deployed bundle hash = latest render: needs the deployed dashboard (12b, publish)"),
    ("R-096 (dashboard drawing)", "debt rising never drawn as good on the dashboard: needs the drawn dashboard (12b)"),
    ("G6-6", "panel C20 is not built yet: its forecasts are compared with section 2a when it is (block 5b is "
             "compared on the drawn page in 'G6-6 (dashboard drawing)')"),
)
DRAWN = ("O5", "O7", "R-096 (dashboard drawing)", "O10", "O3 (dashboard)", "UI-D02 (dashboard drawing)")  # run on the page drawn in headless Chromium


@dataclass
class Inputs:
    playbook_md: str                               # playbook.md (placeholders)
    filled_md: str                                 # playbook.filled.md
    render_map: Mapping[str, Any]                  # render_map.json
    job: Any                                       # pg.render.placeholders.JobData (client mode)
    html: str | None = None                        # playbook.html
    docx_path: Path | None = None
    pdf_path: Path | None = None
    dashboard: Mapping[str, Any] | None = None     # data.json + manifest.json of step 12b; None = not built
    red_team: Mapping[str, Any] | None = None      # {"step": step-11 state, "issues": the issue ledger}; None = unread
    questions: list | None = None                  # [{id, ordinal, kind, status}]; None = unread
    registry_defs: Mapping[str, Any] | None = None  # the metric registry the model was built against; None = read it
    drawn: Any = None                              # pg.render.pageshot.Drawn of 12b's page files; None = not drawn
    registry_tables: list | None = None             # its `tables`; None = read them with registry_defs
    registry_rows: Mapping[str, Any] | None = None  # its table rows and aliases; None = read them with registry_defs
    model_record: Mapping[str, Any] | None = None  # {efm_sha256, registry_sha, job_registry_sha}; None = unread
    panel: Mapping[str, Any] | None = None         # the stored Solution panel and its render now (C.o1_panel)
    quote_corpus: tuple = ()


def selling_terms() -> list[str]:
    from pg.core.registry import load_yaml

    return list((load_yaml("radar_rules.yaml").get("copy_rules") or {}).get("selling_terms_blocked") or [])


def _registry_doc() -> dict:
    from pg.analysis.input_gate import evidence
    from pg.core.registry import load_yaml

    path = evidence.METRICS_REGISTRY
    return load_yaml(path.name, path.parent) or {}


def registry_tables() -> list[dict]:
    return list(_registry_doc().get("tables") or [])


def registry_defs() -> dict[str, dict]:
    """The metric registry the pipeline checks the locked model against (pg.analysis.input_gate.evidence
    .METRICS_REGISTRY, also read by step 11), by id. O2 and R-096 check the model and the playbook against it."""
    return {str(m["id"]): m for m in _registry_doc().get("metrics") or []}


def registry_rows() -> dict[str, dict]:
    """The figure ids the registry defines besides its metrics, read exactly as the analysis input gate reads them
    (pg.analysis.input_gate.evidence.registry_ids, Task G3): each alias (the target metric's definition) and each
    table row `<table>[<key>]` (a category-grouped table: the labels registry's categories; any other: `<table>[*]`),
    typed by the table's one value column; and each draft definition (`draft_metrics`, Task G4) with its own type.
    O2 accepts these as registered figures."""
    from pg.analysis.input_gate import evidence

    doc = _registry_doc()
    metrics = registry_defs()
    tables = {str(t["id"]): t for sec in evidence.TABLE_SECTIONS for t in doc.get(sec) or []
              if isinstance(t, dict) and t.get("id")}
    aliases = {str(a): str(t) for a, t in (doc.get("aliases") or {}).items()}
    out: dict[str, dict] = {str(m["id"]): dict(m) for m in doc.get("draft_metrics") or []
                            if isinstance(m, dict) and m.get("id") and str(m["id"]) not in metrics}
    for fid in evidence.registry_ids(doc, evidence._label_categories()):
        if fid in out:
            continue
        if fid in metrics:
            continue
        base = fid.split("[", 1)[0]
        target = aliases.get(base, base)
        if target in tables:
            cols = [c for c in tables[target].get("columns") or [] if isinstance(c, dict)]
            types = {c.get("type") for c in cols}
            out[fid] = {"id": fid, "table": target, "type": types.pop() if len(types) == 1 else None}
        elif target in metrics:
            out[fid] = dict(metrics[target], id=fid, alias_of=target)
    return out


def _hash_in(text: str | None, prefix: str) -> str | None:
    m = re.search(re.escape(prefix) + r"\s*([0-9a-f]{64})", text or "")
    return m.group(1) if m else None


def run(inp: Inputs) -> Report:
    from pg.render.document import section_titles

    job, copy = inp.job, inp.job.copy
    titles = section_titles(copy)
    model, defs, cur = job.model, job.metric_defs, job.currency
    rep = Report()
    dash = inp.dashboard
    no_dash = "step 12b has not stored data.json, provenance.json and spec.json for these numbers"

    texts: dict[str, str] = {"playbook text": inp.filled_md}
    if inp.html is not None:
        texts["html"] = readers.html_text(inp.html)
    docx = readers.docx_text(inp.docx_path) if inp.docx_path and Path(inp.docx_path).exists() else None
    pdf = readers.pdf_text(inp.pdf_path) if inp.pdf_path and Path(inp.pdf_path).exists() else None
    if docx is not None:
        texts["docx"] = docx
    if pdf is not None:
        texts["pdf"] = pdf

    fails, checked, elsewhere = C.o1(inp.render_map, model, defs, cur)
    fails += C.o1_stray(texts, inp.filled_md, inp.playbook_md, inp.render_map)
    if inp.panel is None:
        rep.wait("O1 (Solution panel)", "the stored Solution panel was not read")
    else:
        fails += C.o1_panel(inp.panel, model, defs, cur)
    rep.add("O1", fails, f"{checked} figures worked out again from the locked model; {elsewhere} checked by their "
                         "own check (projections G6-5, forecasts G6-6)")
    names = C.metric_names(defs)                     # code's fixed text, as step 12 allows it (render._metric_names)
    rep.add("N-1", C.n1(inp.playbook_md, copy, titles, inp.quote_corpus, names)
            + (C.n1_panel(inp.panel, names) if inp.panel is not None else []), "no typed number in the writer's text")
    efm = str(model.get("efm_sha256") or "")
    reg = inp.registry_defs if inp.registry_defs is not None else registry_defs()
    tables = inp.registry_tables if inp.registry_tables is not None else (
        registry_tables() if inp.registry_defs is None else [])
    rows = inp.registry_rows if inp.registry_rows is not None else (
        registry_rows() if inp.registry_defs is None else {})
    x_fails, x_pending, x_rows = C.o2_xtests(model)
    if inp.model_record is None:
        rep.wait("O2 (fingerprint and registry)", "the job's record of the locked model was not read")
    else:
        x_fails = x_fails + C.o2_record(model, inp.model_record)
    rep.add("O2", C.o2(model, reg, rows) + x_fails,
            f"{len(model.get('metrics') or [])} figures of the locked model follow the registry and the model "
            f"contract; every blocking X-test settled; {x_rows} step-8 identity rows run again")
    if x_pending:
        rep.wait("O2 (step-8 identities)", x_pending)
    rep.add("O3", C.o3(inp.render_map, model), "every printed figure carries its V, D or A tag")
    if inp.red_team is None:
        rep.wait("O8", "the red-team ledger was not read")
    else:
        rep.add("O8", C.o8(inp.red_team, efm), "red team passed on this locked model; no blocking issue open")
    if inp.questions is None:
        rep.wait("O9", "the questions were not read")
    else:
        rep.add("O9", C.o9(inp.questions), "no open question: each is answered or an assumption")
    said = [C.placed(sid, f) for sid, body in C.by_section(inp.playbook_md, titles)
            for f in r096.playbook_problems(body, model, reg)]
    # the whole text too, so a sentence outside the sections is still read
    said += [f for f in r096.playbook_problems(inp.playbook_md, model, reg) if f not in said]
    rep.add("R-096", r096.registry_problems(reg, tables) + said + r096.zero_problems(inp.render_map, model),
            "debt rising never called good; owner transfers never called profit; no operating net with loan "
            "repayments; no zero where data exists")
    rep.add("O4", C.o4(inp.filled_md, inp.render_map, copy), "no assumption in a headline without its caveat")
    rep.add("S-1", C.s1(inp.filled_md, inp.render_map, copy), "every figure prints its tag's status words")
    rep.add("S-4", C.s4(inp.playbook_md, inp.filled_md, copy, titles), "every action has an owner, a target and a date")
    rep.add("S-5", C.s5({k: v for k, v in texts.items() if k != "pdf"} | ({"pdf": pdf} if pdf else {}), copy,
                        job.account_numbers, titles), "disclaimer present; no account number printed in full")
    rep.add("S-6", C.s6(inp.playbook_md, job.playbook_actions, titles),
            "every action from a confirmed row, strongest first")
    rep.add("S-7", C.s7(inp.filled_md, inp.render_map, titles, selling_terms())
            + (C.s7_panel(inp.panel, selling_terms(), job.solutions) if inp.panel is not None else []),
            "no selling or projection outside section 12")
    radar = getattr(job.content, "radar", None) if job.content is not None else None
    rep.add("S-8", C.s8(inp.filled_md, inp.render_map, job.solutions, copy, titles, radar),
            "section 12 and the radar part show only confirmed, tested items")

    hashes = {"render map": inp.render_map.get("efm_sha256"), "locked model": efm or None,
              "playbook text": _hash_in(inp.filled_md, copy["data_fingerprint"].split("‹", 1)[0])}
    if inp.panel is not None:
        hashes["Solution panel"] = inp.panel.get("efm_sha256")
    if dash is not None:
        hashes["dashboard manifest"] = (dash.get("manifest") or {}).get("efm_sha256")
        if "spec" in dash:
            hashes["dashboard spec"] = (dash["spec"] or {}).get("efm_sha256")
        rep.add("O1 (data.json)", C.o1_data(dash, model), "every model figure of data.json has the model's amount")
        if "provenance" in dash:
            rep.add("O3 (data.json)", C.o3_data(dash), "every figure of data.json has its tag and provenance entry")
    else:
        rep.wait("G6-1 (dashboard)", no_dash)
    if inp.html is not None:
        hashes["html metadata"] = _hash_in(readers.html_meta(inp.html).get("keywords"), "efm_sha256:")
    if docx is not None:
        hashes["docx properties"] = _hash_in(readers.docx_properties(inp.docx_path).get("keywords"), "efm_sha256:")
        prefix = copy["data_fingerprint"].split("‹", 1)[0]
        footers = readers.docx_footer_texts(inp.docx_path) or {"(none)": ""}
        hashes.update({f"docx footer {n}": _hash_in(t, prefix) for n, t in footers.items()})
    else:
        rep.wait("G6-1 (DOCX)", WORD_PDF_TOOLS)
    if pdf is not None:
        hashes["pdf metadata"] = _hash_in((readers.pdf_metadata(inp.pdf_path) or {}).get("keywords"), "efm_sha256:")
    else:
        rep.wait("G6-1 (PDF)", WORD_PDF_TOOLS)
    rep.add("G6-1", C.g6_1(hashes), "one data fingerprint: " + ", ".join(sorted(hashes)))
    rep.add("X-16 (storyline)", C.x16_storyline(inp.playbook_md, model, inp.render_map),
            "every net loan repayment step 8 tied is explained in the playbook with its sources-and-uses table")

    rep.add("G6-2", C.g6_2(texts, inp.render_map, dash, defs),
            f"same numbers in {', '.join(sorted(texts))}" + (" and the dashboard data" if dash is not None else ""))
    if dash is None:
        rep.wait("G6-2 (dashboard)", no_dash)
    if docx is None or pdf is None:
        rep.wait("G6-2 (DOCX/PDF copies)", WORD_PDF_TOOLS)
    if dash is not None:
        rep.add("G6-3", C.g6_3(inp.render_map, dash), "same labels in the playbook and the dashboard data")
    else:
        rep.wait("G6-3", no_dash)
    if docx is not None and pdf is not None:
        from pg.render.document import footer_text
        rep.add("G6-4", C.g6_4(docx, pdf, [footer_text(efm, copy)]), "the Word and PDF texts are the same")
        heads = [t for t in titles.values() if t]
        missing = [h for h in heads if h not in readers.plain(docx) or h not in readers.plain(pdf)]
        rep.add("O6", [f"heading {h!r} missing from the Word or PDF text" for h in missing if h in inp.filled_md]
                + C.o6_docx(inp.docx_path, inp.filled_md),
                "Word and PDF made; every heading present and in order, every table there")
    else:
        rep.wait("G6-4", WORD_PDF_TOOLS)
        rep.wait("O6", WORD_PDF_TOOLS)
        rep.wait("AT-7.6", WORD_PDF_TOOLS)
    if dash is not None and "page" in dash:              # the browser's own strings at the presets are O7's self-test
        rep.add("G6-5", C.g6_5_data(inp.filled_md, dash, copy, titles),
                "section 12's projection tables equal block 7's projection at the three presets")
    elif any(str(e.get("section") or "").startswith("s12_") and e.get("section") not in ("s12_none", "s12_intro")
             for e in inp.render_map.get("entries") or []):
        rep.wait("G6-5", no_dash)
    words, ordinary = list(copy.get("preview_only") or []), list(copy.get("preview_only_exceptions") or [])
    shown = texts | ({"panel": str(inp.panel.get("stored") or "")} if inp.panel is not None else {})
    rep.add("O10 (playbook)", C.o10_texts(shown, words, ordinary),
            "no preview-only text in the playbook or the panel")
    if dash is not None and "page" in dash:                    # the drawn-page parts of O10 and G6-6 stay pending below
        rep.add("O10 (page data)", C.o10_data(dash, words, ordinary),
                "no preview-only text in spec.json, data.json or provenance.json")
        rep.add("G6-6 (page data)", C.g6_6_data(inp.filled_md, dash, copy, titles),
                "block 5b and section 2a hold the same forecast strings")
        rep.add("Block 6 (page data)", C.radar_data(inp.filled_md, dash, copy, titles),
                "block 6 holds exactly the playbook's radar part: same items, order, figures, proof and next steps")
    else:
        rep.wait("O10 (page data)", no_dash)
        rep.wait("G6-6 (page data)", no_dash)
        rep.wait("Block 6 (page data)", no_dash)
    drawn = inp.drawn
    if drawn is not None and not drawn.not_run:
        from pg.render import pageshot
        charts = sorted({int((p or {}).get("charts") or 0) for p in drawn.probe.values()})
        rep.add("O5", [C.DASHBOARD + f for f in pageshot.o5_problems(drawn)],
                "drawn at 1440 and 390 wide, light and dark: no console error, no failed load, no colour pixel, no "
                f"sideways scroll, the year switch works; also with every module expanded and with a figure's "
                f"drawer open; charts drawn: {', '.join(map(str, charts)) or 'none'}")
        rep.add("O7", [C.DASHBOARD + f for f in pageshot.o7_problems(drawn)],
                "the page's own self-test passed in the browser at every width and theme")
        _drawn_r096(rep, drawn, model, reg)
        _drawn_client(rep, drawn, dash, words, ordinary, model)
        if dash is not None and "page" in dash and "provenance" in dash:
            rep.add("U-REC-10 (drawer)", [C.DASHBOARD + f for f in
                                          pageshot.drawer_problems(drawn, dash["page"], dash["provenance"])],
                    "every Solution panel proof item opens its 'where this number came from' drawer on the drawn "
                    "page, showing what provenance.json holds for it")
            _drawn_block6(rep, drawn, dash["page"], inp.filled_md, copy, titles)
            _drawn_5b(rep, drawn, dash["page"], inp.filled_md, titles)
    for cid, why in PENDING_ALWAYS:
        if cid in DRAWN and drawn is not None:
            if not drawn.not_run:
                continue
            why = f"{why}: {drawn.not_run}"
        rep.wait(cid, why)
    return rep


def _drawn_r096(rep, drawn, model, reg) -> None:
    """R-096 on the page drawn in the browser (plan 2026-11-27 gap 3.4): each distinct drawn text is read once (light
    and dark draw the same text). A drawn page whose text was not read fails; it never passes by reading nothing."""
    texts: dict[str, tuple[int, str]] = {}
    for key, html in sorted(drawn.page_html.items()):
        texts.setdefault(html, key)
    fails = [] if texts else ["the drawn page's text was not read, so R-096 cannot be checked on it"]
    for html, (width, theme) in texts.items():
        fails += [f"{width} wide, {theme}: {f}" for f in r096.page_problems(html, model, reg)]
    rep.add("R-096 (dashboard drawing)", [C.DASHBOARD + f for f in dict.fromkeys(fails)],
            "on the drawn page: debt rising never called good; owner transfers never called profit; no operating "
            "net with loan repayments; no 'Op. Net'; no zero drawn where data exists")


def _drawn_client(rep, drawn, dash, words, ordinary, model=None) -> None:
    """O10 and O3 on the page drawn in the browser (04 §15; 09 §7.9): each distinct drawn page is read once (light and
    dark draw the same body). A drawn page whose body was not read fails; it never passes by reading nothing."""
    from pg.render.crosscheck import drawn_client

    pages: dict[str, tuple[int, str]] = {}
    for key, html in sorted(drawn.page_html.items()):
        pages.setdefault(html, key)
    none = ["the drawn page's body was not read, so it cannot be checked"] if not pages else []
    o10, o3, d02 = list(none), list(none), list(none)
    figures = (dash or {}).get("figures") or {}
    provenance = (dash or {}).get("provenance") or {}
    for html, (width, theme) in pages.items():
        o10 += [f"{width} wide, {theme}: {f}" for f in drawn_client.o10_problems(html, words, ordinary)]
        o3 += [f"{width} wide, {theme}: {f}" for f in drawn_client.o3_problems(html, figures, provenance)]
        d02 += [f"{width} wide, {theme}: {f}" for f in drawn_client.ui_d02_problems(html, model or {}, figures)]
    rep.add("O10", [C.DASHBOARD + f for f in dict.fromkeys(o10)],
            "the drawn client page shows no preview-only text and no edit or layout control")
    rep.add("O3 (dashboard)", [C.DASHBOARD + f for f in dict.fromkeys(o3)],
            "every figure drawn on the page carries its V, D or A badge and a link that provenance.json holds")
    rep.add("UI-D02 (dashboard drawing)", [C.DASHBOARD + f for f in dict.fromkeys(d02)],
            "every figure drawn on the page prints the locked model's value for its id and period (a table cell: "
            "data.json's string for it)")


def _drawn_5b(rep, drawn, page, filled_md, titles) -> None:
    """G6-6 on the page drawn in the browser (plan 2026-11-27 gap 3.3; 04 §15; 15 §18): each distinct drawn page is read
    once. A drawn page whose text was not read fails; it never passes by reading nothing."""
    from pg.render import pageshot

    pages: dict[str, tuple[int, str]] = {}
    for key, html in sorted(drawn.page_html.items()):
        pages.setdefault(html, key)
    fails = [] if pages else ["the drawn page's text was not read, so block 5b cannot be compared with section 2a"]
    for html, (width, theme) in pages.items():
        fails += [f"{width} wide, {theme}: {f}"
                  for f in C.g6_6_drawn(filled_md, page, pageshot.whats_coming_drawn(html), titles)]
    rep.add("G6-6 (dashboard drawing)", [C.DASHBOARD + f for f in dict.fromkeys(fails)],
            "block 5b as drawn shows exactly the forecast strings spec.json holds, each printed in section 2a")


def _drawn_block6(rep, drawn, page, filled_md, copy, titles) -> None:
    """Block 6 as the browser drew it against the playbook's radar part (plan 2026-11-27 gap 3.6; 11 §3.11): each
    distinct drawn page is read once. A drawn page whose text was not read fails; it never passes by reading nothing."""
    from pg.render import pageshot

    pages: dict[str, tuple[int, str]] = {}
    for key, html in sorted(drawn.page_html.items()):
        pages.setdefault(html, key)
    fails = [] if pages else ["the drawn page's text was not read, so block 6 cannot be compared with the playbook"]
    for html, (width, theme) in pages.items():
        fails += [f"{width} wide, {theme}: {f}"
                  for f in C.radar_drawn(filled_md, page, pageshot.radar_drawn(html), copy, titles)]
    rep.add("Block 6 (dashboard drawing)", [C.DASHBOARD + f for f in dict.fromkeys(fails)],
            "block 6 as drawn shows exactly the playbook's radar part: same items, order, figures, proof and next "
            "steps")
