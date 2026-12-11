"""A whole synthetic job through the real steps 10, 11, 12, 12b and 13 in order, with scripted AI answers (Track A4).

No step after 10 is marked passed by the test: 12b opens because step 12 passed, reads the panel step 12 wrote, and
step 13 reads the page files 12b wrote. Steps 0-8a, 9 and 10a-10c are the world's (tests/analysis/step10_world.py).
Needs DATABASE_URL. Synthetic data only (CLAUDE.md S6).
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from pg.db.connect import connect
from pg.render.crosscheck import DRAWN
from services.orchestrator import engine
from tests.orchestrator import test_dashboard_step as D
from tests.orchestrator import test_write_step as W
from tests.orchestrator.test_dashboard_step import registry12b, storage_dir  # noqa: F401  (fixtures)

# what cannot run on this machine: Word and PDF tools, and the drawn (or deployed) dashboard page. The checks step 13
# runs on the page drawn in headless Chromium come from step 13's own list (pg.render.crosscheck.DRAWN), so a new
# drawn check (UI-D02, 2026-12-02) is known here without a second list to keep in step.

TOOLS = W.WORD_PDF | set(DRAWN) | {"final_visual_test (PDF pages)", "final_visual_test (dashboard screenshots)",
                                   "R-096 (stale deploy)", "G6-5", "G6-6", "S-2", "S-3"}
# a limit of this rehearsal: the world's model never went through step 8 (the check itself: tests/render/test_crosscheck)
NO_STEP_8 = "O2 (step-8 identities)"


_WRITE_DEFS = W._defs                             # the real one, before the fixture replaces it


def _all() -> dict:
    from services.orchestrator.dashboard_step import DashboardStep

    return _WRITE_DEFS() | {"12b": DashboardStep()}


def _rehearsal_doc() -> dict:
    doc = D._doc()
    types = {"gross_margin_pct": "pct", "margin_after_interest_pct": "pct", "days_sales_outstanding": "days"}
    for m in doc["metrics"]:
        if m["id"] in types:
            m["type"] = types[m["id"]]                                           # as the metric registry declares them
            m["value"] = m["value"] if "." in m["value"] else m["value"] + ".0000000000"     # days: scale 10
    return doc


def _with_step8(doc: dict) -> dict:
    """The rehearsal's model as step 8 leaves it, three years and ALL (synthetic): the category_out / category_in /
    month_wise tables and the bank figures, every identity holding (04 §10.5). FY2023 money out = the world's operating
    categories 650 + 310 + 40 (= the doc's operating spend 1000) + loan principal repaid 50 = 1050; money in = customer
    receipts 1200 = sales (= the doc's one month_wise row); cash 500 + 1200 - 1050 = 650. ALL (three years): sales
    1000 + 1100 + 1200 = 3300, money out 3150, cash 500 + 3300 - 3150 = 650. FY2021 and FY2022 carry the same
    categories as FY2023 (ALL = 3 x FY2023 for each), receipts = that year's sales: cash 500 -> 450 -> 500, so ALL =
    the sum of the three years for every money flow, as the page's self-test DATA-03 asks (04 §19.4); each year has its
    month_wise row, so X-03 (sales by month = sales) runs on every year at step 13 (O2)."""
    from tests.analysis import model_builder as mb

    figs = {"FY2021": {"money_in": "1000", "money_out": "1050", "operating_spend": "1000", "opening_cash": "500",
                       "closing_cash": "450", "bank_in_total": "1000", "bank_out_total": "1050"},
            "FY2022": {"money_in": "1100", "money_out": "1050", "operating_spend": "1000", "opening_cash": "450",
                       "closing_cash": "500", "bank_in_total": "1100", "bank_out_total": "1050"},
            "FY2023": {"money_in": "1200", "money_out": "1050", "opening_cash": "500",              # spend: the doc's
                       "closing_cash": "650", "bank_in_total": "1200", "bank_out_total": "1050"},
            "ALL": {"money_in": "3300", "money_out": "3150", "operating_spend": "3000", "opening_cash": "500",
                    "closing_cash": "650", "bank_in_total": "3300", "bank_out_total": "3150",
                    "revenue_invoiced": "3300"}}
    doc["metrics"] += [mb.proven(mid, p, f"{v}.000000") for p, row in figs.items() for mid, v in row.items()]
    year = [("rent", "650"), ("raw_material", "310"), ("other_out", "40"), ("loan_principal_repaid", "50")]
    out = {"FY2021": year, "FY2022": year, "FY2023": year,
           "ALL": [("rent", "1950"), ("raw_material", "930"), ("other_out", "120"), ("loan_principal_repaid", "150")]}
    doc["tables"]["category_out"] = {p: [{"key": k, "amount": f"{v}.000000"} for k, v in rows] for p, rows in out.items()}
    doc["tables"]["category_in"] = {p: [{"key": "customer_receipts", "amount": f"{figs[p]['money_in']}.000000"}]
                                    for p in figs}
    for p, sales, net in (("FY2021", "1000", "0"), ("FY2022", "1100", "100")):    # X-03: sales by month = sales
        doc["tables"]["month_wise"][p] = [{"period_id": p, "revenue_invoiced": f"{sales}.000000",
                                           "operating_spend": "1000.000000", "operating_net": f"{net}.000000"}]
    doc["tables"]["month_wise"]["ALL"] = [{"revenue_invoiced": f"{v}.000000"} for v in ("1000", "1100", "1200")]
    return doc


def _world_fixture(doc: dict, monkeypatch) -> Iterator:
    monkeypatch.setattr(W, "_defs", _all)
    monkeypatch.setattr(D, "_defs", _all)
    gen = D._world(doc)
    w = next(gen)
    yield w
    with connect() as conn:
        conn.execute("DELETE FROM presence WHERE user_id = ANY(%s::uuid[])", ([w.owner_id] + w.extra_users,))
        conn.execute("DELETE FROM work_sessions WHERE user_id = ANY(%s::uuid[])", (w.extra_users,))
        conn.execute("DELETE FROM findings WHERE job_id = %s", (w.job_id,))    # the visual tester's (step 13)
    next(gen, None)


@pytest.fixture()
def job(database, storage_dir, registry12b, monkeypatch) -> Iterator:  # noqa: F811
    yield from _world_fixture(_rehearsal_doc(), monkeypatch)


@pytest.fixture()
def job8(database, storage_dir, registry12b, monkeypatch) -> Iterator:  # noqa: F811
    """The rehearsal's world with step 8's tables and bank figures in the model, so O2 runs at step 13. A signed
    approval is append-only (02 §5.4), so this world is kept after the test, as step 15's tests keep theirs; only the
    rows that would get in another test's way are removed."""
    gen = _world_fixture(_with_step8(_rehearsal_doc()), monkeypatch)
    w = next(gen)
    yield w
    with connect() as conn:
        conn.execute("DELETE FROM presence WHERE user_id = ANY(%s::uuid[])", ([w.owner_id] + w.extra_users,))
        conn.execute("DELETE FROM work_sessions WHERE user_id = ANY(%s::uuid[])", (w.extra_users,))


def _settle(w) -> None:
    for _ in range(24):
        with connect() as conn:
            if not engine.tick(conn, w.job_id, _all()):
                return
    raise AssertionError("the engine kept changing the job")


PANEL_MD = ("## The plan\n\n- Owner: renegotiate the rent with the landlord.\n- {{block:target_and_date:A1}}\n"
            "- Why: sales invoiced came to {{m:revenue_invoiced@FY2023}}, so the rent weighs on the margin.\n"
            "- Proof: sales invoiced of {{m:revenue_invoiced@FY2023}}.\n- Strength: strong.\n"
            "- Against this: the lease may not allow a change before it ends.\n"
            "- What would change this: the lease terms.\n")


def _panel_with_plan() -> dict:
    """The Solution panel with one plan action, A1 (the world's analyst action, recommendation R1)."""
    p = W._section("panel", md=PANEL_MD, cites=["F1", "m:revenue_invoiced@FY2023"])
    p["claims"] = [{"claim_id": f"c{n}", "sentence_ref": f"markdown_with_placeholders:{n}",
                    "cites": ["F1", "m:revenue_invoiced@FY2023"], "tag": "VERIFIED"} for n in (4, 5)]
    p["actions"] = [{"action_id": "A1", "rec_id": "R1", "sentence_ref": "markdown_with_placeholders:2",
                     "why_sentence_ref": "markdown_with_placeholders:4", "proof_refs": ["revenue_invoiced@FY2023"],
                     "strength": "strong", "counter_evidence_sentence_ref": "markdown_with_placeholders:7",
                     "would_change_sentence_ref": "markdown_with_placeholders:8", "order": "1"}]
    return p


def _write_chain(job) -> None:
    """Every section as the write-step tests write them, and the panel with a real plan action."""
    W._take_chain(job)
    t = W._write_through(job, until="panel")
    if t is not None:
        W._write(job, t, _panel_with_plan())
        W._write_through(job)


def _bare(amount: str) -> str:
    """$, digits, commas and the point only: "−$40" and "$40", "$3.08M" and "$3.08" compare equal."""
    return re.sub(r"[^\d$,.]", "", amount).rstrip(".,")


def _answer_visual(job) -> None:
    """Where step 12 made playbook.pdf (WeasyPrint: the server image, CI), step 13 posts its visual tester and its gate
    waits for it (engine: no gate while a task is open). A stand-in tester answers it from the copy with aliases
    (tests/orchestrator/test_final_visual_test.fake_visual_tester) and must find nothing blocking. That stand-in knows
    only the values filled from placeholders; a real playbook also prints amounts in the parts code writes itself, so
    here an amount from either is not a finding (the rule of G6-2 (b), 04 §15). No PDF (here): no task to answer."""
    from pg.render.crosscheck import values as V
    from pg.storage import get_bytes
    from services.orchestrator.write_step import out_prefix
    from tests.orchestrator.test_final_visual_test import fake_visual_tester

    rows = W._sql("""SELECT id::text, input_slice_ids::text[], efm_version FROM tasks WHERE job_id = %s
                       AND kind = 'final_visual_test' AND status = 'queued'""", (job.job_id,))
    for tid, slices, v in rows:
        answer = fake_visual_tester(job, {"id": tid, "slices": slices, "v": v})
        rm = json.loads(get_bytes(f"{out_prefix(job.job_id, v)}/render_map.json"))
        made = {_bare(t) for e in rm.get("entries") or [] for t in V.money_tokens(e.get("text") or "")}
        answer["findings"] = [f for f in answer["findings"]
                              if not (f["kind"] == "same_value_mismatch" and _bare(f["printed_value"]) in made)]
        if not any(f["severity"] == "blocking" for f in answer["findings"]):
            answer["checklist"]["same_values"]["verdict"] = "ok"
            answer["verdict"] = "fail" if answer["findings"] else "pass"
        blocking = [f"page {f['locator'].get('page')}: {f['printed_value']}" for f in answer["findings"]
                    if f["severity"] == "blocking"]
        assert blocking == [], "the stand-in visual tester flagged: " + "; ".join(blocking)
        W._accept(job, tid, answer)
        _settle(job)


def _to_step_13(job) -> None:
    """Steps 12, 12b and 13 run for real, with scripted AI answers; step 13 has read 12b's stored page files."""
    _write_chain(job)
    W._accept(job, W._tester(job)["id"], W._tester_payload())
    _settle(job)
    D._compose(job, D._open_task(job, "compose_dashboard"), D.layout())
    _settle(job)
    D._accept(job, D._open_task(job, "dashboard_test")["id"], D._tester_payload())
    _settle(job)
    assert D._step(job)["status"] == "passed"
    _answer_visual(job)


def test_at_6_2_a_planted_contradiction_in_12bs_own_page_files_fails_g6(job):
    """08 AT-6.2 on the real files (no stub): one figure in the data.json 12b stored is changed to contradict the
    playbook; step 13's decision fails G6-2 on that figure and sends it back to 12b. Unchanged files pass G6."""
    import json

    from pg.outputs import jobs as J
    from pg.prescribe import dashdata
    from pg.render.crosscheck import values as V
    from pg.storage import get_bytes
    from services.orchestrator.final_step import FinalCheckStep
    from services.orchestrator.write_step import out_prefix

    _to_step_13(job)
    assert {"G6-1", "G6-2", "G6-3"} <= {c["check_id"] for c in W._final_report(job)["checks"] if c["pass"]}
    printed = set()                                       # the figures the playbook prints (its render map)
    for e in json.loads(get_bytes(f"{out_prefix(job.job_id, 1)}/render_map.json")).get("entries") or []:
        parsed = V.parse(e.get("raw") or "")
        if parsed and parsed[0] == "m" and not parsed[1]["options"].get("alt"):
            printed.add(f"{parsed[1]['id']}@{parsed[1].get('period')}")
    with connect() as conn:
        jb = J.load_job(conn, job.job_id)
        files = dashdata.read(conn, jb, 1)
        data = json.loads(files["data.json"])
        fig = next(f for f in data["metrics"] if f"{f['id']}@{f['period']}" in printed and f.get("amount"))
        key = f"{fig['id']}@{fig['period']}"
        fig["display"] = fig["display"] + "0"                                    # the planted contradiction
        dashdata.write(conn, jb, 1, {"data.json": json.dumps(data, sort_keys=True).encode()})
        conn.commit()
        result = FinalCheckStep._decide(conn, job.job_id)
    assert result.outcome == "failed"
    g62 = [c for c in result.checks if c["check_id"].startswith("G6-2") and not c["pass"]]
    assert g62 and any(key in c["note"] for c in g62), [c["note"] for c in g62]
    assert all(c.get("send_to") == "12b" for c in g62 if key in c["note"])


def test_one_job_from_step_10_to_step_13(job):
    assert W._step(job, 10)["status"] == "passed" and W._step(job, 11)["status"] == "passed"
    assert D._step(job)["status"] == "locked" and W._step(job, 13)["status"] == "locked"

    _write_chain(job)
    W._accept(job, W._tester(job)["id"], W._tester_payload())
    _settle(job)
    assert W._step(job)["status"] == "passed"
    assert W._step(job, 13)["status"] == "locked"                                # 12b comes first

    D._compose(job, D._open_task(job, "compose_dashboard"), D.layout())
    _settle(job)
    D._accept(job, D._open_task(job, "dashboard_test")["id"], D._tester_payload())
    _settle(job)
    _answer_visual(job)                                                          # only where a PDF was made (CI)
    fails = [c for c in W._final_report(job)["checks"] if not c["pass"]]
    assert D._step(job)["status"] == "passed", (fails, [c for c in D._gate_checks(job) if c["pass"] is False])

    files = D._page_files(job)                                                   # what step 13 read
    report = W._final_report(job)
    assert [c for c in report["checks"] if not c["pass"]] == []
    ran = {c["check_id"] for c in report["checks"]}
    assert {"O1", "O2", "O3 (data.json)", "G6-1", "G6-2", "G6-3", "O10 (page data)", "G6-6 (page data)", "G6-5",
            "Block 6 (page data)"} <= ran    # on 12b's own stored files
    assert files["spec.json"]["solutions_panel"]["text"]
    plan = files["spec.json"]["solutions_panel"]["actions"]                     # U-REC-10 (owner answer W5-Q1)
    assert [(a["action_id"], a["strength"]) for a in plan] == [("A1", "strong")]
    assert [f"{p['figure']['id']}@{p['figure']['period']}" for p in plan[0]["proof"]] == ["revenue_invoiced@FY2023"]
    assert plan[0]["proof"][0]["figure"]["prov"] in files["provenance.json"]["entries"]
    assert plan[0]["text"] and plan[0]["why"] and "U-REC-10 (panel plan)" in ran
    pending = {p["check_id"] for p in report["pending"]}
    assert pending <= TOOLS | {NO_STEP_8}, pending - TOOLS
    why = [p["why"] for p in report["pending"] if p["check_id"] == NO_STEP_8]
    assert len(why) == 1 and "holds no step-8 table" in why[0]
    note = W._sql("""SELECT status::text, escalation_note FROM job_steps WHERE job_id = %s AND step_no = 13
                       AND sub_step IS NULL""", (job.job_id,))[0]
    assert note[0] == "working" and note[1].startswith("blocked: Every code check passed")
    no_browser = sorted(pending & set(DRAWN))      # everything above ran; the drawn-page checks need a browser
    if no_browser:
        why = f"couldn't run: no browser here, so step 13's checks of the drawn dashboard did not run: {no_browser}"
        if REQUIRE:
            pytest.fail(why)
        pytest.skip(why)


def _with_14_15() -> dict:
    from services.orchestrator.ship_step import ShipStep
    from services.orchestrator.signoff_step import SignoffStep

    return _all() | {"14": SignoffStep(), "15": ShipStep()}


def _settle_to_15(w) -> None:
    for _ in range(30):
        with connect() as conn:
            if not engine.tick(conn, w.job_id, _with_14_15()):
                return
    raise AssertionError("the engine kept changing the job")


def test_steps_14_and_15_run_on_the_real_step_13(job8, monkeypatch):
    """Item 4 of the owner's list of 2026-12-01: steps 14 and 15 on what our own step 13 produced, not on scripted
    rows. The checks step 13 may pass without (final_step.MAY_BE_MISSING: here, the drawn dashboard) are each a group-8
    item of the hashed sign-off list (04 §16) that the approval signs; the owner may not approve; a signed approval by
    the reviewer passes step 14; step 15 publishes the files step 13 recorded and probes them from outside (logged-out
    requests refused, served hashes = approved ones, no figures and no secrets in the bundle). Where this machine
    cannot make the Word and PDF files, step 13 waits for them and nothing reaches step 14: the test skips with the
    reason, and fails under PG_REQUIRE_DOC_TOOLS=1 (CI)."""
    from pg.auth import clock
    from pg.signoff import approval, looklist
    from services.orchestrator.final_step import MAY_BE_MISSING
    from services.orchestrator.ship_step import run_ship

    job = job8
    _to_step_13(job)
    _settle_to_15(job)
    report = W._final_report(job)
    assert [c for c in report["checks"] if c["pass"] is False] == []
    not_run = {p["check_id"] for p in report["pending"]}
    held = not_run - MAY_BE_MISSING
    assert NO_STEP_8 not in not_run                                              # O2 ran on step 8's tables
    if held and held <= W.WORD_PDF | {"final_visual_test (PDF pages)"}:
        # every drawn-page check is on the closed list since owner answer U1 (approval pack 2026-12-02), so only the
        # Word and PDF files this machine cannot make hold step 13 here
        why = f"couldn't run: step 13 waits for the Word and PDF files this machine cannot make: {sorted(held)}"
        if REQUIRE:
            pytest.fail(why)
        pytest.skip(why)
    assert W._step(job, 13)["status"] == "passed", sorted(held)
    assert W._step(job, 14)["status"] == "waiting_person"

    with connect() as conn:
        doc = looklist.current(conn, job.job_id)
        again = looklist.build(conn, job.job_id)
        efm = looklist.efm_sha256(conn, job.job_id)
        jb = engine._job(conn, job.job_id)
        owner_blocked = approval.blocked_reason(conn, jb["owner_id"], ("analyst",), jb)
        reviewer_blocked = approval.blocked_reason(conn, job.reviewer_id, ("reviewer",), jb)
    assert doc is not None and doc["efm_sha256"] == efm.hex()
    assert again["look_list_sha256"] == doc["look_list_sha256"]                  # the same records, the same hash
    g8 = {(i.get("detail") or {}).get("check_id") for i in doc["items"] if i["n"] == 8}
    assert not_run and not_run <= g8, not_run - g8                               # every not-run check is listed
    assert owner_blocked is not None and reviewer_blocked is None

    with connect() as conn:
        approval.record(conn, job=jb, reviewer_id=job.reviewer_id, efm_sha256=efm,
                        look_list_sha256=bytes.fromhex(doc["look_list_sha256"]), step_up_at=clock.now(),
                        ticked=True, reason=None)
    _settle_to_15(job)
    assert W._step(job, 14)["status"] == "passed"

    admin = W._person(job, "admin")
    monkeypatch.setenv("SHIP_PROBE_USER_ID", admin)
    monkeypatch.setenv("DASH_URL", "http://dash.local")
    out = run_ship(job.job_id)
    assert out["did"] == "probes" and out["passed"] is True, out
    pub = W._sql("""SELECT probe_results FROM publications WHERE job_id = %s AND status = 'live'""", (job.job_id,))
    checks = {c["check_id"]: c["pass"] for c in pub[0][0]["probes"]["checks"]}
    for key in ("logged_out_blocked", "served:data.json", "served:provenance.json", "bundle:no_figures",
                "bundle:secrets"):
        assert checks.get(key) is True, (key, checks)


def test_u_rec_10_a_plan_block_that_differs_from_the_playbooks_row_fails_step_13(job):
    """06 U-REC-10 / 08 AT-7.9, negative: the page's plan block for A1 is given another strength and loses its proof;
    step 13's decision fails the panel-plan check and sends it back to 12b."""
    import json

    from pg.outputs import jobs as J
    from pg.prescribe import dashdata
    from services.orchestrator.final_step import FinalCheckStep

    _to_step_13(job)
    with connect() as conn:
        jb = J.load_job(conn, job.job_id)
        spec = json.loads(dashdata.read(conn, jb, 1)["spec.json"])
        spec["solutions_panel"]["actions"][0]["strength"] = "weak"
        spec["solutions_panel"]["actions"][0]["proof"] = []
        dashdata.write(conn, jb, 1, {"spec.json": json.dumps(spec, sort_keys=True).encode()})
        conn.commit()
        result = FinalCheckStep._decide(conn, job.job_id)
    plan = [c for c in result.checks if c["check_id"].startswith("U-REC-10") and not c["pass"]]
    assert result.outcome == "failed" and plan, [c["check_id"] for c in result.checks if not c["pass"]]
    assert "strength" in plan[0]["note"] or "proof" in plan[0]["note"]
    assert all(c.get("send_to") == "12b" for c in plan)


def _drawn_stub(monkeypatch, make):
    """Step 13 draws 12b's page files with pg.render.pageshot.draw; this replaces the browser with `make(files)`."""
    from pg.render import pageshot

    seen = []
    monkeypatch.setattr(pageshot, "draw", lambda files, out: (seen.append(files), make(files))[1])
    return seen


def test_o5_and_o7_without_a_browser_stay_pending_with_the_reason(job, monkeypatch):
    """04 §15 O5, O7: where the page cannot be drawn, both are pending with why (never passed), on the closed list."""
    from pg.render import pageshot
    from services.orchestrator.final_step import FinalCheckStep, MAY_BE_MISSING

    _to_step_13(job)
    seen = _drawn_stub(monkeypatch, lambda files: pageshot.Drawn(not_run="no headless browser here (test)"))
    with connect() as conn:
        result = FinalCheckStep._decide(conn, job.job_id)
    assert set(seen[0]) == set(pageshot.FILES)                                   # 12b's three stored files
    why = {c["check_id"]: c["note"] for c in result.checks if c.get("not_run")}
    assert result.outcome == "blocked" or {"O5", "O7"} <= set(why)
    report = W._final_report(job)
    pend = {p["check_id"]: p["why"] for p in report["pending"]}
    assert "no headless browser here (test)" in pend["O5"] and "no headless browser here (test)" in pend["O7"]
    assert {"O5", "O7"} <= MAY_BE_MISSING and "O5" not in {c["check_id"] for c in report["checks"]}


def test_o5_and_o7_failures_on_the_drawn_page_go_back_to_12b(job, monkeypatch):
    """04 §15 O5, O7, negative: the drawn page has colour pixels and its self-test failed; step 13 fails both and
    sends them to 12b. A clean drawing passes both and they leave the pending list."""
    from pg.render import pageshot
    from services.orchestrator.final_step import FinalCheckStep

    def drawn(colour: int, passed: bool):
        d = pageshot.Drawn()
        for w in pageshot.WIDTHS:
            for t in pageshot.THEMES:
                d.probe[(w, t)] = {"done": True, "errors": [], "failed": [], "scroll_width": w, "inner_width": w,
                                   "charts": 1, "empty_charts": 0, "periods": []}
                d.self_test[(w, t)] = {"passed": passed, "failures": [] if passed else [{"rule": "DATA-02"}]}
                d.shots[(w, t)] = Path(f"{w}-{t}.png")
                d.colour_pixels[(w, t)] = colour
        return d

    _to_step_13(job)
    _drawn_stub(monkeypatch, lambda files: drawn(5, False))
    with connect() as conn:
        result = FinalCheckStep._decide(conn, job.job_id)
    bad = [c for c in result.checks if c["check_id"] in ("O5", "O7") and not c["pass"]]
    assert result.outcome == "failed" and {c["check_id"] for c in bad} == {"O5", "O7"}
    assert all(c.get("send_to") == "12b" for c in bad)
    assert any("5 colour pixel(s)" in c["note"] for c in bad) and any("DATA-02" in c["note"] for c in bad)

    _drawn_stub(monkeypatch, lambda files: drawn(0, True))
    with connect() as conn:
        FinalCheckStep._decide(conn, job.job_id)
    report = W._final_report(job)
    assert {c["check_id"] for c in report["checks"] if c["pass"]} >= {"O5", "O7"}
    assert not {"O5", "O7"} & {p["check_id"] for p in report["pending"]}


REQUIRE = os.environ.get("PG_REQUIRE_DOC_TOOLS") == "1"


def test_o5_and_o7_on_12bs_page_drawn_in_headless_chromium(job, tmp_path):
    """04 §15 O5 and O7 in a real browser (06 §13.3 UI-01, UI-02, UI-04): 12b's stored page files with the built
    bundle, desktop and phone, light and dark; then a spending category planted in data.json so the categories no
    longer add up to operating spend: the page's own self-test (DATA-02) fails O7. Skips without Chromium and a built
    bundle (DASHBOARD_BUNDLE_DIR); fails instead under PG_REQUIRE_DOC_TOOLS=1 (CI)."""
    import json
    from decimal import Decimal

    from pg.outputs import jobs as J
    from pg.prescribe import dashdata
    from pg.render import pageshot

    why = pageshot.why_not()
    if why:
        if REQUIRE:
            pytest.fail(why)
        pytest.skip(why)
    _to_step_13(job)
    report = W._final_report(job)
    ok = {c["check_id"]: c for c in report["checks"] if c["pass"]}
    assert {"O5", "O7"} <= set(ok), [c for c in report["checks"] if c["check_id"] in ("O5", "O7")]
    with connect() as conn:
        files = dashdata.read(conn, J.load_job(conn, job.job_id), 1)
    data = json.loads(files["data.json"])
    spend = {f["period"] for f in data["metrics"] if f["id"] == "operating_spend" and f.get("amount")}
    cat = next(f for f in data["metrics"] if str(f["id"]).startswith("category_out[") and f.get("amount")
               and f["period"] in spend)                                     # a year DATA-02 compares
    cat["amount"] = str(Decimal(cat["amount"]) + 1)                            # the planted difference
    planted = dict(files, **{"data.json": json.dumps(data, sort_keys=True).encode()})
    drawn = pageshot.draw(planted, tmp_path)
    assert any("DATA-02" in f for f in pageshot.o7_problems(drawn)), pageshot.o7_problems(drawn)

    # R-096 on the drawn page (plan 2026-11-27 gap 3.4): passed on the real page; a zero drawn where the locked
    # model holds a value is caught on the page the browser drew
    from pg.render import crosscheck as X
    from pg.render.crosscheck import r096
    from pg.render.load import load_world

    assert "R-096 (dashboard drawing)" in ok, [c for c in report["checks"] if c["check_id"].startswith("R-096")]
    clean = pageshot.draw(files, tmp_path / "clean", views=[(1440, "light")])
    html = clean.page_html.get((1440, "light"))
    assert html and "data-figure" in html
    with connect() as conn:
        model = load_world(conn, job.job_id, mode="client").job.model
    _text, entries = r096.page_text(html)
    values = {f"{m['id']}@{m['period']}": m.get("value") for m in model.get("metrics") or []}
    ref = next(e["raw"][4:-2] for e in entries
               if values.get(e["raw"][4:-2]) not in (None, "0", "0.00", "0.000000") and "$" in e["text"])
    def zeroed(node):                                  # the page prints spec.json's figures; data.json feeds charts
        if isinstance(node, dict):
            if f"{node.get('id')}@{node.get('period')}" == ref and "display" in node:
                node["display"] = node["displayShort"] = "$0"
            for v in node.values():
                zeroed(v)
        elif isinstance(node, list):
            for v in node:
                zeroed(v)

    data, spec_z = json.loads(files["data.json"]), json.loads(files["spec.json"])
    zeroed(data)
    zeroed(spec_z)
    zero = dict(files, **{"data.json": json.dumps(data, sort_keys=True).encode(),
                          "spec.json": json.dumps(spec_z, sort_keys=True).encode()})
    drawn = pageshot.draw(zero, tmp_path / "zero", views=[(1440, "light")])
    fails = r096.page_problems(drawn.page_html[(1440, "light")], model, X.registry_defs())
    assert any(f.startswith("zero_with_data") and ref in f for f in fails), (ref, fails)

    # U-REC-10 on the drawn page (plan 2026-11-27 gap 3.5, owner's choice (a)): every Solution panel proof item opens
    # its drawer with what provenance.json holds; a proof item whose entry is taken away fails on the page
    assert "U-REC-10 (drawer)" in ok, [c for c in report["checks"] if c["check_id"].startswith("U-REC-10")]
    spec, prov = json.loads(files["spec.json"]), json.loads(files["provenance.json"])
    proofs = clean.probe[(1440, "light")].get("proofs") or []
    assert proofs and all(o["open"] for o in proofs), proofs
    assert pageshot.drawer_problems(clean, spec, prov) == []
    gone = proofs[0]["prov"]
    prov["entries"].pop(gone)
    fails = pageshot.drawer_problems(clean, spec, prov)
    assert any("no entry in provenance.json" in f and gone in f for f in fails), fails

    # block 6 on the drawn page against the playbook's radar part (plan 2026-11-27 gap 3.6): passed on the real page;
    # a radar item planted in spec.json, so the page draws one item the playbook does not print, fails
    from pg.render import document
    from pg.render.crosscheck import checks as C

    assert "Block 6 (dashboard drawing)" in ok, [c for c in report["checks"] if c["check_id"].startswith("Block 6")]
    spec = json.loads(files["spec.json"])
    rad = spec.setdefault("radar", {})
    extra = {"candidate_id": "planted", "headline": "A planted item the playbook does not print",
             "figure": {"display": "—", "status": "not_measurable"}, "why": "Planted.", "proof": [],
             "next": "Nothing.", "who": None, "forecast": False}
    rad.update(state="ok", reason=None, items=list(rad.get("items") or []) + [extra])
    planted = dict(files, **{"spec.json": json.dumps(spec, sort_keys=True).encode()})
    drawn = pageshot.draw(planted, tmp_path / "radar", views=[(1440, "light")])
    with connect() as conn:
        world = load_world(conn, job.job_id, mode="client")
    from pg.storage import get_bytes

    from services.orchestrator.write_step import out_prefix

    filled = get_bytes(f"{out_prefix(job.job_id, 1)}/playbook.filled.md").decode()
    titles = document.section_titles(world.job.copy)
    fails = C.radar_drawn(filled, spec, pageshot.radar_drawn(drawn.page_html[(1440, "light")]), world.job.copy,
                          titles)
    assert fails, "a radar item drawn but not printed in the playbook passed"

    # G6-6 on the drawn page (plan 2026-11-27 gap 3.3): passed on the real page; then a full block 5b (synthetic, the
    # served shape) in spec.json with section 2a printed by the real renderer from the same items: the browser's
    # block 5b reads back as exactly spec.json's strings, all printed in section 2a; one string changed in spec.json
    # only fails on the drawn page
    import re

    from tests.render import test_whats_coming_drawn as WC

    assert "G6-6 (dashboard drawing)" in ok, [c for c in report["checks"] if c["check_id"].startswith("G6-6")]
    data2a = {"include": True, "intro": "This section looks ahead.", "lastcheck": WC.BLOCK["lastcheck"],
              "forecasts": [{"what": s["label"], "range": s["range_summary"], "track_record": s["track_record"],
                             "method": s["method_line"]} for s in WC.BLOCK["series"]],
              "impacts": [{**i, **i["facts"]} for i in WC.BLOCK["impacts"]],
              "cant_forecast": WC.BLOCK["cant_forecast"], "note": WC.BLOCK["foot"]}
    filled5b = document.section_2a_markdown(data2a, world.job) + f"\n\n## {titles['s3']}\n\ntext\n"
    assert re.search(rf"(?m)^## {re.escape(titles['s2a'])}$", filled5b)
    for name, block, clean_ok in (("5b", WC.BLOCK, True), ("5b-planted", None, False)):
        if block is None:
            block = json.loads(json.dumps(WC.BLOCK))
            block["impacts"][0]["facts"]["how_big"] = "Up to $41,000 below the floor"
        spec5 = json.loads(files["spec.json"])
        spec5["whats_coming"] = {"state": "ok", "block": block}
        drawn = pageshot.draw(dict(files, **{"spec.json": json.dumps(spec5, sort_keys=True).encode()}),
                              tmp_path / name, views=[(1440, "light")])
        got = pageshot.whats_coming_drawn(drawn.page_html[(1440, "light")])
        fails = C.g6_6_drawn(filled5b, spec5, got, titles)
        if clean_ok:
            assert got == C.block5b_strings(block) and fails == [], (got, fails)
        else:
            assert any("not printed in section 2a" in f and "$41,000" in f for f in fails), fails

    # O10 and O3 on the drawn page (04 §15; 09 §7.9): both passed on the real page; then a preview word planted in
    # the client's name in spec.json is caught on the page the browser drew; a drawn figure's provenance link
    # changed in data.json only (the page draws spec.json's link) is caught as a difference from data.json; and the
    # drawn link's entry taken out of provenance.json is caught as a link provenance.json does not hold
    from pg.render.crosscheck import drawn_client as DC

    assert {"O10", "O3 (dashboard)"} <= set(ok), [c for c in report["checks"] if c["check_id"] in ("O10", "O3 (dashboard)")]
    words = list(world.job.copy["preview_only"]), list(world.job.copy["preview_only_exceptions"])
    spec10 = json.loads(files["spec.json"])
    spec10["header"]["client_name"] = "SAMPLE DATA Trading"
    drawn = pageshot.draw(dict(files, **{"spec.json": json.dumps(spec10, sort_keys=True).encode()}),
                          tmp_path / "o10", views=[(1440, "light")])
    fails = DC.o10_problems(drawn.page_html[(1440, "light")], *words)
    assert any("'SAMPLE DATA'" in f for f in fails), fails
    shown = next(f for f in DC.read(html).figs if f["kind"] == "1" and f["ref"])     # a figure the clean page draws
    data3 = json.loads(files["data.json"])
    row = next(m for m in data3["metrics"] if f"{m['id']}@{m['period']}" == shown["ref"])
    row["prov"] = "planted-prov"
    drawn = pageshot.draw(dict(files, **{"data.json": json.dumps(data3, sort_keys=True).encode()}),
                          tmp_path / "o3", views=[(1440, "light")])
    fails = DC.o3_problems(drawn.page_html[(1440, "light")],
                           {f"{m['id']}@{m['period']}": m for m in data3["metrics"]}, json.loads(files["provenance.json"]))
    assert any(f"links to {shown['prov']!r}, data.json gives 'planted-prov'" in f for f in fails), fails
    prov = json.loads(files["provenance.json"])
    prov["entries"].pop(shown["prov"])
    fails = DC.o3_problems(html, {f"{m['id']}@{m['period']}": m for m in json.loads(files["data.json"])["metrics"]},
                           prov)
    assert any(f"links to {shown['prov']!r}, which provenance.json does not hold" in f for f in fails), fails


def test_at_7_5_other_views_and_every_industry_design_drawn_in_headless_chromium(job, tmp_path):
    """AT-7.5 (plan 2026-11-27 gap 3.8; R-135): step 13 draws 12b's page with every module expanded and with a
    figure's drawer open, at 1440 and 390, light and dark, and O5 passes on them; then each of the 13 industry packs'
    sample pages (09 §10.3: the pack's sample client, label, layout recipe, motif, key numbers and its own hero type
    with the design spec's made-up data, tests/render/pack_samples.py), at both widths and themes: no console error,
    no colour pixel, no sideways scroll, the page's self-test passes, each design's own glyph and pattern are drawn
    where 09 §8 puts them (13 different patterns and 13 different glyphs: the header motif), and every pair's hero
    card differs by at least the DTP-35 threshold. A pattern the page cannot draw fails the self-test (SELF-47); a
    drawer fault fails. Skips without Chromium and a built bundle, or without Node (the design specs);
    fails instead under PG_REQUIRE_DOC_TOOLS=1 (CI)."""
    import json
    import re

    from pg.outputs import jobs as J
    from pg.prescribe import dashboard_spec as DS
    from pg.prescribe import dashdata
    from pg.render import pageshot

    why = pageshot.why_not()
    if why:
        if REQUIRE:
            pytest.fail(why)
        pytest.skip(why)
    _to_step_13(job)
    report = W._final_report(job)
    o5 = next(c for c in report["checks"] if c["check_id"] == "O5")
    assert o5["pass"], o5
    with connect() as conn:
        files = dashdata.read(conn, J.load_job(conn, job.job_id), 1)
    drawn = pageshot.draw(files, tmp_path / "views")
    assert len(drawn.views_asked) == 8 and set(drawn.views) == set(drawn.views_asked)
    assert pageshot.views_problems(drawn) == [], pageshot.views_problems(drawn)
    assert all(v["probe"]["view"]["applied"] >= 1 for k, v in drawn.views.items() if k[2] == "drawer")

    from tests.render import pack_samples

    why = pack_samples.node_missing()
    if why:
        if REQUIRE:
            pytest.fail(why)
        pytest.skip(why)
    designs = pack_samples.design_specs()
    packs = DS.pack_ids()
    assert len(packs) == 13 and sorted(designs) == packs
    layouts, looks, cards = set(), {}, {}
    for pack_id in packs:
        pack = DS.load_pack(pack_id)[0]
        look = pack.get("look") or {}
        motif = {"pattern": look["motif"]["pattern_drawn_as"], "glyph": look["motif"]["glyph_drawn_as"]}
        layouts.add(look.get("layout"))
        one = pack_samples.sample_files(files, pack_id, designs[pack_id])
        d = pageshot.draw(one, tmp_path / pack_id, extra=[])
        fails = pageshot.o5_problems(d) + pageshot.o7_problems(d)
        assert fails == [], (pack_id, fails)
        # the motif as drawn (09 §8; owner 2026-11-28): the glyph beside the industry name, the pattern in the header
        # band and on the main picture's corner, read back from the page the browser drew
        html = d.page_html[(1440, "light")]
        glyphs = set(re.findall(r'data-glyph="([^"]+)"', html))
        patterns = set(re.findall(r'data-motif="([^"]+)"', html))
        assert glyphs == {motif["glyph"]}, (pack_id, glyphs)
        assert patterns == (set() if motif["pattern"] == "none" else {motif["pattern"]}), (pack_id, patterns)
        looks[pack_id] = (motif["pattern"], motif["glyph"])
        label = pack["label"].replace("&", "&amp;")
        assert f'data-type="{look["hero"]["type"]}"' in html and label in html, pack_id   # its own hero and label
        key = (1440, "light")                              # DTP-35: the hero card as drawn
        cards[pack_id] = pageshot.card_hashes(d.shots[key], d.probe[key].get("rects"))
    assert layouts == {"classic", "cockpit", "split", "story", "board"}
    assert len({p for p, _g in looks.values()}) == 13 and len({g for _p, g in looks.values()}) == 13, looks
    # 09 §11 DTP-35: every pair of packs' sample pages differs in the hero card by at least the threshold
    assert pageshot.dtp35_problems(cards) == [], pageshot.dtp35_problems(cards)

    # a pattern the page cannot draw: the page's own self-test fails (SELF-47), so O7 fails
    spec = json.loads(files["spec.json"])
    spec["pack"] = dict(spec.get("pack") or {}, motif={"pattern": "tartan", "glyph": "ship"})
    d = pageshot.draw(dict(files, **{"spec.json": json.dumps(spec, sort_keys=True).encode()}), tmp_path / "tartan",
                      views=[(1440, "light")], extra=[])
    assert any("SELF-47" in f for f in pageshot.o7_problems(d)), pageshot.o7_problems(d)

    # a fault seen only in the drawer view: the provenance entry of the first figure (the one the drawer view opens)
    # taken away, so its drawer shows nothing of where the number came from; the opening view stays clean
    import re

    first = re.search(r'class="pgd-fig pgd-figbtn[^"]*"[^>]*data-figure="1"[^>]*data-prov="([^"]+)"',
                      drawn.page_html[(390, "light")]) or re.search(
        r'data-figure="1"[^>]*data-prov="([^"]+)"', drawn.page_html[(390, "light")])
    prov = json.loads(files["provenance.json"])
    prov["entries"].pop(first.group(1))
    planted = dict(files, **{"provenance.json": json.dumps(prov, sort_keys=True).encode()})
    d = pageshot.draw(planted, tmp_path / "planted", views=[(390, "light")], extra=["drawer"])
    assert any("the drawer shows nothing" in f for f in pageshot.views_problems(d)), pageshot.views_problems(d)
    opening = d.probe[(390, "light")]
    assert opening.get("done") and not opening.get("errors") and not d.colour_pixels.get((390, "light")), opening


# --- step 13's visual tester on the dashboard (04 §15: "screenshots of every dashboard section at both widths") ----

def _to_12b_with_a_pdf(job) -> None:
    """Steps 12 and 12b for real; step 12's PDF and its copy with aliases are planted (no WeasyPrint here)."""
    from tests.orchestrator.test_final_visual_test import _plant_pdf

    _write_chain(job)
    W._accept(job, W._tester(job)["id"], W._tester_payload())
    _settle(job)
    _plant_pdf(job, [["Turnaround playbook"], ["The plan"]])
    D._compose(job, D._open_task(job, "compose_dashboard"), D.layout())
    _settle(job)
    D._accept(job, D._open_task(job, "dashboard_test")["id"], D._tester_payload())
    _settle(job)
    assert D._step(job)["status"] == "passed"


def _visual(job) -> tuple[str, list[dict]]:
    from services.orchestrator.queue.slices import read_slice

    [(tid, slices)] = W._sql("""SELECT id::text, input_slice_ids::text[] FROM tasks WHERE job_id = %s
                                  AND kind = 'final_visual_test' AND status = 'queued'""", (job.job_id,))
    with connect() as conn:
        return tid, [read_slice(conn, s)[0] for s in slices]


def test_the_visual_tester_sees_the_pdf_pages_then_the_dashboard_with_aliases(job, monkeypatch):
    """One task: the PDF pages of the copy with aliases, then 12b's page built again with aliases at desktop and
    phone width (never the delivered page), numbered on after the PDF, each saying what it shows. A blocking finding
    on a dashboard image goes back to 12b; a small one is listed for sign-off; the dashboard part is no longer
    pending."""
    from services.orchestrator.dashboard_step import TESTER_VIEWS, page_strings
    from services.orchestrator.final_step import DASHBOARD_PART, final_check_flags

    calls = D._browser(monkeypatch)
    _to_12b_with_a_pdf(job)
    tid, metas = _visual(job)
    assert all(m["route"] == "page_image" and m["image"] for m in metas)
    assert [m["locator_range"] for m in metas] == [
        {"page": 1}, {"page": 2},                                       # the PDF pages first, as before
        {"page": 3, "dashboard": "desktop, 1440 wide, light, part 1 of 2"},
        {"page": 4, "dashboard": "desktop, 1440 wide, light, part 2 of 2"},
        {"page": 5, "dashboard": "phone, 390 wide, light, part 1 of 2"},
        {"page": 6, "dashboard": "phone, 390 wide, light, part 2 of 2"}]
    seen = page_strings([c for c in calls if c[1] == list(TESTER_VIEWS)][-1][2])
    assert "Gate test client" not in seen and "The client" in seen  # 02 §14.2, D147: the copy with aliases

    def finding(page, severity):
        return {"finding_id": f"V{page}", "severity": severity, "kind": "wording",
                "locator": {"kind": "pdf", "page": page}, "printed_value": None, "extracted_value": None,
                "record_ids": [], "rule": None, "text": "A rising cost reads as good news."}

    W._accept(job, tid, {"checklist": {"same_values": {"verdict": "ok", "note": "Compared."},
                                       "wording": {"verdict": "problem", "note": "Image 4."}},
                         "findings": [finding(4, "blocking"), finding(6, "cosmetic")], "verifications": [],
                         "verdict": "fail", "basis": "Every image.", "model_self_report": "stand-in",
                         "canaries_seen": []})
    _settle(job)
    report = W._final_report(job)
    assert DASHBOARD_PART not in {p["check_id"] for p in report["pending"]}
    assert {"check_id": "visual:dashboard:wording", "pass": False, "send_to": "12b",
            "note": "Visual check, dashboard image 4 (desktop, 1440 wide, light, part 2 of 2): A rising cost reads "
                    "as good news."} in report["checks"]
    assert report["visual_test"]["dashboard"] == "4 dashboard image(s) served after the PDF pages"
    with connect() as conn:
        texts = [f["text"] for f in final_check_flags(conn, job.job_id)]
    assert ("Final visual check, dashboard image 6 (phone, 390 wide, light, part 2 of 2) (small): A rising cost "
            "reads as good news.") in texts


def test_where_the_dashboard_cannot_be_drawn_the_visual_tester_gets_the_pdf_pages_only(job, monkeypatch):
    """No browser here: the task holds the PDF pages only and the dashboard part stays pending with the reason."""
    from pg.render import pageshot
    from services.orchestrator.final_step import DASHBOARD_PART, MAY_BE_MISSING

    monkeypatch.setattr(pageshot, "why_not", lambda: "no headless browser here (test)")
    _to_12b_with_a_pdf(job)
    tid, metas = _visual(job)
    assert [m["locator_range"] for m in metas] == [{"page": 1}, {"page": 2}]
    W._accept(job, tid, {"checklist": {"same_values": {"verdict": "ok", "note": "Compared."},
                                       "wording": {"verdict": "ok", "note": "Read."}},
                         "findings": [], "verifications": [], "verdict": "pass", "basis": "Every page.",
                         "model_self_report": "stand-in", "canaries_seen": []})
    _settle(job)
    pend = {p["check_id"]: p["why"] for p in W._final_report(job)["pending"]}
    assert pend[DASHBOARD_PART] == "no headless browser here (test)" and DASHBOARD_PART in MAY_BE_MISSING


