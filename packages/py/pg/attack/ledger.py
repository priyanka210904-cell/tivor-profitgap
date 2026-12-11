"""Step 11 issue ledger (04 §13.4): attack submissions, analyst replies, closure, rounds and gate G11.

No AI closes an issue (D-43). Submit functions only ever set `open` or `replied`. Closure is:
  fixed_verified  code re-ran the check and it passed (an attacker's "fixed" in the next round only triggers it)
  judged          a named person decided a judgment issue, with a written reason (`judge`)
  caveat_printed  code found the caveat in the rendered text (`confirm_caveats`, run by steps 12/13)

Rounds: 1 attack round + up to 2 fix rounds (round 1..3). Each round has a fresh package and fresh attacker tasks.
The same open set twice, or blocking issues still open after round 3, escalates to a person.

State: job.state()["steps"]["attack"]; issues in attack/issues.json; submissions in attack/round-<n>/<task>.json.
"""
import datetime as dt

from ..diagnose.placeholders import check as ph_check, render
from ..diagnose.scope import GateError
from . import code_checks, k1, package, verify

ATTACKERS = ("attack_story", "attack_claims")
SEVERITIES = ("blocker", "major", "minor")
BLOCKING = ("blocker", "major")
KINDS = ("evidence", "judgment")
FINDING_KINDS = ("unsupported_claim", "lost_caveat", "direction", "label", "wording",
                 "recommendation_unsupported", "recommendation_not_strongest", "counter_evidence_missing",
                 "options_not_neutral", "absence_claim_false", "option_missing", "assumption_in_headline",
                 "period_mismatch", "open_reading_as_fact", "alternative_cause_missing")      # issues.finding_kind CHECK
FORCED_BLOCKER = ("absence_claim_false", "assumption_in_headline")                         # RT-D5, 04 §13.4
FIX_ONLY = ("absence_claim_false", "option_missing")                                       # E2E I1
REC_CHECKS = ("follows_evidence", "strongest_chosen", "counter_evidence_considered", "options_neutral")
REC_KINDS = ("recommendation_unsupported", "recommendation_not_strongest", "counter_evidence_missing",
             "options_not_neutral", "option_missing")
REPLIES = ("evidence", "fix", "judgment")
JUDGE_OPTIONS = ("uphold", "uphold_with_caveat", "withdraw")                               # fixed order (04 §13.4)
STRENGTHS = ("strong", "moderate", "weak")
YES_NO = ("yes", "no")
MAX_ROUNDS = 3
MAX_TRIES = 3
NOT_A_PERSON = ("", "ai", "system", "code", "claude", "chatgpt", "analyst", "attack_story", "attack_claims")


def _now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


# ------------------------------------------------------------------ state
def _step(job):
    return job.state()["steps"].get("attack")


def _save_step(job, step):
    st = job.state()
    st["steps"]["attack"] = step
    job.save_state(st)


def issues(job):
    return job.load("attack/issues.json", [])


def _save_issues(job, rows):
    job.save("attack/issues.json", rows)


def _require(job):
    step = _step(job)
    if not step:
        raise GateError(["step 11 has not started"], "NOT_STARTED")
    if step["status"] == "escalated":
        raise GateError([f"step 11 is escalated to a person: {step.get('escalation')}"], "ESCALATED")
    if step["status"] == "passed":
        raise GateError(["step 11 has already passed"], "ALREADY_PASSED")
    return step


def start(job):
    """Open step 11: round 1, package built from the accepted analysis."""
    if _step(job):
        raise GateError(["step 11 has already started"], "ALREADY_STARTED")
    pkg = package.build(job, 1)
    _save_step(job, {"status": "attacking", "round": 1, "package_sha256": pkg["package_sha256"],
                     "efm_sha256": pkg["efm_sha256"], "submitted": {}, "tries": {}, "open_sets": [],
                     "started_at": _now()})
    raised = raise_code_issues(job, 1)
    return {"round": 1, "package_sha256": pkg["package_sha256"], "claims": len(pkg["claims"]),
            "recommendations": len(pkg["recommendations"]), "code_issues": raised}


def raise_code_issues(job, round_no):
    """Code's own attack (code_checks RC-1..RC-8) on the current claims: every problem not already in the ledger
    (same check, claim and text, still open or replied) becomes a blocking evidence issue raised by `code`."""
    rows = issues(job)
    live = {(i.get("check"), i["claim_id"], i["text"]) for i in rows
            if i["raised_by"] == "code" and i["status"] in ("open", "replied")}
    n = sum(1 for i in rows if i["raised_by"] == "code" and i["round"] == round_no)
    added = []
    for p in code_checks.run(job):
        if (p["check"], p["claim_id"], p["text"]) in live:
            continue
        n += 1
        row = {"id": f"ISS-{round_no}-K-{n}", "issue_id": f"K-{n}", "round": round_no, "raised_by": "code",
               "check": p["check"], "severity": p["severity"], "severity_raised_by_code": False, "kind": "evidence",
               "finding_kind": p["finding_kind"], "claim_id": p["claim_id"], "text": p["text"], "query_ids": [],
               "status": "open", "reply": None, "closed_by_code": False, "closed_by_user": None, "closed_at": None,
               "closed_note": None, "history": [{"at": _now(), "event": "raised", "by": "code", "check": p["check"]}]}
        rows.append(row)
        added.append(row["id"])
    _save_issues(job, rows)
    return added


def inputs(job, task):
    """What a task is served (route-logged). Attackers: the round's package only. Analyst reply: the package plus
    the issues waiting for a reply (never the attackers' basis or other notes)."""
    step = _require(job)
    pkg = package.load(job, step["round"])
    if task in ATTACKERS:
        job.audit("task_inputs", task=task, round=step["round"], slices=sorted(pkg))
        return package.attacker_view(pkg)
    if task == "analyst_reply":
        todo = [_public(i) | {"allowed_replies": allowed_replies(i)} for i in issues(job) if i["status"] == "open"]
        job.audit("task_inputs", task=task, round=step["round"], issues=len(todo))
        return {"claims_package": pkg, "issues_to_answer": todo, "judgment_options": list(JUDGE_OPTIONS),
                "output": "analyst_reply.v2"}
    raise GateError([f"unknown task {task}"], "UNKNOWN_TASK")


def allowed_replies(i) -> list[str]:
    """The reply kinds submit_reply accepts for this issue, served with it so the analyst does not learn them from a
    refusal (audit 2026-12-02). Same order of rules as submit_reply; `caveat` is never one (a person's
    uphold_with_caveat decides a caveat)."""
    if i.get("raised_by") == "code" or i.get("finding_kind") in FIX_ONLY:
        return ["fix"]
    if i.get("kind") == "judgment":
        return list(REPLIES)
    return ["evidence", "fix"]


def _public(i):
    return {k: i.get(k) for k in ("id", "round", "severity", "kind", "finding_kind", "claim_id", "text", "query_ids",
                                  "status", "raised_by")}


# ------------------------------------------------------------------ attack submissions
OWN_QUERIES = (" (cite only query_ids pg_verify returned to this task in this round; run the query again with your "
               "own pg_verify call, or leave query_ids empty)")


def _text_problems(text, model, where):
    if not isinstance(text, str) or not text.strip():
        return [f"{where}: text is empty"]
    return [f"{where}: {p}" for p in ph_check(text, model)]


def check_attack(job, task, sub, pkg, round_no):
    """All problems with an attack submission (empty list = accepted). Pure: changes nothing."""
    model = package.current_model(job)
    probs = []
    for key in ("issues", "absence_checks", "recommendation_checks", "k1_checks", "basis", "model_self_report",
                "canaries_seen"):
        if key not in sub:
            probs.append(f"missing field {key}")
    if task == "attack_claims" and "checks" not in sub:
        probs.append("missing field checks")
    if probs:
        return probs
    if sub.get("efm_sha256") != pkg["efm_sha256"]:
        probs.append("STALE_EFM: the submission is not on the package's locked model")
    if sub["canaries_seen"]:
        probs.append("SESSION_NOT_FRESH: this session has seen earlier Tivor work; use a fresh session")

    claim_ids = {c["claim_id"] for c in pkg["claims"]}
    rec_ids = {r["rec_id"] for r in pkg["recommendations"]}
    my_queries = verify.known(job, task, round_no)

    # issues (RT-T01: issue_id and finding_kind are required)
    seen = []
    for n, i in enumerate(sub["issues"], 1):
        w = f"issue {i.get('issue_id') or '#' + str(n)}"
        if i.get("issue_id") != f"I-{n}":
            probs.append(f"{w}: issue_id must be I-{n} (numbered from one in order)")
        if i.get("finding_kind") not in FINDING_KINDS:
            probs.append(f"{w}: finding_kind missing or not in the closed list")
        if i.get("severity") not in SEVERITIES:
            probs.append(f"{w}: severity must be one of {', '.join(SEVERITIES)}")
        if i.get("kind") not in KINDS:
            probs.append(f"{w}: kind must be evidence or judgment")
        if i.get("claim_id") not in claim_ids | rec_ids:
            probs.append(f"{w}: claim_id {i.get('claim_id')} is not a claim or recommendation in the package")
        if i.get("finding_kind") in REC_KINDS and i.get("claim_id") not in rec_ids:
            probs.append(f"{w}: a {i.get('finding_kind')} issue must name a rec_id")
        bad_q = [q for q in i.get("query_ids", []) if q not in my_queries]
        if bad_q:
            probs.append(f"{w}: query_ids not run by this task in this round: {', '.join(bad_q)}{OWN_QUERIES}")
        if task == "attack_claims" and i.get("kind") == "evidence" and not i.get("query_ids"):
            probs.append(f"{w}: an evidence issue from the claim checker must cite its pg_verify query_ids")
        probs += _text_problems(i.get("text"), model, w)
        seen.append(i)
    raised = {(i.get("claim_id"), i.get("finding_kind")) for i in seen}
    raised_on = {i.get("claim_id") for i in seen}
    ids = {i.get("issue_id") for i in seen}

    # claim checks (attack_claims): every claim checked with queries; unsupported -> an issue
    if task == "attack_claims":
        got = {c.get("claim_id"): c for c in sub["checks"]}
        for cid in sorted(claim_ids - set(got)):
            probs.append(f"claim {cid} has no check")
        for cid, c in got.items():
            if cid not in claim_ids:
                probs.append(f"check names unknown claim {cid}")
                continue
            if c.get("supported") not in YES_NO:
                probs.append(f"check {cid}: supported must be yes or no")
            if not c.get("query_ids"):
                probs.append(f"check {cid}: no pg_verify query_ids")
            bad_q = [q for q in c.get("query_ids", []) if q not in my_queries]
            if bad_q:
                probs.append(f"check {cid}: query_ids not run by this task in this round: {', '.join(bad_q)}"
                             f"{OWN_QUERIES}")
            if c.get("supported") == "no" and cid not in raised_on:
                probs.append(f"check {cid} says not supported but no issue names it")

    # absence checks: one per absence claim; must agree with code's reading of the files list and record schema
    need = {(a["claim_id"], a["ref"]) for a in pkg["absence_claims"]}
    got_abs = {(a.get("claim_id"), a.get("ref")): a for a in sub["absence_checks"]}
    for cid, ref in sorted(need - set(got_abs)):
        probs.append(f"absence claim {cid} ({ref}) has no absence check")
    for (cid, ref), a in got_abs.items():
        truth, note = package.absence_truth(job, ref or "")
        if truth is None:
            probs.append(f"absence check {cid}: {ref} is not an nr: or schema: reference")
            continue
        if a.get("true_per_files") not in YES_NO:
            probs.append(f"absence check {cid}: true_per_files must be yes or no")
        elif (a["true_per_files"] == "yes") != truth:
            probs.append(f"ABSENCE_CHECK_WRONG {cid} ({ref}): the files list says {'true' if truth else 'false'} ({note})")
        if a.get("true_per_files") == "no" and (cid, "absence_claim_false") not in raised:
            probs.append(f"absence check {cid} is false but no absence_claim_false issue names it")

    # recommendation checks: one per recommendation; any 'no' -> an issue on that rec_id
    got_rec = {r.get("rec_id"): r for r in sub["recommendation_checks"]}
    for rid in sorted(rec_ids - set(got_rec)):
        probs.append(f"recommendation {rid} has no recommendation check")
    for rid, r in got_rec.items():
        if rid not in rec_ids:
            probs.append(f"recommendation check names unknown {rid}")
            continue
        vals = [r.get(k) for k in REC_CHECKS]
        if any(v not in YES_NO for v in vals):
            probs.append(f"recommendation check {rid}: {', '.join(REC_CHECKS)} must each be yes or no")
        if "no" in vals and rid not in raised_on:
            probs.append(f"recommendation check {rid} has a 'no' but no issue names {rid}")
        bad_q = [q for q in r.get("query_ids", []) if q not in my_queries]
        if bad_q:
            probs.append(f"recommendation check {rid}: query_ids not run by this task: {', '.join(bad_q)}{OWN_QUERIES}")

    # K-1: all 12 patterns, each answered once (RT-D1)
    got_k1 = [x.get("pattern") for x in sub["k1_checks"]]
    for pid in k1.IDS:
        if got_k1.count(pid) != 1:
            probs.append(f"K-1 pattern {pid} must be answered exactly once")
    for x in sub["k1_checks"]:
        if x.get("pattern") not in k1.IDS:
            probs.append(f"unknown K-1 pattern {x.get('pattern')}")
        if x.get("result") not in k1.RESULTS:
            probs.append(f"K-1 {x.get('pattern')}: result must be one of {', '.join(k1.RESULTS)}")
        if x.get("result") == "issue" and (not x.get("issue_ids") or not set(x["issue_ids"]) <= ids):
            probs.append(f"K-1 {x.get('pattern')}: an 'issue' result must name issue_ids raised in this submission")

    # round 2 onward: confirm every replied evidence issue in the package (triggers code's re-check)
    if round_no > 1:
        want = {i["id"] for i in pkg["open_issues"] if i["status"] == "replied" and i["kind"] == "evidence"}
        got_c = {c.get("issue_id"): c for c in sub.get("confirmations", [])}
        for iid in sorted(want - set(got_c)):
            probs.append(f"replied issue {iid} has no confirmation (fixed: yes|no)")
        for iid, c in got_c.items():
            if iid not in want:
                probs.append(f"confirmation names {iid}, which is not a replied evidence issue in the package")
            elif c.get("fixed") not in YES_NO:
                probs.append(f"confirmation {iid}: fixed must be yes or no")
    return probs


def submit_attack(job, task, sub):
    """pg_submit_attack. Accepts or refuses (GateError); accepted issues go into the ledger as `open`."""
    if task not in ATTACKERS:
        raise GateError([f"{task} is not an attacker task"], "UNKNOWN_TASK")
    step = _require(job)
    rnd = step["round"]
    if task in step["submitted"]:
        raise GateError([f"{task} already submitted for round {rnd}"], "ALREADY_SUBMITTED")
    pkg = package.load(job, rnd)
    key = f"{task}@{rnd}"
    step["tries"][key] = step["tries"].get(key, 0) + 1
    _save_step(job, step)
    if step["tries"][key] > MAX_TRIES:
        _escalate(job, f"{task} failed its submission checks {MAX_TRIES} times in round {rnd}")
        raise GateError([f"more than {MAX_TRIES} tries: escalated to the person"], "ESCALATED")
    probs = check_attack(job, task, sub, pkg, rnd)
    if probs:
        code = "STALE_EFM" if any(p.startswith("STALE_EFM") for p in probs) else (
            "SESSION_NOT_FRESH" if any(p.startswith("SESSION_NOT_FRESH") for p in probs) else "BAD_SHAPE")
        raise GateError(probs, code)

    job.save(f"attack/round-{rnd}/{task}.json", sub)
    rows = issues(job)
    tag = "S" if task == "attack_story" else "C"
    added = []
    for i in sub["issues"]:
        sev = i["severity"]
        raised = i["finding_kind"] in FORCED_BLOCKER and sev != "blocker"
        row = {"id": f"ISS-{rnd}-{tag}-{i['issue_id'][2:]}", "issue_id": i["issue_id"], "round": rnd,
               "raised_by": task, "severity": "blocker" if raised else sev, "severity_raised_by_code": raised,
               "kind": i["kind"], "finding_kind": i["finding_kind"], "claim_id": i["claim_id"], "text": i["text"],
               "query_ids": list(i.get("query_ids", [])), "status": "open", "reply": None,
               "closed_by_code": False, "closed_by_user": None, "closed_at": None, "closed_note": None,
               "history": [{"at": _now(), "event": "raised", "by": task}]}
        rows.append(row)
        added.append(row["id"])
    _save_issues(job, rows)
    step = _step(job)
    step["submitted"][task] = {"at": _now(), "issues": added, "confirmations": sub.get("confirmations", [])}
    if all(t in step["submitted"] for t in ATTACKERS):
        _settle(job, step)
        step["status"] = "replying" if any(i["status"] == "open" for i in issues(job)) else "attacked"
    _save_step(job, step)
    return {"status": "accepted", "round": rnd, "issues": added}


# ------------------------------------------------------------------ settling a round (code re-checks)
def _settle(job, step):
    """Both attackers of a round > 1 are in: for every replied evidence issue, both said fixed -> code re-check;
    any 'no' -> reopened. Judgment issues wait for a person; nothing here closes them."""
    if step["round"] == 1:
        return
    conf = {}
    for t in ATTACKERS:
        for c in step["submitted"][t]["confirmations"]:
            conf.setdefault(c["issue_id"], []).append(c["fixed"])
    rows = issues(job)
    for i in rows:
        if i["id"] not in conf or i["status"] != "replied":
            continue
        if all(v == "yes" for v in conf[i["id"]]):
            ok, note = recheck(job, i)
            if ok:
                _close(i, "fixed_verified", note)
            else:
                _reopen(i, f"code re-check failed: {note}")
        else:
            _reopen(i, "an attacker found it not fixed")
    _save_issues(job, rows)


def _close(i, status, note, by_user=None):
    assert status in ("fixed_verified", "caveat_printed", "judged")
    if status == "judged":
        assert by_user, "a judged issue needs a named person"
    else:
        i["closed_by_code"] = True
    i.update({"status": status, "closed_by_user": by_user, "closed_at": _now(), "closed_note": note})
    i["history"].append({"at": i["closed_at"], "event": status, "by": by_user or "code", "note": note})


def _reopen(i, note):
    i["status"] = "open"
    i["history"].append({"at": _now(), "event": "reopened", "by": "code", "note": note})


def recheck(job, i):
    """Code's own re-check of a replied evidence issue. Returns (ok, note)."""
    reply = i.get("reply") or {}
    model = package.current_model(job)
    if i["raised_by"] == "code":
        left = [p for p in code_checks.run(job, model) if p["check"] == i.get("check") and p["claim_id"] == i["claim_id"]]
        return (not left), ("; ".join(p["text"] for p in left) or f"{i.get('check')} passes on the revised block")
    if reply.get("reply") == "evidence":
        qs = reply.get("query_ids", [])
        if not qs:
            return False, "no query_ids to re-run"
        bad = [q for q in qs if not verify.replay(job, q)]
        if bad:
            return False, f"queries did not reproduce on the current locked model: {', '.join(bad)}"
        refs = reply.get("evidence_refs", [])
        unresolved = [r for r in refs if r.startswith(package.FIGURE_KINDS) and model.resolve(r)[0] is None]
        if unresolved:
            return False, f"evidence does not resolve: {', '.join(unresolved)}"
        return True, f"re-ran {', '.join(qs)}: same rows on the current locked model"
    if reply.get("reply") == "fix":
        rf, rr = reply.get("revised_finding"), reply.get("revised_recommendation")
        if rf:
            probs = ph_check(rf.get("claim_template_with_placeholders", ""), model)
            probs += [f"cite {c} does not resolve" for c in rf.get("cites", [])
                      if c.startswith(package.FIGURE_KINDS) and model.resolve(c)[0] is None]
            if i["finding_kind"] == "absence_claim_false":
                for c in rf.get("cites", []) + [x.get("separating_ref", "") for x in rf.get("causes", [])]:
                    truth, note = package.absence_truth(job, c)
                    if truth is False:
                        probs.append(f"absence {c} is still false: {note}")
            if probs:
                return False, "; ".join(probs)
        if i["finding_kind"] == "option_missing":
            before = _original_rec(job, i["claim_id"])
            if not rr or len(rr.get("options", [])) <= len((before or {}).get("options", [])):
                return False, "the revised recommendation adds no option"
        return True, "revised block passes the code checks"
    return False, f"a {reply.get('reply')} reply is not closed by code"


def _original_rec(job, rec_id):
    acc = package.accepted_analysis(job)
    return next((r for r in acc["submission"].get("recommendations", []) if r["rec_id"] == rec_id), None)


# ------------------------------------------------------------------ analyst reply
def _effects(pkg, claim_id):
    """Code-computed effect of each judgment option: which claims, recommendations and storyline places change."""
    recs = [r["rec_id"] for r in pkg["recommendations"] if claim_id in r.get("finding_ids", []) or r["rec_id"] == claim_id]
    story = claim_id in pkg.get("storyline", [])
    return {"uphold": {"changes": []},
            "uphold_with_caveat": {"changes": [f"caveat printed with {claim_id}"] + [f"caveat printed with {r}" for r in recs]},
            "withdraw": {"changes": [f"{claim_id} removed"] + [f"{r} loses this finding" for r in recs]
                         + (["storyline loses this step"] if story else [])}}


def submit_reply(job, sub):
    """pg_submit_reply (analyst_reply, P-09 respond mode). Moves answered issues from open to replied."""
    step = _require(job)
    for key in ("replies", "model_self_report", "canaries_seen"):
        if key not in sub:
            raise GateError([f"missing field {key}"], "BAD_SHAPE")
    if sub["canaries_seen"]:
        raise GateError(["this session has seen earlier Tivor work; use a fresh session"], "SESSION_NOT_FRESH")
    model = package.current_model(job)
    pkg = package.load(job, step["round"])
    rows = issues(job)
    by_id = {i["id"]: i for i in rows}
    analyst_q = verify.known(job, "analyst_reply", step["round"])
    probs, ok = [], []
    for r in sub["replies"]:
        iid = r.get("issue_id")
        i = by_id.get(iid)
        w = f"reply to {iid}"
        if i is None:
            probs.append(f"{w}: unknown issue id (use the stored id, e.g. ISS-1-C-1)")
            continue
        if i["status"] != "open":
            probs.append(f"{w}: the issue is {i['status']}, not open")
            continue
        kind = r.get("reply")
        if kind not in REPLIES:
            probs.append(f"{w}: reply must be evidence, fix or judgment")
            continue
        if i["raised_by"] == "code" and kind != "fix":
            probs.append(f"{w}: a problem found by code's own checks is closed only by a fix that passes them")
            continue
        if i["finding_kind"] in FIX_ONLY and kind != "fix":
            probs.append(f"{w}: a {i['finding_kind']} issue can be closed only by a fix reply")
            continue
        if kind == "judgment" and i["kind"] != "judgment":
            probs.append(f"{w}: an evidence issue needs evidence or a fix, not a judgment")
            continue
        if kind == "evidence":
            if not r.get("query_ids"):
                probs.append(f"{w}: evidence replies cite pg_verify query_ids")
            bad = [q for q in r.get("query_ids", []) if q not in analyst_q]
            if bad:
                probs.append(f"{w}: query_ids not run by analyst_reply this round: {', '.join(bad)}")
            probs += _text_problems(r.get("text"), model, w)
        if kind == "fix":
            rf, rr = r.get("revised_finding"), r.get("revised_recommendation")
            if not rf and not rr:
                probs.append(f"{w}: a fix carries revised_finding or revised_recommendation")
            if rf:
                if rf.get("finding_id") != i["claim_id"]:
                    probs.append(f"{w}: revised_finding must keep finding_id {i['claim_id']}")
                probs += [f"{w}: {p}" for p in ph_check(rf.get("claim_template_with_placeholders", ""), model)]
            if rr:
                if rr.get("rec_id") != i["claim_id"]:
                    probs.append(f"{w}: revised_recommendation must keep rec_id {i['claim_id']}")
                for o in rr.get("options", []):
                    probs += _text_problems(o.get("label"), model, f"{w} option {o.get('option_key')}")
            if i["finding_kind"] == "option_missing":
                before = _original_rec(job, i["claim_id"])
                if not rr or len(rr.get("options", [])) <= len((before or {}).get("options", [])):
                    probs.append(f"{w}: an option_missing fix must add the missing option")
        if kind == "judgment":
            rec = r.get("recommendation") or {}
            if rec.get("recommended_option_key") not in JUDGE_OPTIONS:
                probs.append(f"{w}: recommended_option_key must be one of {', '.join(JUDGE_OPTIONS)}")
            if rec.get("strength") not in STRENGTHS:
                probs.append(f"{w}: strength must be strong, moderate or weak")
            for f in ("reasoning_tpl", "counter_evidence_tpl", "would_change_if_tpl"):
                probs += _text_problems(rec.get(f), model, f"{w} {f}")
            evid = rec.get("evidence") or []
            if not evid:
                probs.append(f"{w}: the recommendation needs evidence")
            for e in evid:
                ref = e.get("ref", "")
                if ref.startswith(package.FIGURE_KINDS) and model.resolve(ref)[0] is None:
                    probs.append(f"{w}: evidence {ref} does not resolve")
        ok.append((i, r))
    if probs:
        raise GateError(probs, "BAD_SHAPE")

    rev = package.revisions(job)
    for i, r in ok:
        stored = dict(r)
        if r["reply"] == "judgment":
            stored["options"] = list(JUDGE_OPTIONS)
            stored["effects"] = _effects(pkg, i["claim_id"])
        if r["reply"] == "fix":
            if r.get("revised_finding"):
                rev["findings"][i["claim_id"]] = r["revised_finding"]
            if r.get("revised_recommendation"):
                rev["recommendations"][i["claim_id"]] = r["revised_recommendation"]
        i["reply"] = stored
        i["status"] = "replied"
        i["history"].append({"at": _now(), "event": "replied", "by": "analyst_reply", "reply": r["reply"]})
    job.save("attack/revisions.json", rev)
    # problems code found are re-checked by code at once: no attacker is needed to settle a deterministic check
    for i, _ in ok:
        if i["raised_by"] == "code":
            fixed, note = recheck(job, i)
            _close(i, "fixed_verified", note) if fixed else _reopen(i, f"code re-check failed: {note}")
    _save_issues(job, rows)
    return {"status": "accepted", "replied": [i["id"] for i, _ in ok],
            "closed_by_code": [i["id"] for i, _ in ok if i["status"] == "fixed_verified"]}


# ------------------------------------------------------------------ person decisions
def judge(job, issue_id, decision, by, reason):
    """pg_issue_judge (web "Judgment calls"): a named person decides a judgment issue, with a written reason.
    Choosing other than the recommendation is allowed; the reason is required either way and prints in the QA log."""
    _require(job)
    if (by or "").strip().lower() in NOT_A_PERSON:
        raise GateError(["a judgment is made by a named person, never by an AI or code"], "NOT_A_PERSON")
    if not (reason or "").strip():
        raise GateError(["a written reason is required"], "REASON_REQUIRED")
    if decision not in JUDGE_OPTIONS:
        raise GateError([f"decision must be one of {', '.join(JUDGE_OPTIONS)}"], "BAD_SHAPE")
    rows = issues(job)
    i = next((x for x in rows if x["id"] == issue_id), None)
    if i is None:
        raise GateError([f"unknown issue {issue_id}"], "UNKNOWN_ISSUE")
    if i["kind"] != "judgment":
        raise GateError(["evidence issues are closed by code re-checks, not by a person"], "NOT_JUDGMENT")
    if i["status"] != "replied":
        raise GateError(["the analyst's judgment recommendation is not in yet"], "NOT_READY")
    # The analyst may answer a judgment issue with evidence or a fix instead of a recommendation (allowed_replies;
    # option_missing is fix-only). No AI closes it then, so the person decides without a recommendation: nothing to
    # differ from, the reply itself is the material shown. J-2026-41D95A (2026-12-03): 16 such issues were judged on
    # the web after round 3 and could not be carried into the ledger, leaving step 11 waiting forever.
    rec = (i.get("reply") or {}).get("recommendation") or {}
    recommended = rec.get("recommended_option_key") if (i.get("reply") or {}).get("reply") == "judgment" else None
    _close(i, "judged", f"{decision}: {reason}", by_user=by)
    i["decision"] = {"option": decision, "recommended": recommended,
                     "differs": recommended is not None and decision != recommended, "reason": reason, "by": by}
    _save_issues(job, rows)
    st = job.state()
    items = st.setdefault("signoff_items", [])
    if recommended is None:
        items.append({"kind": "decided_without_recommendation", "issue_id": issue_id,
                      "text": f"{by} chose {decision} (the analyst answered with "
                              f"{(i.get('reply') or {}).get('reply')}, no recommendation): {reason}", "open": False})
    elif decision != recommended:
        items.append({"kind": "decision_differs", "issue_id": issue_id, "text": f"{by} chose {decision}, "
                      f"we recommended {recommended}: {reason}", "open": False})
    if decision == "uphold_with_caveat":
        items.append({"kind": "caveat_required", "issue_id": issue_id, "claim_id": i["claim_id"], "open": True})
    job.save_state(st)
    if decision == "withdraw":
        rev = package.revisions(job)
        acc = package.accepted_analysis(job)
        f = next((x for x in acc["submission"]["findings"] if x["finding_id"] == i["claim_id"]), None)
        if f is not None:
            rev["findings"][i["claim_id"]] = dict(rev["findings"].get(i["claim_id"], f), withdrawn=True)
            job.save("attack/revisions.json", rev)
    return {"issue": issue_id, "status": "judged", "decision": decision}


# A person kept a finding "with a printed caveat" but the analyst answered the issue with a fix or evidence, so no
# caveat text was ever written. Code prints this fixed line (no figures, plain words) so the decision is carried out
# and checked, rather than lost. J-2026-41D95A (2026-12-03): 11 issues judged this way after round 3.
FIXED_CAVEAT = ("Read this point with care: our independent review questioned it, and it was revised before it "
                "was kept.")


def caveat_tpl(i) -> str:
    """The caveat text (placeholders allowed) a judged-with-caveat issue must print: the analyst's caveat reply,
    else the fixed line."""
    tpl = (i.get("reply") or {}).get("caveat_tpl") or ""
    if not tpl and (i.get("decision") or {}).get("option") == "uphold_with_caveat":
        return FIXED_CAVEAT
    return tpl


def confirm_caveats(job, rendered_text):
    """Run by steps 12/13 on the rendered playbook: every judged-with-caveat issue must have its caveat (the
    caveat text from the analyst's reply, rendered) in the text. Returns the issue ids still missing their caveat."""
    model = package.current_model(job)
    missing = []
    rows = issues(job)
    for i in rows:
        dec = i.get("decision") or {}
        if dec.get("option") != "uphold_with_caveat":
            continue
        cav = render(caveat_tpl(i), model)
        if cav and cav in (rendered_text or ""):
            i["caveat_printed_at"] = _now()
        else:
            missing.append(i["id"])
    _save_issues(job, rows)
    return missing


# ------------------------------------------------------------------ rounds and gate
def _blocking_open(rows):
    return sorted(i["id"] for i in rows if i["severity"] in BLOCKING and i["status"] in ("open", "replied")
                  and i["kind"] == "evidence")


def _escalate(job, why):
    step = _step(job)
    step["status"] = "escalated"
    step["escalation"] = why
    _save_step(job, step)
    st = job.state()
    st.setdefault("signoff_items", []).append({"kind": "escalation", "step": 11, "text": why, "open": True})
    job.save_state(st)


def next_round(job):
    """Start the next attack round after the analyst replied: fresh tasks, rebuilt package with the open issues."""
    step = _require(job)
    if not all(t in step["submitted"] for t in ATTACKERS):
        raise GateError(["both attackers must submit before the next round"], "NOT_READY")
    rows = issues(job)
    if gate(job)["passed"]:
        raise GateError(["gate G11 passes: no next round is needed"], "NOT_NEEDED")
    open_set = _blocking_open(rows)
    if not open_set:
        raise GateError(["no blocking evidence issue is left: the remaining judgment calls wait for a person"],
                        "NOT_NEEDED")
    if any(i["status"] == "open" and i["severity"] in BLOCKING for i in rows):
        raise GateError(["the analyst has not replied to every open blocking issue"], "NOT_READY")
    if step["open_sets"] and step["open_sets"][-1] == open_set:
        _escalate(job, "the same blocking issues are open twice: " + ", ".join(open_set))
        raise GateError(["same open set twice: escalated to the person"], "ESCALATED")
    if step["round"] >= MAX_ROUNDS:
        _escalate(job, f"blocking issues still open after round {MAX_ROUNDS}: " + ", ".join(open_set))
        raise GateError([f"no round after {MAX_ROUNDS}: escalated to the person"], "ESCALATED")
    nxt = step["round"] + 1
    carried = [_public(i) | {"reply": _render_reply(job, i)} for i in rows
               if i["status"] in ("open", "replied") and i["severity"] in BLOCKING]
    pkg = package.build(job, nxt, open_issues=carried)
    raise_code_issues(job, nxt)
    step.update({"round": nxt, "status": "attacking", "submitted": {}, "package_sha256": pkg["package_sha256"],
                 "efm_sha256": pkg["efm_sha256"]})
    step["open_sets"].append(open_set)
    _save_step(job, step)
    return {"round": nxt, "package_sha256": pkg["package_sha256"], "open_issues": [i["id"] for i in carried]}


def _render_reply(job, i):
    """The analyst's reply as the next attackers see it: kind, cited queries, revised blocks rendered by code."""
    r = i.get("reply") or {}
    if not r:
        return None
    model = package.current_model(job)
    aliases = job.aliases() if hasattr(job, "aliases") else {}      # the job's stored aliases (D155)
    out = {"reply": r.get("reply"), "query_ids": r.get("query_ids", []),
           "text_rendered": render(r.get("text", ""), model, mode="ai", aliases=aliases)}
    if r.get("revised_finding"):
        out["revised_finding_rendered"] = render(r["revised_finding"].get("claim_template_with_placeholders", ""),
                                                 model, mode="ai", aliases=aliases)
    if r.get("revised_recommendation"):
        out["revised_recommendation_options"] = [render(o.get("label", ""), model, mode="ai", aliases=aliases)
                                                 for o in r["revised_recommendation"].get("options", [])]
    return out


def gate(job):
    """Gate G11. Passes when no BLOCKER/MAJOR issue is open or replied, every judgment issue is judged, both
    attackers of the latest round submitted (recommendation checks and all 12 K-1 rows are enforced on submit), and
    the latest package is on the current locked model."""
    step = _step(job)
    if not step:
        return {"passed": False, "problems": ["step 11 has not started"]}
    rows = issues(job)
    probs = []
    if step["status"] == "escalated":
        probs.append(f"escalated to a person: {step.get('escalation')}")
    missing = [t for t in ATTACKERS if t not in step["submitted"]]
    if missing:
        probs.append(f"round {step['round']}: waiting for {', '.join(missing)}")
    for i in rows:
        if i["severity"] in BLOCKING and i["status"] in ("open", "replied"):
            probs.append(f"{i['id']} ({i['severity']}, {i['finding_kind']}) is {i['status']}")
    model = package.current_model(job)
    if step["efm_sha256"] != model.efm["efm_sha256"]:
        probs.append("the locked model changed since the package was built: re-run step 11")
    if not probs:                                     # belt and braces: code's checks on the claims as they now stand
        probs += [f"code check {p['check']} on {p['claim_id']}: {p['text']}" for p in code_checks.run(job, model)]
    passed = not probs
    if passed and step["status"] != "passed":
        step["status"] = "passed"
        step["passed_at"] = _now()
        _save_step(job, step)
    counts = {s: sum(1 for i in rows if i["status"] == s) for s in
              ("open", "replied", "fixed_verified", "caveat_printed", "judged")}
    minors = sum(1 for i in rows if i["severity"] == "minor")
    return {"passed": passed, "problems": probs, "round": step["round"], "counts": counts, "minor_logged": minors}
