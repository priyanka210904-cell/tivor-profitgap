"""Step 10b's human part: the build check, reminders and the Opportunities board (10-TIVOR-SOLUTIONS §6;
CLAUDE.md §0 items 4-6, §9.2 item 121; 02 DDL `build_checks`, `opportunities`; 04 step 10b).

    list_checks(conn, roles=..., filter="waiting", page=1)        the builders' queue (04 §6.7 empty shape)
    get_card(conn, build_check_id, roles=..., scan=None)          the card of 10 §6.2, never a client or party name
    check_answer(conn, build_check_id, roles=..., args=...)        validation only (the prepare step of #118)
    answer(conn, build_check_id, user_id=..., roles=..., args=..., via=...)   the person's answer, then apply
    remind(conn, build_check_id, user_id=..., roles=..., channel=...)          at most once per 4 hours per check
    list_opportunities(conn, roles=..., stage=None, page=1)        the board (admins see client names)
    check_opportunity_update / update_opportunity(...)              any move, with a required note, kept in history
    request_quote(conn, solution_id, channel=...)                  "Request a quote": card -> client_interested
    builder_estimate(conn, solution_id)                            the estimate a projection uses (part a)
    client_safe(view)                                              drops every internal figure (C7 #2)

Rules (all code):
- Only a builder or an admin answers (an admin may act as builder). The AI never answers: in chat the commit tool
  needs the person's nonce (services/mcp/intents.py). Answers are `yes` or `not_now` only (C7 #7: no partner).
- `yes` needs weeks low-high (whole weeks, 1..weeks_max), a build cost range and a monthly running cost (plain
  decimal strings in the client's currency, 0 < low <= high <= the currency cap, 0 <= running <= cost_high), team,
  risks and reuse (3-500 characters). `not_now` needs "Why not now?". An answer that differs from the recommendation
  needs a reason (3-300 characters), stored as the recommendation's override reason (sign-off list).
- `yes` -> solution `confirmed` and `client_visible`, an Opportunities card at `proposed`; `not_now` -> solution
  `not_now`, left out with reason `not_now`. A late answer (the check expired) is recorded and reaches the board;
  the solution stays left out (the delivered outputs do not change). Changing an answer is allowed until the job is
  delivered; a change from yes to not now closes the card with a note (nothing is ever deleted).
- apply runs as code for the check's client (`app.client_id` set for this transaction only, 02 §11.2
  `buildcheck.apply`): the builder never reads solutions, jobs or clients.
- The card carries the code-suggested build time with its basis (the pattern's effort band and similar past builds
  answered yes), labelled as a suggestion (C7 #19, #20). It is scanned for the client's name and every party name
  of the job before it is served; a hit refuses it (REFUSED_PREFLIGHT).
- Reminders: the job owner or an admin, once per 4 hours per check (RATE_LIMITED), an in-app notification to every
  builder, no client data, audited. No email is sent from here.
- Board: admins and builders; every stage move needs a note (3-200 characters), is appended to the history and
  audited; nothing moves a stage by itself (a quote request only moves `proposed` to `client_interested`).
Numbers travel as strings (N3); money is Decimal and is printed only through pg.core.format.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable

import yaml

from pg.audit import append
from pg.core.errors import TivorError, not_found
from pg.core.format import fmt

REGISTRY = Path(__file__).resolve().parents[4] / "registry"

ANSWERS = ("yes", "not_now")
ANSWER_WORDS = {"yes": "Yes, we can build it", "not_now": "Not now"}
ANSWER_HELP = {"yes": "We build it, and supply and fit any hardware ourselves.",
               "not_now": "We can't take this on now. It won't be shown to the client."}
ANSWER_FIELDS = ("answer", "weeks_low", "weeks_high", "cost_low", "cost_high", "running_monthly", "team", "risks",
                 "reuse", "reason")
STAGES = ("proposed", "client_interested", "building", "live", "closed")
STAGE_WORDS = {"proposed": "Proposed", "client_interested": "Client interested", "building": "Building",
               "live": "Live", "closed": "Closed"}
STATUS_WORDS = {"waiting": "Waiting for an answer", "answered": "Answered", "expired": "No answer in time",
                "cancelled": "No longer needed"}
FILTERS = ("waiting", "answered", "all")
KIND_WORDS = {"software": "Software", "ai_assistant": "AI assistant", "automation": "Automation",
              "hardware": "Sensor / hardware", "connection": "Connection to their systems"}
HARDWARE_WORDS = {"weighbridge": "Weighbridge", "scale": "Scale", "cold_chain_sensor": "Cold-chain sensor",
                  "barcode": "Barcode scanner", "rfid": "RFID tags and readers", "machine_sensor": "Machine sensor",
                  "gps": "GPS tracker", "other": "Other hardware"}
DIRECTION_WORDS = {"read": "reads from it", "write": "writes to it", "read_write": "reads and writes"}
METHOD_WORDS = {"connection": "a direct connection", "file_export": "a file export", "manual_upload": "a manual upload",
                "unknown": "a way still to be agreed"}
INDUSTRY_WORDS = {
    "agro_exports": "Agro & food exports", "textiles": "Textiles & apparel",
    "manufacturing": "Manufacturing & engineering", "wholesale": "Wholesale & distribution",
    "restaurants": "Restaurants & food service", "retail_ecom": "Retail & e-commerce",
    "hospitality": "Hotels & hospitality", "healthcare": "Clinics & healthcare practices",
    "services": "Professional services & agencies", "construction": "Construction & contracting",
    "logistics": "Logistics & transport", "saas": "SaaS & software", "generic": "Any other business",
}
COUNTRY_WORDS = {"US": "United States", "IN": "India"}
COUNTRY_CURRENCY = {"US": "USD", "IN": "INR"}
DEFAULT_LIMITS = {"weeks_max": "104", "cost_max": {"INR": "50000000", "USD": "1000000"}}
DEFAULT_QUOTE_TO = "info@tivor.us"
REMIND_HOURS = 4
QUOTE_REPEAT_HOURS = 24
PAGE_SIZE = 20
EMPTY_MESSAGE = {"waiting": "No build checks waiting. We'll tell you when there's a new one.",
                 "answered": "Nothing answered yet.", "all": "Nothing here yet."}
BOARD_EMPTY = "No confirmed solutions yet. They appear here when Tivor engineering says yes to one."
PROJECTION_NOTE = "Projection, not a promise"
REMIND_TEXT = "A build check is waiting for your answer. Open \"Can we build this?\" to see it."
ANSWERED_TEXT = {"yes": "Tivor engineering answered a build check on your job: yes, we can build it.",
                 "not_now": "Tivor engineering answered a build check on your job: not now. It won't be shown to the "
                            "client.",
                 "changed": "Tivor engineering changed its answer on a build check for your job."}
QUOTE_THANKS = "Thanks. We'll get back to you with a quote."

_DIGITS = re.compile(r"^[0-9]{1,4}$")
_MONEY = re.compile(r"^[0-9]{1,13}(\.[0-9]{1,2})?$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_CHECK_COLS = ("id", "solution_id", "job_id", "client_id", "client_code", "industry_pack_id", "country", "spec_enc",
               "scale_enc", "rec_id", "status", "opened_at", "wait_until", "answer", "weeks_low", "weeks_high",
               "currency", "cost_low", "cost_high", "running_monthly", "team_enc", "risks_enc", "reuse_enc",
               "reason_enc", "answered_by", "answered_via", "answered_at", "last_reminded_at")

Scan = Callable[[str], Iterable[str]]


# ================================================================ small helpers ===============================
def _schema(message: str, fix: str = "Fix the answer and send it again.", field: str | None = None) -> TivorError:
    return TivorError("invalid", "SCHEMA", message, fix, details={"field_errors": {field: message}} if field else None)


def _refused_role(message: str, fix: str = "Ask an admin if you need this.") -> TivorError:
    return TivorError("refused", "REFUSED_ROLE", message, fix)


def _uuid(value: Any, what: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise not_found(what) from None


def _text(value: Any) -> str | None:
    return bytes(value).decode("utf-8", "replace") if value is not None else None


def _json(value: Any, default: Any) -> Any:
    if value is None:
        return default
    try:
        return json.loads(bytes(value))
    except (ValueError, TypeError):
        return default


def _iso(ts: datetime | None) -> str | None:
    return ts.astimezone(timezone.utc).isoformat() if ts is not None else None


def _now(conn) -> datetime:
    return conn.execute("SELECT now()").fetchone()[0]


def is_builder(roles: Iterable[str]) -> bool:
    return bool({"builder", "admin"} & set(roles))


def _require_builder(roles: Iterable[str]) -> None:
    if not is_builder(roles):
        raise _refused_role("Only Tivor engineering (a builder) or an admin can do this.",
                            "Ask a builder or an admin.")


def _plain_decimal(d: Decimal) -> str:
    """A Decimal as a plain string without trailing zeros: 18000.00 -> '18000', 400.50 -> '400.5'."""
    s = format(d, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


def _money(value: Decimal | str | None, currency: str) -> str | None:
    return fmt(Decimal(str(value)), "money", currency=currency) if value is not None else None


def _hours_left(conn, wait_until: datetime | None) -> str | None:
    if wait_until is None:
        return None
    secs = (wait_until - _now(conn)).total_seconds()
    return str(max(0, int((Decimal(str(int(secs))) / Decimal(3600)).to_integral_value(ROUND_HALF_UP))))


def _names(conn, user_ids: Iterable[str | None]) -> dict[str, str]:
    ids = [str(u) for u in user_ids if u]
    if not ids:
        return {}
    return {str(i): n for i, n in conn.execute(
        "SELECT id, display_name FROM users WHERE id = ANY(%s::uuid[])", (ids,)).fetchall()}


def client_safe(view: Any) -> Any:
    """Drop every internal figure (payback, the 24-month curve, the build price): anything marked internal: true.
    Clients and team members outside the builder view and sign-off never get them (CLAUDE.md §0 item 4)."""
    if isinstance(view, dict):
        return {k: client_safe(v) for k, v in view.items()
                if not (isinstance(v, dict) and v.get("internal") is True)}
    if isinstance(view, list):
        return [client_safe(v) for v in view if not (isinstance(v, dict) and v.get("internal") is True)]
    return view


def sees_internal(roles: Iterable[str]) -> bool:
    """Payback, the curve and the build price: the builder view and sign-off only (builders, admins, reviewers)."""
    return bool({"builder", "admin", "reviewer"} & set(roles))


# ================================================================ settings and registry ========================
def _setting(conn, key: str) -> Any:
    row = conn.execute("SELECT value FROM settings WHERE key = %s", (key,)).fetchone()
    return row[0] if row else None


def quote_request_to(conn) -> str:
    """Where "Request a quote" requests go (setting `quote_request_to`, default info@tivor.us; live)."""
    value = _setting(conn, "quote_request_to")
    return value if isinstance(value, str) and _EMAIL.match(value) else DEFAULT_QUOTE_TO


def estimate_limits(conn) -> dict:
    """Setting `build_estimate_limits` (10 §8.5, proposed; default owner can change)."""
    value = _setting(conn, "build_estimate_limits")
    limits = json.loads(json.dumps(DEFAULT_LIMITS))
    if isinstance(value, dict):
        if str(value.get("weeks_max", "")).isdigit():
            limits["weeks_max"] = str(value["weeks_max"])
        for cur, cap in (value.get("cost_max") or {}).items():
            if cur in limits["cost_max"] and _MONEY.match(str(cap)):
                limits["cost_max"][cur] = str(cap)
    return limits


@lru_cache(maxsize=1)
def _patterns() -> dict[str, dict]:
    data = yaml.safe_load((REGISTRY / "solution_patterns.yaml").read_text(encoding="utf-8"))
    return {p["id"]: p for p in data.get("patterns", [])}


# ================================================================ the check row ================================
def load_check(conn, build_check_id: Any, *, lock: bool = False) -> dict:
    key = _uuid(build_check_id, "build check")
    row = conn.execute(f"SELECT {', '.join(_CHECK_COLS)} FROM build_checks WHERE id = %s"
                       f"{' FOR UPDATE' if lock else ''}", (key,)).fetchone()
    if row is None:
        raise not_found("build check")
    check = dict(zip(_CHECK_COLS, row))
    for k in ("id", "solution_id", "job_id", "client_id", "rec_id", "answered_by"):
        check[k] = str(check[k]) if check[k] is not None else None
    check["spec"] = _json(check.pop("spec_enc"), {})
    check["scale"] = _json(check.pop("scale_enc"), [])
    for k in ("team", "risks", "reuse", "reason"):
        check[k] = _text(check.pop(f"{k}_enc"))
    return check


def _currency(check: dict) -> str:
    cur = check.get("currency") or check["spec"].get("currency")
    return cur if cur in ("USD", "INR") else COUNTRY_CURRENCY.get(check["country"], "USD")


def _spec_text(spec: dict, key: str) -> Any:
    """Code renders the AI's *_tpl fields before it stores the card (part a); fall back to the raw field."""
    return spec.get(key) if spec.get(key) is not None else spec.get(f"{key}_tpl")


def _code(check: dict) -> dict:
    """Part a's open_build_check keeps code's own fields (name, kinds, pattern) under spec["code"]."""
    code = check["spec"].get("code")
    return code if isinstance(code, dict) else {}


def _pattern_id(conn, check: dict) -> str | None:
    pid = check["spec"].get("pattern_id") or _code(check).get("pattern_id")
    if pid:
        return pid
    row = conn.execute("SELECT pattern_id FROM solutions WHERE id = %s", (check["solution_id"],)).fetchone()
    return row[0] if row else None


def _name(check: dict) -> str:
    spec = check["spec"]
    pid = spec.get("pattern_id") or _code(check).get("pattern_id")
    name = spec.get("solution_name") or spec.get("name") or _code(check).get("name")
    if not name and pid in _patterns():
        name = _patterns()[pid].get("name")
    return name or f"A solution for {INDUSTRY_WORDS.get(check['industry_pack_id'], 'a client')}"


def _kinds(conn, check: dict) -> list[str]:
    kinds = check["spec"].get("kinds") or _code(check).get("kinds")
    if kinds is None:
        row = conn.execute("SELECT kinds FROM solutions WHERE id = %s", (check["solution_id"],)).fetchone()
        kinds = list(row[0]) if row else []
    if check["spec"].get("hardware") and "hardware" not in kinds:
        kinds = list(kinds) + ["hardware"]
    return list(kinds)


def _kinds_text(kinds: list[str]) -> str:
    return " · ".join(KIND_WORDS.get(k, k) for k in kinds)


# ================================================================ suggested build time ==========================
def _median(values: list[int]) -> int:
    v = sorted(values)
    n = len(v)
    mid = Decimal(v[n // 2]) if n % 2 else (Decimal(v[n // 2 - 1]) + Decimal(v[n // 2])) / 2
    return int(mid.to_integral_value(ROUND_HALF_UP))


def suggest_weeks_from(bands: list[tuple[int, int]], past: list[tuple[int, int]]) -> tuple[int, int] | None:
    """Code's suggestion (C7 #19): the pattern's registered effort band (widest over its bands) together with
    similar past builds answered yes: low = median of [band low] + past lows, high = median of [band high] + past
    highs, half up. None when there is neither."""
    lows = ([min(b[0] for b in bands)] if bands else []) + [p[0] for p in past]
    highs = ([max(b[1] for b in bands)] if bands else []) + [p[1] for p in past]
    if not lows:
        return None
    low, high = _median(lows), _median(highs)
    return max(1, low), max(max(1, low), high)


def _similar_builds(conn, check: dict, pattern_id: str | None) -> list[tuple[int, int]]:
    if not pattern_id:
        return []
    rows = conn.execute(
        """SELECT spec_enc, weeks_low, weeks_high FROM build_checks
           WHERE answer = 'yes' AND id <> %s AND weeks_low IS NOT NULL ORDER BY answered_at DESC LIMIT 200""",
        (check["id"],)).fetchall()
    out = []
    for raw, lo, hi in rows:
        spec = _json(raw, {})
        code = spec.get("code") if isinstance(spec.get("code"), dict) else {}
        if (spec.get("pattern_id") or code.get("pattern_id")) == pattern_id:
            out.append((int(lo), int(hi)))
    return out


def suggest_weeks(conn, check: dict) -> dict | None:
    pattern_id = _pattern_id(conn, check)
    pattern = _patterns().get(pattern_id or "")
    bands = [(int(b["weeks_low"]), int(b["weeks_high"])) for b in (pattern or {}).get("build_effort_bands") or []]
    past = _similar_builds(conn, check, pattern_id)
    got = suggest_weeks_from(bands, past)
    if got is None:
        return None
    low, high = got
    n = len(past)
    basis_words = []
    if bands:
        basis_words.append(f"the {pattern.get('name', pattern_id)} effort band")
    if n:
        basis_words.append(f"{n} similar build{'s' if n != 1 else ''}")
    return {"low": str(low), "high": str(high),
            "text": f"Suggested: {low}–{high} weeks (from {' and '.join(basis_words)}). A suggestion: confirm or "
                    f"change it.",
            "basis": {"pattern_id": pattern_id, "band_weeks_low": str(min(b[0] for b in bands)) if bands else None,
                      "band_weeks_high": str(max(b[1] for b in bands)) if bands else None,
                      "similar_builds": str(n)}}


def _typical_effort(check: dict) -> dict | None:
    pattern = _patterns().get(check["spec"].get("pattern_id") or _code(check).get("pattern_id") or "")
    cur = _currency(check)
    bands = [b for b in (pattern or {}).get("build_effort_bands") or [] if b.get("currency") == cur]
    if not bands:
        return None
    lo = min(Decimal(str(b["cost_low"])) for b in bands)
    hi = max(Decimal(str(b["cost_high"])) for b in bands)
    run = max(Decimal(str(b["running_monthly"])) for b in bands)
    return {"text": f"Typical for this kind of solution: {_money(lo, cur)}–{_money(hi, cur)} to build, "
                    f"{_money(run, cur)} a month to run. A starting point, not a quote.",
            "currency": cur}


# ================================================================ the name scan =================================
def job_names(conn, job_id: str) -> list[str]:
    """The client's name and every party name of the job (pseudonyms' real names). Needs a connection that may
    read them (code, or an admin); a builder's own connection cannot."""
    out = []
    row = conn.execute("SELECT c.name FROM jobs j JOIN clients c ON c.id = j.client_id WHERE j.id = %s",
                       (job_id,)).fetchone()
    if row:
        out.append(row[0])
    rows = conn.execute("SELECT client_id::text, party_key_hash, real_name_enc FROM pseudonyms WHERE job_id = %s",
                        (job_id,)).fetchall()
    if rows:      # Task C: real_name_enc is encrypted with the client's key and bound to its row (02 §5.2)
        from pg.crypto.envelope import decrypt_value
        from pg.crypto.keys import client_dek
        from pg.labels.db import pseudonym_row_id

        dek, _ = client_dek(conn, rows[0][0], create=False)
        out += [decrypt_value(dek, bytes(enc), table="pseudonyms", column="real_name_enc",
                              row_id=pseudonym_row_id(str(job_id), bytes(h))).decode("utf-8")
                for _c, h, enc in rows]
    return [n for n in out if n and len(n.strip()) >= 3]


def scan_names(conn, check: dict) -> list[str]:
    """job_names read as code for this check's client only (app.client_id for this transaction, as
    `buildcheck.apply`): a builder's own connection cannot read client or party names, the scan must."""
    old = conn.execute("SELECT current_setting('app.client_id', true)").fetchone()[0]
    conn.execute("SELECT set_config('app.client_id', %s, true)", (check["client_id"],))
    try:
        return job_names(conn, check["job_id"])
    finally:
        conn.execute("SELECT set_config('app.client_id', %s, true)", (old or "",))


def name_hits(payload: Any, names: Iterable[str]) -> list[str]:
    text = json.dumps(payload, ensure_ascii=False).lower()
    return [n for n in names if re.search(r"(?<!\w)" + re.escape(n.lower().strip()) + r"(?!\w)", text)]


def _refuse_names() -> TivorError:
    return TivorError("refused", "REFUSED_PREFLIGHT",
                      "This build check names the client or someone they deal with, so we can't show it.",
                      "Ask the person running the job to send the question again without names.")


# ================================================================ the queue =====================================
def _row(conn, check: dict) -> dict:
    kinds = _kinds(conn, check)
    return {
        "build_check_id": check["id"], "name": _name(check),
        "industry": INDUSTRY_WORDS.get(check["industry_pack_id"], check["industry_pack_id"]),
        "country": COUNTRY_WORDS.get(check["country"], check["country"]), "client_code": check["client_code"],
        "kinds": kinds, "kinds_text": _kinds_text(kinds), "hardware": bool(check["spec"].get("hardware")),
        "status": check["status"], "status_text": STATUS_WORDS.get(check["status"], ""),
        "asked_at": _iso(check["opened_at"]), "answer_by": _iso(check["wait_until"]),
        "hours_left": _hours_left(conn, check["wait_until"]) if check["status"] == "waiting" else None,
        "answer": check["answer"], "answer_text": ANSWER_WORDS.get(check["answer"] or "", None),
        "answered_at": _iso(check["answered_at"]),
    }


def list_checks(conn, *, roles: Iterable[str], filter: str = "waiting", page: int = 1,
                page_size: int = PAGE_SIZE) -> dict:
    """The builders' queue, oldest first; never the client's name (03 #116). Empty: the fixed shape of 04 §6.7."""
    _require_builder(roles)
    if filter not in FILTERS:
        raise _schema("Show waiting, answered or all build checks.", "Use filter waiting, answered or all.", "filter")
    try:
        page, page_size = max(1, int(page)), min(500, max(1, int(page_size)))
    except (TypeError, ValueError):
        raise _schema("The page must be a whole number.", "Use page 1, 2, ...", "page") from None
    where = {"waiting": "status = 'waiting'", "answered": "status = 'answered'",
             "all": "status IN ('waiting','answered','expired')"}[filter]
    ids = [str(r[0]) for r in conn.execute(
        f"SELECT id FROM build_checks WHERE {where} ORDER BY opened_at, id LIMIT %s OFFSET %s",
        (page_size + 1, (page - 1) * page_size)).fetchall()]
    counts = dict(conn.execute(
        """SELECT 'waiting', count(*) FILTER (WHERE status = 'waiting') FROM build_checks
           UNION ALL SELECT 'answered', count(*) FILTER (WHERE status = 'answered') FROM build_checks
           UNION ALL SELECT 'all', count(*) FILTER (WHERE status IN ('waiting','answered','expired'))
           FROM build_checks""").fetchall())
    rows = [_row(conn, load_check(conn, i)) for i in ids[:page_size]]
    next_at = conn.execute("SELECT min(wait_until) FROM build_checks WHERE status = 'waiting'").fetchone()[0]
    return {"checks": rows, "next_check_at": _iso(next_at) if rows else None,
            "message": "" if rows else EMPTY_MESSAGE[filter], "filter": filter, "page": str(page),
            "has_more": len(ids) > page_size, "counts": {k: str(v) for k, v in counts.items()}}


# ================================================================ the card ======================================
def _recommendation(conn, check: dict) -> dict | None:
    if not check["rec_id"]:
        return None
    rec = conn.execute(
        """SELECT option_id, strength, reasoning_enc, counter_evidence_enc, flip_condition_enc, status
           FROM recommendations WHERE id = %s""", (check["rec_id"],)).fetchone()
    if rec is None or rec[5] != "shown":
        return None
    proof = [{"kind": k, "display": _text(p), "source": _proof_source(k, ref)} for k, ref, p, ok in conn.execute(
        """SELECT kind, ref, printed_value_enc, confirmed FROM recommendation_evidence WHERE rec_id = %s
           ORDER BY ordinal""", (check["rec_id"],)).fetchall() if ok]
    return {"option_key": rec[0], "label": ANSWER_WORDS.get(rec[0], rec[0]), "strength": rec[1], "why": _text(rec[2]),
            "proof": proof, "counter_evidence": _text(rec[3]), "would_change_if": _text(rec[4])}


def _proof_source(kind: str, ref: Any) -> str:
    ref = ref if isinstance(ref, dict) else {}
    if kind == "pattern":
        return "Our list of solutions we know how to build"
    if kind == "component":
        return "Parts we have built before"
    if kind == "past_build":
        return "An earlier build Tivor engineering said yes to"
    if kind == "metric":
        return "The client's checked numbers"
    return "The client's records"


def _answer_view(conn, check: dict) -> dict | None:
    if not check["answer"]:
        return None
    cur = _currency(check)
    rec = conn.execute("SELECT option_id, followed FROM recommendations WHERE id = %s",
                       (check["rec_id"],)).fetchone() if check["rec_id"] else None
    view = {"answer": check["answer"], "label": ANSWER_WORDS[check["answer"]], "reason": check["reason"],
            "by": _names(conn, [check["answered_by"]]).get(check["answered_by"] or "", ""),
            "at": _iso(check["answered_at"]), "via": check["answered_via"],
            "followed": None if rec is None else rec[0] == check["answer"],
            "recommended": None if rec is None else rec[0]}
    if check["answer"] == "yes":
        view |= {"weeks": f"{check['weeks_low']}–{check['weeks_high']} weeks",
                 "cost": f"{_money(check['cost_low'], cur)}–{_money(check['cost_high'], cur)}",
                 "running": f"{_money(check['running_monthly'], cur)} a month",
                 "team": check["team"], "risks": check["risks"], "reuse": check["reuse"],
                 "estimate": {"weeks_low": str(check["weeks_low"]), "weeks_high": str(check["weeks_high"]),
                              "cost_low": _plain_decimal(check["cost_low"]),
                              "cost_high": _plain_decimal(check["cost_high"]),
                              "running_monthly": _plain_decimal(check["running_monthly"]), "currency": cur}}
    return view


def get_card(conn, build_check_id: Any, *, roles: Iterable[str], scan: Scan | None = None) -> dict:
    """The card of 10 §6.2 (03 #117). `scan(job_id)` returns the names to look for; by default they are read on
    this connection (code or an admin). A hit refuses the card (10 §6.8)."""
    _require_builder(roles)
    check = load_check(conn, build_check_id)
    spec = check["spec"]
    reuse = spec.get("reuse") or {}
    limits = estimate_limits(conn)
    cur = _currency(check)
    card = _row(conn, check) | {
        "problem": _spec_text(spec, "problem_summary"),
        "scale": [{"label": s.get("label"), "display": s.get("display"), "tag": s.get("tag")}
                  for s in check["scale"] if isinstance(s, dict)],
        "what_it_does": list(_spec_text(spec, "what_it_does") or []),
        "users": [{"role": u.get("role") or u.get("role_tpl"), "use": u.get("use") or u.get("use_tpl")}
                  for u in spec.get("users") or []],
        "data_in": [{"system": d.get("system") or d.get("system_id") or "Their records",
                     "what": d.get("what") or d.get("what_tpl")} for d in spec.get("data_in") or []],
        "data_out": [{"what": d.get("what") or d.get("what_tpl"), "to": d.get("to") or d.get("to_tpl")}
                     for d in spec.get("data_out") or []],
        "integrations": [{"system": d.get("system") or d.get("system_id"),
                          "direction": DIRECTION_WORDS.get(d.get("direction"), d.get("direction")),
                          "method": METHOD_WORDS.get(d.get("method"), d.get("method")),
                          "note": d.get("note") or d.get("note_tpl") or ""} for d in spec.get("integrations") or []],
        "hardware": [{"kind": HARDWARE_WORDS.get(d.get("kind"), d.get("kind")), "what": d.get("what") or
                      d.get("what_tpl"), "supplied_by": "Tivor"} for d in spec.get("hardware") or []],
        "ai_parts": [{"what": d.get("what") or d.get("what_tpl"),
                      "person_approves": d.get("person_approves") or d.get("person_approves_tpl")}
                     for d in spec.get("ai_parts") or []],
        "out_of_scope": list(_spec_text(spec, "out_of_scope") or []),
        "questions": list(_spec_text(spec, "builder_questions") or []),
        "reuse": {"past_builds": [{"ref": p.get("ref"), "why": p.get("why_similar") or p.get("why_similar_tpl")}
                                  for p in reuse.get("past_builds") or []],
                  "components": [{"ref": c.get("ref"), "how": c.get("how_reused") or c.get("how_reused_tpl")}
                                 for c in reuse.get("components") or []],
                  "none_found": reuse.get("none_found", "yes") in ("yes", True)},
        "suggested_build_time": suggest_weeks(conn, check),
        "typical_effort": _typical_effort(check),
        "answer_options": [{"key": k, "label": ANSWER_WORDS[k], "help": ANSWER_HELP[k]} for k in ANSWERS],
        "recommendation": _recommendation(conn, check),
        "estimate_rules": {"currency": cur, "weeks_max": limits["weeks_max"],
                           "cost_max": limits["cost_max"][cur]},
        "answer": _answer_view(conn, check),
        "can_change": check["status"] in ("waiting", "answered", "expired") and not _delivered(conn, check),
    }
    names = list(scan(check["job_id"]) if scan is not None else scan_names(conn, check))
    if name_hits(card, names):
        raise _refuse_names()
    return card


def _delivered(conn, check: dict) -> bool:
    row = conn.execute("SELECT status::text FROM jobs WHERE id = %s", (check["job_id"],)).fetchone()
    if row is not None:
        return row[0] in ("delivered", "recalled", "archived", "purged")
    row = conn.execute("SELECT status FROM solutions WHERE id = %s", (check["solution_id"],)).fetchone()
    return bool(row) and row[0] == "shown"


# ================================================================ answering ======================================
def _str_field(args: dict, key: str, lo: int, hi: int, label: str) -> str:
    value = args.get(key)
    if not isinstance(value, str) or not (lo <= len(value.strip()) <= hi):
        raise _schema(f"{label} needs {lo} to {hi} characters.", f"Type the {label.lower()} in your own words.", key)
    return value.strip()


def _weeks(args: dict, key: str, weeks_max: int) -> int:
    value = args.get(key)
    if not isinstance(value, str) or not _DIGITS.match(value):
        raise _schema("Weeks must be whole numbers, sent as text.", "Type whole weeks, for example 6.", key)
    n = int(value)
    if not 1 <= n <= weeks_max:
        raise _schema(f"Weeks must be between 1 and {weeks_max}.", f"Type whole weeks from 1 to {weeks_max}.", key)
    return n


def _amount(args: dict, key: str) -> Decimal:
    value = args.get(key)
    if not isinstance(value, str) or not _MONEY.match(value.replace(",", "")):
        raise _schema("Amounts must be plain numbers, sent as text.", "Type the amount, for example 18000.", key)
    return Decimal(value.replace(",", ""))


def validate_answer(conn, check: dict, args: dict) -> dict:
    """Refuses (SCHEMA) anything but a complete, sane answer (10 §6.5; ST-19, ST-37). Returns it normalised."""
    if not isinstance(args, dict):
        raise _schema("The answer is a set of named fields.")
    unknown = sorted(set(args) - set(ANSWER_FIELDS) - {"build_check_id"})
    if unknown:
        raise _schema(f"Unknown field: {unknown[0]}.", "Send only the fields of the answer.", unknown[0])
    answer = args.get("answer")
    if answer not in ANSWERS:
        raise _schema("The answer is \"Yes, we can build it\" or \"Not now\".", "Answer yes or not_now.", "answer")
    out: dict[str, Any] = {"answer": answer}
    reason = args.get("reason")
    if reason is not None and not isinstance(reason, str):
        raise _schema("The reason must be text.", field="reason")
    reason = (reason or "").strip()
    if answer == "yes":
        limits = estimate_limits(conn)
        cur = _currency(check)
        wmax = int(limits["weeks_max"])
        lo_w, hi_w = _weeks(args, "weeks_low", wmax), _weeks(args, "weeks_high", wmax)
        if lo_w > hi_w:
            raise _schema("\"From\" weeks can't be more than \"to\" weeks.", field="weeks_low")
        lo_c, hi_c, run = _amount(args, "cost_low"), _amount(args, "cost_high"), _amount(args, "running_monthly")
        cap = Decimal(limits["cost_max"][cur])
        if lo_c <= 0:
            raise _schema("The build cost must be more than zero.", field="cost_low")
        if lo_c > hi_c:
            raise _schema("\"From\" cost can't be more than \"to\" cost.", field="cost_low")
        if hi_c > cap:
            raise _schema(f"The build cost is above the limit of {_money(cap, cur)}.",
                          "Check the amount, or ask an admin to change the limit.", "cost_high")
        if run > hi_c:
            raise _schema("The monthly running cost can't be more than the build cost.", field="running_monthly")
        out |= {"weeks_low": lo_w, "weeks_high": hi_w, "cost_low": lo_c, "cost_high": hi_c, "running_monthly": run,
                "currency": cur, "team": _str_field(args, "team", 3, 200, "Team"),
                "risks": _str_field(args, "risks", 3, 500, "Risks"),
                "reuse": _str_field(args, "reuse", 3, 500, "What we reuse")}
    else:
        for key in ("weeks_low", "weeks_high", "cost_low", "cost_high", "running_monthly", "team", "risks", "reuse"):
            if args.get(key) not in (None, ""):
                raise _schema("\"Not now\" takes no estimate.", "Leave the estimate empty for \"Not now\".", key)
        if not 3 <= len(reason) <= 300:
            raise _schema("Tell the team why not now (3 to 300 characters).", field="reason")
    rec = conn.execute("SELECT option_id FROM recommendations WHERE id = %s AND status = 'shown'",
                       (check["rec_id"],)).fetchone() if check["rec_id"] else None
    recommended = rec[0] if rec else None
    if recommended is not None and answer != recommended and not 3 <= len(reason) <= 300:
        raise _schema(f"Our recommendation was \"{ANSWER_WORDS.get(recommended, recommended)}\". Tell us why you "
                      f"chose differently (3 to 300 characters).", field="reason")
    out["reason"] = reason or None
    out["recommended"] = recommended
    return out


def summary_line(check: dict, a: dict) -> str:
    """The plain line the person confirms (chat form, web confirm modal)."""
    head = f"Answer the build check \"{_name(check)}\": {ANSWER_WORDS[a['answer']]}"
    if a["answer"] == "not_now":
        return f"{head}. This solution will not be shown to the client. Reason: {a['reason']}"
    cur = a["currency"]
    return (f"{head} · {a['weeks_low']}–{a['weeks_high']} weeks · {_money(a['cost_low'], cur)}–"
            f"{_money(a['cost_high'], cur)} to build · {_money(a['running_monthly'], cur)} a month to run. "
            f"The client sees this solution once the job is approved.")


def check_answer(conn, build_check_id: Any, *, roles: Iterable[str], args: dict) -> dict:
    """The prepare step of #118: role, state and fields. Returns {"summary", "answer"}."""
    _require_builder(roles)
    check = load_check(conn, build_check_id)
    _answerable(conn, check)
    a = validate_answer(conn, check, args)
    return {"summary": summary_line(check, a), "answer": a, "check": check}


def _answerable(conn, check: dict) -> None:
    if check["status"] == "cancelled":
        raise TivorError("changed", "VERSION_MOVED", "This build check is no longer needed.",
                         "Open the list of build checks again.")
    if check["answer"] is not None and _delivered(conn, check):
        raise TivorError("changed", "VERSION_MOVED", "The job is delivered, so this answer can't change now.",
                         "Ask an admin if the answer must change.")


def answer(conn, build_check_id: Any, *, user_id: str, roles: Iterable[str], args: dict, via: str,
           audit: bool = True, apply: bool = True) -> dict:
    """The person's answer (10 §6.4): writes the answer, the recommendation's decision and (unless the caller audits
    the action itself) the `build_check.answer` audit row, then applies it as code. With apply=False (the web: the
    answer is written under the builder's own row-level security) the caller commits and runs apply_answer on a
    code connection with `previous` and `late` from the result (02 §11.2 `buildcheck.apply`)."""
    _require_builder(roles)
    check = load_check(conn, build_check_id, lock=True)
    _answerable(conn, check)
    a = validate_answer(conn, check, args)
    late = check["status"] == "expired"
    previous = check["answer"]
    conn.execute(
        """UPDATE build_checks SET status = 'answered', answer = %s, weeks_low = %s, weeks_high = %s, currency = %s,
                  cost_low = %s, cost_high = %s, running_monthly = %s, team_enc = %s, risks_enc = %s, reuse_enc = %s,
                  reason_enc = %s, answered_by = %s, answered_via = %s, answered_at = now()
           WHERE id = %s""",
        (a["answer"], a.get("weeks_low"), a.get("weeks_high"), a.get("currency"), a.get("cost_low"),
         a.get("cost_high"), a.get("running_monthly"), _enc(a.get("team")), _enc(a.get("risks")),
         _enc(a.get("reuse")), _enc(a["reason"]), user_id, via, check["id"]))
    followed = None
    if a["recommended"] is not None:
        followed = a["answer"] == a["recommended"]
        conn.execute(
            """UPDATE recommendations SET decided_option_id = %s, followed = %s, override_reason_enc = %s,
                      decided_by = %s, decided_at = now() WHERE id = %s""",
            (a["answer"], followed, None if followed else _enc(a["reason"]), user_id, check["rec_id"]))
    why = audit_reason(a, followed, late, previous)
    if audit:
        append(conn, actor_kind="person", channel="web" if via == "web" else "mcp", action="build_check.answer",
               outcome="ok", user_id=user_id, job_id=check["job_id"], client_id=check["client_id"], reason=why)
    applied = apply_answer(conn, check["id"], previous=previous, late=late) if apply else {"solution_status": None}
    return {"previous": previous, "build_check": {"id": check["id"], "status": "answered", "answer": a["answer"], "followed": followed,
                            "late": late, "changed": previous is not None},
            "solution": {"status": applied["solution_status"]},
            "opportunity": applied.get("opportunity"), "audit_reason": why,
            "job_id": check["job_id"], "client_id": check["client_id"]}


def audit_reason(a: dict, followed: bool | None, late: bool, previous: str | None) -> str:
    parts = [a["answer"]]
    if a["answer"] == "yes":
        parts.append(f"weeks {a['weeks_low']}-{a['weeks_high']}; cost {_plain_decimal(a['cost_low'])}-"
                     f"{_plain_decimal(a['cost_high'])} {a['currency']}; running {_plain_decimal(a['running_monthly'])}")
    parts.append("no recommendation" if followed is None else
                 "followed our recommendation" if followed else "chose differently; listed for sign-off")
    if late:
        parts.append("late answer")
    if previous:
        parts.append(f"changed from {previous}")
    return "; ".join(parts)


def _enc(text: str | None) -> bytes | None:
    return text.encode("utf-8") if text else None


def apply_answer(conn, build_check_id: str, *, previous: str | None = None, late: bool = False) -> dict:
    """`buildcheck.apply` (02 §11.2): code, for this check's client only (app.client_id for this transaction), sets
    the solution's status and client_visible and keeps the Opportunities card. The builder never reads solutions."""
    row = conn.execute("SELECT client_id::text FROM build_checks WHERE id = %s", (build_check_id,)).fetchone()
    old = conn.execute("SELECT current_setting('app.client_id', true)").fetchone()[0]
    conn.execute("SELECT set_config('app.client_id', %s, true)", (row[0],))
    try:
        return _apply(conn, load_check(conn, build_check_id), previous=previous, late=late)
    finally:
        conn.execute("SELECT set_config('app.client_id', %s, true)", (old or "",))


def _apply(conn, check: dict, *, previous: str | None, late: bool) -> dict:
    """Part a (pg.prescribe.solutions.apply_build_check_answer) owns the solution's status, client_visible, the
    projection's estimate and the board row it creates (coordinator decision, P3). This side keeps the board card's
    history (a change to not now closes it; nothing is deleted), tells the job owner, and leaves a late answer (or a
    solution already left out or shown) out of the delivered outputs without calling part a."""
    from pg.prescribe import solutions as part_a

    sol = conn.execute("SELECT status, left_out_reason FROM solutions WHERE id = %s",
                       (check["solution_id"],)).fetchone()
    status = sol[0] if sol else None
    left_out = sol[1] if sol else None
    keep_out = late or left_out in ("no_answer_in_time", "dropped_by_person") or status in ("shown", "superseded")
    if sol is not None and not keep_out:
        status = part_a.apply_build_check_answer(conn, check["id"])["status"]
    else:
        append(conn, actor_kind="code", channel="code", action="buildcheck.apply", outcome="ok",
               job_id=check["job_id"], client_id=check["client_id"],
               reason=f"{check['answer']}: solution {status or 'not found'}; late, left out")
    opp = _keep_card(conn, check, previous)
    owner = conn.execute("SELECT owner_id::text FROM jobs WHERE id = %s", (check["job_id"],)).fetchone()
    if owner:
        text = ANSWERED_TEXT["changed"] if previous and previous != check["answer"] else ANSWERED_TEXT[check["answer"]]
        conn.execute("""INSERT INTO notifications (user_id, job_id, kind, text)
                        VALUES (%s, %s, 'build_check_answered', %s)""", (owner[0], check["job_id"], text))
    return {"solution_status": status, "opportunity": opp}


def _history(raw: Any) -> list[dict]:
    value = _json(raw, [])
    return value if isinstance(value, list) else []


def _keep_card(conn, check: dict, previous: str | None) -> dict | None:
    """yes -> one card at `proposed` (created once); a change to not now closes it with a note (never deleted)."""
    row = conn.execute("SELECT id::text, stage, history_enc FROM opportunities WHERE build_check_id = %s",
                       (check["id"],)).fetchone()
    now = _iso(_now(conn))
    if check["answer"] == "yes":
        if row is None:
            history = [{"stage": "proposed", "note": "Tivor engineering said yes.", "by": check["answered_by"],
                        "at": now, "source": "build_check"}]
            oid = str(conn.execute(
                """INSERT INTO opportunities (build_check_id, solution_id, job_id, client_id, stage, projected_enc,
                                              history_enc, updated_by)
                   VALUES (%s, %s, %s, %s, 'proposed', %s, %s, %s) RETURNING id""",
                (check["id"], check["solution_id"], check["job_id"], check["client_id"], _projected(conn, check),
                 json.dumps(history).encode(), check["answered_by"])).fetchone()[0])
            return {"id": oid, "stage": "proposed"}
        if not _history(row[2]):                          # created by part a: start its history here
            history = [{"stage": row[1], "note": "Tivor engineering said yes.", "by": check["answered_by"],
                        "at": now, "source": "build_check"}]
            conn.execute("UPDATE opportunities SET history_enc = %s, updated_by = %s WHERE id = %s",
                         (json.dumps(history).encode(), check["answered_by"], row[0]))
            return {"id": row[0], "stage": row[1]}
        if row[1] == "closed" and previous == "not_now":
            note = "Tivor engineering changed its answer to yes."
            history = _history(row[2]) + [{"stage": "proposed", "note": note, "by": check["answered_by"], "at": now,
                                           "source": "build_check"}]
            conn.execute("""UPDATE opportunities SET stage = 'proposed', note_enc = %s, history_enc = %s, updated_by = %s,
                                   updated_at = now() WHERE id = %s""",
                         (note.encode(), json.dumps(history).encode(), check["answered_by"], row[0]))
            return {"id": row[0], "stage": "proposed"}
        return {"id": row[0], "stage": row[1]}
    if row is not None and row[1] != "closed":
        note = "Tivor engineering changed its answer to not now."
        history = _history(row[2]) + [{"stage": "closed", "note": note, "by": check["answered_by"], "at": now,
                                       "source": "build_check"}]
        conn.execute("""UPDATE opportunities SET stage = 'closed', note_enc = %s, history_enc = %s, updated_by = %s,
                               updated_at = now() WHERE id = %s""",
                     (note.encode(), json.dumps(history).encode(), check["answered_by"], row[0]))
        return {"id": row[0], "stage": "closed"}
    return None


def _projected(conn, check: dict) -> bytes | None:
    """The Expected-scenario extra profit per year, as code's display string, from the solution's projection
    (projections.outputs_enc, written by part a). None until it exists."""
    row = conn.execute("SELECT outputs_enc FROM projections WHERE solution_id = %s ORDER BY created_at DESC LIMIT 1",
                       (check["solution_id"],)).fetchone()
    data = _json(row[0], None) if row else None
    expected = data.get("expected") if isinstance(data, dict) else None
    outputs = expected.get("outputs") if isinstance(expected, dict) else None
    for o in outputs or []:
        if isinstance(o, dict) and o.get("id") == "gain" and o.get("display"):
            return json.dumps({"display": o["display"], "tag": o.get("tag", "A")}).encode()
    return None


def builder_estimate(conn, solution_id: Any) -> dict | None:
    """The builder's confirmed estimate for a solution's projection (part a's `pg.prescribe.projection.prepare`
    `builder_estimate`), or None while there is no `yes`."""
    row = conn.execute(
        """SELECT weeks_low, weeks_high, cost_low, cost_high, running_monthly, currency FROM build_checks
           WHERE solution_id = %s AND answer = 'yes'""", (_uuid(solution_id, "solution"),)).fetchone()
    if row is None:
        return None
    return {"weeks_low": int(row[0]), "weeks_high": int(row[1]), "cost_low": _plain_decimal(row[2]),
            "cost_high": _plain_decimal(row[3]), "running_monthly": _plain_decimal(row[4]), "currency": row[5]}


# ================================================================ reminders ======================================
def remind(conn, build_check_id: Any, *, user_id: str, roles: Iterable[str], channel: str = "web",
           audit: bool = True) -> dict:
    """#126: the job owner or an admin; at most once per 4 hours per check; an in-app note to every builder with no
    client data (10 §6.6). No email is sent here."""
    check = load_check(conn, build_check_id, lock=True)
    owner = conn.execute("SELECT owner_id::text FROM jobs WHERE id = %s", (check["job_id"],)).fetchone()
    if "admin" not in set(roles) and (owner is None or owner[0] != user_id):
        raise _refused_role("Only the person running this job or an admin can remind Tivor engineering.",
                            "Ask the person running the job.")
    if check["status"] != "waiting":
        raise TivorError("changed", "VERSION_MOVED", "This build check is already answered or closed.",
                         "Open the solution again to see where it stands.")
    now = _now(conn)
    last = check["last_reminded_at"]
    if last is not None and now - last < timedelta(hours=REMIND_HOURS):
        wait = int((last + timedelta(hours=REMIND_HOURS) - now).total_seconds())
        raise TivorError("rate_limited", "RATE_LIMITED", "Tivor engineering was reminded less than 4 hours ago.",
                         "You can remind them again later.", retryable=True,
                         details={"retry_after_s": str(max(1, wait)),
                                  "next_allowed_at": _iso(last + timedelta(hours=REMIND_HOURS))})
    builders = [str(r[0]) for r in conn.execute(
        """SELECT id FROM users WHERE status = 'active' AND 'builder' = ANY(roles)""").fetchall()]
    for uid in builders:
        conn.execute("""INSERT INTO notifications (user_id, job_id, kind, text) VALUES (%s, NULL,
                        'build_check_waiting', %s)""", (uid, REMIND_TEXT))
    conn.execute("UPDATE build_checks SET last_reminded_at = %s WHERE id = %s", (now, check["id"]))
    if audit:
        append(conn, actor_kind="person", channel="web" if channel == "web" else "mcp", action="build_check.remind",
               outcome="ok", user_id=user_id, job_id=check["job_id"], client_id=check["client_id"],
               reason=f"reminded {len(builders)} builders")
    return {"build_check_id": check["id"], "reminded": True, "notified": str(len(builders)),
            "next_allowed_at": _iso(now + timedelta(hours=REMIND_HOURS)),
            "message": "We reminded Tivor engineering. You can remind them again in 4 hours."}


# ================================================================ the Opportunities board =========================
def _require_board(roles: Iterable[str]) -> None:
    if not is_builder(roles):
        raise _refused_role("Only admins and Tivor engineering see the Opportunities board.",
                            "Ask an admin if you need it.")


def _opp_row(conn, row: tuple, *, admin: bool, names: dict[str, str], client_names: dict[str, str]) -> dict:
    (oid, bcid, sol, job, client, stage, projected, note, history, updated_by, updated_at, created_at) = row
    check = load_check(conn, bcid)
    hist = _history(history)
    last = hist[-1] if hist else {}
    est = _answer_view(conn, check) or {}
    out = {
        "opportunity_id": str(oid), "build_check_id": str(bcid), "name": _name(check),
        "client_code": check["client_code"],
        "industry": INDUSTRY_WORDS.get(check["industry_pack_id"], check["industry_pack_id"]),
        "country": COUNTRY_WORDS.get(check["country"], check["country"]),
        "kinds": _kinds(conn, check),
        "stage": stage, "stage_text": STAGE_WORDS[stage],
        "projected": {"label": "Extra profit per year (expected)",
                      "display": (_json(projected, {}) or {}).get("display"), "note": PROJECTION_NOTE},
        "estimate": {k: est.get(k) for k in ("weeks", "cost", "running")} if est.get("answer") == "yes" else None,
        "note": {"text": _text(note) or last.get("note"), "by": names.get(str(updated_by or ""), ""),
                 "at": _iso(updated_at)},
        "quote_requests": str(sum(1 for h in hist if h.get("source") == "quote_request")),
        "created_at": _iso(created_at),
    }
    out["kinds_text"] = _kinds_text(out["kinds"])
    if admin:
        out["client_name"] = client_names.get(str(client), "")
        out["solution_id"], out["job_id"] = str(sol), str(job) if job else None
    return out


def list_opportunities(conn, *, roles: Iterable[str], stage: str | None = None, page: int = 1,
                       page_size: int = 50) -> dict:
    """The board (03 #124; 10 §6.9): client names for admins only; builders see the client code and industry."""
    _require_board(roles)
    if stage not in (None, "", *STAGES):
        raise _schema("That stage is not on the board.", "Use proposed, client_interested, building, live or closed.",
                      "stage")
    try:
        page, page_size = max(1, int(page)), min(500, max(1, int(page_size)))
    except (TypeError, ValueError):
        raise _schema("The page must be a whole number.", field="page") from None
    admin = "admin" in set(roles)
    where, params = ("WHERE stage = %s", [stage]) if stage else ("", [])
    rows = conn.execute(
        f"""SELECT id, build_check_id, solution_id, job_id, client_id, stage, projected_enc, note_enc, history_enc,
                   updated_by, updated_at, created_at FROM opportunities {where}
            ORDER BY updated_at DESC, id LIMIT %s OFFSET %s""", (*params, page_size + 1, (page - 1) * page_size)).fetchall()
    counts = dict(conn.execute("SELECT stage, count(*) FROM opportunities GROUP BY stage").fetchall())
    names = _names(conn, [r[9] for r in rows])
    client_names = {}
    if admin and rows:
        client_names = {str(i): n for i, n in conn.execute(
            "SELECT id, name FROM clients WHERE id = ANY(%s::uuid[])", ([str(r[4]) for r in rows],)).fetchall()}
    items = [_opp_row(conn, r, admin=admin, names=names, client_names=client_names) for r in rows[:page_size]]
    return {"opportunities": items, "page": str(page), "has_more": len(rows) > page_size,
            "stages": [{"id": s, "label": STAGE_WORDS[s], "count": str(counts.get(s, 0))} for s in STAGES],
            "quote_request_to": quote_request_to(conn), "message": "" if items else BOARD_EMPTY,
            "note": "Values are projections, not promises, in each client's own currency."}


def _load_opp(conn, opportunity_id: Any, *, lock: bool = False) -> tuple:
    key = _uuid(opportunity_id, "opportunity")
    row = conn.execute(f"""SELECT id::text, build_check_id::text, solution_id::text, job_id::text, client_id::text,
                                  stage, history_enc FROM opportunities WHERE id = %s{' FOR UPDATE' if lock else ''}""",
                       (key,)).fetchone()
    if row is None:
        raise not_found("opportunity")
    return row


def check_opportunity_update(conn, opportunity_id: Any, *, roles: Iterable[str], stage: Any, note: Any) -> dict:
    """The prepare step of #125: role, a known stage and a note of 3 to 200 characters."""
    _require_board(roles)
    row = _load_opp(conn, opportunity_id)
    if stage not in STAGES:
        raise _schema("That stage is not on the board.", "Use proposed, client_interested, building, live or closed.",
                      "stage")
    if not isinstance(note, str) or not 3 <= len(note.strip()) <= 200:
        raise _schema("Write a short note: every stage change needs one (3 to 200 characters).", field="note")
    name = _name(load_check(conn, row[1]))
    return {"summary": f"Move \"{name}\" to {STAGE_WORDS[stage]}. Note: {note.strip()}", "row": row}


def update_opportunity(conn, opportunity_id: Any, *, user_id: str, roles: Iterable[str], stage: Any, note: Any,
                       via: str, audit: bool = True) -> dict:
    info = check_opportunity_update(conn, opportunity_id, roles=roles, stage=stage, note=note)
    row = _load_opp(conn, opportunity_id, lock=True)
    note = note.strip()
    history = _history(row[6]) + [{"stage": stage, "from": row[5], "note": note, "by": user_id,
                                   "at": _iso(_now(conn)), "source": "person"}]
    conn.execute("""UPDATE opportunities SET stage = %s, note_enc = %s, history_enc = %s, updated_by = %s,
                           updated_at = now() WHERE id = %s""",
                 (stage, note.encode(), json.dumps(history).encode(), user_id, row[0]))
    if audit:
        append(conn, actor_kind="person", channel="web" if via == "web" else "mcp", action="opportunity.update",
               outcome="ok", user_id=user_id, job_id=row[3], client_id=row[4], reason=f"{row[5]} -> {stage}")
    del info
    return {"opportunity": {"id": row[0], "stage": stage, "stage_text": STAGE_WORDS[stage], "note": note}}


# ================================================================ the what-if (#113, projection.preview) ========
WHAT_IF_NOTE = "Projection, not a promise. Worked out from your verified numbers and the assumptions listed."
REDEPLOY = "Redeploy or reduce: your choice"


def what_if(solution: dict | None, *, roles: Iterable[str], scenario: str | None, levers: dict | None) -> dict:
    """Code works out one what-if from the solution's projection spec (part a's get_solution `projection.spec`):
    a scenario's presets, with any lever values the person named on top (then the result is "own_view"). A value
    outside its range, off its step, or an unknown lever is refused (SCHEMA); nothing is moved into range. Payback
    and the curve only for the builder view and sign-off (C7 #2)."""
    from pg.prescribe import projection as pj
    from pg.prescribe.projection_formulas import ProjectionError

    if scenario is None and not levers:
        raise _schema("Name a scenario (cautious, expected or ambitious) or lever values.",
                      "Pass a scenario, or values the person named inside each lever's range.", "scenario")
    if scenario is not None and scenario not in pj.SCENARIOS:
        raise _schema("The scenario is cautious, expected or ambitious.", "Use one of those three.", "scenario")
    if levers is not None and (not isinstance(levers, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in levers.items())):
        raise _schema("Lever values are text, for example \"4\".", "Send each lever value as a decimal string.",
                      "levers")
    proj = (solution or {}).get("projection") or {}
    spec = proj.get("spec")
    if not spec:
        raise TivorError("invalid", "INPUTS_NOT_READY", "This solution has no projection to work out.",
                         "Nothing to work out for a plan without software.")
    try:
        values = pj.scenario_values(spec, scenario or "expected")
        label = scenario or "expected"
        for k, v in (levers or {}).items():
            if k not in spec["levers"]:
                raise ProjectionError("UNKNOWN_NAME", f"{k!r} is not a lever of this projection")
            if v != values[k]:
                label = "own_view"
            values[k] = v
        result = pj.compute(spec, values)
    except ProjectionError as e:
        raise TivorError("invalid", "SCHEMA", "That value is outside the allowed range for this projection.",
                         "Use a value inside each lever's range, or pick a scenario.",
                         details={"field_errors": {"levers": str(e)}}) from None
    note = proj.get("note")
    if not (isinstance(note, str) and note.startswith("Projection, not a promise.")):
        note = WHAT_IF_NOTE
    out = {"solution_id": solution.get("solution_id"), "scenario": label, "currency": result["currency"],
           "levers": result["levers"], "outputs": result["outputs"], "note": note, "redeploy_or_reduce": REDEPLOY}
    if sees_internal(roles):
        return out | {"curve": result["curve"], "payback_from_curve": result["payback_from_curve"]}
    return client_safe(out)


# ================================================================ Request a quote ===============================
def request_quote(conn, solution_id: Any, *, requested_by: str | None = None, channel: str = "client") -> dict:
    """"Request a quote" (CLAUDE.md §0 item 4; 10 ST-41): one click, nothing typed. The request names the client and
    the solution on the Opportunities board: the card moves from `proposed` to `client_interested` (a later stage
    is kept) and the request is recorded in its history and the audit log. A second click within 24 hours records
    nothing new. No email is sent from here; the answer names the quote address for the fallback line. No price,
    no payback."""
    key = _uuid(solution_id, "solution")
    row = conn.execute(
        """SELECT o.id::text, o.stage, o.history_enc, o.job_id::text, o.client_id::text FROM opportunities o
           JOIN solutions s ON s.id = o.solution_id
           WHERE o.solution_id = %s AND s.client_visible FOR UPDATE OF o""", (key,)).fetchone()
    if row is None:
        raise not_found("solution")
    oid, stage, raw, job_id, client_id = row
    history = _history(raw)
    now = _now(conn)
    recent = [h for h in history if h.get("source") == "quote_request"
              and h.get("at") and now - datetime.fromisoformat(h["at"]) < timedelta(hours=QUOTE_REPEAT_HOURS)]
    to = quote_request_to(conn)
    recorded = not recent
    if recorded:
        new_stage = "client_interested" if stage == "proposed" else stage
        note = "The client asked for a quote."
        history.append({"stage": new_stage, "from": stage, "note": note, "by": requested_by, "at": _iso(now),
                        "source": "quote_request"})
        conn.execute("""UPDATE opportunities SET stage = %s, note_enc = %s, history_enc = %s, updated_at = now()
                        WHERE id = %s""", (new_stage, note.encode(), json.dumps(history).encode(), oid))
        append(conn, actor_kind="person" if requested_by else "system", channel="web", action="quote.request",
               outcome="ok", job_id=job_id, client_id=client_id, reason=f"{stage} -> {new_stage}; via {channel}")
        stage = new_stage
    return {"opportunity_id": oid, "stage": stage, "recorded": recorded, "quote_request_to": to,
            "email_sent": False, "message": QUOTE_THANKS, "fallback": f"or email {to}"}


__all__ = [
    "ANSWERS", "ANSWER_WORDS", "STAGES", "STAGE_WORDS", "list_checks", "get_card", "check_answer", "validate_answer",
    "answer", "apply_answer", "remind", "list_opportunities", "check_opportunity_update", "update_opportunity",
    "request_quote", "quote_request_to", "builder_estimate", "client_safe", "sees_internal", "suggest_weeks",
    "suggest_weeks_from", "job_names", "scan_names", "what_if", "name_hits", "is_builder", "load_check", "summary_line",
]
