"""Code's own attack on the claims (04 §13.1 "numeric problems are re-checked by code"): deterministic checks that
run on every claim and recommendation of every round, next to the two AI attackers. What code can decide, code
decides; the attackers add what needs judgment.

    RC-1 figure     every cited or placeholder figure resolves on the locked model and is measurable
    RC-2 sql        every cited metric's SQL-engine value equals the locked value (K-1 #2, #9, #10)
    RC-3 direction  "rose / fell from {{A}} to {{B}}" agrees with the values (a verb carries over to the next
                    "from … to …" pair in the same sentence)
    RC-4 period     a from/to comparison never mixes a partial period with a full one
    RC-5 absence    every nr:/schema: absence claim is true per the files list and record schema
    RC-6 tag        a claim that cites an assumption (A) figure is tagged A (K-1 #6)
    RC-7 headline   the first storyline claim cites no assumption figure (K-1 #6)
    RC-8 rec        every recommendation's evidence is confirmed and its recommended option exists

Each problem is {"check", "claim_id", "finding_kind", "severity", "text"}; every one blocks (blocker or major).
"""
import re

from ..diagnose.placeholders import PH_RE
from . import package

UP = r"rose|rise|risen|rises|grew|grown|grows|increased|increases|climbed|went up|higher"
DOWN = r"fell|fall|fallen|falls|dropped|declined|declines|decreased|decreases|went down|shrank|lower"
TOKEN = re.compile(rf"\b(?P<up>{UP})\b|\b(?P<down>{DOWN})\b|"
                   r"\bfrom\s+\{\{m:(?P<a>[^}|]+)[^}]*\}\}(?P<mid>[^{]*?)\bto\s+\{\{m:(?P<b>[^}|]+)[^}]*\}\}")
SENTENCE = re.compile(r"(?<=[.;:])\s+")


def _metric(model, fid):
    mid, pid = fid.rsplit("@", 1)
    return model.get(mid, pid), model.periods.get(pid)


def _pairs(text):
    """(direction, A, B) for every from/to pair, the last direction word in the sentence carried over."""
    out = []
    for sentence in SENTENCE.split(text or ""):
        direction = None
        for m in TOKEN.finditer(sentence):
            if m.group("up"):
                direction = "up"
            elif m.group("down"):
                direction = "down"
            elif direction:
                out.append((direction, m.group("a"), m.group("b")))
    return out


def _p(check, claim_id, kind, sev, text):
    return {"check": check, "claim_id": claim_id, "finding_kind": kind, "severity": sev, "text": text}


TAG_LETTER = {"VERIFIED": "V", "DERIVED": "D", "ASSUMPTION": "A"}     # pg.analysis.submit.TAG_WORD


def _finding_tag(f):
    """A finding's tag as the model's letter. Findings carry the word (analyst_tree.v2 / analyst_respond.v2:
    VERIFIED | DERIVED | ASSUMPTION); figures carry the letter. Comparing the word with 'A' made RC-6 refuse every
    correctly tagged assumption finding and RC-7 never fire (J-2026-F221E9 step 11, 2026-11-20)."""
    tag = f.get("tag")
    return TAG_LETTER.get(tag, tag)


def check_claim(job, model, sql, f, headline=False):
    """Problems with one finding (the accepted or revised block, before rendering)."""
    cid, tpl = f["finding_id"], f.get("claim_template_with_placeholders", "")
    probs = []
    figures = list(dict.fromkeys(list(f.get("cites", [])) +
                                 [f"{k}:{b.split('|', 1)[0]}" for k, b in PH_RE.findall(tpl) if k in ("m", "t", "x")]))
    a_tagged = []
    for fid in figures:
        if not fid.startswith(package.FIGURE_KINDS):
            continue
        kind, obj = model.resolve(fid)
        if kind is None:
            probs.append(_p("RC-1", cid, "unsupported_claim", "blocker", f"{fid} does not resolve: {obj}"))
            continue
        if kind != "metric":
            continue
        if obj is None or obj.get("value") is None:
            probs.append(_p("RC-1", cid, "unsupported_claim", "blocker", f"{fid} is not measurable"))
            continue
        if obj.get("tag") == "A":
            a_tagged.append(fid)
        key = fid[2:]
        if key not in sql or sql[key] != str(obj["value"]):
            probs.append(_p("RC-2", cid, "unsupported_claim", "blocker",
                            f"{fid}: the SQL engine does not give the locked value"))
    for direction, a, b in _pairs(tpl):
        (ma, pa), (mb, pb) = _metric(model, a), _metric(model, b)
        if ma is None or mb is None or ma.get("value") is None or mb.get("value") is None:
            continue                                            # RC-1 already reports it
        va, vb = model.value(*a.rsplit("@", 1)), model.value(*b.rsplit("@", 1))
        if (direction == "up" and not vb > va) or (direction == "down" and not vb < va):
            probs.append(_p("RC-3", cid, "direction", "blocker",
                            f"the words say {direction} from {a} to {b}, the locked values do not"))
        if pa and pb and bool(pa.get("partial")) != bool(pb.get("partial")):
            probs.append(_p("RC-4", cid, "period_mismatch", "major",
                            f"{a} and {b} compare a partial period with a full one"))
    refs = list(f.get("cites", [])) + [c.get("separating_ref", "") for c in f.get("causes", [])]
    for ref in dict.fromkeys(refs):
        if ref.startswith(package.ABSENCE_KINDS):
            truth, note = package.absence_truth(job, ref)
            if truth is False:
                probs.append(_p("RC-5", cid, "absence_claim_false", "blocker", f"{ref}: {note}"))
    if a_tagged and _finding_tag(f) != "A":
        probs.append(_p("RC-6", cid, "open_reading_as_fact", "blocker",
                        f"tagged {f.get('tag')} but cites assumption figures {', '.join(a_tagged)}"))
    if headline and (a_tagged or _finding_tag(f) == "A"):
        probs.append(_p("RC-7", cid, "assumption_in_headline", "blocker", "the headline claim rests on an assumption"))
    return probs


def check_recommendation(job, model, rec):
    rid, body = rec["rec_id"], rec.get("recommendation", {})
    probs = []
    keys = [o.get("option_key") for o in rec.get("options", [])]
    if body.get("recommended_option_key") not in keys:
        probs.append(_p("RC-8", rid, "recommendation_unsupported", "blocker", "the recommended option is not offered"))
    evid = body.get("evidence", [])
    if not evid:
        probs.append(_p("RC-8", rid, "recommendation_unsupported", "blocker", "no evidence"))
    for e in evid:
        row = package._evidence_row(job, model, e)
        if not row["confirmed"]:
            probs.append(_p("RC-8", rid, "recommendation_unsupported", "blocker",
                            f"evidence {row['ref']} is not confirmed by code"))
    return probs


def run(job, model=None):
    """Every problem code finds in the current (accepted + revised) claims and recommendations."""
    from .verify import sql_values
    model = model or package.current_model(job)
    sql = sql_values(job, model)
    acc = package.accepted_analysis(job)
    story = acc["submission"].get("storyline", [])
    probs = []
    for f in package._findings(job, acc):
        probs += check_claim(job, model, sql, f, headline=bool(story) and f["finding_id"] == story[0])
    for rec in package._recommendations(job, acc):
        probs += check_recommendation(job, model, rec)
    return probs
