"""pg_verify (03 tool; 04 step 10): the only way an AI task reads a figure. Every call is logged on the route log.

The AI gets ids, display names, statuses, formatted values and definitions (04 §10.4 rule 6); it never receives a
desired conclusion (X-18) and never types a number: it cites the figure id.
Record queries use typed filters, return at most 20 rows, and pseudonymise party names (CLAUDE.md §9.2 item 77).
"""
from . import registry
from .placeholders import pseudonym, render_metric

TAG_WORDS = {"V": "verified", "D": "derived", "A": "assumption", "N": "not measurable"}
MAX_ROWS = 20


def public_parties(job):
    """Parties an AI task may see by role instead of a pseudonym (processors, lenders, the owner): the job's fact file
    `public_parties` list, [{"party_key", "label"}]. Every other party is pseudonymised."""
    return {p["party_key"]: p["label"] for p in job.facts().get("public_parties", [])}


def party_label(pk, public):
    return public.get(pk) or pseudonym(pk)


def _cur(model):
    return model.efm.get("currency") or "USD"


def figure(job, model, fid, who="analyst"):
    job.audit("pg_verify", who=who, figure=fid, efm_version=model.efm["efm_version"])
    kind, obj = model.resolve(fid)
    if kind is None:
        return {"figure_id": fid, "error": obj}
    if kind == "metric":
        mid, pid = fid[2:].rsplit("@", 1)
        d = registry.metric_def(mid)
        per = model.periods[pid]
        return {"figure_id": fid, "display_name": registry.display_name(mid), "period": pid, "period_label": per["label"],
                "partial_period": per["partial"], "value_display": render_metric(obj, with_period=False, currency=_cur(model)),
                "tag": obj["tag"], "status": TAG_WORDS[obj["tag"]], "not_measurable_reason": obj["reason"],
                "caveats": obj["caveats"], "definition": d["definition"], "polarity": d.get("polarity"),
                "efm_version": model.efm["efm_version"]}
    if kind == "table":
        rows = []
        for r in obj:
            m = model.get(r["figure"][2:].rsplit("@", 1)[0], r["figure"].rsplit("@", 1)[1])
            row = {k: v for k, v in r.items() if k not in ("value",)}
            row["value_display"] = render_metric(m, with_period=False, currency=_cur(model))
            if r.get("share_of_operating_spend") is not None:
                from .core.format import fmt
                row["share_display"] = fmt(r["share_of_operating_spend"], "pct", currency=_cur(model))
                del row["share_of_operating_spend"]
            rows.append(row)
        return {"figure_id": fid, "rows": rows, "efm_version": model.efm["efm_version"]}
    if kind == "xtest":
        return {"figure_id": fid, "id": obj["id"], "period": obj["period"], "result": obj["result"], "type": obj["type"],
                "caveat": obj.get("caveat")}
    return {"figure_id": fid, "error": "unsupported"}


def catalogue(model):
    """The metric catalogue (fact sheet header): ids, names, definitions, type, polarity. No values."""
    out, absent = [], []
    measured, reason = set(), {}
    for m in model.efm["metrics"]:
        for key in {m["id"], m["id"].split("[", 1)[0]}:
            if m["tag"] != "N":
                measured.add(key)
            else:
                reason.setdefault(key, m.get("reason"))
    for mid in registry.metric_ids():
        if mid not in measured:     # never measurable for this business (no such data): listed apart, with the reason
            absent.append({"metric_id": mid, "reason": reason.get(mid)})
            continue
        d = registry.metric_def(mid)
        out.append({"metric_id": mid, "display_name": registry.display_name(mid), "definition": d["definition"],
                    "type": d["type"], "polarity": d.get("polarity")})
    return {"metrics": out, "not_measurable": absent, "periods": model.efm["periods"],
            "figure_id_form": "m:<metric_id>@<period_id>",
            "tables": ["t:sources_uses@<period_id>", "t:category_out@<period_id>"]}


FILTERS = ("doc_type", "category", "party_key", "direction", "location", "channel", "ref")


def records(job, model, who="analyst", period=None, limit=MAX_ROWS, **filters):
    """Typed record query: at most 20 rows, pseudonymised parties. Returns rows plus the total match count."""
    job.audit("pg_records", who=who, filters={k: v for k, v in filters.items() if v}, period=period)
    for k in filters:
        if k not in FILTERS:
            return {"error": f"unknown filter {k}; allowed: {', '.join(FILTERS)}"}
    per = model.periods.get(period) if period else None
    if period and per is None:
        return {"error": f"unknown period {period}"}
    rows = []
    for r in job.records():
        if per and not (per["start"] <= r["date"] <= per["end"]):
            continue
        if any(v and r.get(k) != v for k, v in filters.items()):
            continue
        rows.append(r)
    out = []
    public = public_parties(job)
    for r in rows[: min(int(limit), MAX_ROWS)]:
        x = {k: r[k] for k in ("record_id", "doc_type", "date", "amount", "category", "direction", "location", "channel", "ref", "locator")
             if k in r}
        if "party_key" in r:
            x["party"] = party_label(r["party_key"], public)
            x["party_key"] = r["party_key"]
        if r["doc_type"] == "bank":
            x["description"] = "[bank narration withheld]" if r.get("party_key") not in public and r.get("category") in ("unsorted", "unsorted_assumed") else r.get("description")
        out.append(x)
    return {"total_matches": len(rows), "returned": len(out), "rows": out, "printed_amounts_are_source_text": True}
