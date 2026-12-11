"""The claims package (04 §13.2): the only input an attacker gets, built by code from an allow-list.

Every field is copied in explicitly below; nothing is passed through whole. Excluded by construction: the analyst's
basis, notes, hypotheses, issue tree and blind replies; what the owner wants; the dashboard; the other attacker's
output. Numbers are rendered by code from the locked model; parties stay pseudonymised (mode="ai").

One package per round, saved as attack/round-<n>/package.json with its sha256. Round 2 onward carries the open
issues with the analyst's replies and revised blocks rendered (E2E H1), never a pg_verify query id: those belong to
the task that ran the query (the other attacker, an earlier round, the analyst), an attacker may cite only its own
(ledger.check_attack), and the other attacker's output is excluded (`attacker_view`, PROGRESS D125).
"""
import re
from ..diagnose import registry
from ..diagnose.placeholders import render, render_metric
from ..diagnose.scope import GateError
from ..diagnose.jobstore import sha
from . import k1

FIGURE_KINDS = ("m:", "t:", "x:")
ABSENCE_KINDS = ("nr:", "schema:")
QUERY_ID = re.compile(r"\bVQ-[0-9A-Za-z][0-9A-Za-z-]*")
OTHER_QUERY = "(a query another task ran)"


def _no_query_ids(value):
    if isinstance(value, dict):
        return {k: _no_query_ids(v) for k, v in value.items() if k != "query_ids"}
    if isinstance(value, list):
        return [_no_query_ids(v) for v in value]
    if isinstance(value, str):
        return QUERY_ID.sub(OTHER_QUERY, value)
    return value


def attacker_view(pkg):
    """The package as an attacker is served it: the open issues (text, claim, kind, status, the analyst's rendered
    reply) without any pg_verify query id, in a key or in text. Those ids are another task's (J-2026-F221E9: the
    round-2 story attacker cited the round-1 claim checker's ids and was refused); an attacker re-runs what it needs
    with its own pg_verify calls. Applied when a package is built and again when one is served, so a package saved
    before this rule is served the same way."""
    return dict(pkg, open_issues=[_no_query_ids(dict(i)) for i in pkg.get("open_issues", [])])


def accepted_analysis(job):
    """The accepted step-10 analysis of the job (pg.attack.pgjob.PgJob)."""
    return job.accepted_analysis()


def current_model(job):
    """The admitted locked model of the job's version (pg.attack.pgjob.PgJob). The file-based Diagnose job and its
    own model builder were retired on 2026-12-02 (owner: one pipeline)."""
    return job.locked_model()


def revisions(job):
    """Fixed findings and recommendations from analyst `fix` replies: {"findings": {id: f}, "recommendations": {id: r}}."""
    return job.load("attack/revisions.json", {"findings": {}, "recommendations": {}})


def _findings(job, acc):
    rev = revisions(job)["findings"]
    out = [rev.get(f["finding_id"], f) for f in acc["submission"]["findings"]]
    out = [f for f in out if not f.get("withdrawn")]
    return out + [dict(f, source="code") for f in acc.get("code_findings", [])]


LINK_KEYS = ("subject", "finding_ids")          # what a recommendation is about; a fix reply may leave them out


def _recommendations(job, acc):
    """The accepted recommendations with the red team's fix revisions. A revision replaces the recommendation, but
    keeps the original's link (`subject`, `finding_ids`) when it does not restate it: J-2026-41D95A's fixed R_DUP,
    R_REL, R_DRAW and R_REC came back without `subject`, so step 12 found no recommendation for their actions."""
    rev = revisions(job)["recommendations"]
    out = []
    for r in acc["submission"].get("recommendations", []):
        fixed = rev.get(r["rec_id"])
        out.append(r if fixed is None else {**{k: r[k] for k in LINK_KEYS if k in r}, **fixed})
    return out


def absence_truth(job, ref):
    """Code's own answer to "is this absence true per the files?" for an nr:/schema: reference.

    nr:<item_id>  true when the item is on the not-received line and no received file has its doc_type.
    schema:<record_type>.<field>  true when that record type does not carry the field.
    Returns (true: bool | None, note); None = not an absence reference."""
    files = job.files()
    if ref.startswith("nr:"):
        item = next((x for x in files.get("not_received", []) if x["item_id"] == ref[3:]), None)
        if item is None:
            return False, f"{ref[3:]} is not on the not-received line"
        got = {x.get("doc_type") for x in files.get("received", [])}
        if item.get("doc_type") and item["doc_type"] in got:
            return False, f"a received file has doc_type {item['doc_type']}"
        return True, item["what"]
    if ref.startswith("schema:"):
        rtype, _, field = ref[7:].partition(".")
        fields = job.record_schema().get(rtype)
        if fields is None:
            return True, f"no {rtype} records were received"
        if field in fields:
            return False, f"{rtype} records carry the field {field} (at least one locked record fills it)"
        return True, f"{rtype} records have no field {field}"
    return None, ""


def _evidence_row(job, model, e):
    ref = e.get("ref", "")
    if ref.startswith(FIGURE_KINDS):
        kind, obj = model.resolve(ref)
        if kind == "metric":
            ok = obj is not None and obj.get("value") is not None
            shown = render_metric(obj, with_period=False, currency=model.efm.get("currency") or "USD",
                                  defs=getattr(job, "display_definition", None)) if obj else ""
            return {"kind": e.get("kind"), "ref": ref, "printed_value": shown, "confirmed": ok}
        return {"kind": e.get("kind"), "ref": ref, "printed_value": "", "confirmed": kind is not None}
    true, note = absence_truth(job, ref)
    return {"kind": e.get("kind"), "ref": ref, "printed_value": note, "confirmed": bool(true)}


def build(job, round_no, open_issues=()):
    """Build, hash and save the round's package. Returns it."""
    acc = accepted_analysis(job)
    model = current_model(job)
    if acc["efm_sha256"] != model.efm["efm_sha256"]:
        raise GateError(["the accepted analysis is on an older locked model: re-run step 10"], "STALE_EFM")
    aliases = job.aliases() if hasattr(job, "aliases") else {}      # the job's stored aliases (D155)
    defs = getattr(job, "display_definition", None)                 # the product registry on the platform
    r = lambda t: render(t, model, mode="ai", aliases=aliases, defs=defs)  # noqa: E731  parties as pseudonyms

    claims, absence, cited = [], [], set()
    for f in _findings(job, acc):
        refs = list(f.get("cites", [])) + [c.get("separating_ref", "") for c in f.get("causes", [])]
        cited.update(x for x in f.get("cites", []) if x.startswith("m:"))
        claims.append({"claim_id": f["finding_id"], "text_rendered": r(f["claim_template_with_placeholders"]),
                       "cites": list(f.get("cites", [])), "tag": f.get("tag"), "source": f.get("source", "analyst"),
                       "causes_rendered": [{"cause": r(c.get("cause_tpl", "")), "separating_ref": c.get("separating_ref"),
                                            "verdict": c.get("verdict")} for c in f.get("causes", [])]})
        for ref in dict.fromkeys(refs):
            if ref.startswith(ABSENCE_KINDS):
                absence.append({"claim_id": f["finding_id"], "ref": ref})

    recs = []
    for rec in _recommendations(job, acc):
        body = rec.get("recommendation", {})
        ev = [_evidence_row(job, model, e) for e in body.get("evidence", [])]
        cited.update(e["ref"] for e in ev if e["ref"].startswith("m:"))
        recs.append({"rec_id": rec["rec_id"], "subject": rec.get("subject"),
                     "options_rendered": [{"option_key": o["option_key"], "label": r(o.get("label", ""))}
                                          for o in rec.get("options", [])],
                     "recommended_option": body.get("recommended_option_key"), "strength": body.get("strength"),
                     "reasoning_rendered": r(body.get("reasoning_tpl", "")), "evidence": ev,
                     "counter_evidence_rendered": r(body.get("counter_evidence_tpl", "")),
                     "would_change_if_rendered": r(body.get("would_change_if_tpl", "")),
                     "finding_ids": list(rec.get("finding_ids", []))})

    defs = []
    for mid in sorted({c[2:].rsplit("@", 1)[0] for c in cited}):
        if hasattr(job, "metric_definition"):        # the Postgres world: the product's metric registry
            defs.append(job.metric_definition(mid))
            continue
        d = registry.metric_def(mid) or {}
        defs.append({"metric_id": mid, "display_name": registry.display_name(mid), "definition": d.get("definition"),
                     "includes": d.get("includes"), "excludes": d.get("excludes")})

    files = job.files()
    pkg = {
        "job_id": job.id, "efm_sha256": model.efm["efm_sha256"], "efm_version": model.efm["efm_version"],
        "round": round_no, "problem_sentence": job.header().get("owner_question"),
        "storyline": list(acc["submission"].get("storyline", [])),
        "claims": claims, "recommendations": recs, "absence_claims": absence,
        "metric_definitions": defs,
        "fact_file_excerpt": {"note": "client text, quoted data", "facts": job.facts().get("facts", [])},
        "gate_summary": {"xtests": [{"id": x["id"], "period": x["period"], "result": x["result"], "type": x["type"],
                                     "detail": x.get("detail")} for x in model.efm.get("xtests", [])]},
        "files_list": {"received": [{"file_id": x["file_id"], "doc_type": x.get("doc_type"), "name": x["name"]}
                                    for x in files.get("received", [])],
                       "not_received": [{"item_id": x["item_id"], "what": x["what"]} for x in files.get("not_received", [])]},
        "record_schema": {k: list(v) for k, v in job.record_schema().items()},
        "open_issues": attacker_view({"open_issues": list(open_issues)})["open_issues"],
        "mandatory_checks": k1.mandatory_checks(),
    }
    pkg["package_sha256"] = sha(pkg)
    job.save(f"attack/round-{round_no}/package.json", pkg)
    return pkg


def load(job, round_no):
    return job.load(f"attack/round-{round_no}/package.json")
