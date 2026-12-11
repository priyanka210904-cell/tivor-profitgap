"""The shared "recommendation with proof" engine (CLAUDE.md W13, §9.2 item 107; 04 §6.8; 02 DDL `recommendations`,
`recommendation_evidence`, `question_options.recommended`).

    from pg.prescribe.recommend import confirm_evidence, store_recommendation, record_choice, view
    items = confirm_evidence(conn, job_id, efm_version, [{"kind": "metric", "ref": "revenue_invoiced@FY2024"}])
    rec = store_recommendation(conn, job_id=..., efm_version=3, subject_type="question", subject_id=q_id,
                               options=[{"key": "A", "effect_ref": "scn_a"}, {"key": "B", "effect_none_reason":
                               "no_figure_yet"}], recommended_option_key="A", strength="strong",
                               reasoning_tpl="...", counter_evidence_tpl="...", would_change_if_tpl="...",
                               evidence=[...], created_by_task=task_id)          # or created_by_rule=...
    rec.status                                   # 'shown' | 'blocked'
    record_choice(conn, rec.rec_id, user_id, "B", "the person's reason")   # a different choice needs a reason
    view(conn, rec.rec_id)                       # the plain block in the 04 §6.8 order; never a blocked one

Rules (04 §6.8):
1. Code confirms every cited figure before the block is shown. `metric`: the id must resolve in the admitted locked
   model of that EFM version and must not be `not_measurable`; its printed value is the `pg.core.format` display
   string with its V / D / A tag, e.g. "$1,000 (V)". An A-tagged figure is valid proof; rule 3 caps the strength. `file_locator`: code re-reads the spot in this
   job's stored original through the hook `locator_reread` (services/orchestrator/hooks.py; the re-read service is
   another owner's part); it must be a file of this job; without the hook the item is unconfirmed. ANY unconfirmed
   item blocks the recommendation: it is stored with status `blocked`, never shown, and listed for sign-off.
2. The AI never types a figure: reasoning, counter-evidence and "would change if" pass the numeral scan of the
   submit path (services.mcp.submit.numeral_scan, 04 §14.3); an evidence item may hold only `kind` and `ref`.
3. Strength caps: every item A -> weak; any item A -> moderate; strong needs a V or D item and no open blocking
   tester finding on a cited file. Code lowers an over-strong strength and records the change (never refuses).
4. Options are kept in their given (fixed) order with a code-computed effect reference or a reason why there is
   none; the recommended option is not moved or marked among them.
6. The person decides; a different choice needs a reason and goes on the sign-off list (04 §16 group 10).
Numbers are strings or Decimal, never float (N3).
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from typing import Any

from pg.analysis.input_gate import AdmittedModel, read_admitted_model, require_admitted
from pg.audit import append, append_now, holds_chain_lock
from pg.core.errors import TivorError
from pg.core.format import fmt
from pg.core.log import get_logger

log = get_logger(__name__)

PURPOSE = "prescribe.recommend"
STRENGTHS = ("weak", "moderate", "strong")                       # weakest first
SUBJECT_TYPES = frozenset({"question", "escalation", "issue", "signoff_item", "disagreement", "playbook_action",
                           "solution_action", "solution", "build_check", "forecast_impact", "forecast_action"})
NO_OPTION_SUBJECTS = frozenset({"playbook_action", "solution_action", "forecast_impact"})   # option_id NULL (0017)
FIXED_OPTION_KEYS = {"signoff_item": ("ok", "send_back", "note"), "disagreement": ("source_value", "cannot_settle"),
                     "build_check": ("yes", "not_now")}                                    # 02 DDL comments
EVIDENCE_KINDS = frozenset({"file_locator", "metric"})   # pattern / component / past_build: solution.v1 and
                                                          # build_spec.v1 only (04 §6.8 Extensions; P3)
SUBJECT_EVIDENCE_KINDS = {                               # 04 §6.7a.2-3; 0002 recommendation_evidence.kind comment
    "solution": frozenset({"file_locator", "metric", "pattern"}),
    "build_check": frozenset({"pattern", "component", "past_build", "metric"}),
}
ONE_OPTION_SUBJECTS = frozenset({"solution",             # a problem with no candidate pattern: manual_only alone
                                 "forecast_action"})     # 0017 / 04 §6.7a.6: act_now alone (D91)
EFFECT_NONE_REASONS = frozenset({"no_figure_yet", "not_a_number"})      # question_options.effect_none_reason
FIGURE_TAGS = frozenset({"V", "D", "A"})                 # 04 §7.3: every measurable figure carries one of these
PROVED_TAGS = frozenset({"V", "D"})                      # rule 3: strong needs at least one of these
TESTER_BLOCKING = frozenset({"recommendation_unsupported", "recommendation_not_strongest",
                             "counter_evidence_missing", "options_not_neutral"})            # 04 §6.8 rule 5
OPEN_FINDING = ("open", "confirmed", "sent_to_third_method")
NO_REREAD = "the re-read service is not available"

_KEY = re.compile(r"^[A-Za-z0-9_]{1,40}$")
_METRIC_REF = re.compile(r"^([a-z][a-z0-9_]*)@([A-Za-z0-9-]+)$")
_LOCATOR_KEYS = ("page", "line", "sheet", "cell", "row", "field", "part", "path", "xpath")
_FORMATS = frozenset({"money", "money_full", "money_lakh", "money_cr", "money_k", "money_m", "money_short", "pct",
                      "points", "count", "days", "ratio"})
_TYPE_FORMAT = {"money": "money", "ratio": "pct", "pct": "pct", "count": "count", "per_unit": "money_full", "days": "days"}


@dataclass(frozen=True)
class StoredRecommendation:
    rec_id: str
    status: str                         # shown | blocked
    strength: str                       # after the code caps (rule 3)
    strength_submitted: str
    strength_note: str | None           # why code lowered it; None when unchanged
    items: tuple[dict, ...]             # confirm_evidence results, in order
    block_reason: str | None


# --- small helpers -----------------------------------------------------------------------------------------------

def _schema(message: str, fix: str = "Send the recommendation again in the agreed shape.") -> TivorError:
    return TivorError("invalid", "SCHEMA", message, fix)


def _text(value) -> str | None:
    return bytes(value).decode("utf-8", "replace") if value is not None else None


def _find_float(value: Any, where: str) -> str | None:
    if isinstance(value, float):
        return where
    if isinstance(value, dict):
        for k, v in value.items():
            hit = _find_float(v, f"{where}.{k}")
            if hit:
                return hit
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            hit = _find_float(v, f"{where}[{i}]")
            if hit:
                return hit
    return None


def _sha(value: Any) -> bytes:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()).digest()


def _is_uuid(value: Any) -> bool:
    try:
        uuid.UUID(str(value))
        return True
    except ValueError:
        return False


def _job(conn, job_id: str) -> str:
    row = conn.execute("SELECT client_id::text FROM jobs WHERE id = %s", (job_id,)).fetchone() \
        if _is_uuid(job_id) else None
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That job was not found.", "Check the job id.")
    return row[0]


def _metric_ref(ref: Any) -> tuple[str, str] | None:
    if isinstance(ref, str):
        m = _METRIC_REF.match(ref)
        return (m.group(1), m.group(2)) if m else None
    if isinstance(ref, dict) and set(ref) == {"metric_id", "period_id"} \
            and all(isinstance(v, str) and v for v in ref.values()):
        return ref["metric_id"], ref["period_id"]
    return None


def _check_evidence_shape(evidence: Any, kinds: frozenset[str] = EVIDENCE_KINDS) -> None:
    if not isinstance(evidence, list) or not 1 <= len(evidence) <= 8:
        raise _schema("A recommendation needs between one and eight proof items.")
    for i, item in enumerate(evidence):
        if not isinstance(item, dict) or set(item) != {"kind", "ref"}:
            raise _schema(f"Proof item {i + 1} must hold only its kind and where it comes from; code fills the "
                          "printed value itself.")
        if item["kind"] not in kinds:
            raise _schema(f"Proof item {i + 1} has a kind not allowed here; use "
                          f"{' or '.join(sorted(kinds))}.")
        if item["kind"] not in EVIDENCE_KINDS and (not isinstance(item["ref"], str) or not item["ref"]):
            raise _schema(f"Proof item {i + 1} must name what it cites by its id.")
        if item["kind"] == "metric" and _metric_ref(item["ref"]) is None:
            raise _schema(f"Proof item {i + 1} must name a metric as <metric_id>@<period_id>.")
        if item["kind"] == "file_locator" and not isinstance(item["ref"], dict):
            raise _schema(f"Proof item {i + 1} must give the place in the file as a locator object.")


# --- 1. confirm_evidence (04 §6.8 rule 1) ------------------------------------------------------------------------

def _definitions():
    try:
        from pg.analysis.financial_metrics import load_definitions
        return load_definitions()
    except Exception:               # no registry file at all: the model's own type decides the format
        return None


def _display(metric: dict, currency: str, defs) -> str:
    defn = defs.by_id.get(metric["id"]) if defs is not None else None
    spec = dict(defn.display or {}) if defn is not None else {}
    fmt_id = spec.get("format") or (defn.type if defn is not None else None)
    if fmt_id not in _FORMATS:
        fmt_id = _TYPE_FORMAT.get(metric["type"])
    if fmt_id is None:
        raise ValueError(f"a {metric['type']} figure has no single display value")
    if fmt_id == "pct":
        return fmt(metric["value"], "pct", precision=int(spec.get("precision", 1)), sign=bool(spec.get("sign", False)))
    return fmt(metric["value"], fmt_id, currency=currency)


def _model(conn, job_id: str, efm_version: int, admitted: AdmittedModel | None) -> tuple[dict | None, str | None]:
    try:
        if admitted is None:
            admitted = require_admitted(conn, job_id, efm_version, purpose=PURPOSE)
        elif admitted.job_id != job_id or admitted.efm_version != efm_version:
            return None, "the admitted figures given are for another job or version"
        return read_admitted_model(admitted), None
    except TivorError as err:
        if err.reason == "TRANSACTION_ORDER":
            raise
        return None, f"the locked figures of version {efm_version} are not open for analysis ({err.message})"


def _confirm_metric(ref: Any, doc: dict | None, model_problem: str | None, defs) -> dict:
    metric_id, period_id = _metric_ref(ref)
    out = {"kind": "metric", "ref": {"metric_id": metric_id, "period_id": period_id}, "confirmed": False,
           "printed_value": None, "tag": None, "reason": None}
    if doc is None:
        return out | {"reason": model_problem}
    m = next((x for x in doc["metrics"] if x.get("id") == metric_id and x.get("period") == period_id), None)
    if m is None:
        return out | {"reason": f"{metric_id} for {period_id} is not in the locked figures"}
    out["tag"] = m.get("tag")
    if m.get("status") == "not_measurable" or m.get("value") is None:
        return out | {"reason": f"{metric_id} for {period_id} is not measurable from these files"}
    if m.get("tag") not in FIGURE_TAGS:
        return out | {"reason": f"{metric_id} for {period_id} has no V, D or A tag in the locked figures"}
    try:
        shown = _display(m, doc["currency"], defs)
    except (ValueError, ArithmeticError) as err:
        return out | {"reason": f"{metric_id} for {period_id} can't be shown as one figure ({err})"}
    return out | {"confirmed": True, "printed_value": f"{shown} ({m['tag']})"}


def _confirm_locator(conn, job_id: str, ref: dict) -> dict:
    """04 §6.8 rule 1 for a place in an original. An AI's locator names no file (the locked schemas have no field
    for it; owner 2026-10-26, gap 3 option A 2026-11-23): code re-reads the place in every file of the job and
    confirms it only when exactly one file prints something there; a place printed in two or more files cannot say
    which one it proves, so it is refused, never guessed (as pg.compute.match_questions._reread). A locator code
    built itself may carry `file_id`; then that file only. The confirmed ref carries the file code found."""
    out = {"kind": "file_locator", "ref": ref, "confirmed": False, "printed_value": None, "tag": None, "reason": None}
    file_id = ref.get("file_id")
    if file_id is not None:
        if not _is_uuid(file_id) or conn.execute("SELECT 1 FROM files WHERE id = %s AND job_id = %s",
                                                 (str(file_id), job_id)).fetchone() is None:
            return out | {"reason": "the place cited is not in one of this job's files"}
        files = [str(file_id)]
    else:
        files = [str(r[0]) for r in conn.execute("SELECT id FROM files WHERE job_id = %s ORDER BY id", (job_id,))]
        if not files:
            return out | {"reason": "this job has no files to find the place in"}
    from services.orchestrator import hooks      # the plug-in points live with the orchestrator (02 §9.3)

    reread = hooks.get("locator_reread")
    if reread is None:
        return out | {"reason": NO_REREAD}
    hits = []
    for fid in files:
        try:
            printed = reread(conn, job_id, dict(ref, file_id=fid))
        except TivorError as err:              # one file unread: code cannot tell the place is in one file only
            return out | {"reason": f"the spot could not be re-read ({err.message})"}
        if isinstance(printed, str) and printed.strip():
            hits.append((fid, printed))
    if not hits:
        return out | {"reason": "nothing is printed at that place in this job's files"}
    if len(hits) > 1:
        return out | {"reason": "the place is printed in more than one of this job's files, and the proof names "
                                "none of them, so code cannot tell which one it proves"}
    fid, printed = hits[0]
    return out | {"ref": dict(ref, file_id=fid), "confirmed": True, "printed_value": printed}


def confirm_evidence(conn, job_id: str, efm_version: int, evidence: list[dict], *,
                     admitted: AdmittedModel | None = None, kinds: frozenset[str] = EVIDENCE_KINDS,
                     confirm_other: Any = None) -> list[dict]:
    """Code confirms every cited figure (04 §6.8 rule 1). Returns, per item in order, {kind, ref (normalised),
    confirmed, printed_value (code-read text or None), tag (V / D / A for metrics, else None), reason (None when
    confirmed)}. Never raises for an unconfirmable item; a bad shape raises SCHEMA. Runs the analysis input gate
    when a metric is cited (on its own connection), so call it before this transaction writes the audit log."""
    _check_evidence_shape(evidence, kinds)
    hit = _find_float(evidence, "evidence")
    if hit:
        raise _schema(f"{hit} is a float; every value must be text.")
    doc, problem, defs = None, None, None
    if any(i["kind"] == "metric" for i in evidence):
        doc, problem = _model(conn, job_id, efm_version, admitted)
        defs = _definitions() if doc is not None else None
    return [_confirm_metric(i["ref"], doc, problem, defs) if i["kind"] == "metric"
            else _confirm_locator(conn, job_id, i["ref"]) if i["kind"] == "file_locator"
            else _confirm_other(i, confirm_other) for i in evidence]


def _confirm_other(item: dict, confirm_other: Any) -> dict:
    """pattern / component / past_build (solution.v1, build_spec.v1): confirmed by the owning module's callback
    (pg.prescribe.solutions), which returns {confirmed, printed_value, tag, reason}; without one, unconfirmed."""
    out = {"kind": item["kind"], "ref": item["ref"], "confirmed": False, "printed_value": None, "tag": None,
           "reason": "nothing here can confirm this kind of proof"}
    if confirm_other is None:
        return out
    got = confirm_other(item) or {}
    return out | {k: got.get(k, out[k]) for k in ("confirmed", "printed_value", "tag", "reason")}


# --- rule 3: strength caps -----------------------------------------------------------------------------------------

def cap_strength(submitted: str, tags: list[str | None], *, open_blocking_on_cited_file: bool = False
                 ) -> tuple[str, str | None]:
    """04 §6.8 rule 3 (default, owner can change). `tags`: one per proof item (V / D / A; a re-read file value
    counts as V). Returns (strength, why it was lowered or None)."""
    allowed, why = "strong", None
    if tags and all(t == "A" for t in tags):
        allowed, why = "weak", "every proof item is an assumption"
    elif any(t == "A" for t in tags):
        allowed, why = "moderate", "a proof item is an assumption"
    elif not any(t in PROVED_TAGS for t in tags):
        allowed, why = "moderate", "no proof item is a verified or derived figure"
    elif open_blocking_on_cited_file:
        allowed, why = "moderate", "a cited file has an open blocking tester finding"
    if STRENGTHS.index(submitted) > STRENGTHS.index(allowed):
        return allowed, why
    return submitted, None


def _open_blocking(conn, job_id: str, items: list[dict]) -> bool:
    files = [str(i["ref"]["file_id"]) for i in items if i["kind"] == "file_locator" and i["confirmed"]]
    if not files:
        return False
    return conn.execute(
        """SELECT EXISTS (SELECT 1 FROM findings WHERE job_id = %s AND file_id = ANY(%s::uuid[])
                          AND severity = 'blocking' AND status = ANY(%s))""",
        (job_id, files, list(OPEN_FINDING))).fetchone()[0]


# --- options --------------------------------------------------------------------------------------------------------

def _check_options(subject_type: str, options: Any, recommended: Any) -> list[dict]:
    if subject_type in NO_OPTION_SUBJECTS:
        if options or recommended is not None:
            raise _schema("This kind of recommendation has no options to choose between.")
        return []
    low = 1 if subject_type in ONE_OPTION_SUBJECTS else 2
    if not isinstance(options, list) or not low <= len(options) <= 4:
        raise _schema("A recommendation needs between two and four options." if low == 2 else
                      "A recommendation needs between one and four options.")
    seen, out = set(), []
    for i, o in enumerate(options):
        if not isinstance(o, dict) or not set(o) <= {"key", "label", "effect_ref", "effect_none_reason"}:
            raise _schema(f"Option {i + 1} has fields that are not allowed.")
        key, ref, none = o.get("key"), o.get("effect_ref"), o.get("effect_none_reason")
        if not isinstance(key, str) or not _KEY.match(key) or key in seen:
            raise _schema(f"Option {i + 1} needs its own short key.")
        if subject_type == "question" and key not in ("A", "B", "C", "D"):
            raise _schema("A question's options are A to D.")
        if (ref is None) == (none is None):
            raise _schema(f"Option {key} needs either its code-computed effect or the reason it has none.")
        if ref is not None and (not isinstance(ref, str) or not ref):
            raise _schema(f"Option {key}'s effect must be the id of a code-computed effect.")
        if none is not None and none not in EFFECT_NONE_REASONS:
            raise _schema(f"Option {key}'s reason for having no effect must be one of "
                          f"{', '.join(sorted(EFFECT_NONE_REASONS))}.")
        if o.get("label") is not None and not isinstance(o["label"], str):
            raise _schema(f"Option {key}'s label must be text.")
        seen.add(key)
        out.append({"key": key, "label": o.get("label"), "effect_ref": ref, "effect_none_reason": none})
    if recommended not in seen:
        raise _schema("The recommended option must be one of the options.")
    return out


def _question_options(conn, job_id: str, question_id: str) -> list[dict]:
    if not _is_uuid(question_id) or conn.execute("SELECT 1 FROM questions WHERE id = %s AND job_id = %s",
                                                 (question_id, job_id)).fetchone() is None:
        raise TivorError("not_found", "NOT_FOUND", "That question was not found in this job.", "Check the question id.")
    return [{"key": k.strip(), "label": _text(label), "effect_ref": ref, "effect_none_reason": none}
            for k, label, ref, none in conn.execute(
                """SELECT option_key, label_enc, effect_ref, effect_none_reason FROM question_options
                   WHERE question_id = %s ORDER BY option_key""", (question_id,)).fetchall()]


def _known_keys(conn, subject_type: str, subject_id: str) -> tuple[str, ...] | None:
    if subject_type == "question":
        return tuple(r[0].strip() for r in conn.execute(
            "SELECT option_key FROM question_options WHERE question_id = %s ORDER BY option_key", (subject_id,)))
    if subject_type == "escalation":
        row = conn.execute("SELECT choices FROM escalations WHERE id = %s", (subject_id,)).fetchone()
        return tuple(row[0]) if row else None
    return FIXED_OPTION_KEYS.get(subject_type)


# --- 2. store_recommendation ----------------------------------------------------------------------------------------

def _refuse(conn, err: TivorError, *, job_id: str, client_id: str, task_id: str | None) -> TivorError:
    """The refusal is committed on its own, so it stays on record, unless this transaction has already written to the
    audit log (e.g. the job engine's tick): a second connection would then wait for this transaction's chain lock for
    ever, so the refusal is written here, with the rest of this transaction (as services.orchestrator.queue does)."""
    row = dict(actor_kind="code", channel="code", action="recommendation.store", outcome="refused", job_id=job_id,
               client_id=client_id, task_id=task_id, reason=f"{err.reason}: {err.message}")
    if holds_chain_lock(conn):
        append(conn, **row)
    else:
        append_now(**row)
    return err


def store_recommendation(conn, *, job_id: str, efm_version: int, subject_type: str, subject_id: str,
                         options: list[dict], recommended_option_key: str | None, strength: str, reasoning_tpl: str,
                         counter_evidence_tpl: str, would_change_if_tpl: str, evidence: list[dict],
                         created_by_task: str | None = None, created_by_rule: str | None = None,
                         admitted: AdmittedModel | None = None, confirm_other: Any = None) -> StoredRecommendation:
    """Validate, confirm every proof item, cap the strength, and store the block (`recommendations` +
    `recommendation_evidence` + an audit row) inside the caller's transaction. Any unconfirmed item -> stored as
    `blocked` (never shown). A bad shape or a typed number is refused (SCHEMA / NUMERAL_SCAN) and nothing is
    stored; the refusal is audited. A previous live block for the same subject is superseded. Subjects `solution`
    and `build_check` also take proof kinds pattern / component / past_build, confirmed by `confirm_other`."""
    client_id = _job(conn, job_id)
    kinds = SUBJECT_EVIDENCE_KINDS.get(subject_type, EVIDENCE_KINDS)
    try:
        if subject_type not in SUBJECT_TYPES:
            raise _schema("That is not a kind of decision that takes a recommendation.")
        if not _is_uuid(subject_id):
            raise _schema("The decision the recommendation belongs to must be given by its id.")
        if strength not in STRENGTHS:
            raise _schema("Strength must be strong, moderate or weak.")
        if (created_by_task is None) == (created_by_rule is None):
            raise _schema("A recommendation is made either by one AI task or by one code rule.")
        hit = _find_float({"options": options, "evidence": evidence}, "recommendation")
        if hit:
            raise _schema(f"{hit} is a float; every value must be text.")
        opts = _check_options(subject_type, options, recommended_option_key)
        _check_evidence_shape(evidence, kinds)
        texts = {"reasoning": reasoning_tpl, "counter-evidence": counter_evidence_tpl,
                 "what would change our mind": would_change_if_tpl}
        for name, text in texts.items():
            if not isinstance(text, str) or not text.strip():
                raise _schema(f"The {name} text is missing.")
        from services.mcp.submit import numeral_scan        # the one numeral rule of the submit path (04 §14.3)

        typed = [hit for text in texts.values() for hit in numeral_scan(text)]
        if typed:
            raise TivorError("invalid", "NUMERAL_SCAN", "The text has typed numbers; numbers come only from code "
                             "placeholders and proof items.",
                             "Replace each typed figure with a placeholder or a proof item.",
                             details={"count": str(len(typed))})
        if subject_type == "question":
            stored = _question_options(conn, job_id, subject_id)
            if [(o["key"], o["effect_ref"], o["effect_none_reason"]) for o in stored] != \
                    [(o["key"], o["effect_ref"], o["effect_none_reason"]) for o in opts]:
                raise _schema("The options do not match the question's own options and effects.")
    except TivorError as err:
        raise _refuse(conn, err, job_id=job_id, client_id=client_id, task_id=created_by_task)

    items = confirm_evidence(conn, job_id, efm_version, evidence, admitted=admitted, kinds=kinds,
                             confirm_other=confirm_other)
    unconfirmed = [i for i in items if not i["confirmed"]]
    status = "blocked" if unconfirmed else "shown"
    block_reason = (f"{len(unconfirmed)} of {len(items)} proof items could not be confirmed: "
                    + "; ".join(i["reason"] for i in unconfirmed)) if unconfirmed else None
    tags = [i["tag"] or "V" for i in items if i["confirmed"]]       # a re-read file value counts as V
    final, why = cap_strength(strength, tags, open_blocking_on_cited_file=_open_blocking(conn, job_id, items))

    # supersede the live block of this subject (rule 7: re-made)
    old = [r[0] for r in conn.execute(
        """UPDATE recommendations SET status = 'superseded' WHERE subject_type = %s AND subject_id = %s
           AND status IN ('pending_confirm', 'shown') RETURNING id::text""", (subject_type, subject_id)).fetchall()]
    rec_id = str(conn.execute(
        """INSERT INTO recommendations (job_id, client_id, subject_type, subject_id, option_id, strength,
                                        reasoning_enc, counter_evidence_enc, flip_condition_enc, created_by_task,
                                        created_by_rule, efm_version, status)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'pending_confirm') RETURNING id""",
        (job_id, client_id, subject_type, subject_id, recommended_option_key, final, reasoning_tpl.encode(),
         counter_evidence_tpl.encode(), would_change_if_tpl.encode(), created_by_task, created_by_rule,
         efm_version)).fetchone()[0])
    for n, item in enumerate(items, start=1):
        conn.execute(
            """INSERT INTO recommendation_evidence (rec_id, client_id, ordinal, kind, ref, printed_value_enc, confirmed,
                                                    confirm_note, confirmed_at)
               VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s, %s, CASE WHEN %s THEN now() END)""",
            (rec_id, client_id, n, item["kind"], json.dumps(item["ref"]), (item["printed_value"] or "").encode(),
             item["confirmed"], item["reason"], item["confirmed"]))
    conn.execute("UPDATE recommendations SET status = %s WHERE id = %s", (status, rec_id))
    if subject_type == "question":
        conn.execute("UPDATE question_options SET recommended = (%s AND option_key = %s) WHERE question_id = %s",
                     (status == "shown", recommended_option_key, subject_id))

    audit = {"job_id": job_id, "client_id": client_id, "task_id": created_by_task}
    append(conn, actor_kind="code", channel="code", action="recommendation.store", outcome="ok",
           input_sha256=_sha({"subject": [subject_type, subject_id], "options": opts, "evidence": evidence,
                              "strength": strength, "rule": created_by_rule}),
           output_sha256=_sha({"rec_id": rec_id, "status": status, "items": items}),
           reason=(f"{status} as {final}" + (f"; {block_reason}" if block_reason else "")
                   + (f"; superseded {len(old)} earlier" if old else "")), **audit)
    if final != strength:
        note = f"strength lowered from {strength} to {final}: {why}"
        append(conn, actor_kind="code", channel="code", action="recommendation.strength_lowered", outcome="ok",
               reason=note, **audit)
        log.info("recommendation strength lowered", extra={"rec_id": rec_id, "from": strength, "to": final})
    return StoredRecommendation(rec_id=rec_id, status=status, strength=final, strength_submitted=strength,
                                strength_note=(f"lowered from {strength} to {final}: {why}" if final != strength
                                               else None),
                                items=tuple(items), block_reason=block_reason)


# --- rule 5: the step's tester ---------------------------------------------------------------------------------------

def record_tester_verdict(conn, rec_id: str, *, tester_task: str | None, finding_kinds: list[str]) -> dict:
    """The step's tester checked the four points (04 §6.8 rule 5). A finding of any of the four blocking kinds
    blocks the recommendation (never shown; listed for sign-off)."""
    if not isinstance(finding_kinds, list) or not all(isinstance(k, str) for k in finding_kinds):
        raise _schema("Finding kinds must be a list of names.")
    row = _rec(conn, rec_id)
    if row["status"] not in ("pending_confirm", "shown"):
        raise TivorError("changed", "VERSION_MOVED", "This recommendation is no longer live.", "Read it again.")
    bad = sorted(set(finding_kinds) & TESTER_BLOCKING)
    status = "blocked" if bad else row["status"]
    conn.execute("UPDATE recommendations SET tester_task = %s, tester_passed = %s, status = %s WHERE id = %s",
                 (tester_task, not bad, status, rec_id))
    if bad and row["subject_type"] == "question":
        conn.execute("UPDATE question_options SET recommended = false WHERE question_id = %s", (row["subject_id"],))
    append(conn, actor_kind="code", channel="code", action="recommendation.tester", outcome="ok",
           job_id=row["job_id"], client_id=row["client_id"], task_id=tester_task,
           reason=("blocked by the tester: " + ", ".join(bad)) if bad else "tester passed")
    return {"rec_id": rec_id, "status": status, "tester_passed": not bad, "findings": bad}


# --- 3. record_choice ----------------------------------------------------------------------------------------------

def _rec(conn, rec_id: str, *, lock: bool = False) -> dict:
    row = conn.execute(
        f"""SELECT job_id::text, client_id::text, subject_type, subject_id::text, option_id, strength, status,
                   reasoning_enc, counter_evidence_enc, flip_condition_enc, efm_version, tester_passed,
                   decided_option_id, followed, override_reason_enc, decided_by::text, decided_at
            FROM recommendations WHERE id = %s{' FOR UPDATE' if lock else ''}""", (rec_id,)).fetchone() \
        if _is_uuid(rec_id) else None
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That recommendation was not found.", "Check its id.")
    keys = ("job_id", "client_id", "subject_type", "subject_id", "option_id", "strength", "status", "reasoning",
            "counter_evidence", "flip", "efm_version", "tester_passed", "decided_option_id", "followed",
            "override_reason", "decided_by", "decided_at")
    out = dict(zip(keys, row))
    for k in ("reasoning", "counter_evidence", "flip", "override_reason"):
        out[k] = _text(out[k])
    return out


def record_choice(conn, rec_id: str, user_id: str, chosen_option_key: str, reason: str | None, *,
                  via: str = "web") -> dict:
    """The person decides (04 §6.8 rule 6). A choice different from the recommended option needs a reason; it is
    stored with followed = false and shows on the sign-off list (04 §16 group 10). One decision per block."""
    row = _rec(conn, rec_id, lock=True)
    if row["status"] != "shown":
        raise TivorError("changed", "VERSION_MOVED", "This recommendation is not shown, so it takes no choice.",
                         "Record the person's decision on the decision itself; the blocked recommendation is listed "
                         "for sign-off.")
    if row["decided_option_id"] is not None:
        raise TivorError("changed", "VERSION_MOVED", "A person already decided this one.", "Read it again.")
    if row["subject_type"] in NO_OPTION_SUBJECTS:
        raise _schema("This recommendation has no options to choose between.")
    keys = _known_keys(conn, row["subject_type"], row["subject_id"])
    if not isinstance(chosen_option_key, str) or not _KEY.match(chosen_option_key) \
            or (keys is not None and chosen_option_key not in keys):
        raise _schema("That choice is not one of the options.", "Choose one of the options shown.")
    followed = chosen_option_key == row["option_id"]
    if reason is not None and not isinstance(reason, str):
        raise _schema("The reason must be text.")
    reason = (reason or "").strip()
    if not followed and not reason:
        raise _schema("A choice different from our recommendation needs the person's reason.",
                      "Ask the person why, and pass it as the reason.")
    conn.execute(
        """UPDATE recommendations SET decided_option_id = %s, followed = %s, override_reason_enc = %s,
                  decided_by = %s, decided_at = now() WHERE id = %s""",
        (chosen_option_key, followed, None if followed else reason.encode(), user_id, rec_id))
    append(conn, actor_kind="person", channel=via, action="recommendation.decide", outcome="ok", user_id=user_id,
           job_id=row["job_id"], client_id=row["client_id"],
           reason="followed our recommendation" if followed else "chose differently; listed for sign-off")
    return {"rec_id": rec_id, "chosen_option_key": chosen_option_key, "followed": followed, "signoff": not followed}


def signoff_group10(conn, job_id: str) -> list[dict]:
    """04 §16 group 10: every decision against our recommendation (with the person's reason and the proof), and
    every judgement whose recommendation was blocked."""
    out = []
    for rec_id, subject_type, subject_id, option_id, status, decided, followed, why in conn.execute(
            """SELECT id::text, subject_type, subject_id::text, option_id, status, decided_option_id, followed,
                      override_reason_enc FROM recommendations
               WHERE job_id = %s AND (followed = false OR status = 'blocked') ORDER BY created_at, id""",
            (job_id,)).fetchall():
        proof = [{"kind": k, "ref": r, "printed_value": _text(p) or None, "confirmed": c, "reason": n}
                 for k, r, p, c, n in conn.execute(
                     """SELECT kind, ref, printed_value_enc, confirmed, confirm_note FROM recommendation_evidence
                        WHERE rec_id = %s ORDER BY ordinal""", (rec_id,)).fetchall()]
        item = {"rec_id": rec_id, "subject_type": subject_type, "subject_id": subject_id, "recommended": option_id,
                "proof": proof}
        if status == "blocked":
            out.append(item | {"kind": "blocked", "reason": _block_reason(proof)})
        else:
            out.append(item | {"kind": "decided_against", "chosen": decided, "reason": _text(why)})
    return out


def _block_reason(proof: list[dict]) -> str:
    bad = [p["reason"] for p in proof if not p["confirmed"]]
    if bad:
        return "A figure behind the recommendation could not be confirmed: " + "; ".join(bad)
    return "The step's tester found a problem with this recommendation."


# --- 4. view ---------------------------------------------------------------------------------------------------------

def _source(kind: str, ref: dict, efm_version: int | None) -> str:
    if kind == "metric":
        return f"{ref['metric_id']}, {ref['period_id']}, in the locked figures (version {efm_version})"
    if kind not in EVIDENCE_KINDS:                            # pattern / component / past_build: an id (P3)
        return {"pattern": "solution pattern", "component": "reusable component",
                "past_build": "past build"}.get(kind, kind) + f" {ref}"
    where = ", ".join(f"{k} {ref[k]}" for k in _LOCATOR_KEYS if k in ref)
    return f"file {ref.get('file_id')}" + (f", {where}" if where else "")


def view(conn, rec_id: str, *, options: list[dict] | None = None) -> dict:
    """The plain block in the 04 §6.8 order: options neutrally with their effects, "Our recommendation" with its
    strength, why, the proof (printed value + where it comes from, each a link target), what would change our mind,
    and the person's choice. A blocked recommendation is never shown: the reason comes back instead.
    `options`: the subject's options, required unless the subject keeps them itself (questions)."""
    row = _rec(conn, rec_id)
    proof_rows = conn.execute(
        """SELECT kind, ref, printed_value_enc, confirmed, confirm_note FROM recommendation_evidence WHERE rec_id = %s
           ORDER BY ordinal""", (rec_id,)).fetchall()
    proof = [{"kind": k, "ref": r, "printed_value": _text(p) or None, "confirmed": c, "reason": n}
             for k, r, p, c, n in proof_rows]
    head = {"rec_id": rec_id, "subject_type": row["subject_type"], "subject_id": row["subject_id"]}
    if row["status"] == "blocked":
        return {"status": "blocked", "reason": _block_reason(proof),
                "unconfirmed": [{"kind": p["kind"], "ref": p["ref"], "reason": p["reason"]}
                                for p in proof if not p["confirmed"]]} | head
    if row["status"] != "shown" or not proof or not all(p["confirmed"] for p in proof):
        raise TivorError("changed", "VERSION_MOVED", "This recommendation is not shown any more.",
                         "Read the decision again for its current recommendation.")
    if row["subject_type"] == "question":
        opts = _question_options(conn, row["job_id"], row["subject_id"])
    elif row["subject_type"] in NO_OPTION_SUBJECTS:
        opts = []
    elif options is None:
        raise _schema("Pass the options of this decision; only questions keep their options with them.")
    else:
        opts = _check_options(row["subject_type"], options, row["option_id"])
    decision = None
    if row["decided_option_id"] is not None:
        decision = {"chosen_option_key": row["decided_option_id"], "followed": row["followed"],
                    "reason": row["override_reason"], "decided_by": row["decided_by"],
                    "decided_at": row["decided_at"].isoformat() if row["decided_at"] else None}
    return {
        "status": "shown",
        "options": [{"key": o["key"], "label": o["label"], "effect": o["effect_ref"],
                     "effect_none_reason": o["effect_none_reason"]} for o in opts],
        "recommendation": {"title": "Our recommendation", "option_key": row["option_id"], "strength": row["strength"]},
        "why": row["reasoning"],
        "proof": [{"kind": p["kind"], "printed_value": p["printed_value"],
                   "source": _source(p["kind"], p["ref"], row["efm_version"]), "link": p["ref"]} for p in proof],
        "what_would_change_our_mind": {"counter_evidence": row["counter_evidence"], "would_change_if": row["flip"]},
        "decision": decision,
    } | head
