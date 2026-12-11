"""Settings → Rules: `rules.get` (GET /api/rules) and `rules.update` (PATCH /api/rules) (02 §5.6, §19.5; 05 §6.7.4).

The rows come from registry/settings.yaml (the one list of 02 §5.6). The `settings` table holds the current value of
each row; a missing row means the registry default. `snapshot` rows are copied into `jobs.settings_snapshot` when a job
starts (`snapshot_values`); `live` rows are read at the moment of use (`live_value`). Everyone may read the rules;
only admins change them; locked rows never change through the API (CLAUDE.md §9.2 item 70).

JSON carries numbers as strings (02 §19.2): counts such as `retry_limit.default` are stored as JSON integers (the
database checks read them) and sent and accepted as digit strings.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict

from pg.core.errors import TivorError
from services.api.auth import require_csrf
from services.api.deps import WebUser, current_user
from services.api.idempotency import Ctx, Done, idempotency_key, run_action

router = APIRouter(tags=["settings"], dependencies=[Depends(require_csrf)])   # CSRF on every write (GETs pass)
REGISTRY = Path(__file__).resolve().parents[3] / "registry" / "settings.yaml"
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@lru_cache(maxsize=1)
def rows() -> tuple[dict, ...]:
    return tuple(yaml.safe_load(REGISTRY.read_text(encoding="utf-8")))


def row(key: str) -> dict | None:
    return next((r for r in rows() if r["key"] == key), None)


def seed_settings(conn) -> int:
    """Insert every registry row that the settings table does not have yet (02 §5.6 'seeded from
    registry/settings.yaml'). Existing values are kept. Returns the number of rows added."""
    added = 0
    for r in rows():
        cur = conn.execute("INSERT INTO settings (key, value) VALUES (%s, %s::jsonb) ON CONFLICT (key) DO NOTHING",
                           (r["key"], json.dumps(r["default"])))
        added += cur.rowcount
    return added


def stored_values(conn) -> dict[str, Any]:
    keys = [r["key"] for r in rows()]
    found = dict(conn.execute("SELECT key, value FROM settings WHERE key = ANY(%s)", (keys,)).fetchall())
    return {r["key"]: found.get(r["key"], r["default"]) for r in rows()}


def live_value(conn, key: str) -> Any:
    found = conn.execute("SELECT value FROM settings WHERE key = %s", (key,)).fetchone()
    return found[0] if found else row(key)["default"]


def snapshot_values(conn) -> dict[str, Any]:
    """The `snapshot` rows, frozen into jobs.settings_snapshot at job start."""
    values = stored_values(conn)
    return {r["key"]: values[r["key"]] for r in rows() if r["applies"] == "snapshot"}


# ---- numbers as strings in JSON ----------------------------------------------------------------------------------

def to_json_strings(value: Any) -> Any:
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, int):
        return str(value)
    if isinstance(value, dict):
        return {k: to_json_strings(v) for k, v in value.items()}
    if isinstance(value, list):
        return [to_json_strings(v) for v in value]
    raise TypeError(f"setting value of type {type(value).__name__}")


def _bad(key: str, why: str) -> TivorError:
    return TivorError("invalid", "SCHEMA", f"That value is not allowed for this rule: {why}",
                      "Pick one of the choices shown on the Rules screen.",
                      details={"field_errors": [{"field": f"changes.{key}", "problem": why}]})


def _as_int(key: str, v: Any) -> int:
    if isinstance(v, bool):
        raise _bad(key, "expected a whole number")
    if isinstance(v, int):
        return v
    if isinstance(v, str) and re.fullmatch(r"-?\d+", v.strip()):
        return int(v.strip())
    raise _bad(key, "expected a whole number written as a string")


def check_value(key: str, spec: dict, v: Any, current: Any = None) -> Any:
    """Return the value to store, or raise SCHEMA. `current` fills the fields an object change leaves out."""
    if v is None:
        if spec.get("nullable"):
            return None
        raise _bad(key, "a value is required")
    if "bool" in spec:
        if not isinstance(v, bool):
            raise _bad(key, "expected true or false")
        return v
    if "enum" in spec:
        choices = spec["enum"]
        if all(isinstance(c, int) and not isinstance(c, bool) for c in choices):
            v = _as_int(key, v)
        if v not in choices:
            raise _bad(key, f"choose one of {', '.join(str(c) for c in choices)}")
        return v
    if "int" in spec:
        lo, hi = spec["int"]
        n = _as_int(key, v)
        if not lo <= n <= hi:
            raise _bad(key, f"between {lo} and {hi}")
        return n
    if "decimal" in spec:
        lo, hi = (Decimal(x) for x in spec["decimal"])
        try:
            d = Decimal(v) if isinstance(v, str) else None
        except InvalidOperation:
            d = None
        if d is None or not d.is_finite() or not lo <= d <= hi:
            raise _bad(key, f"a number written as a string, between {lo} and {hi}")
        return v
    if "email" in spec:
        if not isinstance(v, str) or not EMAIL.match(v):
            raise _bad(key, "an email address")
        return v
    if "int_list" in spec:
        rule = spec["int_list"]
        if not isinstance(v, list) or len(v) > rule["max_items"]:
            raise _bad(key, f"a list of at most {rule['max_items']} values")
        nums = [_as_int(key, x) for x in v]
        if any(not rule["min"] <= n <= rule["max"] for n in nums):
            raise _bad(key, f"each between {rule['min']} and {rule['max']}")
        if rule.get("rising") and any(b <= a for a, b in zip(nums, nums[1:])):
            raise _bad(key, "each value bigger than the one before")
        return nums
    if "object" in spec:
        if not isinstance(v, dict):
            raise _bad(key, "expected a set of fields")
        fields = spec["object"]
        unknown = set(v) - set(fields)
        if unknown:
            raise _bad(key, f"unknown field {sorted(unknown)[0]}")
        out = dict(current or {})
        for name, value in v.items():
            out[name] = check_value(f"{key}.{name}", fields[name], value)
        return out
    raise _bad(key, "this rule cannot be changed")


# ---- endpoints ---------------------------------------------------------------------------------------------------

def _view(r: dict, value: Any, can_edit: bool) -> dict:
    return {"key": r["key"], "title": r["title"], "value": to_json_strings(value),
            "default": to_json_strings(r["default"]), "applies": r["applies"], "locked": r["locked"],
            "who": r["who"], "canChange": can_edit and not r["locked"], "ledger": r["ledger"]}


@router.get("/api/rules")
def rules_get(user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        can_edit = "admin" in user.roles
        values = stored_values(conn)
        return Done({"rules": [_view(r, values[r["key"]], can_edit) for r in rows()], "canEdit": can_edit})

    return run_action(user, "rules.get", work)


class RulesUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    changes: dict[str, Any]


SNAPSHOT_ONLY = "Rules saved. They apply to new jobs from now on."
WITH_LIVE = ("Rules saved. Who can approve and who can see clients changed now; the other rules apply to new jobs.")


def checked_changes(conn, changes: dict[str, Any]) -> dict[str, Any]:
    """Range-check every change against registry/settings.yaml; return the values to store, or raise SCHEMA (or
    REFUSED_ROLE for a locked row). Changes nothing. Shared by `rules.update` and `pg_settings_change_prepare`."""
    if not changes:
        raise _bad("changes", "nothing to change")
    current = stored_values(conn)
    new: dict[str, Any] = {}
    for k, v in changes.items():
        r = row(k)
        if r is None:
            raise TivorError("invalid", "SCHEMA", "There is no rule with that name.",
                             "Use the rules listed on the Rules screen.",
                             details={"field_errors": [{"field": f"changes.{k}", "problem": "unknown rule"}]})
        if r["locked"]:
            raise TivorError("refused", "REFUSED_ROLE", "This rule is locked. Only the owner can change it.",
                             "Ask the owner if this rule should change.")
        new[k] = check_value(k, r["allowed"], v, current[k])
    return new


def save_changes(conn, user_id: str, changes: dict[str, Any]) -> dict:
    """`rules.update` (web) and `pg_settings_change` (MCP #78): check, then save. Admins only (callers check)."""
    new = checked_changes(conn, changes)
    for k, v in new.items():
        conn.execute("""INSERT INTO settings (key, value, updated_by, updated_at) VALUES (%s, %s::jsonb, %s, now())
                        ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_by = EXCLUDED.updated_by,
                                                        updated_at = now()""",
                     (k, json.dumps(v), user_id))
    keys = sorted(new)
    live = [k for k in keys if row(k)["applies"] == "live"]
    return {"changed": keys, "live": live, "snapshot": [k for k in keys if k not in live],
            "message": WITH_LIVE if live else SNAPSHOT_ONLY}


@router.patch("/api/rules")
def rules_update(body: RulesUpdate, user: WebUser = Depends(current_user), key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        if "admin" not in user.roles:
            raise TivorError("refused", "REFUSED_ROLE", "Only an admin can change the rules.",
                             "Ask an admin if a rule should change.")
        out = save_changes(conn, user.user_id, body.changes)
        keys = out["changed"]
        ctx.extra_audit = [{"reason": f"changed {k}"} for k in keys[1:]]
        return Done(out, audit_reason=f"changed {keys[0]}")

    return run_action(user, "rules.update", work, key=key, body=body.model_dump(), path="/api/rules")
