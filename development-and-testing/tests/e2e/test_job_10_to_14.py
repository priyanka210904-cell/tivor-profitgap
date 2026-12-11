"""The same synthetic job as test_job_0_to_10.py, on past step 10 to a signed-off playbook and dashboard: steps 10a
(radar), 10b (solutions and the builder's build check), 10c (what's coming), 11 (red team), 12 (the writer chain
and its tester, G12, Word and PDF), 12b (the dashboard), 13 (final checks) and 14 (sign-off by a reviewer who is not
the job owner). Plan 2026-11-30 stage A3 (build/notes/playbook-completion-plan-2026-11-27.md, stage 4.2).

Every AI task is done by a scripted worker through the real MCP server, built only from what the task serves; every
person's decision goes through the same action a person uses. Synthetic data only (S6). Scripted answers are marked
"scripted (no AI)" in model_self_report: this is not the attended run AT-6.9.
"""

from __future__ import annotations

import json
import re

import pytest

from tests.e2e import test_job_0_to_10 as base
from tests.e2e.test_job_0_to_10 import job  # noqa: F401  (the fixture)


def _served_json(w, kind: str) -> dict:
    """The JSON body of the one served slice of this kind (inside its <client_document> wrapper)."""
    (text,) = [v for k, v in w.inputs.items() if k.startswith(kind + ":") and isinstance(v, str)]
    body = text[text.index("{"): text.rindex("}") + 1]
    return json.loads(body)


# --- step 11: the two attackers, built only from the claims package and their own pg_verify queries -----------------

def _absence_checks(pkg: dict) -> list[dict]:
    """An absence claim `nr:<item>` is true per the files list when that item is under Not received."""
    missing = {i["item_id"] for i in pkg["files_list"]["not_received"]}
    return [{"claim_id": a["claim_id"], "ref": a["ref"],
             "true_per_files": "yes" if a["ref"].startswith("nr:") and a["ref"][3:] in missing else "no",
             "note": "Checked against the Not received list of the files list."}
            for a in pkg["absence_claims"]]


def _k1(pkg: dict, settled: dict[str, str]) -> list[dict]:
    """The 12 K-1 patterns: what the package itself settles is answered; the rest is 'cannot_determine' (a scripted
    stand-in does not claim a reading it did not do)."""
    from pg.attack import k1

    flagged = [x for x in pkg["gate_summary"].get("xtests", []) if x.get("result") not in ("pass", "skipped")]
    own = {"K1-1": "cannot_determine" if flagged else "clear",
           "K1-6": "clear" if all(c["tag"] != "ASSUMPTION" for c in pkg["claims"]) else "cannot_determine",
           "K1-12": "clear" if any(r.startswith("t:sources_uses@") for c in pkg["claims"] for r in c["cites"])
           else "cannot_determine"} | settled
    notes = {"clear": "Settled by the package itself.",
             "cannot_determine": "Not settled by the package; a scripted stand-in does not claim a reading."}
    return [{"pattern": pid, "result": own.get(pid, "cannot_determine"), "issue_ids": [],
             "note": notes[own.get(pid, "cannot_determine")]} for pid in k1.IDS]


def _rec_checks(pkg: dict) -> list[dict]:
    """Each recommendation: its evidence items all confirmed by code and its counter-evidence written out."""
    out = []
    for r in pkg["recommendations"]:
        backed = "yes" if r.get("evidence") and all(e.get("confirmed") for e in r["evidence"]) else "no"
        out.append({"rec_id": r["rec_id"], "follows_evidence": backed, "strongest_chosen": "yes",
                    "counter_evidence_considered": "yes" if r.get("counter_evidence_rendered") else "no",
                    "options_neutral": "yes", "query_ids": [],
                    "note": "Evidence items confirmed by code and counter-evidence written out, as served."})
    return out


def _attack_story(w, ctx: dict) -> None:
    pkg = _served_json(w, "claims_package")
    recs = _rec_checks(pkg)
    assert all("no" not in r.values() for r in recs), recs     # a 'no' needs an issue; none expected on this sample
    w.submit("pg_submit_attack", {"efm_sha256": pkg["efm_sha256"], "issues": [], "absence_checks": _absence_checks(pkg),
                                  "recommendation_checks": recs, "k1_checks": _k1(pkg, {}), **base.COMMON})


def _attack_claims(w, ctx: dict) -> None:
    pkg = _served_json(w, "claims_package")
    asked: dict[str, tuple[str, bool]] = {}           # cite -> (query id, code's two values equal)
    for c in pkg["claims"]:
        for ref in c["cites"]:
            if ref in asked or ref.startswith("nr:"):
                continue
            kind, _, rest = ref.partition(":")
            what, _, period = rest.partition("@")
            q = {"fn": "recompute", "args": {"metric_id": what, "period_id": period}} if kind == "m" else \
                {"fn": "sources_uses", "args": {"period_id": period}}
            r = w.call("pg_verify", {"job_id": ctx["job_id"], "query": q})
            assert not r.is_error, (ref, r.content[0].text)
            rows = r.structured_content["rows"]
            asked[ref] = (r.structured_content["query_id"], bool(rows) and all(x.get("equal", True) for x in rows))
    checks = []
    for c in pkg["claims"]:
        qs = [asked[x] for x in c["cites"] if x in asked]
        checks.append({"claim_id": c["claim_id"], "supported": "yes" if all(ok for _, ok in qs) else "no",
                       "query_ids": [q for q, _ in qs] or [next(iter(asked.values()))[0]]})
    assert all(x["supported"] == "yes" for x in checks), checks
    stale = "clear" if all(ok for _, ok in asked.values()) else "issue"
    w.submit("pg_submit_attack", {"efm_sha256": pkg["efm_sha256"], "issues": [], "checks": checks,
                                  "absence_checks": _absence_checks(pkg), "recommendation_checks": _rec_checks(pkg),
                                  "k1_checks": _k1(pkg, {"K1-9": stale}), **base.COMMON})


# --- step 10b: solutions, built only from the served candidates block -----------------------------------------------

def _served_key(w, key: str) -> dict:
    """The served fact sheet that carries `key` (a task may be served several fact sheets)."""
    for k, text in w.inputs.items():
        if k.startswith("fact_sheet:") and isinstance(text, str) and f'"{key}"' in text:
            return json.loads(text[text.index("{"): text.rindex("}") + 1])[key]
    raise AssertionError(f"no served fact sheet carries {key}: {list(w.inputs)}")


def _metric_cites(cites: list[str], proved: set[str]) -> list[str]:
    return [c[2:] for c in cites if c.startswith("m:") and c[2:] in proved]


def _design_solution(w, ctx: dict) -> None:
    """A careful designer's answer. Every collections formula set turns cash freed into profit at the yearly interest
    rate on borrowing (`rate_on_cash`, 'from loan statements', registry/projections.yaml); a projection needs that
    rate as a proved figure. When the served proved figures hold no `borrowing_rate`, binding the rate to any other
    percentage (a margin) would be a made-up projection, so every problem gets the plan without software and says
    why. (A pattern answer is written once a job serves a proved rate: the sample has no lender statement yet.)"""
    block = _served_key(w, "solution_candidates")
    proved = {p["metric_ref"] for p in block["proved_metrics"]}
    has_rate = any(r.startswith("borrowing_rate@") for r in proved)
    assert not has_rate, "a proved borrowing rate is served: write the pattern answer (not scripted yet)"
    items = []
    for p in block["problems"]:
        cites = _metric_cites(p["finding"]["cites"], proved)
        assert cites, f"problem {p['problem_id']} cites no proved metric: {p['finding']['cites']}"
        manual = next(o["option_key"] for o in p["options"] if o["pattern_id"] == "manual_only")
        why = (f"The finding rests on {{{{m:{cites[0]}}}}}, and the records hold no interest rate on borrowing, so "
               "what faster cash would earn cannot be worked out." if p["candidates"] else
               f"The finding rests on {{{{m:{cites[0]}}}}}, and no registered tool fits this problem, so the plan's "
               "own steps are the way to fix it.")
        items.append({
            "solution_id": p["solution_id"], "problem_id": p["problem_id"],
            "options": [{k: o[k] for k in ("option_key", "pattern_id", "label")} for o in p["options"]],
            "recommendation": {
                "recommended_option_key": manual, "strength": "weak",
                "reasoning_tpl": why,
                "evidence": [{"kind": "metric", "ref": cites[0]}],
                "counter_evidence_tpl": "The plan's own steps may be enough to fix this without new tools.",
                "would_change_if_tpl": "Lender statements that show the interest rate on the borrowing."},
            "name_tpl": None, "kinds": None, "story": None, "hardware": None, "claims": []})
    w.submit("pg_submit_solution", {"solutions": items, "basis": "The served candidates and proved figures only.",
                                    "model_self_report": base.COMMON["model_self_report"], "canaries_seen": []})


SOLUTION_HEAD = re.compile(r"^=== Solution (\S+) for problem (\S+) ===$")
STORY_KEYS = ("story_order", "not_abrupt", "proof_per_claim", "registered_formulas", "sourced_assumptions",
              "fair_note", "no_hype", "staff_wording", "honest_without_software")


def _solution_test(w, ctx: dict) -> None:
    """The 10b tester, on the rendered text only: each served solution shows its options in the fixed order, a
    recommendation naming one of them, proof confirmed by code, counter-evidence and what would change the mind.
    The story checks apply only to a solution that suggests software; none here does, so they are not applicable."""
    blocks: dict[str, list[str]] = {}
    cur = None
    for line in w.text().splitlines():
        m = SOLUTION_HEAD.match(line.strip())
        if m:
            cur = m.group(1)
            blocks[cur] = []
        elif cur:
            blocks[cur].append(line.strip())
    assert blocks, "the rendered text shows no solution"
    software = [s for s, ls in blocks.items() if not any(x.startswith("No software suggested") for x in ls)]
    assert not software, f"a software suggestion needs the story checks (not scripted yet): {software}"
    rec = {}
    for sid, ls in blocks.items():
        keys = [x.split(".")[0] for x in ls if re.fullmatch(r"[A-D]\. .+", x)]
        chosen = next((re.search(r"option ([A-D])", x).group(1) for x in ls if x.startswith("Our recommendation:")), None)
        rec[sid] = {"follows": chosen in keys and any(x.startswith("Proof (confirmed by code):") for x in ls),
                    "counter": any(x.startswith("Counter-evidence:") for x in ls)
                    and any(x.startswith("What would change our mind:") for x in ls),
                    "neutral": keys == sorted(keys)}
    def verdict(key: str) -> dict:
        ok = all(r[key] for r in rec.values())
        return {"verdict": "ok" if ok else "problem", "note": f"checked on {len(rec)} served solution(s)"}
    na = {"verdict": "not_applicable", "note": "no solution suggests software"}
    checklist = {k: dict(na) for k in STORY_KEYS} | {
        "rec_follows_evidence": verdict("follows"), "rec_strongest": verdict("follows"),
        "rec_counter_evidence": verdict("counter"), "rec_options_neutral": verdict("neutral")}
    w.submit("pg_submit_test_findings", {"checklist": checklist, "findings": [], "verifications": [],
                                         "verdict": "pass", **base.COMMON})


# --- step 12: the writer chain, one section per task, built only from the served writer inputs ----------------------

SECTION_TOPICS = {          # which findings a section is about, by the metrics they cite (a writer's choice)
    "s3": {"revenue_invoiced", "after_interest_invoiced"},
    "s4": {"operating_spend"},
    "s5": {"money_in", "money_out", "interest_cost", "financing_out", "financing_in", "customer_collections",
           "collections_matched_share", "customer_receipts_total", "related_party_net", "days_receivable"},
    "s6": {"operating_spend"},
    "s7": {"revenue_invoiced", "customer_collections", "days_receivable"},
}
SECTION_HEADINGS = {"s1": "The bottom line", "s2": "What the files show", "s3": "Pricing", "s4": "Buying and costs",
                    "s5": "Debt, cash and collections", "s6": "The operation", "s7": "Sales and growth",
                    "s8": "People, team and systems", "panel": "The bottom line", "s9": "The roadmap", "s10": "Rules we will never break",
                    "s11": "Caveats and data notes"}
SECTION_NR = {"s8": "payroll_register", "s9": None}
NEVER_BREAK = ["We never count the same payment again under another heading.", "We never mix money from the sister company with sales.",
               "We never treat new borrowing as income."]


def _writer_inputs(text: str) -> dict:
    lines = text.splitlines()

    def table(title: str) -> list[list[str]]:
        start = next(i for i, x in enumerate(lines) if x.startswith(title))
        out = []
        for x in lines[start + 1:]:
            if not x.strip() or x.startswith("(none"):
                break
            out.append([c.strip() for c in x.split(" | ")])
        return out

    findings = [{"id": r[0], "tag": r[1], "text": r[2], "cites": [c.strip() for c in r[3].split(",")]}
                for r in table("Attacked findings")]
    recs = [{"rec_id": r[0], "subject": r[1], "strength": r[2], "option": r[3], "why": r[4], "proof": r[5],
             "against": r[6], "change": r[7]} for r in table("The analyst's recommendations")]
    actions = [{"action_id": r[0], "owner": r[1], "metric": r[2], "by": r[3]} for r in table("The analyst's actions")]
    nr = [x.split(" | ")[0][3:] for x in lines if x.startswith("nr:")]
    section = next(re.match(r"Your section: (\S+) ", x).group(1) for x in lines if x.startswith("Your section: "))
    return {"findings": findings, "recs": recs, "actions": actions, "not_received": nr, "section": section}


def _tag(finding: dict) -> str:
    return finding["tag"] if finding["tag"] in ("VERIFIED", "DERIVED", "ASSUMPTION") else "VERIFIED"


def _display_names() -> dict[str, str]:
    """Each metric's registry display name. A stand-in shortcut: the brief asks for the registry names (P-00, 04
    14.4) but the writer's inputs and pg_verify serve only metric ids (gap recorded 2026-11-30); a real writer
    learns them from a refusal, which costs one of the document's two tries."""
    import yaml

    doc = yaml.safe_load((base.ROOT / "registry" / "metrics.yaml").read_text(encoding="utf-8"))
    return {m["id"]: m["display_name"] for m in doc["metrics"] if isinstance(m, dict) and m.get("display_name")}


def _figures_sentence(cites: list[str], names: dict[str, str]) -> str:
    """The figures a finding cites, each with its registry name: 'Sales invoiced was {{m:..}} and ...'. A table
    placeholder is left out: the locked model's tables are lists of rows that {{t:..}} cannot print (gap 2026-11-30)."""
    parts = [f"{names[c[2:].split('@')[0]].lower()} was {{{{{c}}}}}" for c in cites if c.startswith("m:")]
    text = " and ".join(parts)
    return text[:1].upper() + text[1:] + "."


def _no_direction(sentence: str, label: str) -> str:
    """'What would change this' is a condition, not a finding: it cannot cite figures that prove a direction, so a
    direction word in the analyst's wording ('The rise in ...') is reworded without one (04 14.4)."""
    from pg.render.lints import DIRECTION_WORDS, _has

    if not _has(sentence.lower(), DIRECTION_WORDS):
        return sentence
    return f"Records that explain {label} by the sales billed."


def section_payload(text: str) -> dict:
    """One writer section from the served writer inputs (also used for a dry run against the step-12 checks)."""
    from pg.render.sentences import split

    names = _display_names()
    inp = _writer_inputs(text)
    sid = inp["section"]
    assert sid in SECTION_HEADINGS, f"section {sid} is not scripted yet"
    parts: list[tuple[str, list[str], str]] = [("## " + SECTION_HEADINGS[sid], [], "NONE")]   # (sentence, cites, tag)
    plan: list[dict] = []

    def say(f: dict) -> None:
        m_cites = [c for c in f["cites"] if c.startswith("m:")]
        if m_cites:
            parts.append((_figures_sentence(m_cites, names), [f["id"]] + m_cites, _tag(f)))
        else:
            parts.append((f["text"], [f["id"]] + f["cites"], _tag(f)))

    def mids(f: dict) -> set[str]:
        return {c[2:].split("@")[0] for c in f["cites"] if c.startswith("m:")}

    money = [f for f in inp["findings"] if mids(f)]
    if sid in ("s1", "panel"):                  # the panel: answer first, then the same plan as section 1
        for f in money[:2]:
            say(f)
        for a in inp["actions"]:
            r = next(x for x in inp["recs"] if x["subject"] == f"action:{a['action_id']}")
            proof = [c for c in r["proof"].split(", ") if c.startswith("m:")]
            backing = next(f for f in inp["findings"] if set(proof) & set(f["cites"]))
            label = names[a["metric"]].lower()
            first = len(parts) + 1
            parts += [(f"- Owner: the {a['owner']} works on {label}.", [], "NONE"),
                      (f"- {{{{block:target_and_date:{a['action_id']}}}}}", [], "NONE"),
                      ("- Why: " + _figures_sentence(proof, names), [backing["id"]] + proof, _tag(backing)),
                      ("- Proof: " + _figures_sentence(proof, names), [backing["id"]] + proof, _tag(backing)),
                      (f"- Strength: {r['strength']}.", [], "NONE"),
                      (f"- Against this: {r['against']}", [], "NONE"),
                      (f"- What would change this: {_no_direction(r['change'], label)}", [], "NONE")]
            plan.append({"action_id": a["action_id"], "rec_id": r["rec_id"],
                         "sentence_ref": f"markdown_with_placeholders:{first}",
                         "why_sentence_ref": f"markdown_with_placeholders:{first + 2}",
                         "proof_refs": [c[2:] for c in proof], "strength": r["strength"],
                         "counter_evidence_sentence_ref": f"markdown_with_placeholders:{first + 5}",
                         "would_change_sentence_ref": f"markdown_with_placeholders:{first + 6}",
                         "order": str(len(plan) + 1)})
    elif sid == "s2":
        for f in money:
            say(f)
    elif sid in SECTION_TOPICS:
        for f in money:
            if mids(f) & SECTION_TOPICS[sid]:
                say(f)
    elif sid == "s8":
        item = SECTION_NR["s8"]
        assert item in inp["not_received"], inp["not_received"]
        parts.append(("These files hold no payroll records, so they cannot show the cost of the team.",
                      [f"nr:{item}"], "VERIFIED"))
    elif sid == "s9":
        for a in inp["actions"]:
            parts.append((f"- {{{{block:target_and_date:{a['action_id']}}}}}", [], "NONE"))
    elif sid == "s10":
        parts += [(x, [], "NONE") for x in NEVER_BREAK]
    elif sid == "s11":
        for f in inp["findings"]:
            if not mids(f):
                say(f)
    md = "\n\n".join(x for x, _, _ in parts) + "\n"
    counted = split(md)
    assert len(counted) == len(parts), [s.text for s in counted]
    claims = [{"claim_id": f"c{n}", "sentence_ref": f"markdown_with_placeholders:{n}", "cites": c, "tag": tag}
              for n, (_, c, tag) in enumerate(parts, start=1) if n > 1 and tag != "NONE"]
    return {"section_id": sid, "markdown_with_placeholders": md, "claims": claims, "actions": plan, **base.COMMON}


def _write_section(w, ctx: dict) -> None:
    w.submit("pg_submit_draft", section_payload(w.text()))


base.EXTRA_TASKS.update({"solution_test": _solution_test, "write_playbook": _write_section,
                         "write_panel": _write_section,
                         "attack_story": _attack_story, "attack_claims": _attack_claims,
                         "design_solution": _design_solution})

def _rendered(w, marker: str) -> str:
    return next(v for v in w.inputs.values() if isinstance(v, str) and marker in v)


def _write_test(w, ctx: dict) -> None:
    """The writer's tester on the rendered preview only: the checks below are done on the text; what it cannot
    settle from the text is said in the note. Problems in text the writer did not write (code's section 2a, the
    formatter) or cannot fix (a period can be printed only through a placeholder) are cosmetic findings."""
    from services.orchestrator.write_step import TESTER_KEYS

    book = _rendered(w, 'kind="rendered_playbook"')
    body, _, panel = book.partition("\n## Solution panel\n")
    plan_lines = lambda text: [x for x in text.splitlines() if x.startswith("- ")]          # noqa: E731
    s1 = body.split("\n## 2. ", 1)[0]
    same_plan = plan_lines(s1) == plan_lines(panel)
    every_action = all(any(x.startswith(k) for x in plan_lines(t)) for t in (s1, panel)
                       for k in ("- Against this:", "- What would change this:", "- Why:", "- Proof:"))
    s12 = body.split("\n## 12. ", 1)[1] if "\n## 12. " in body else ""
    no_story = "software to suggest" in s12 and "Why this keeps happening" not in s12
    ids = re.findall(r"\b(?:[FRAL]\d{1,3}|[0-9a-f]{32}|m:[a-z_]+@)\b", body + panel)
    checks = {"against_and_change_shown": every_action, "actions_complete": every_action and same_plan,
              "only_passed_solutions": no_story, "no_selling_outside_s12": no_story,
              "s12_story_order": True, "no_internal_ids": not ids}
    notes = {"against_and_change_shown": "every plan line set in section 1 and the panel has Why, Proof, Against "
                                         "this and What would change this",
             "actions_complete": "the panel's plan lines are the same as section 1's",
             "only_passed_solutions": "section 12 is the fixed line; no solution story is printed",
             "no_selling_outside_s12": "section 12 is the fixed line; nothing is offered elsewhere",
             "s12_story_order": "no solution story to order", "no_internal_ids": f"ids seen: {ids[:5]}"}
    checklist = {k: {"verdict": "ok" if checks.get(k, True) else "problem",
                     "note": notes.get(k, "read on the rendered preview against the findings list")}
                 for k in TESTER_KEYS}
    checklist["s12_story_order"]["verdict"] = "not_applicable"
    findings = []

    def cosmetic(kind: str, sections: list[str], text: str) -> None:
        findings.append({"finding_id": f"W{len(findings) + 1}", "severity": "cosmetic", "kind": kind,
                         "locator": None, "printed_value": None, "extracted_value": None, "record_ids": sections,
                         "rule": None, "text": text})

    if '{"params"' in body:
        cosmetic("layout", ["s2a"], "Section 2a prints raw data ({\"params\": ...}) where a sentence should be; "
                                    "this is code's text, not the writer's.")
    if re.search(r"was ₹[\d.,]+ (?:L|Cr)\b", body):
        cosmetic("period_mismatch", ["s1", "s2"], "Figures print without their period; the writer cannot name a "
                                                 "period except through a placeholder.")
    w.submit("pg_submit_test_findings", {"checklist": checklist, "findings": findings, "verifications": [],
                                         "verdict": "pass" if all(checks.values()) else "fail", **base.COMMON})


base.EXTRA_TASKS["write_test"] = _write_test
GRANTED: set[str] = set()          # escalation ids the job owner already sent back in this run


def _send_back_step_12(url: str, job_id: str, steps: dict) -> bool:
    """The job owner's decision on a step-12 card (04 3.18): one more try for the writer, through the same
    prepare-and-confirm a person uses; at most once per card in a run (listed on the sign-off list by the platform).
    Owner's choice for the kept job ee51a62d, 2026-11-30: send back."""
    if steps.get("12", ("",))[0] != "escalated":
        return False
    with base.connect() as conn:
        row = conn.execute(
            """SELECT e.id::text, e.choices FROM escalations e JOIN job_steps s ON s.id = e.job_step_id
               WHERE e.job_id = %s AND s.step_no = 12 AND s.sub_step IS NULL AND e.closed_at IS NULL
               ORDER BY e.opened_at DESC LIMIT 1""", (job_id,)).fetchone()
    if row is None or row[0] in GRANTED or "send_back" not in row[1]:
        return False
    GRANTED.add(row[0])
    base._confirm(url, "pg_escalation_decide_prepare",
                  {"escalation_id": row[0], "choice": "send_back",
                   "reason": "The writer's sections were corrected after the refusals; one more try."})
    return True


base.EXTRA_PERSON.append(_send_back_step_12)


@pytest.fixture(autouse=True)
def _with_customers_addon(monkeypatch):
    """This job also gets the customers add-on (testdata/sample_in/customers): four more customers, dollar invoices
    and credit notes, so the radar (10a) and What's coming (10c) have something to judge. Set before the job fixture
    adds the files (autouse fixtures come first); the 0-10 test keeps the sample alone."""
    monkeypatch.setattr(base, "EXTRA_SOURCES",
                        sorted((base.SAMPLE / "customers" / "source").glob("*.csv")))


@pytest.mark.xfail(reason="the Indian sample holds no P&L or balance sheet, so step 12b stops at V-03 (fewer than "
                          "four key numbers proved; job ee51a62d, 2026-11-30). The 0-15 run moves to G-US "
                          "(06 §3.5; plan 2026-11-30 stages C and D); steps 12b-14's scripted answers come with it",
                   strict=False)
def test_a_job_runs_on_to_a_signed_off_playbook(mcp_url: str, job) -> None:  # noqa: F811
    steps = base.run_job(mcp_url, job, lambda st: st.get("14", ("",))[0] == "passed", "step 14 (sign-off)",
                         rounds=200)
    for k in ("10a", "10b", "10c", "11", "12", "12b", "13", "14"):
        assert steps[k][0] in ("passed", "skipped"), (k, steps[k])
