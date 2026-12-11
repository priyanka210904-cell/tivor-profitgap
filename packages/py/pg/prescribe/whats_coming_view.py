"""What's coming (sub-step 10c) after the gate: the display hand-off and the team reads behind tools #127-#135
(15-FORECAST-TEAM §3, §8, §9, §10.6, §11.4-§11.5, §13.1, §13.3; 04 block 5b rules, the data-notes line, §16 group 16;
CLAUDE.md §9.2 items 107, 120, 132; N1, N3, N5, U2, W4).

    from pg.prescribe import whats_coming_view as wc
    wc.block_5b(conn, job_id)          # dashboard block 5b data: SHOWN items only (or left out, with the data-notes line)
    wc.section_2a(conn, job_id)        # playbook section 2a data: the same shown items, in the fixed outline
    wc.data_note(conn, job_id)         # the data-notes line (forecast_off / skip_forecast / show_forecasts_only) or None
    wc.team_view(conn, job_id)         # Job page: shown and held back (with reasons), can't-forecast notes
    wc.signoff_group16(conn, job_id)   # sign-off list group 16
    wc.forecast_list / forecast_detail / backtest_view / impacts_view / action_preview / lastcheck_view / track_record
    wc.check_event / add_event         # #133 known events (prepare -> the person confirms)

Rules kept here:
- Client views (block 5b, section 2a) carry only impacts whose status is 'shown' (G10c passed). Held-back, proposed and
  candidate impacts, task ids and statuses never reach them (15 §3.4, FC-30). Every item is a forecast: label
  "Forecast", tag A and the fixed note.
- Code makes every figure: this module only reads what compute (10c-1) and the impact part (10c-2) stored, and fills
  placeholders through pg.prescribe.forecast_impacts.Renderer. The what-if re-runs code's own rule on the stored error
  replays; it never saves anything and refuses a lever outside its registered range or off its step (SCHEMA).
- Every number in a result is a string (N3); the technical words of "How we tested this" stay in `how_we_tested`
  (the data-technical region) and in backtest_view (#129) only.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import uuid
from collections import Counter
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable

from pg.core.errors import TivorError, not_found
from pg.core.format import fmt
from pg.prescribe import forecast_impacts as fi
from pg.prescribe import radar

DATA_NOTE_NOT_PREPARED = "What's coming was not prepared for this job."
DATA_NOTE_FORECASTS_ONLY = ("What's coming shows the forecasts only for this job: no impacts or actions were "
                            "prepared.")
SECTION_2A_TITLE = "2a. What's coming: the next months"
SECTION_2A_INTRO = ("This section looks ahead. Code worked out each forecast from your records and tested it on your "
                    "own past; the ranges show where the figure landed most of the time in those tests. These are "
                    "forecasts, not promises. None of them changes the diagnosis above.")
NOT_READY = "Not ready yet: What's coming is worked out after the analysis and checked separately."
HELD_BACK_STATUS = "Held back; not shown to the client"
REASON_TEXT = {
    "weaker": "Left out because the impacts shown are stronger.",
    "not_material": "Left out because it is too small to matter.",
    "cannot_follow_proof": "Left out because its proof could not be followed; a person decides at sign-off.",
}
RESULT_TEXT = {"inside": "Landed inside the range", "above": "Came in above the range",
               "below": "Came in below the range", "happened": "It happened",
               "avoided_actions_done": "It did not happen, and actions were marked done",
               "did_not_happen": "It did not happen"}
EVENT_KINDS = {"dated_contract_payment": "known_event", "stated_event": "known_event",
               "planned_change": "planned_change", "business_change": "business_change",
               "safety_floor": "safety_floor"}
GRAIN_ONE = {"week": "one week", "month": "one month", "quarter": "one quarter"}
SIGNOFF_STARTED = ("in_review", "approved", "shipping", "delivered", "recalled", "archived", "purged", "cancelled")
PAGE_SIZE = 20
_LEFT = re.compile(r"\{\{[^{}]*\}\}")


# --- small helpers ------------------------------------------------------------------------------------------------

def strs(node: Any) -> Any:
    """N3: every number a string (booleans and None unchanged). A float is a bug and is refused."""
    if isinstance(node, bool) or node is None:
        return node
    if isinstance(node, (int, Decimal)):
        return str(node)
    if isinstance(node, float):
        raise TivorError("server", "INTERNAL", "A figure was not ready to show.", "Try again in a minute.",
                         retryable=True)
    if isinstance(node, dict):
        return {k: strs(v) for k, v in node.items()}
    if isinstance(node, (list, tuple)):
        return [strs(v) for v in node]
    return node


def _schema(message: str, fix: str, **details: Any) -> TivorError:
    return TivorError("invalid", "SCHEMA", message, fix, details=details or None)


def _clean(text: str | None, fallback: str | None = None) -> str | None:
    """A rendered line with a placeholder code could not fill is never shown half-filled."""
    if text is None:
        return fallback
    return fallback if _LEFT.search(text) else text


def _uuid(value: Any, what: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        raise not_found(what) from None


def _job(conn, job_id: str) -> dict:
    row = conn.execute(
        """SELECT j.id::text, j.client_id::text, j.owner_id::text, j.status::text, j.settings_snapshot, c.currency,
                  c.is_synthetic FROM jobs j JOIN clients c ON c.id = j.client_id WHERE j.id = %s""",
        (job_id,)).fetchone()
    if row is None:
        raise not_found("job")
    out = dict(zip(("id", "client_id", "owner_id", "status", "settings", "currency", "is_synthetic"), row))
    out["settings"] = out["settings"] or {}
    return out


def _scan(job_id: str, efm: int, rules: dict | None = None) -> dict:
    """Code's own read of the impact rules on the stored replays. It reads client facts the web role may not read,
    so it runs on code's connection, after the caller checked the person may see the job (S3)."""
    from pg.db.connect import connect

    with connect() as code:
        return fi.scan(code, job_id, efm, rules=rules)


def _efm(conn, job_id: str) -> int | None:
    return radar._current_efm(conn, job_id)


def _step(conn, job_id: str) -> dict | None:
    row = conn.execute("""SELECT id::text, status::text, skip_reason FROM job_steps WHERE job_id = %s AND step_no = 10
                          AND sub_step = 'c' AND file_id IS NULL AND area_key IS NULL""", (job_id,)).fetchone()
    return dict(zip(("id", "status", "skip_reason"), row)) if row else None


def _decisions(conn, job_id: str) -> list[dict]:
    rows = conn.execute(
        """SELECT d.kind, d.decided_at, coalesce(u.display_name, '') FROM human_decisions d
           LEFT JOIN users u ON u.id = d.decided_by
           WHERE d.job_id = %s AND d.kind IN ('skip_forecast', 'show_forecasts_only') ORDER BY d.decided_at""",
        (job_id,)).fetchall()
    return [{"kind": k, "when": at.isoformat() if at else None, "who": who} for k, at, who in rows]


def mode(conn, job_id: str) -> tuple[str, str | None]:
    """('off' | 'skipped' | 'forecasts_only' | 'full' | 'not_ready', reason)."""
    job = _job(conn, job_id)
    if job["settings"].get("forecast_on") is False:
        return "off", "forecast_off"
    step = _step(conn, job_id)
    if step and step["status"] == "skipped" and step["skip_reason"] in ("forecast_off", "skip_forecast"):
        return ("off" if step["skip_reason"] == "forecast_off" else "skipped"), step["skip_reason"]
    decided = _decisions(conn, job_id)
    last = decided[-1]["kind"] if decided else None
    if last == "skip_forecast":
        return "skipped", "skip_forecast"
    done = step is not None and step["status"] in ("passed", "skipped")
    if last == "show_forecasts_only":
        return ("forecasts_only" if done else "not_ready"), "show_forecasts_only"
    if done:
        return "full", step["skip_reason"]
    return "not_ready", None


def data_note(conn, job_id: str) -> str | None:
    m, _ = mode(conn, job_id)
    return DATA_NOTE_NOT_PREPARED if m in ("off", "skipped") else DATA_NOTE_FORECASTS_ONLY \
        if m == "forecasts_only" else None


# --- the series ---------------------------------------------------------------------------------------------------

def _extras(conn, job_id: str, efm: int) -> dict[str, dict]:
    rows = conn.execute(
        """SELECT id::text, fix_needed_enc, change_at, events_used::text[], events_scenario::text[], nested_methods,
                  test_origin_from, test_origin_to, test_origins, mase::text, miss_share::text, interval_score::text,
                  basis_from, basis_to
           FROM forecasts WHERE job_id = %s AND efm_version = %s""", (job_id, efm)).fetchall()
    keys = ("fix_needed", "change_at", "events_used", "events_kept_out", "nested_methods", "test_origin_from",
            "test_origin_to", "test_origins", "mase", "miss_share", "interval_score", "basis_from", "basis_to")
    out = {}
    for r in rows:
        d = dict(zip(keys, r[1:]))
        d["all_missing"] = _all_missing(d["fix_needed"], d.pop("basis_from"), d.pop("basis_to"))
        d["fix_needed"] = _fix_text(d["fix_needed"])
        out[r[0]] = d
    return out


# D178 (J-2026-41D95A, 2026-12-07): a series with no value in any month of its span failed G-F3 as missing_months,
# and section 2a printed "Some months are missing from the records" although every bank statement month was there;
# the playbook tester read that as unsupported. Such a series is not short of months: the records never give it.
NO_MONTH_TEXT = "These records do not give this figure for any month; we never fill it in."
NO_MONTH_FIX = "records that give this figure month by month"


def _all_missing(stored, start, end) -> bool:
    """True when the stored missing_months params name every month from basis_from to basis_to."""
    if not stored or not start or not end:
        return False
    try:
        doc = json.loads(bytes(stored).decode())
        miss = doc["params"]["missing"]
    except (ValueError, KeyError, TypeError):
        return False
    have = {m.strip() for m in (miss.split(",") if isinstance(miss, str) else miss)}
    def idx(p):
        m = re.fullmatch(r"M(\d{4})-(\d{2})", str(p))
        return int(m[1]) * 12 + int(m[2]) - 1 if m else None
    a, b = idx(start), idx(end)
    if a is None or b is None or b < a:
        return False
    return all(f"M{i // 12:04d}-{i % 12 + 1:02d}" in have for i in range(a, b + 1))


def _fix_text(stored) -> str | None:
    """The `fix_needed` field (15 §7.9) from the stored column: forecast.compute writes {"text", "params"} as JSON
    and the line prints the text only (copy `cant.fix_line`); older rows hold the text itself."""
    if not stored:
        return None
    raw = bytes(stored).decode()
    try:
        doc = json.loads(raw)
    except ValueError:
        return raw
    return str(doc["text"]) if isinstance(doc, dict) and doc.get("text") else raw


def _series_reg(rules: dict) -> dict[str, dict]:
    return {re.sub(r"\[\*\]$", "", x["id"]): x for x in rules.get("series") or []}


def _label(render: fi.Renderer, f: dict, *, names: bool = True) -> str:
    reg = _series_reg(render.rules).get(f["series_id"]) or {}
    label = reg.get("label") or f["series_id"]
    party = f["subject_key"].split(":", 1)[1] if str(f["subject_key"]).startswith("party:") else None
    if party and names:
        label = render(label.replace("$party", party))
    return _clean(label, re.sub(r"\{\{p:\$?party\}\}", "a customer", reg.get("label") or "")) or f["series_id"]


def _method_plain(render: fi.Renderer, f: dict) -> str | None:
    m = next((x for x in render.rules.get("methods") or [] if x.get("id") == f["method"]), {})
    return m.get("plain_balance") if f["series_id"].startswith("fc_cash") and m.get("plain_balance") else m.get("plain")


def _track_line(render: fi.Renderer, f: dict) -> str | None:
    if f["status"] != "forecast":
        return None
    copy = render.rules["copy"]
    one = GRAIN_ONE.get(f["grain"], "one period")
    text = copy["track_record"].replace("{{fc:$self.horizon_label}}", one).replace("$self", f["id"])
    line = render(text) + " " + copy["track_record_how"]
    if f["far_tested"]:
        far = f"{f['horizon']} {f['grain']}s"
        line += " " + render(copy["track_record_far"].replace("{{fc:$self.horizon_far_label}}", far)
                             .replace("$self", f["id"]))
    if any(p.get("rough") for p in f["points"]):
        line += " " + copy["track_record_rough"]
    return _clean(line)


def _points(render: fi.Renderer, f: dict) -> list[dict]:
    out = []
    for p in f["points"]:
        out.append({"period": p["period"], "period_label": fi.period_label(p["period"]),
                    "low": render.fc_field(f, "low", p["period"]), "middle": render.fc_field(f, "middle", p["period"]),
                    "high": render.fc_field(f, "high", p["period"]), "rough": bool(p.get("rough")), "tag": "A"})
    return out


def _cant(render: fi.Renderer, f: dict, extra: dict) -> dict:
    cant = render.rules["copy"]["cant"]
    reason = _clean(render((cant.get(f["cant_reason"]) or "").replace("$self", f["id"])),
                    "There is not enough of your records to forecast this yet.")
    fix = extra.get("fix_needed")
    if f["cant_reason"] == "missing_months" and extra.get("all_missing"):
        reason, fix = NO_MONTH_TEXT, NO_MONTH_FIX
    return {"forecast_id": f["id"], "series_id": f["series_id"], "label": _label(render, f), "title": cant["title"],
            "reason": f["cant_reason"], "reason_text": reason,
            "fix": cant["fix_line"].replace("{{fc:$self.fix_needed}}", fix) if fix else None}


def _series(render: fi.Renderer, f: dict, extra: dict) -> dict:
    row = {"forecast_id": f["id"], "series_id": f["series_id"], "label": _label(render, f), "grain": f["grain"],
           "status": f["status"], "forecast": True, "tag": "A", "chip": render.rules["copy"]["chip"]}
    if f["status"] != "forecast":
        return row | {"cant": _cant(render, f, extra)}
    pts = _points(render, f)
    change = extra.get("change_at")
    return row | {
        "method": f["method"], "method_line": _clean(render.rules["copy"]["method_line"].replace(
            "{{fc:$self.method_plain}}", _method_plain(render, f) or "")),
        "basis_from": fi.period_label(f["basis_from"]), "basis_to": fi.period_label(f["basis_to"]),
        "points": pts, "rough": any(p["rough"] for p in pts), "track_record": _track_line(render, f),
        "held": f["h1_held"], "tested": f["h1_tested"],
        "range_summary": (f"{pts[0]['low']} to {pts[0]['high']} for {pts[0]['period_label']}, middle "
                          f"{pts[0]['middle']}" + ("; rough" if pts[0]["rough"] else "")) if pts else None,
        "change_note": _clean(render(render.rules["copy"]["note_changed_since"].replace(
            "{{fc:$self.change_at}}", fi.period_label(change)))) if change else None}


def _ctx(conn, job_id: str, *, parties: bool = True) -> tuple[int | None, fi.Renderer | None, dict]:
    efm = _efm(conn, job_id)
    if efm is None or not fi.has_forecasts(conn, job_id, efm):
        return efm, None, {}
    return efm, fi.Renderer(conn, job_id, efm, parties=parties), _extras(conn, job_id, efm)


def series_views(conn, job_id: str, *, parties: bool = True) -> list[dict]:
    _efm_v, render, extras = _ctx(conn, job_id, parties=parties)
    if render is None:
        return []
    return [_series(render, f, extras.get(f["id"], {})) for f in render.fc.values()]


# --- impacts ------------------------------------------------------------------------------------------------------

CLIENT_DROP = ("created_by_task", "tester_task", "status")


def _client_item(item: dict) -> dict:
    out = {k: v for k, v in item.items() if k not in CLIENT_DROP}
    out["actions"] = [{k: v for k, v in a.items() if k != "status"} for a in item.get("actions") or []]
    return out


def _impact_rows(conn, job_id: str, efm: int, statuses: Iterable[str]) -> list[dict]:
    rows = conn.execute(
        """SELECT i.id::text, i.rule_id, i.status, i.not_chosen_reason, i.severity, i.likelihood_word, i.hits,
                  i.replays, i.when_period, i.code_rank, i.must_show, f.series_id
           FROM forecast_impacts i JOIN forecasts f ON f.id = i.forecast_id
           WHERE i.job_id = %s AND i.efm_version = %s AND i.status = ANY(%s) ORDER BY i.code_rank""",
        (job_id, efm, list(statuses))).fetchall()
    rules = fi.load_rules()
    titles = {r["id"]: r.get("title") for r in rules["impact_rules"]}
    words = rules["likelihood"]["words"]
    out = []
    for iid, rid, status, why, sev, word, hits, replays, when, rank, must, series in rows:
        label = (words.get(word) or {}).get("label") or "Can't say how likely"
        out.append({"impact_id": iid, "rule_id": rid, "title": titles.get(rid), "series_id": series,
                    "status": status, "status_text": HELD_BACK_STATUS if status == "held_back" else status,
                    "reason": why, "reason_text": REASON_TEXT.get(why or "", "Not chosen for the client."),
                    "severity": sev, "severity_label": rules["severity"][sev]["label"], "must_show": must,
                    "when": fi.period_label(when), "code_rank": rank,
                    "how_likely": f"{label}: in {hits} of {replays} tests on your past records"})
    return out


def _counts(conn, job_id: str, efm: int | None) -> tuple[int, int]:
    if efm is None:
        return 0, 0
    row = conn.execute("""SELECT count(*) FILTER (WHERE status = 'shown'), count(*) FILTER (WHERE status = 'held_back')
                          FROM forecast_impacts WHERE job_id = %s AND efm_version = %s""", (job_id, efm)).fetchone()
    return row[0], row[1]


# --- block 5b and section 2a (client views) ----------------------------------------------------------------------

def _empty(rules: dict, **over) -> dict:
    copy = rules["copy"]
    return {"include": False, "ready": True, "data_note": None, "title": copy["block_title"], "chip": copy["chip"],
            "sub": None, "lastcheck": None, "series": [], "impacts": [], "cant_forecast": [], "foot": copy["note"],
            "how_we_tested": {"data_technical": True, "series": []}} | over


def _how_we_tested(conn, render: fi.Renderer, series: list[dict], extra_series: list[dict],
                   extra_cant: list[dict]) -> dict:
    out = []
    for s in series:
        out.append({"forecast_id": s["forecast_id"], "label": s["label"],
                    "methods": backtest_methods(conn, s["forecast_id"], render)})
    return {"data_technical": True, "series": out,
            "not_drawn": [s["label"] for s in extra_series], "cant_forecast_more": [c["label"] for c in extra_cant]}


def block_5b(conn, job_id: str) -> dict:
    """Dashboard block 5b data (15 §3.1, §8): shown items only, or left out with the data-notes line."""
    rules = fi.load_rules()
    m, reason = mode(conn, job_id)
    if m in ("off", "skipped"):
        return strs(_empty(rules, data_note=DATA_NOTE_NOT_PREPARED, reason=reason))
    if m == "not_ready":
        return strs(_empty(rules, ready=False, reason=reason))
    efm, render, extras = _ctx(conn, job_id)
    if render is None:
        return strs(_empty(rules, ready=False, reason="no forecasts"))
    d = rules["defaults"]
    rows = [_series(render, f, extras.get(f["id"], {})) for f in render.fc.values()]
    good = [r for r in rows if r["status"] == "forecast"]
    cant = [r["cant"] for r in rows if r["status"] != "forecast"]
    shown_series, extra_series = good[:int(d["max_series_on_dashboard"])], good[int(d["max_series_on_dashboard"]):]
    shown_cant, extra_cant = cant[:int(d["max_cant_forecast_notes"])], cant[int(d["max_cant_forecast_notes"]):]
    impacts = [] if m == "forecasts_only" else \
        [_client_item(i) for i in fi.list_whats_coming(conn, job_id, include_proposed=False, efm_version=efm)]
    impacts = impacts[:int(d["max_impacts_shown"])]
    sub = None
    if good:
        sub = rules["copy"]["block_sub"].replace("{{fc:$block.basis_from}}", min(
            (f["basis_from"] for f in render.fc.values() if f["status"] == "forecast"), key=_period_key)) \
            .replace("{{fc:$block.basis_to}}", max(
                (f["basis_to"] for f in render.fc.values() if f["status"] == "forecast"), key=_period_key))
        sub = re.sub(r"\b(M\d{4}-\d{2})\b", lambda x: fi.period_label(x.group(1)), sub)
    last = lastcheck_view(conn, job_id)
    return strs({"include": True, "ready": True, "reason": reason,
                 "data_note": DATA_NOTE_FORECASTS_ONLY if m == "forecasts_only" else None,
                 "title": rules["copy"]["block_title"], "chip": rules["copy"]["chip"], "sub": sub,
                 "lastcheck": last if last["forecasts"] or last["impacts"] else None,
                 "series": shown_series, "impacts": impacts, "cant_forecast": shown_cant,
                 # the note speaks of ranges and charts: printed only when a forecast is shown, as section 2a does
                 # (pg.render.document.section_2a_markdown; G6-6 holds the two equal, J-2026-41D95A 2026-12-05)
                 "foot": rules["copy"]["note"] if shown_series or impacts else None,
                 "how_we_tested": _how_we_tested(conn, render, shown_series, extra_series, extra_cant)})


def _period_key(pid: str) -> str:
    return pid or ""


def section_2a(conn, job_id: str) -> dict:
    """Playbook section 2a data (15 §3.2, §9), printed by code from the same shown items as block 5b."""
    block = block_5b(conn, job_id)
    out = {"include": block["include"], "ready": block["ready"], "data_note": block["data_note"],
           "title": SECTION_2A_TITLE, "intro": SECTION_2A_INTRO, "lastcheck": block["lastcheck"],
           "forecasts": [{"forecast_id": s["forecast_id"], "what": s["label"], "range": s.get("range_summary"),
                          "track_record": s.get("track_record"), "method": s.get("method_line"), "tag": "A"}
                         for s in block["series"]],
           "impacts": [], "cant_forecast": block["cant_forecast"], "note": block["foot"]}
    for item in block["impacts"]:
        facts = item.get("facts") or {}
        out["impacts"].append({
            "impact_id": item["impact_id"], "label": item["label"], "tag": "A",
            "severity_label": item["severity_label"], "severity_icon": item["severity_icon"],
            "headline": item["headline"], "when": facts.get("when"), "how_likely": facts.get("how_likely"),
            "how_big": facts.get("how_big"), "why": item["why"], "proof": item["proof"],
            "assumptions": item["assumptions"],
            "actions": [{"n": str(n), "text": a["text"], "who": a["who"], "by": a["by"], "effect": a["effect"],
                         "strength": a["strength"], "proof": a["proof"]}
                        for n, a in enumerate(item["actions"], start=1)],
            "all_done": item.get("all_done")})
    return strs(out)


# --- team views: Job page, sign-off group 16, #127 ------------------------------------------------------------------

def team_view(conn, job_id: str) -> dict:
    """The Job page's What's coming section (15 §13.3): the series with track records, impacts shown and held back
    (with reasons), can't-forecast notes. "Not ready yet" before 10c-1."""
    m, reason = mode(conn, job_id)
    efm = _efm(conn, job_id)
    series = series_views(conn, job_id)
    shown, held = [], []
    if efm is not None:
        shown = fi.list_whats_coming(conn, job_id, include_proposed=True, efm_version=efm)
        held = _impact_rows(conn, job_id, efm, ("held_back",))
    return strs({"job_id": job_id, "mode": m, "reason": reason, "data_note": data_note(conn, job_id),
                 "ready": bool(series), "not_ready_text": None if series else NOT_READY, "series": series,
                 "shown": shown, "held_back": held,
                 "cant_forecast": [s["cant"] for s in series if s["status"] != "forecast"]})


def _events(conn, job_id: str) -> list[dict]:
    rows = conn.execute(
        """SELECT f.fact_code, f.kind, f.confidence, f.body_enc, f.recorded_at, coalesce(u.display_name, '')
           FROM client_facts f LEFT JOIN users u ON u.id = f.recorded_by
           WHERE f.job_id = %s AND f.kind = ANY(%s) ORDER BY f.recorded_at""",
        (job_id, sorted(set(EVENT_KINDS.values())))).fetchall()
    out = []
    for code, kind, conf, body, at, who in rows:
        value = (json.loads(bytes(body)) or {}).get("value") or {}
        out.append({"fact_code": code, "kind": kind, "label": value.get("label"), "date": value.get("date"),
                    "in_main_forecast": bool(value.get("in_main_forecast")),
                    "tag": "V" if conf == "document_verified" else "A", "who": who,
                    "when": at.isoformat() if at else None})
    return out


def signoff_group16(conn, job_id: str) -> dict:
    """Sign-off list group 16 "What's coming" (04 §16): impacts shown and held back (with reasons), can't-forecast
    series, stated events kept out of the forecast, known events added (who, when), the skip / forecasts-only choices."""
    m, _reason = mode(conn, job_id)
    efm = _efm(conn, job_id)
    shown = held = []
    if efm is not None:
        shown = _impact_rows(conn, job_id, efm, ("shown",))
        held = _impact_rows(conn, job_id, efm, ("held_back",))
    series = series_views(conn, job_id)
    events = _events(conn, job_id)
    return strs({"group": "16", "title": "What's coming", "mode": m, "data_note": data_note(conn, job_id),
                 "shown": shown, "held_back": held,
                 "cant_forecast": [s["cant"] for s in series if s["status"] != "forecast"],
                 "stated_events_kept_out": [e for e in events if not e["in_main_forecast"]],
                 "known_events_added": events, "decisions": _decisions(conn, job_id)})


def forecast_list(conn, job_id: str) -> dict:
    """#127: per series status, method, range summary, track record, can't-forecast reason and fix; counts of
    impacts shown and held back; the last-check summary on re-check jobs."""
    efm = _efm(conn, job_id)
    series = series_views(conn, job_id)
    n_shown, n_held = _counts(conn, job_id, efm)
    last = lastcheck_view(conn, job_id)
    return strs({"job_id": job_id, "ready": bool(series), "mode": mode(conn, job_id)[0],
                 "data_note": data_note(conn, job_id), "series": series, "impacts_shown": n_shown,
                 "impacts_held_back": n_held, "lastcheck": last["summary"],
                 "note": ("Every figure is a forecast: say it as a range, with its track record. A forecast, not a "
                          "promise.") if series else NOT_READY})


# --- #128 / #129 one forecast and how it was tested ------------------------------------------------------------------

def load_forecast(conn, forecast_id: str) -> dict:
    row = conn.execute("""SELECT id::text, job_id::text, client_id::text, efm_version FROM forecasts
                          WHERE id = %s""", (_uuid(forecast_id, "forecast"),)).fetchone()
    if row is None:
        raise not_found("forecast")
    return dict(zip(("id", "job_id", "client_id", "efm_version"), row))


def _history(render: fi.Renderer, f: dict) -> list[dict]:
    return [{"period": str(x["period"]), "period_label": fi.period_label(str(x["period"])),
             "value": render.num(x["value"], fi._unit(f["series_id"])), "tag": x.get("tag")}
            for x in _history_metrics(render, f)]


def _history_metrics(render: fi.Renderer, f: dict) -> list[dict]:
    """The locked model's metric rows behind a series' history, in model order (one filter for #128 and the plot)."""
    reg = _series_reg(render.rules).get(f["series_id"]) or {}
    metric = re.sub(r"\[.*\]$", "", str(reg.get("metric") or ""))
    prefix = {"month": "M", "week": "W"}.get(f["grain"])
    rows = []
    for x in render.doc.get("metrics") or []:
        period = str(x.get("period") or "")
        if x.get("id") != metric or not isinstance(x.get("value"), str):
            continue
        if (prefix and not period.startswith(prefix)) or (f["grain"] == "quarter" and "Q" not in period):
            continue
        rows.append(x)
    return rows


def forecast_detail(conn, forecast_id: str) -> dict:
    """#128: the series in full as display strings (never raw decimals)."""
    row = load_forecast(conn, forecast_id)
    render = fi.Renderer(conn, row["job_id"], row["efm_version"])
    f = render.fc[row["id"]]
    extra = _extras(conn, row["job_id"], row["efm_version"]).get(row["id"], {})
    view = _series(render, f, extra)
    gates = [g["name"] for g in (render.rules.get("gates") or {}).values()] if f["status"] == "forecast" else []
    view |= {"history": _history(render, f), "gates_passed": gates,
             "events_used": extra.get("events_used") or [], "events_kept_out": extra.get("events_kept_out") or [],
             "assumptions": ["Worked out only from verified records; figures that are assumptions never enter it.",
                             "Known payments with a document behind them are included; events you told us about "
                             "without a document are shown separately."]}
    return strs({"forecast_id": row["id"], "job_id": row["job_id"], "forecast": view,
                 "note": "Every figure is a forecast range worked out by code. A forecast, not a promise."})


def _dec_text(value: str | None, places: str = "0.001") -> str | None:
    if value is None:
        return None
    try:
        return str(Decimal(value).quantize(Decimal(places)))
    except InvalidOperation:
        return str(value)


def backtest_methods(conn, forecast_id: str, render: fi.Renderer | None = None) -> list[dict]:
    rows = conn.execute(
        """SELECT method, eligible, chosen, origins, mase::text, miss_share::text, typical_miss::text,
                  interval_score::text, in_band, held_by_h FROM forecast_backtests WHERE forecast_id = %s
           ORDER BY chosen DESC, method""", (forecast_id,)).fetchall()
    plain = {m["id"]: m.get("plain") for m in (render.rules if render else fi.load_rules()).get("methods") or []}
    return [{"method": m, "plain": plain.get(m), "eligible": el, "chosen": ch, "origins": o, "mase": _dec_text(ma),
             "miss_share": _dec_text(ms), "typical_miss": _dec_text(tm, "0.01"), "interval_score": _dec_text(isc),
             "in_band": ib, "held_by_h": hb or {}} for m, el, ch, o, ma, ms, tm, isc, ib, hb in rows]


def backtest_view(conn, forecast_id: str, page: int = 1) -> dict:
    """#129 "How we tested this" (technical words allowed here only)."""
    row = load_forecast(conn, forecast_id)
    if not isinstance(page, int) or page < 1:
        raise _schema("The page must be 1 or more.", "Ask for page 1.")
    extra = _extras(conn, row["job_id"], row["efm_version"]).get(row["id"], {})
    detail = conn.execute("SELECT detail_enc FROM forecast_backtests WHERE forecast_id = %s AND chosen",
                          (row["id"],)).fetchone()
    origins: Any = json.loads(bytes(detail[0])) if detail and detail[0] else []
    if isinstance(origins, dict):
        origins = origins.get("origins") or [origins] if origins else []
    start = (page - 1) * PAGE_SIZE
    likely = conn.execute(
        """SELECT rule_id, likelihood_word, rel_called, rel_happened, brier::text FROM forecast_impacts
           WHERE forecast_id = %s ORDER BY code_rank""", (row["id"],)).fetchall()
    return strs({"forecast_id": row["id"], "data_technical": True,
                 "methods": backtest_methods(conn, row["id"]),
                 "nested_methods": extra.get("nested_methods") or {},
                 "test_origins": {"from": fi.period_label(extra.get("test_origin_from")),
                                  "to": fi.period_label(extra.get("test_origin_to")),
                                  "count": extra.get("test_origins")},
                 "change_at": fi.period_label(extra.get("change_at")) if extra.get("change_at") else None,
                 "origins": origins[start:start + PAGE_SIZE], "page": page,
                 "has_more": len(origins) > start + PAGE_SIZE,
                 "likelihood": [{"rule_id": r, "word": w, "called": c, "happened": h, "brier": _dec_text(b)}
                                for r, w, c, h, b in likely],
                 "note": ("This table compares every method on the same past dates, which flatters the winner; the "
                          "line under each chart is the honest score.")})


# --- #130 impacts --------------------------------------------------------------------------------------------------

def impacts_view(conn, job_id: str, include: str = "shown") -> dict:
    if include not in ("shown", "all"):
        raise _schema("include must be shown or all.", "Ask for shown or all.")
    efm = _efm(conn, job_id)
    if efm is None:
        return strs({"job_id": job_id, "include": include, "impacts": [], "held_back": [], "not_fired": [],
                     "note": NOT_READY})
    items = fi.list_whats_coming(conn, job_id, include_proposed=include == "all", efm_version=efm)
    held, not_fired = [], []
    if include == "all":
        held = _impact_rows(conn, job_id, efm, ("held_back",))
        try:
            s = _scan(job_id, efm)
            titles = {r["id"]: r.get("title") for r in fi.load_rules()["impact_rules"]}
            not_fired = [{"rule_id": x["rule_id"], "title": titles.get(x["rule_id"]),
                          "reason_text": f"Did not run: {x['reason']}"} for x in s["could_not_run"]] + \
                        [{"rule_id": x["rule_id"], "title": titles.get(x["rule_id"]),
                          "reason_text": f"Not raised: it happened in {x['hits']} of {x['replays']} tests"}
                         for x in s["not_raised"]]
        except TivorError:
            not_fired = []
    else:
        items = [_client_item(i) for i in items]
    return strs({"job_id": job_id, "include": include, "impacts": items, "held_back": held, "not_fired": not_fired,
                 "note": ("Each one is a forecast: give when, how likely and how big exactly as returned."
                          if items else "No impacts are shown for this job.")})


# --- #131 the what-if --------------------------------------------------------------------------------------------

_WANTED = {"one_off_inflow": ("amount", "at"), "receipts_sooner": ("amount", "at"),
           "shift_outflow": ("amount", "at", "delay"), "reduce_outflow_recurring": ("amount", "at"),
           "margin_points": ("points", "at"), "days_reduction": ("days", "at")}


def load_impact(conn, impact_id: str) -> dict:
    row = conn.execute(
        """SELECT id::text, job_id::text, client_id::text, efm_version, rule_id, subject_key, forecast_id::text,
                  status, hits, replays, likelihood_word FROM forecast_impacts WHERE id = %s""",
        (_uuid(impact_id, "impact"),)).fetchone()
    if row is None:
        raise not_found("impact")
    return dict(zip(("id", "job_id", "client_id", "efm_version", "rule_id", "subject_key", "forecast_id", "status",
                     "hits", "replays", "word"), row))


def holds_forecast_write(conn, user_id: str) -> bool:
    return conn.execute(
        """SELECT 1 FROM leases l JOIN tasks t ON t.id = l.task_id
           WHERE l.user_id = %s AND l.ended_at IS NULL AND l.expires_at > now() AND t.kind = 'forecast_write'
           LIMIT 1""", (user_id,)).fetchone() is not None


def _lever_values(action: dict, scenario: str, levers: dict | None) -> dict[str, Decimal]:
    values = fi._lever_values(action, scenario)
    for lid, raw in (levers or {}).items():
        reg = (action.get("levers") or {}).get(lid)
        if not isinstance(reg, dict) or "fixed" in reg or not isinstance(reg.get("range"), dict):
            raise _schema(f"{lid} is not a value you can change for this action.",
                          "Use only the values listed for the action.")
        rng = reg["range"]
        allowed = {"lever_id": lid, "min": rng["min"], "max": rng["max"], "step": rng.get("step")}
        if not isinstance(raw, str):
            raise _schema(f"{lid} must be given as text, for example \"{rng['min']}\".",
                          "Send the value as text.", allowed_range=allowed)
        try:
            v = Decimal(raw.strip())
        except InvalidOperation:
            raise _schema(f"{lid} is not a number.", "Choose a value inside the range.", allowed_range=allowed) from None
        lo, hi = Decimal(rng["min"]), Decimal(rng["max"])
        step = Decimal(rng["step"]) if rng.get("step") else None
        if not lo <= v <= hi or (step and (v - lo) % step != 0):
            raise _schema(f"{lid} must be between {rng['min']} and {rng['max']}"
                          + (f" in steps of {rng['step']}." if step else "."),
                          "Choose a value inside the range.", allowed_range=allowed)
        values[lid] = v
    return values


def action_preview(conn, impact_id: str, actions: list[dict]) -> dict:
    """#131: code applies the chosen actions to the stored error replays and re-runs the impact's own rule. Nothing
    is saved; every figure is a display string labelled "Forecast"."""
    imp = load_impact(conn, impact_id)
    if not isinstance(actions, list) or not 1 <= len(actions) <= 3:
        raise _schema("Choose between one and three actions.", "Pick the actions from this impact's list.")
    served = {r[0] for r in conn.execute("SELECT action_id FROM forecast_actions WHERE impact_id = %s",
                                         (imp["id"],)).fetchall()}
    rules = fi.load_rules()
    reg = {a["id"]: a for a in rules.get("actions") or []}
    s = _scan(imp["job_id"], imp["efm_version"], rules)
    match = next((x for x in s["found"] if x[0]["id"] == imp["rule_id"] and x[1]["subject_key"] == imp["subject_key"]),
                 None)
    if match is None:
        raise TivorError("invalid", "INPUTS_NOT_READY", "This impact can't be worked out again right now.",
                         "Try again once What's coming has been worked out for the latest numbers.")
    rule, f, ev, base_imp, b, party = match
    b2 = dict(b, low_weeks_start=Decimal(base_imp["earliest_i"]))
    used, best = [], {}
    for entry in actions:
        if not isinstance(entry, dict) or not isinstance(entry.get("action_key"), str):
            raise _schema("Each action needs its action_key.", "Pick the actions from this impact's list.")
        iid, _, aid = entry["action_key"].rpartition(":")
        if iid != imp["id"] or aid not in served or aid not in reg:
            raise _schema("That action was not offered for this impact.", "Pick the actions from this impact's list.")
        scenario, levers = entry.get("scenario"), entry.get("levers")
        if (scenario is None) == (not levers):
            raise _schema("Give either a scenario or lever values for each action.",
                          "Use cautious, expected or ambitious, or name the values.")
        if scenario is not None and scenario not in fi.PRESETS:
            raise _schema("The scenario must be cautious, expected or ambitious.", "Choose one of the three.")
        if levers is not None and not isinstance(levers, dict):
            raise _schema("Lever values must be named.", "Send them as {lever: value}.")
        a = reg[aid]
        kind = fi._effect_kind(a, fi._series_kind(f["series_id"]))
        values = _lever_values(a, scenario or "expected", levers)
        out = {}
        try:
            for name in _WANTED[kind]:
                src = "at_month" if kind == "days_reduction" and name == "at" and "at_month" in a["formula"] else name
                out["at_month" if src == "at_month" else name] = fi._run(a["formula"][src], b2, values)
        except Exception as exc:                                    # a formula input code does not have
            raise TivorError("invalid", "INPUTS_NOT_READY", "This action can't be worked out from these records.",
                             "Choose another action.") from exc
        pool = fi._subst(a.get("money_pool") or aid, impact_id=imp["id"], party=party, event=aid)
        amount = next((v for k, v in out.items() if k in ("amount", "points", "days")), Decimal(0))
        if pool not in best or amount > best[pool][0]:
            best[pool] = (amount, kind, out)
        used.append({"action_key": entry["action_key"], "scenario": scenario,
                     "levers": {k: str(v) for k, v in values.items()} if levers else None})
    paths = ev["paths"]
    for _amt, kind, out in best.values():
        paths = [fi._apply(p, kind, out) for p in paths]
    got = fi._assess(ev["kind"], paths, ev["thr"], ev["w"])
    hits, n = got["hits"], ev["n"]
    word = fi.likelihood(Decimal(hits) / Decimal(n), ev["windows"], rules)
    words = rules["likelihood"]["words"]
    label = (words.get(word) or {}).get("label") or ("Rare in the tests" if word == "hidden" else
                                                     "Can't say how likely")
    from_label = (words.get(imp["word"]) or {}).get("label") or "Can't say how likely"
    periods = [p["period"] for p in f["points"]] or [str(i + 1) for i in range(len(ev["paths"][0]))]
    when = None
    if got["firsts"]:
        counts = Counter(got["firsts"])
        when = fi.period_label(periods[min(counts, key=lambda i: (-counts[i], i)) - 1])
    unit = fi._unit(f["series_id"])
    size = None
    if got["sizes"]:
        mid = fi._median(got["sizes"])
        size = _num(mid, "points" if unit == "pct" else unit, s["doc"].get("currency"))
    copy = rules["copy"]
    return strs({"impact_id": imp["id"], "label": copy["chip"], "tag": "A", "note": copy["note"], "saved": False,
                 "actions": used, "hits": hits, "replays": n, "likelihood_word": word,
                 "how_likely": f"{label}: in {hits} of {n} tests on your past records",
                 "from_how_likely": f"{from_label}: in {imp['hits']} of {imp['replays']} tests on your past records",
                 "when": when, "how_big": size,
                 "pool_note": copy["all_done_pool_note"] if len(best) < len(used) else None})


def _num(value: Decimal, unit: str, currency: str | None) -> str:
    if unit == "money":
        return fmt(value, "money", currency=currency)
    if unit == "pct":
        return fmt(value, "pct", precision=1)
    return fmt(value, unit)


# --- #134 / #135 --------------------------------------------------------------------------------------------------

LASTCHECK_MARK = {"inside": "✓ inside", "above": "✕ above the range", "below": "✕ below the range"}   # 15 §8.7
LASTCHECK_SAID = {"happened": "it did", "avoided_actions_done": "it did not", "did_not_happen": "it did not"}


def _lastcheck_line(render: fi.Renderer | None, kind: str, item: dict, d: dict, done: Any, total: Any) -> str:
    """15 §8.7: "Sales, Oct 2025: forecast ₹454.2 L–₹476.7 L · actual ₹462.2 L · ✓ inside" (a miss reads "✕ below the
    range", the same size as a hit); "Money may fall below the floor in Dec: it did not; 2 of 3 actions were marked
    done". The figures are the strings pg.lastcheck wrote through pg.core.format. A row without them (written before
    this wording) keeps the plain "<period>: <result>"."""
    if kind == "forecast" and d.get("series_id") and d.get("low") and d.get("high") and d.get("actual"):
        label = _label(render, d) if render is not None else \
            _clean(re.sub(r"\{\{p:\$?party\}\}", "a customer", (_series_reg(fi.load_rules()).get(d["series_id"]) or
                                                               {}).get("label") or ""), d["series_id"])
        return (f"{label}, {item['period']}: forecast {d['low']}–{d['high']} · actual {d['actual']} · "
                f"{LASTCHECK_MARK.get(item['result'], item['result_text'])}")
    if kind == "impact" and d.get("title") and item["result"] in LASTCHECK_SAID:
        line = f"{d['title']} in {item['period']}: {LASTCHECK_SAID[item['result']]}"
    else:
        line = f"{item['period']}: {item['result_text']}"
    return line + (f"; {done} of {total} actions were marked done" if kind == "impact" and total else "")


def lastcheck_view(conn, job_id: str) -> dict:
    rows = conn.execute(
        """SELECT kind, previous_ref::text, period, result, actions_done, actions_total, detail_enc
           FROM forecast_checks WHERE job_id = %s ORDER BY kind, previous_ref, period""", (job_id,)).fetchall()
    fc, imps = [], []
    render = _ctx(conn, job_id)[1] if rows else None
    for kind, ref, period, result, done, total, detail in rows:
        d = json.loads(bytes(detail)) if detail else {}
        shown = {k: v for k, v in (d if isinstance(d, dict) else {}).items() if isinstance(v, str)}
        item = {"ref": ref, "period": shown.get("period_label") or fi.period_label(period), "result": result,
                "result_text": RESULT_TEXT.get(result, result), "detail": shown}
        item["line"] = _lastcheck_line(render, kind, item, shown, done, total)   # 15 §8.7: code text only
        if kind == "forecast":
            fc.append(item)
        else:
            imps.append(item | {"actions_done": done, "actions_total": total})
    inside = sum(1 for x in fc if x["result"] == "inside")
    summary = (f"{inside} of {len(fc)} forecasts from your last review landed inside their range." if fc else None)
    return strs({"job_id": job_id, "title": "How our last forecast did", "summary": summary, "forecasts": fc,
                 "impacts": imps,
                 "note": ("Misses are shown with the same weight as hits." if fc or imps else
                          "Nothing to compare yet: this is not a re-check, or the months forecast last time are not "
                          "in the records yet.")})


def track_record(conn, *, roles: Iterable[str], series: str | None = None, method: str | None = None,
                 rule: str | None = None, page: int = 1) -> dict:
    """#135 (admin): counts across all re-check jobs; no client names."""
    if "admin" not in set(roles):
        raise TivorError("refused", "REFUSED_ROLE", "Only an admin can see the track record across clients.",
                         "Ask an admin.")
    if not isinstance(page, int) or page < 1:
        raise _schema("The page must be 1 or more.", "Ask for page 1.")
    rules = fi.load_rules()
    level = Decimal(rules["defaults"]["range_level"])
    reg = _series_reg(rules)
    rows = conn.execute(
        """SELECT f.series_id, coalesce(f.method, ''), c.result FROM forecast_checks c
           JOIN forecasts f ON f.id = c.previous_ref WHERE c.kind = 'forecast'""").fetchall()
    by_series: dict[tuple[str, str], list[int]] = {}
    for sid, meth, result in rows:
        if (series and sid != series) or (method and meth != method):
            continue
        cell = by_series.setdefault((sid, meth), [0, 0])
        cell[0] += result == "inside"
        cell[1] += 1
    irows = conn.execute(
        """SELECT i.rule_id, i.likelihood_word, i.hits, i.replays, c.result, coalesce(c.actions_done, 0)
           FROM forecast_checks c JOIN forecast_impacts i ON i.id = c.previous_ref WHERE c.kind = 'impact'""").fetchall()
    by_rule: dict[str, Counter] = {}
    by_word: dict[str, list] = {}
    for rid, word, hits, replays, result, done in irows:
        if rule and rid != rule:
            continue
        by_rule.setdefault(rid, Counter())[result] += 1
        if done == 0 and result != "avoided_actions_done":
            happened = result == "happened"
            p = Decimal(hits) / Decimal(replays) if replays else Decimal(0)
            by_word.setdefault(word, []).append((happened, (p - (1 if happened else 0)) ** 2))
    flags = []
    series_rows = []
    for (sid, meth), (held, checks) in sorted(by_series.items()):
        label = re.sub(r"\{\{p:\$?party\}\}", "a customer", (reg.get(sid) or {}).get("label") or sid)
        series_rows.append({"series_id": sid, "label": label, "method": meth, "held": held, "checks": checks,
                            "line": f"{label}: {held} of {checks} ranges held"})
        if checks >= 30 and Decimal(held) / Decimal(checks) < level:
            flags.append(f"{label} ({meth}): ranges held less often than the target over {checks} checks.")
    word_rows = []
    labels = rules["likelihood"]["words"]
    for word, xs in sorted(by_word.items()):
        called, happened = len(xs), sum(1 for h, _ in xs if h)
        brier = (sum((sq for _, sq in xs), Decimal(0)) / Decimal(called)).quantize(Decimal("0.001"))
        name = (labels.get(word) or {}).get("label") or word
        word_rows.append({"word": word, "label": name, "called": called, "happened": happened, "brier": brier,
                          "line": f"Of impacts called {name}, {happened} of {called} happened"})
        if called >= 20 and word == "likely" and happened * 2 < called:
            flags.append(f"{name} looks too high: {happened} of {called} happened.")
        if called >= 20 and word == "unlikely" and Decimal(happened) / Decimal(called) >= \
                Decimal(labels["possible"]["min_share"]):
            flags.append(f"{name} looks too low: {happened} of {called} happened.")
    start = (page - 1) * 50
    return strs({"by_series": series_rows[start:start + 50], "has_more": len(series_rows) > start + 50, "page": page,
                 "by_rule": [{"rule_id": r, "happened": c["happened"], "avoided_actions_done": c["avoided_actions_done"],
                              "did_not_happen": c["did_not_happen"]} for r, c in sorted(by_rule.items())],
                 "by_word": word_rows, "flags": flags,
                 "note": "Counts only, across every re-check; no client is named. Not a promise about future forecasts."})


# --- #133 known events -------------------------------------------------------------------------------------------

def _may_add(job: dict, user_id: str, roles: Iterable[str]) -> None:
    roles = set(roles)
    if job["owner_id"] == user_id or roles & {"admin", "analyst"}:
        return
    raise TivorError("refused", "REFUSED_ROLE", "Only the person running this job or an analyst on it can add a "
                     "known event.", "Ask the person running the job.")


def _validate_event(conn, job: dict, args: dict) -> dict:
    kind = args.get("kind")
    if kind not in EVENT_KINDS:
        raise _schema("The kind must be one of: " + ", ".join(EVENT_KINDS) + ".", "Choose one of the listed kinds.")
    if args.get("one_off") != "yes":
        raise _schema("Only one-off events can be added; regular payments are already in the records.",
                      "Add only a payment or receipt that is not part of the normal monthly pattern.")
    direction = args.get("direction")
    if kind != "safety_floor" and direction not in ("in", "out"):
        raise _schema("Say whether the money comes in or goes out.", "Use in or out.")
    amount = args.get("amount")
    if not isinstance(amount, str):
        raise _schema("The amount must be given as text, exactly as the person said it.", "Send the amount as text.")
    from pg.core.money import MoneyParseError, parse_money

    try:
        value = parse_money(amount.strip(), currency=job["currency"]).value
    except (MoneyParseError, ValueError):
        raise _schema("The amount is not an exact figure.", "Give the amount exactly, for example 25000.") from None
    if value <= 0:
        raise _schema("The amount must be more than nothing.", "Give the amount without a minus sign; say in or out.")
    date = args.get("date")
    if kind != "safety_floor" or date is not None:
        try:
            if not isinstance(date, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
                raise ValueError
            dt.date.fromisoformat(date)
        except ValueError:
            raise _schema("The date must be a real date written as year-month-day.", "For example 2026-06-15.") from None
    label = args.get("label")
    if not isinstance(label, str) or not label.strip() or len(label) > 120:
        raise _schema("Give a short label in the person's own words (at most 120 letters).", "Add a label.")
    source = args.get("source")
    if kind == "dated_contract_payment" and not isinstance(source, dict):
        raise _schema("A dated contract payment needs the document and the place in it.",
                      "Give the file and the place, or add it as an event the client told you about.")
    if kind == "stated_event" and source != "stated":
        raise _schema("An event the client told you about has no document.", "Use source: stated.")
    if source != "stated" and not (isinstance(source, dict) and set(source) == {"file_id", "locator"}):
        raise _schema("The source must be stated, or the file and the place in it.", "Use stated or {file_id, locator}.")
    return {"kind": kind, "fact_kind": EVENT_KINDS[kind], "direction": direction, "amount": amount.strip(),
            "value": value, "date": date, "label": label.strip(), "source": source}


def _confirm_source(conn, job: dict, ev: dict) -> bool:
    """N1: with a document, code re-reads the place and the printed amount must equal the given amount."""
    if ev["source"] == "stated":
        return False
    from pg.core.money import MoneyParseError, parse_money
    from pg.prescribe.recommend import confirm_evidence

    got = confirm_evidence(conn, job["id"], _efm(conn, job["id"]) or 0,
                           [{"kind": "file_locator", "ref": dict(ev["source"])}])[0]
    if not got["confirmed"]:
        raise TivorError("invalid", "EVIDENCE_UNCONFIRMED", f"The place in the document could not be checked: "
                         f"{got['reason']}.", "Check the file and the place, or add it as an event the client told you "
                         "about.")
    try:
        printed = parse_money(got["printed_value"], currency=job["currency"]).value
    except (MoneyParseError, ValueError):
        printed = None
    if printed is None or abs(printed) != ev["value"]:
        raise TivorError("invalid", "LOCATOR_MISMATCH", "The amount printed at that place is not the amount given.",
                         "Give the amount exactly as printed in the document.")
    return True


def check_event(conn, job_id: str, args: dict, *, user_id: str, roles: Iterable[str]) -> dict:
    """The prepare step of #133: refuses a bad request; returns the Confirm card summary."""
    job = _job(conn, job_id)
    _may_add(job, user_id, roles)
    if job["status"] in SIGNOFF_STARTED or conn.execute("SELECT 1 FROM signoff_links WHERE job_id = %s LIMIT 1",
                                                        (job_id,)).fetchone():
        raise TivorError("refused", "REFUSED_STAGE_LOCKED", "Sign-off has started, so known events can't be added "
                         "to this job.", "Start a re-check job to add it.")
    ev = _validate_event(conn, job, args)
    way = "the document" if ev["source"] != "stated" else "what the client told you (kept out of the main forecast)"
    summary = (f"Add a one-off {'payment' if ev['direction'] == 'out' else 'receipt' if ev['direction'] == 'in' else 'floor'}"
               f" '{ev['label']}' of {_num(ev['value'], 'money', job['currency'])}"
               + (f" on {ev['date']}" if ev["date"] else "") + f", from {way}. What's coming will be worked out again.")
    return {"summary": summary, "client_id": job["client_id"]}


def add_event(conn, job_id: str, args: dict, *, user_id: str, roles: Iterable[str], via: str) -> dict:
    """The commit of #133 (after the person confirmed): the client fact, then 10c is marked to run again."""
    check_event(conn, job_id, args, user_id=user_id, roles=roles)
    job = _job(conn, job_id)
    ev = _validate_event(conn, job, args)
    verified = _confirm_source(conn, job, ev)
    in_main = verified and ev["kind"] in ("dated_contract_payment",)
    n = conn.execute("SELECT count(DISTINCT fact_code) FROM client_facts WHERE client_id = %s",
                     (job["client_id"],)).fetchone()[0]
    code = f"F-{n + 1:04d}"
    while conn.execute("SELECT 1 FROM client_facts WHERE client_id = %s AND fact_code = %s",
                       (job["client_id"], code)).fetchone():
        n += 1
        code = f"F-{n + 1:04d}"
    body = {"statement": ev["label"], "value": {"event_kind": ev["kind"], "direction": ev["direction"],
                                                 "amount": ev["amount"], "date": ev["date"], "label": ev["label"],
                                                 "one_off": "yes", "source": ev["source"],
                                                 "in_main_forecast": in_main},
            "scope": {"job_id": job_id}}
    conn.execute(
        """INSERT INTO client_facts (fact_code, client_id, kind, affects_numbers, subject, value_type, body_enc,
                                     confidence, source, channel, job_id, recorded_by)
           VALUES (%s, %s, %s, true, %s, 'money', %s, %s, 'client', %s, %s, %s)""",
        (code, job["client_id"], ev["fact_kind"], f"forecast_event:{ev['kind']}",
         json.dumps(body, sort_keys=True).encode(), "document_verified" if verified else "owner_stated",
         "document" if verified else ("web" if via == "web" else "chat"), job_id, user_id))
    from services.orchestrator.rerun import known_event_changed     # 04 step 10c: a known-event change re-runs 10c

    stale = known_event_changed(conn, job_id)
    return {"fact_code": code, "kind": ev["fact_kind"], "tag": "V" if verified else "A", "in_main_forecast": in_main,
            "rerun": bool(stale),
            "message": ("Saved. What's coming will be worked out again with this event; it is listed for sign-off."
                        if in_main else "Saved. It is shown separately as an 'if this happens' line, not in the main "
                        "forecast, and listed for sign-off.")}


# --- panel C20's extras (GET /api/panel/forecast only; never a chat tool) ---------------------------------------

FLOOR_RULE = "fi_cash_below_floor"         # the one rule whose threshold is the client's safety floor
FLOOR_LABEL = "Your safety floor"          # registry floors copy: "Your safety floor: ..."


def _exact(value: Any) -> str | None:
    """Code's exact decimal as plain text (N3: never a float, never scientific notation), or None."""
    if not isinstance(value, str):
        return None
    try:
        d = Decimal(value.strip())
    except InvalidOperation:
        return None
    return format(d, "f") if d.is_finite() else None


def _markers(events: list[dict], grain: str, periods: list[str]) -> list[dict]:
    """Chart markers: events inside the main forecast whose month is on the chart (month charts only in v1)."""
    if grain != "month":
        return []
    out = []
    for e in events:
        m = re.match(r"^(\d{4})-(\d{2})-\d{2}$", str(e.get("date") or ""))
        if not e.get("in_main_forecast") or not m:
            continue
        period = f"M{m.group(1)}-{m.group(2)}"
        if period in periods:
            out.append({"period": period, "label": e.get("label")})
    return out


def _plot(render: fi.Renderer, f: dict, floor: dict | None, events: list[dict]) -> dict | None:
    """Sizing values for one series' chart: code's exact decimals, used by the panel only to place marks
    (owner choice 2026-12-01, as the dashboard's svg.ts reads `amount`). Every label stays a display string."""
    if f["status"] != "forecast":
        return None
    hist = _history_metrics(render, f)
    plot = {"history": [_exact(x["value"]) for x in hist]}
    for k in ("low", "middle", "high"):
        plot[k] = [_exact(p.get(k)) for p in f["points"]]
    if any(v is None for vals in plot.values() for v in vals):
        return None                                           # anything but exact text: no chart, the list stays
    periods = [str(x["period"]) for x in hist] + [p["period"] for p in f["points"]]
    return plot | {"floor": floor, "markers": _markers(events, f["grain"], periods)}


def _impact_extras(conn, items: list[dict], rules: dict) -> dict[str, dict]:
    reg = {a["id"]: a for a in rules.get("actions") or []}
    out = {}
    for item in items:
        rec = conn.execute("SELECT rec_id::text FROM forecast_impacts WHERE id = %s", (item["impact_id"],)).fetchone()
        rec_id = rec[0] if rec else None
        ords = [r[0] for r in conn.execute("SELECT ordinal FROM recommendation_evidence WHERE rec_id = %s "
                                           "ORDER BY ordinal", (rec_id,))] if rec_id else []
        acts = {}
        for a in item.get("actions") or []:
            levers = []
            for lid, x in ((reg.get(a.get("action_id")) or {}).get("levers") or {}).items():
                if not isinstance(x, dict) or "fixed" in x or not isinstance(x.get("range"), dict):
                    continue                                  # what the what-if (#131) refuses is never offered
                label = x.get("label")
                if not (isinstance(label, str) and label.strip()):
                    continue                                  # owner 2026-12-01: no slider without an approved name
                r = x["range"]
                levers.append({"id": lid, "label": label, "unit": x.get("unit"), "unit_label": x.get("unit_label"),
                               "min": r["min"], "max": r["max"],
                               "step": r.get("step"), "presets": x.get("presets"),
                               "source": (x.get("source") or {}).get("text")})
            acts[a["action_key"]] = {"levers": levers}
        out[item["impact_id"]] = {"rec_id": rec_id, "proof": ords, "actions": acts}
    return out


def panel_extras(conn, job_id: str, listed: dict, impacts: dict) -> dict:
    """What panel C20 needs beyond the chat tools' answers (15 §13.2): chart sizing values with the floor and the
    event markers, each shown impact's recommendation id and proof ordinals (See proof), each action's lever
    ranges (Try other values), and the known events. Served only by GET /api/panel/forecast, under `extras`."""
    events = [{"label": e["label"], "date": e["date"], "in_main_forecast": e["in_main_forecast"], "tag": e["tag"]}
              for e in _events(conn, job_id)]
    efm = _efm(conn, job_id)
    plots: dict[str, Any] = {}
    if efm is not None:
        render = fi.Renderer(conn, job_id, efm)
        shown_ids = {i["impact_id"] for i in impacts.get("impacts") or []}
        for s in listed.get("series") or []:
            f = render.fc.get(s.get("forecast_id"))
            if f is None or f["status"] != "forecast":
                continue
            floor = next((imp for iid, imp in render.fi.items() if iid in shown_ids and imp["rule_id"] == FLOOR_RULE
                          and imp["forecast_id"] == f["id"] and imp["size"].get("threshold") is not None), None)
            floor_view = None
            if floor is not None and _exact(floor["size"]["threshold"]) is not None:
                floor_view = {"value": _exact(floor["size"]["threshold"]),
                              "display": render.num(floor["size"]["threshold"], fi._unit(f["series_id"])),
                              "label": FLOOR_LABEL}
            plot = _plot(render, f, floor_view, events)
            if plot is not None:
                plots[f["id"]] = plot
    return strs({"plots": plots, "impacts": _impact_extras(conn, impacts.get("impacts") or [], fi.load_rules()),
                 "events": events})


__all__ = ["block_5b", "section_2a", "data_note", "mode", "team_view", "signoff_group16", "forecast_list",
           "forecast_detail", "backtest_view", "impacts_view", "action_preview", "lastcheck_view", "track_record",
           "check_event", "add_event", "panel_extras", "load_forecast", "load_impact", "holds_forecast_write", "series_views", "strs",
           "DATA_NOTE_NOT_PREPARED", "DATA_NOTE_FORECASTS_ONLY"]
