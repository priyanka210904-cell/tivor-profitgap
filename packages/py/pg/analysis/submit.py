"""The owner checks of #68 `pg_submit_analysis` for step 10 (Analyse): task kinds `analyse` (analyst_tree.v2, and
v1) and `analyse_blind` (breadth.v1). 04 §3 step 10, §12.2-§12.3; SCHEMAS-2026-10-02b §11.2.

    handle_analysis(conn, ctx)                 # the submit pipeline's handler(conn, SubmitContext)
    handle_analysis(conn, task, payload)       # or directly, with the task row and the payload

The shared pipeline (services/mcp/submit.py) has already validated the payload against the task's own schema
(additionalProperties false) and run the route, canary, model and interim numeral checks. This handler reads the
locked model of the task's exact `efm_version` through the analysis input gate (require_admitted +
read_admitted_model) and refuses, with every problem listed in plain words, a submission that breaks a rule:

    figures      every {{m:…@…}} / {{t:…}} / {{x:…}} placeholder and every cite resolves in that version; every
                 placeholder figure is also cited; no typed numbers or number words, no broken placeholder
    tags         a finding's tag follows its cited figures (V only if all are V; A if any is A; else D); an
                 absence-only claim is V; a finding resting only on not-measurable figures must cite what is missing
    absence      a "the files cannot show" claim cites nr:<item> (on the Not received line) or
                 schema:<record_type>.<field> (truly absent from the job's records), else ABSENCE_CLAIM_FALSE /
                 ABSENCE_CLAIM_UNCITED (AN-T07); every finding cites at least one figure or absence (AN-T02)
    mandatory    the 7 mandatory questions end as a finding, a step-9 question or "cannot answer without X" (an nr:
                 or schema: ref); a cash job (M2) with debt movement has a sources-and-uses finding (AN-T01)
    tree         one root, known parents, no cycle, every leaf an m: figure of the model or an aq: catalogue id
                 (free only with metric_gap yes; never in the blind tree); MECE where code can compute it: children
                 that are one keyed metric family sum to the family total exactly (up to the rounding of the
                 stored figures), "Other" at most the registry share (AN-T04); no leaf_ref on two leaves and no
                 whole figure next to one of its parts (no record in two branches)
    periods      no from-to comparison of one metric across a full year and a part-year period (PD-04)
    actions      enums, target_metric in the model or set_at_review, a lever for every measurable target;
                 levers: metric_ref = target metric in the main period, past_period target in another full year and
                 measurable, benchmark registered; no vague time words (AN-T05)
    advice       one recommendation per action, option keys unique, the recommended one among them, effect refs
                 resolve, findings exist, every evidence item confirmed by code (EVIDENCE_UNCONFIRMED), strength not
                 above what the proof carries (04 §6.8 rule 3), actions ranked strongest first
    blind        every leaf and must-answer item of the accepted blind analysis of the same version is a leaf of
                 the tree, is cited by a finding, or is rejected with a reason (`rejected: <leaf_ref>: <reason>` in
                 notes.text) (AN-T03)

breadth.v1 (blind): the tree checks without free leaves, valid must-answer refs with plain reasons, and every
mandatory question present as a leaf or a must-answer item.

A refusal raises a TivorError; the pipeline stores the rejected submission and the job engine counts it as a failed
try (3 tries, then the person: 04 §2.4, W5). Nothing new is stored here; the accepted payload is stored by the
pipeline and read back by pg.analysis.findings.step10_findings.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Callable

from pg.core.errors import TivorError
from pg.diagnose import placeholders as PH
from pg.diagnose.analysis import ABSENCE, OTHER, VAGUE_TIME
from pg.diagnose.locked_view import LockedView

PURPOSE = "analysis.submit"
KINDS = {"analyse": ("analyst_tree", ("v1", "v2")), "analyse_blind": ("breadth", ("v1",))}
TAG_WORD = {"VERIFIED": "V", "DERIVED": "D", "ASSUMPTION": "A"}
STRENGTH_RANK = {"strong": 3, "moderate": 2, "weak": 1}
DEBT_METRICS = ("financing_in", "financing_out", "loan_drawn", "loan_repaid", "debt_repaid", "net_borrowing_flow")
REJECTED_LINE = re.compile(r"^\s*rejected:\s*((?:m|aq|spend|money_in):[^\s:]+(?:\[[^\]]*\])?)\s*:\s*(.+?)\s*$", re.I)
CHANGE_TOP = 3            # the biggest moves per kind (spending, money in) that must be addressed (2026-12-09)
CHANGE_SHARE = Decimal("0.05")   # ... when the move is at least this share of the kind's total the year before
GAP_REASONS = ("source_missing",)   # a confirmed area's figure missing for want of a file: a gap to address
GAP_MAX = 10
FIGURE = ("m:", "t:", "x:")
ABSENT = ("nr:", "schema:")


@dataclass
class Problem:
    code: str
    text: str


@dataclass
class Step10Context:
    """Everything the checks compare a submission with, for one job and one locked model version."""
    view: LockedView
    efm_version: int
    catalogue: dict[str, dict]
    mandatory: list[str]
    not_received: frozenset[str]
    record_schema: dict[str, list[str]]
    areas: list[str] = field(default_factory=list)
    questions: set[str] = field(default_factory=set)
    fact_codes: frozenset[str] = frozenset()
    exporter: bool = False
    blind: dict | None = None
    industry_group: str | None = None
    confirm: Callable[[list[dict]], list[dict]] | None = None     # code confirms evidence (04 §6.8 rule 1)


# --- shared pieces ---------------------------------------------------------------------------------------------

def _checks():
    from pg.diagnose import registry
    return registry.checks()


def _scan(text: str, where: str, out: list[Problem]) -> None:
    hits = PH.numeral_scan(text or "")
    if hits:
        out.append(Problem("TYPED_NUMBER", f"{where}: typed numbers or number words outside placeholders "
                                           f"({', '.join(sorted(set(hits)))}); use a placeholder for every figure"))


def _template(text: str, where: str, view: LockedView, out: list[Problem]) -> None:
    """Placeholder grammar + figures resolve in this version + numeral scan (pg.diagnose.placeholders.check)."""
    for p in PH.check(text or "", view):
        code = "TYPED_NUMBER" if p.startswith("typed number") else "CITE_UNRESOLVED"
        out.append(Problem(code, f"{where}: {p}"))


def _leaves(tree: list[dict]) -> list[dict]:
    parents = {n.get("parent") for n in tree}
    return [n for n in tree if n.get("node_id") not in parents]


def check_tree(tree: list[dict], who: str, ctx: Step10Context, *, allow_free: bool) -> list[Problem]:
    out: list[Problem] = []
    ids = [n.get("node_id") for n in tree]
    if len(set(ids)) != len(ids):
        out.append(Problem("TREE", f"{who}: node ids must be unique"))
    roots = [n for n in tree if n.get("parent") in (None, "")]
    if len(roots) != 1:
        out.append(Problem("TREE", f"{who}: the tree needs exactly one root (it has {len(roots)})"))
    known = set(ids)
    parent = {n.get("node_id"): n.get("parent") for n in tree}
    for n in tree:
        if n.get("parent") not in (None, "") and n["parent"] not in known:
            out.append(Problem("TREE", f"{who}: node {n['node_id']} names a parent that is not in the tree "
                                       f"({n['parent']})"))
        _scan(n.get("text", ""), f"{who}: node {n.get('node_id')}", out)
    for nid in parent:
        seen, cur = set(), nid
        while cur not in (None, ""):
            if cur in seen:
                out.append(Problem("TREE", f"{who}: the tree loops back on itself through {nid}"))
                break
            seen.add(cur)
            cur = parent.get(cur)
    leaf_ids = {n["node_id"] for n in _leaves(tree)}
    for n in tree:
        ref = n.get("leaf_ref")
        if n.get("node_id") not in leaf_ids:
            if ref not in (None, ""):
                out.append(Problem("TREE", f"{who}: node {n['node_id']} has branches under it, so it cannot carry "
                                           f"a leaf_ref ({ref})"))
            continue
        if not ref:
            out.append(Problem("TREE", f"{who}: leaf {n['node_id']} needs a leaf_ref (m:<metric_id> or aq:<id>)"))
        elif ref.startswith("m:"):
            if not ctx.view.has_metric(ref[2:]):
                out.append(Problem("LEAF_UNKNOWN", f"{who}: leaf {n['node_id']} names {ref}, which is not a figure "
                                                   f"of locked model version {ctx.efm_version}"))
        elif ref.startswith("aq:"):
            if ref[3:] not in ctx.catalogue:
                out.append(Problem("LEAF_UNKNOWN", f"{who}: leaf {n['node_id']} names {ref}, which is not in the "
                                                   "analysis-question catalogue"))
        elif ref == "free":
            if not allow_free:
                out.append(Problem("FREE_LEAF", f"{who}: leaf {n['node_id']} is free text with no catalogue id; "
                                                "the blind tree must use m: or aq: ids (04 §12.2 item 4)"))
            elif n.get("metric_gap") != "yes":
                out.append(Problem("FREE_LEAF", f"{who}: free-text leaf {n['node_id']} must set metric_gap: yes"))
        else:
            out.append(Problem("TREE", f"{who}: leaf {n['node_id']} leaf_ref must be m:<metric_id>, aq:<id> or free"))
    return out


def _keyed(ref: str | None) -> tuple[str, str] | None:
    if not ref or not ref.startswith("m:") or not ref.endswith("]") or "[" not in ref:
        return None
    base, key = ref[2:-1].split("[", 1)
    return base, key


def _rounding_slack(values: list[Decimal]) -> Decimal:
    """What rounding of the stored figures alone can explain: half a unit of the coarsest decimal place stored, once
    per figure. Each figure is stored rounded to its own scale (04 §10.3), so 'exactly' means equal up to that."""
    unit = max(Decimal(1).scaleb(v.as_tuple().exponent) for v in values)
    return unit * len(values) / 2


def check_overlap(tree: list[dict]) -> list[Problem]:
    """No record in two branches (04 §12.2 item 4), as far as code can tell from a v2 tree, whose leaves name only
    figure and question ids: the same leaf_ref on two leaves counts the same thing twice, and so do a whole figure
    `m:<base>` and one of its parts `m:<base>[<key>]` on two leaves."""
    out: list[Problem] = []
    seen: dict[str, str] = {}
    for n in _leaves(tree):
        ref = n.get("leaf_ref")
        if not ref or ref == "free":
            continue
        if ref in seen:
            out.append(Problem("MECE_OVERLAP", f"leaves {seen[ref]} and {n['node_id']} both name {ref}, so the same "
                                               "records sit in two branches; keep one"))
        else:
            seen[ref] = n["node_id"]
    for ref, nid in seen.items():
        part = _keyed(ref)
        if part and f"m:{part[0]}" in seen:
            out.append(Problem("MECE_OVERLAP", f"leaf {nid} ({ref}) is a part of leaf {seen[f'm:{part[0]}']} "
                                               f"(m:{part[0]}), so its records sit in two branches"))
    return out


def check_mece(tree: list[dict], ctx: Step10Context) -> list[Problem]:
    """MECE where code can compute it (04 §12.2 item 4; AN-T04). In analyst_tree.v2 a branch carries no figure of
    its own, so the parent total is known only when every child is a figure of one keyed metric family
    (`<base>[<key>]`): the total is the model's `<base>` figure, or else the sum of every key the model holds.
    Children must sum to it exactly (up to the rounding of the stored figures), and an "Other" child may be at most
    the registry share. No record in two branches: check_overlap."""
    out: list[Problem] = check_overlap(tree)
    mp = ctx.view.main_period()
    if mp is None:
        return out
    other_max = Decimal(_checks()["other_max_share"])
    children: dict[str, list[dict]] = {}
    for n in tree:
        children.setdefault(n.get("parent"), []).append(n)
    for node_id, kids in children.items():
        if node_id in (None, "") or len(kids) < 2:
            continue
        keyed = [_keyed(k.get("leaf_ref")) for k in kids]
        if any(k is None for k in keyed) or len({b for b, _ in keyed}) != 1:
            continue
        base = keyed[0][0]
        family = ctx.view.keyed_family(base, mp)
        total = ctx.view.value(base, mp) if ctx.view.has_metric(base) else (
            sum(family.values(), Decimal(0)) if family and None not in family.values() else None)
        values = [family.get(key) for _, key in keyed]
        if total is None or None in values:
            continue                                    # not computable: a figure is not measurable
        if abs(sum(values, Decimal(0)) - total) > _rounding_slack(values + [total]):
            out.append(Problem("MECE_SUM", f"the branches under {node_id} do not add up to the whole of {base} in "
                                           f"{mp}: a part is missing or counted twice; re-split them"))
        for kid, (_, key), v in zip(kids, keyed, values):
            if (key == "other" or OTHER.search(kid.get("text", ""))) and total > 0 and v / total > other_max:
                out.append(Problem("MECE_OTHER", f"the branch '{kid.get('text')}' ({kid['node_id']}) holds more "
                                                 f"than the allowed share of {base} in {mp}; re-split it (AN-T04)"))
    return out


# --- analyst_tree.v2 (and v1) ------------------------------------------------------------------------------------

def _cite_ok(c: str, ctx: Step10Context, fids: set[str], out: list[Problem], fid: str) -> None:
    if c.startswith(FIGURE):
        kind, obj = ctx.view.resolve(c)
        if kind is None:
            out.append(Problem("CITE_UNRESOLVED", f"{fid}: cite {c} does not resolve in version "
                                                  f"{ctx.efm_version}: {obj}"))
    elif c.startswith("nr:"):
        if c[3:] not in ctx.not_received:
            out.append(Problem("ABSENCE_CLAIM_FALSE", f"{fid}: cites {c}, but that item is not on the Not received "
                                                      "line of the files list (it was received or is unknown) (AN-T07)"))
    elif c.startswith("schema:"):
        ok, why = _schema_absent(ctx, c[7:])
        if not ok:
            out.append(Problem("ABSENCE_CLAIM_FALSE", f"{fid}: says the files cannot show {c}, but {why} (AN-T07)"))
    elif c.startswith("aq:"):
        if c[3:] not in ctx.catalogue:
            out.append(Problem("CITE_UNRESOLVED", f"{fid}: {c} is not in the analysis-question catalogue"))
    elif c not in fids and c not in ctx.questions and c not in ctx.fact_codes:
        out.append(Problem("CITE_UNRESOLVED", f"{fid}: cite {c} is not a figure, finding, step-9 question, client "
                                              "fact, nr: item or schema: field of this job"))


def _schema_absent(ctx: Step10Context, ref: str) -> tuple[bool, str]:
    from pg.analysis.step10_data import schema_field_absent
    return schema_field_absent(ctx.record_schema, ref)


def _want_tag(cites: list[str], ctx: Step10Context) -> tuple[str | None, bool]:
    """(V | D | A | None, rests only on not-measurable figures)."""
    tags: list[str] = []
    not_measurable = False
    for c in cites:
        if c.startswith("m:"):
            kind, obj = ctx.view.resolve(c)
            if kind == "metric":
                if obj["tag"] == "N":
                    not_measurable = True
                else:
                    tags.append(obj["tag"])
        elif c.startswith("t:") and "@" in c:
            tid, pid = c[2:].rsplit("@", 1)
            tags += ctx.view.table_tags(tid, pid)
    absence = any(c.startswith(ABSENT) for c in cites)
    if tags:
        return ("A" if "A" in tags else "V" if all(t == "V" for t in tags) else "D"), False
    if absence:
        return "V", False                          # code checks the absence itself (ABSENCE_CLAIM_FALSE)
    return None, not_measurable


def check_findings(findings: list[dict], ctx: Step10Context, all_fids: set[str]) -> list[Problem]:
    out: list[Problem] = []
    for f in findings:
        fid = f.get("finding_id")
        tpl = f.get("claim_template_with_placeholders", "")
        cites = list(f.get("cites") or [])
        _template(tpl, fid, ctx.view, out)
        for c in cites:
            _cite_ok(c, ctx, all_fids, out, fid)
        if not any(c.startswith(FIGURE + ABSENT) for c in cites):
            out.append(Problem("NO_FIGURE_CITED", f"{fid}: a finding must cite at least one figure of the locked "
                                                  "model (m:, t:, x:) or what is missing (nr:, schema:) (AN-T02)"))
        for ref in PH.figure_ids(tpl):
            if ref not in cites:
                out.append(Problem("CITE_UNRESOLVED", f"{fid}: the placeholder figure {ref} is not in cites"))
        if ABSENCE.search(tpl) and not any(c.startswith(ABSENT) for c in cites):
            out.append(Problem("ABSENCE_CLAIM_UNCITED", f"{fid}: says something cannot be shown or is missing; cite "
                                                        "nr:<item_id> or schema:<record_type>.<field> (PD-02)"))
        want, only_nm = _want_tag(cites, ctx)
        if only_nm:
            out.append(Problem("TAG_MISMATCH", f"{fid}: rests only on figures the files cannot measure; cite what "
                                               "is missing (nr: or schema:) instead"))
        elif want and TAG_WORD.get(f.get("tag")) != want:
            word = {v: k for k, v in TAG_WORD.items()}[want]
            out.append(Problem("TAG_MISMATCH", f"{fid}: tag must be {word} for these cites (VERIFIED only if every "
                                               "cited figure is verified; ASSUMPTION if any is an assumption; an "
                                               "absence-only claim is VERIFIED; otherwise DERIVED)"))
        by_metric: dict[str, set[str]] = {}
        for ref in PH.figure_ids(tpl):
            if ref.startswith("m:") and "@" in ref:
                mid, pid = ref[2:].rsplit("@", 1)
                by_metric.setdefault(mid, set()).add(pid)
        for mid, pids in by_metric.items():
            per_kind: dict[str, int] = {}
            for p in pids:
                if p in ctx.view.periods:
                    k = ctx.view.periods[p]["kind"]
                    per_kind[k] = per_kind.get(k, 0) + 1
            # a mismatch is a period with no partner of its own kind: year against quarter. Year against year plus
            # quarter against quarter in one finding is a like-for-like comparison twice, which PD-04 asks for
            # (J-2026-41D95A, 2026-12-02: "FY24-25 to FY25-26, and Q2 to Q2" was refused as a mismatch)
            if len(per_kind) > 1 and min(per_kind.values()) < 2:
                out.append(Problem("PERIOD_MISMATCH", f"{fid}: compares {mid} across a full year and a part-year "
                                                      "period; compare periods of the same kind (PD-04)"))
    return out


def _cannot_answer_ok(aq: str, ref: str, ctx: Step10Context) -> bool:
    if aq == "aq_export_proceeds" and ref == "na:not_exporter" and not ctx.exporter:
        return True
    if ref.startswith("nr:"):
        return ref[3:] in ctx.not_received
    if ref.startswith("schema:"):
        return _schema_absent(ctx, ref[7:])[0]
    return False


def check_mandatory(payload: dict, ctx: Step10Context, fids: set[str]) -> list[Problem]:
    out: list[Problem] = []
    got = {m.get("aq_id"): m for m in payload.get("mandatory_answers") or []}
    for aq in ctx.mandatory:
        m = got.get(aq)
        if m is None:
            out.append(Problem("MANDATORY_MISSING", f"{aq} must end as a finding, a question or 'cannot answer "
                                                    "without X'"))
            continue
        ref, outcome = m.get("ref") or "", m.get("outcome")
        if outcome == "finding" and ref not in fids:
            out.append(Problem("MANDATORY_MISSING", f"{aq}: names finding {ref}, which is not one of your findings"))
        elif outcome == "question" and ref not in ctx.questions:
            out.append(Problem("MANDATORY_MISSING", f"{aq}: names question {ref}, which is not a step-9 question of "
                                                    "this job"))
        elif outcome == "cannot_answer" and not _cannot_answer_ok(aq, ref, ctx):
            out.append(Problem("ABSENCE_CLAIM_FALSE", f"{aq}: 'cannot answer' must name what is missing as nr:<item> "
                                                      "on the Not received line or schema:<record_type>.<field> "
                                                      f"absent from the records (got {ref!r})"))
    if "M2" in ctx.areas and _debt_moved(ctx):
        findings = payload.get("findings") or []
        if (ctx.view.efm.get("tables") or {}).get("sources_uses"):
            ok = any(c.startswith("t:sources_uses@") for f in findings for c in f.get("cites") or [])
        else:
            ok = all((got.get(a) or {}).get("outcome") == "finding" for a in ("aq_cash_from", "aq_cash_to"))
        if not ok:
            out.append(Problem("SOURCES_USES_MISSING", "this cash job has loan money moving, so it needs a "
                                                       "sources-and-uses finding (cite t:sources_uses@<period>) "
                                                       "(AN-T01)"))
    return out


def _debt_moved(ctx: Step10Context) -> bool:
    for mid in DEBT_METRICS:
        for pid in ctx.view.periods:
            v = ctx.view.value(mid, pid)
            if v is not None and v != 0:
                return True
    return False


def _rejections(payload: dict) -> dict[str, str]:
    text = (payload.get("notes") or {}).get("text") or ""
    return {m.group(1): m.group(2) for m in map(REJECTED_LINE.match, text.splitlines()) if m}


def check_blind_coverage(payload: dict, ctx: Step10Context) -> list[Problem]:
    from pg.analysis.step10_data import must_answer_items

    if ctx.blind is None:
        return [Problem("BLIND_MISSING", f"the blind analysis of version {ctx.efm_version} is not accepted yet, so "
                                         "the two trees cannot be compared")]
    out: list[Problem] = []
    leaves = {n.get("leaf_ref") for n in _leaves(payload.get("tree") or []) if n.get("leaf_ref")}
    cited: set[str] = set()
    for f in payload.get("findings") or []:
        for c in f.get("cites") or []:
            cited.add(c)
            if c.startswith("m:") and "@" in c:
                cited.add(c.rsplit("@", 1)[0])
    cited |= {f"aq:{m.get('aq_id')}" for m in payload.get("mandatory_answers") or []}
    rejected = _rejections(payload)
    for item in must_answer_items(ctx.blind):
        ref = item["leaf_ref"]
        if ref in leaves or ref in cited:
            continue
        reason = rejected.get(ref)
        if reason is None:
            out.append(Problem("MUST_ANSWER_OPEN", f"the blind analysis raised {ref} ({item['why']}); put it in your "
                                                   "tree, cite it in a finding, or reject it with a reason in "
                                                   f"notes.text as 'rejected: {ref}: <reason>' (AN-T03)"))
        else:
            _scan(reason, f"the reason for rejecting {ref}", out)
    return out


def _effect_ok(ref: str | None, ctx: Step10Context) -> bool:
    if not ref:
        return False
    if ref.startswith("m:"):
        return ctx.view.resolve(ref)[0] == "metric"
    if ref.startswith("scenario:"):
        ids = {s.get("id") or s.get("scenario_id") for s in ctx.view.efm.get("scenarios") or [] if isinstance(s, dict)}
        return ref[len("scenario:"):] in ids
    if "@" in ref and ":" not in ref:
        return ctx.view.resolve("m:" + ref)[0] == "metric"
    return False


def check_recommendations(payload: dict, ctx: Step10Context, fids: set[str]) -> list[Problem]:
    from pg.prescribe.recommend import cap_strength

    out: list[Problem] = []
    action_strengths = []
    rec_by_action: dict[str, dict] = {}
    for r in payload.get("recommendations") or []:
        rid, subject = r.get("rec_id"), r.get("subject", "")
        kind, _, target = subject.partition(":")
        if kind == "action":
            if target in rec_by_action:
                out.append(Problem("RECOMMENDATION", f"{rid}: action {target} already has a recommendation"))
            rec_by_action[target] = r
        elif target not in ctx.questions:
            out.append(Problem("RECOMMENDATION", f"{rid}: reading {target} is not a step-9 question of this job (a "
                                                 "choice between two readings also becomes a question)"))
        opts = r.get("options") or []
        keys = [o.get("option_key") for o in opts]
        if len(set(keys)) != len(keys):
            out.append(Problem("RECOMMENDATION", f"{rid}: option keys must be unique"))
        for o in opts:
            if not _effect_ok(o.get("effect_ref"), ctx):
                out.append(Problem("RECOMMENDATION", f"{rid}: option {o.get('option_key')} effect_ref "
                                                     f"{o.get('effect_ref')!r} must be a figure of version "
                                                     f"{ctx.efm_version} (m:<metric_id>@<period_id>) or a code-run "
                                                     "scenario of the model (scenario:<id>)"))
            _scan(o.get("label", ""), f"{rid}: option {o.get('option_key')}", out)
        block = r.get("recommendation") or {}
        if block.get("recommended_option_key") not in keys:
            out.append(Problem("RECOMMENDATION", f"{rid}: the recommended option must be one of the options"))
        for k in ("reasoning_tpl", "counter_evidence_tpl", "would_change_if_tpl"):
            _template(block.get(k, ""), f"{rid}: {k}", ctx.view, out)
        for fr in r.get("finding_ids") or []:
            if fr not in fids:
                out.append(Problem("RECOMMENDATION", f"{rid}: names finding {fr}, which is not one of your findings"))
        strength = block.get("strength")
        if ctx.confirm is not None and block.get("evidence"):
            results = ctx.confirm(block["evidence"])
            bad = [x for x in results if not x.get("confirmed")]
            for x in bad:
                out.append(Problem("EVIDENCE_UNCONFIRMED", f"{rid}: a proof item cannot be confirmed by code "
                                                           f"({x.get('reason')})"))
            if not bad and strength in STRENGTH_RANK:
                allowed, why = cap_strength(strength, [x.get("tag") or "V" for x in results])
                if allowed == "strong" and len(results) < 2:       # item 8 (owner, 2026-12-09): strong needs at
                    allowed, why = "moderate", "only one proof item"   # least two proof items pointing the same way
                if allowed != strength:
                    out.append(Problem("STRENGTH_ABOVE_PROOF", f"{rid}: strength {strength} is above what the proof "
                                                               f"carries ({why}); at most {allowed}"))
        if kind == "action":
            action_strengths.append(STRENGTH_RANK.get(strength, 0))
    if action_strengths != sorted(action_strengths, reverse=True):
        out.append(Problem("NOT_STRONGEST_FIRST", "the recommendations for actions must be listed strongest first"))
    out += check_actions(payload, ctx, rec_by_action)
    return out


def _benchmarks(ctx: Step10Context, metric: str) -> set[str]:
    from pg.diagnose import registry

    for pack in (ctx.industry_group, "generic"):
        if not pack:
            continue
        try:
            return {k for k, b in registry.benchmarks(pack).items() if b.get("metric") == metric}
        except (FileNotFoundError, OSError):
            continue
    return set()


def check_actions(payload: dict, ctx: Step10Context, rec_by_action: dict[str, dict]) -> list[Problem]:
    out: list[Problem] = []
    actions: dict[str, dict] = {}
    for a in payload.get("actions") or []:
        aid = a.get("action_id")
        if aid in actions:
            out.append(Problem("ACTION", f"action {aid} is listed twice"))
        actions[aid] = a
        if aid not in rec_by_action:
            out.append(Problem("ACTION", f"action {aid} has no recommendation (04 §12.2 item 7)"))
        tm = a.get("target_metric")
        if tm != "set_at_review" and not ctx.view.has_metric(tm or ""):
            out.append(Problem("ACTION", f"action {aid}: target_metric {tm} is not a figure of version "
                                         f"{ctx.efm_version}; use a metric id of the model or set_at_review"))
        _scan(a.get("owner_role", ""), f"action {aid}: owner_role", out)
    for aid in rec_by_action:
        if aid not in actions:
            out.append(Problem("ACTION", f"action {aid} has a recommendation but no actions[] entry (PD-06)"))
    ranks = [STRENGTH_RANK.get(((rec_by_action.get(aid) or {}).get("recommendation") or {}).get("strength"), 0)
             for aid in actions]
    if ranks != sorted(ranks, reverse=True):
        out.append(Problem("NOT_STRONGEST_FIRST", "actions must be ranked strongest first"))
    mp = ctx.view.main_period()
    levers: dict[str, dict] = {}
    for lv in payload.get("levers") or []:
        lid, aid = lv.get("lever_id"), lv.get("action_id")
        if lid in levers:
            out.append(Problem("LEVER", f"lever {lid} is listed twice"))
            continue
        levers[lid] = lv
        a = actions.get(aid)
        if a is None:
            out.append(Problem("LEVER", f"lever {lid}: names action {aid}, which is not in actions[]"))
            continue
        tm = a.get("target_metric")
        if tm == "set_at_review":
            out.append(Problem("LEVER", f"lever {lid}: action {aid} has no target metric (set_at_review), so it "
                                        "takes no lever"))
            continue
        if lv.get("metric_ref") != f"{tm}@{mp}":
            out.append(Problem("LEVER", f"lever {lid}: metric_ref must be {tm}@{mp} (the action's target metric in "
                                        "the main period)"))
        elif ctx.view.value(tm, mp) is None:
            out.append(Problem("LEVER", f"lever {lid}: {tm} is not measurable in {mp}"))
        basis, ref = lv.get("target_basis"), lv.get("target_ref")
        if basis == "past_period":
            mid, _, pid = (ref or "").rpartition("@")
            period = ctx.view.periods.get(pid)
            if mid != tm or period is None:
                out.append(Problem("LEVER", f"lever {lid}: target_ref must be {tm}@<period> of this model"))
            elif period["kind"] != "fy" or pid == mp:
                out.append(Problem("LEVER", f"lever {lid}: the target period must be another full year"))
            elif ctx.view.value(mid, pid) is None:
                out.append(Problem("LEVER", f"lever {lid}: {ref} is not measurable"))
        elif basis == "benchmark" and ref not in _benchmarks(ctx, tm):
            out.append(Problem("LEVER", f"lever {lid}: {ref!r} is not a registered benchmark for {tm}"))
    for aid, a in actions.items():
        if a.get("target_metric") != "set_at_review" and not any(l.get("action_id") == aid for l in levers.values()):
            out.append(Problem("LEVER", f"action {aid}: its target metric exists, so it needs a lever (PD-06)"))
    return out


def _strings(node: Any):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for v in node.values():
            yield from _strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from _strings(v)


def _texts(payload: dict) -> str:
    """Every client sentence of the analysis, lower case: tree nodes, hypotheses, finding claims."""
    parts = [n.get("text", "") for n in payload.get("tree") or []]
    parts += [h for h in payload.get("hypotheses") or [] if isinstance(h, str)]
    parts += [f.get("claim_template_with_placeholders", "") for f in payload.get("findings") or []]
    return " ".join(parts).lower()


def check_changes_addressed(payload: dict, ctx: Step10Context) -> list[Problem]:
    """Item 7 (owner, 2026-12-09): the biggest moves in spending and in money in since the year before (code's
    t:change_breakdown, latest year) are each named in the analysis, or rejected with a reason in notes.text as
    'rejected: spend:<key>: <reason>' / 'rejected: money_in:<key>: <reason>'. Moves under CHANGE_SHARE of the kind's
    total are not asked about."""
    from pg.labels.registry import load_labels

    table = (ctx.view.efm.get("tables") or {}).get("change_breakdown") or {}
    years = [p for p in ctx.view.periods if p in table]
    if not years:
        return []
    rows, latest = table[years[-1]], years[-1]
    labels = {k: c.label for k, c in load_labels().categories.items()}
    text, rejected = _texts(payload), _rejections(payload)
    out: list[Problem] = []
    for kind in ("spend", "money_in"):
        mine = [r for r in rows if r.get("kind") == kind and r.get("change") not in (None, "0")]
        total = sum((abs(Decimal(r["from"])) for r in mine if r.get("from") is not None), Decimal(0))
        big = sorted((r for r in mine if abs(Decimal(r["change"])) >= total * CHANGE_SHARE and Decimal(r["change"])),
                     key=lambda r: -abs(Decimal(r["change"])))[:CHANGE_TOP]
        for r in big:
            key = r["key"]
            names = {key.lower(), key.replace("_", " ").lower(), (labels.get(key) or "").lower()} - {""}
            if any(n in text for n in names) or f"{kind}:{key}" in rejected:
                continue
            word = "spending" if kind == "spend" else "money in"
            out.append(Problem("CHANGE_NOT_ADDRESSED",
                               f"{labels.get(key) or key} is one of the biggest moves in {word} in {latest} "
                               f"(t:change_breakdown@{latest}); name it in the tree or a finding, or reject it in "
                               f"notes.text as 'rejected: {kind}:{key}: <reason>'"))
    return out


def check_gaps_addressed(payload: dict, ctx: Step10Context) -> list[Problem]:
    """Item 9 (owner, 2026-12-09): each figure of a confirmed area that cannot be measured because a file is
    missing (latest year) is covered: cited (m:<id>@<period> or as a leaf), or rejected with a reason in notes.text
    as 'rejected: m:<id>: <reason>'. Code lists the gaps, so none is left out of 'what the data cannot show'."""
    from pg.core.registry import load_yaml

    years = [p for p, info in ctx.view.periods.items() if info.get("kind") == "fy"]
    if not years or not ctx.areas:
        return []
    latest = years[-1]
    area_metrics = {mid for a in load_yaml("areas.yaml").get("areas") or [] if a.get("id") in ctx.areas
                    for mid in a.get("metrics") or []}
    gaps = []
    for mid in sorted(area_metrics):
        m = ctx.view.get(mid, latest)
        if m is not None and m.get("status") == "not_measurable" and m.get("reason") in GAP_REASONS:
            gaps.append(mid)
    cited = {c.split("@", 1)[0] for f in payload.get("findings") or [] for c in f.get("cites") or []}
    cited |= {n.get("leaf_ref") for n in payload.get("tree") or []}
    rejected = _rejections(payload)
    return [Problem("GAP_NOT_ADDRESSED", f"m:{mid} cannot be measured for {latest} because a file is missing; cite "
                                         "it in 'what the data cannot show', or reject it in notes.text as "
                                         f"'rejected: m:{mid}: <reason>'")
            for mid in gaps[:GAP_MAX] if f"m:{mid}" not in cited and f"m:{mid}" not in rejected]


def check_analysis(payload: dict, ctx: Step10Context) -> list[Problem]:
    """Every step-10 rule on an analyst_tree.v2 (or v1) payload. [] = accepted."""
    tree = payload.get("tree") or []
    findings = payload.get("findings") or []
    fids = [f.get("finding_id") for f in findings]
    out: list[Problem] = []
    if len(set(fids)) != len(fids):
        out.append(Problem("FINDING", "finding ids must be unique"))
    fid_set = set(fids)
    out += check_tree(tree, "tree", ctx, allow_free=True)
    out += check_mece(tree, ctx)
    for i, h in enumerate(payload.get("hypotheses") or []):
        _template(h, f"hypothesis {i + 1}", ctx.view, out)
    out += check_findings(findings, ctx, fid_set)
    out += check_mandatory(payload, ctx, fid_set)
    out += check_blind_coverage(payload, ctx)
    out += check_recommendations(payload, ctx, fid_set)
    out += check_changes_addressed(payload, ctx)
    out += check_gaps_addressed(payload, ctx)
    hit = next((VAGUE_TIME.search(s) for s in _strings(payload) if VAGUE_TIME.search(s)), None)
    if hit:
        out.append(Problem("VAGUE_TIME", f"'{hit.group(0)}': say when with a horizon code; code sets calendar dates "
                                         "(AN-T05)"))
    return out


def check_breadth(payload: dict, ctx: Step10Context) -> list[Problem]:
    """The blind breadth pass (breadth.v1): tree checks (no free leaves), valid must-answer refs with plain
    reasons, and every mandatory question present as a leaf or a must-answer item."""
    tree = payload.get("tree") or []
    out = check_tree(tree, "blind tree", ctx, allow_free=False)
    refs = {n.get("leaf_ref") for n in _leaves(tree) if n.get("leaf_ref")}
    for i, m in enumerate(payload.get("must_answer") or []):
        ref = m.get("leaf_ref", "")
        refs.add(ref)
        known = (ref.startswith("m:") and ctx.view.has_metric(ref[2:])) or (ref.startswith("aq:") and ref[3:] in ctx.catalogue)
        if not known:
            out.append(Problem("LEAF_UNKNOWN", f"must_answer item {i + 1}: {ref} is not a figure of version "
                                               f"{ctx.efm_version} or a catalogue question"))
        _scan(m.get("why", ""), f"must_answer item {i + 1}", out)
    for aq in ctx.mandatory:
        if f"aq:{aq}" not in refs:
            out.append(Problem("MANDATORY_MISSING", f"the blind analysis must include the mandatory question aq:{aq} "
                                                    "as a leaf or a must_answer item"))
    return out


# --- the handler -------------------------------------------------------------------------------------------------

def _unpack(task_or_ctx: Any, payload: dict | None) -> tuple[dict, dict]:
    if payload is None:
        return getattr(task_or_ctx, "task"), getattr(task_or_ctx, "payload")
    return task_or_ctx, payload


def _schema_error(message: str) -> TivorError:
    return TivorError("invalid", "SCHEMA", message, "Use the submit tool and output contract the brief names.")


def _task(conn, task_id: str) -> dict:
    row = conn.execute("""SELECT id::text, job_id::text, kind, efm_version, schema_id, schema_version FROM tasks
                          WHERE id = %s::uuid""", (task_id,)).fetchone()
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That piece of AI work was not found.",
                         "List your work with pg_tasks_list.")
    return dict(zip(("id", "job_id", "kind", "efm_version", "schema_id", "schema_version"), row))


def build_context(conn, job_id: str, efm_version: int, doc: dict, *, admitted=None,
                  with_blind: bool = True) -> Step10Context:
    from pg.analysis import step10_data as D
    from pg.prescribe.recommend import confirm_evidence

    info = D.client_info(conn, job_id)
    facts, exporter = D.fact_codes(conn, info.client_id)
    blind = D.accepted_blind(conn, job_id, efm_version) if with_blind else None

    def confirm(evidence: list[dict]) -> list[dict]:
        try:
            return confirm_evidence(conn, job_id, efm_version, evidence, admitted=admitted)
        except TivorError as err:
            return [{"confirmed": False, "reason": err.message} for _ in evidence]

    return Step10Context(
        view=LockedView(doc, country=info.country, fy_start_month=info.fy_start_month,
                      fy_week_end=info.fy_week_end), efm_version=efm_version,
        catalogue=D.analysis_questions(), mandatory=D.mandatory_question_ids(),
        not_received=frozenset(i["item_id"] for i in D.not_received(conn, job_id)),
        record_schema=D.record_schema(conn, job_id), areas=D.confirmed_areas(conn, job_id),
        questions=D.job_questions(conn, job_id), fact_codes=facts, exporter=exporter,
        blind=blind[1] if blind else None, industry_group=info.industry_group, confirm=confirm)


def refusal(problems: list[Problem], kind: str) -> TivorError:
    codes = [p.code for p in problems]
    reason = next((r for r in ("ABSENCE_CLAIM_FALSE", "EVIDENCE_UNCONFIRMED") if r in codes), "ANALYSIS_REFUSED")
    what = "blind analysis" if kind == "analyse_blind" else "analysis"
    n = len(problems)
    return TivorError("invalid", reason,
                      f"The {what} breaks {n} step-10 rule{'s' if n != 1 else ''}: {problems[0].text}"
                      + (f" (and {n - 1} more)" if n > 1 else "") + ".",
                      "Stop now. The work goes back for another try with these problems listed; after three tries "
                      "a person decides.",
                      # one free re-ask in the same session (owner, 2026-12-09): the session fixes the listed
                      # problems instead of the whole try being spent; a second refusal stands
                      details={"problems": [{"code": p.code, "text": p.text} for p in problems], "reaskable": True})


def handle_analysis(conn, task_or_ctx: Any, payload: dict | None = None) -> dict | None:
    """The owner handler of pg_submit_analysis (#68). Raises a TivorError (the submission is rejected and counts as
    a try) when any step-10 rule is broken; returns None when accepted (the pipeline stores the payload)."""
    from pg.analysis.input_gate import read_admitted_model, require_admitted

    task, payload = _unpack(task_or_ctx, payload)
    t = _task(conn, str(task["id"]))
    expected = KINDS.get(t["kind"])
    if expected is None:
        raise _schema_error("This piece of AI work is not step-10 analysis work.")
    if t["schema_id"] != expected[0] or t["schema_version"] not in expected[1]:
        raise _schema_error(f"A {t['kind']} task is submitted as {expected[0]}.{'/'.join(expected[1])}.")
    if t["efm_version"] is None:
        raise _schema_error("This analysis work names no locked model version.")
    admitted = require_admitted(conn, t["job_id"], t["efm_version"], purpose=PURPOSE)
    doc = read_admitted_model(admitted)
    ctx = build_context(conn, t["job_id"], t["efm_version"], doc, admitted=admitted,
                        with_blind=t["kind"] == "analyse")
    problems = check_breadth(payload, ctx) if t["kind"] == "analyse_blind" else check_analysis(payload, ctx)
    if problems:
        raise refusal(problems, t["kind"])
    return None
