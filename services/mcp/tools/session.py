"""#80 pg_session_start: one work session per fresh conversation or sub-agent (03 §6.2, 13 §7.4).

MCP is stateless and the token is per person, so Tivor issues its own session id. Every AI-work tool
needs it, and the server uses it to refuse a checker that shares a session with the work it checks.
"""

from __future__ import annotations

import secrets
from typing import Literal, TypedDict

from pg.core.errors import TivorError
from pg.db.connect import connect
from services.mcp.caller import current_caller
from services.mcp.pack import PACK
from services.mcp.server import mcp

SESSION_IDLE_HOURS = 2          # 03 §8.2 default (owner can change)
Surface = Literal["claude_web", "claude_desktop", "claude_mobile", "claude_code", "chatgpt_web", "codex"]
SURFACES = Surface.__args__

_ADJECTIVES = ("amber", "brisk", "calm", "dusky", "eager", "fern", "gilded", "hazel", "ivory", "jade",
               "keen", "lunar", "mossy", "noble", "opal", "plum", "quiet", "russet", "silver", "tidal")
_NOUNS = ("falcon", "otter", "heron", "lynx", "marten", "osprey", "badger", "wren", "ibis", "stoat",
          "kestrel", "puffin", "tapir", "quail", "raven", "gecko", "bison", "egret", "finch", "mole")


def _canary() -> str:
    return f"{secrets.choice(_ADJECTIVES)}-{secrets.choice(_NOUNS)}-{secrets.randbelow(90) + 10}"


class SessionStart(TypedDict):
    session_id: str
    canary: str
    expires_at: str
    instructions_version: str
    rules_version: str
    rules: dict


@mcp.catalog_tool
def pg_session_start(surface: Surface, model_self_report: str) -> SessionStart:
    me = current_caller()
    if surface not in SURFACES:
        raise TivorError("invalid", "SCHEMA", "That app name is not one Tivor knows.",
                         f"Pass surface as one of: {', '.join(SURFACES)}.")
    if me.vendor is None:
        raise TivorError("refused", "REFUSED_WRONG_AI", "This AI app is not set up for Tivor yet.",
                         "Ask an admin to approve the app in Settings > Team.")
    canary = _canary()
    with connect() as conn:
        row = conn.execute(
            """INSERT INTO work_sessions (user_id, oauth_client_id, vendor, surface, canary, model_self_report,
                                          expires_at)
               VALUES (%s, %s, %s::vendor_t, %s, %s, %s, now() + make_interval(hours => %s))
               RETURNING id, expires_at""",
            (me.user_id, me.oauth_client_id, me.vendor, surface, canary, model_self_report[:200],
             SESSION_IDLE_HOURS),
        ).fetchone()
    return {
        "session_id": PACK.session_id(row[0]),
        "canary": canary,
        "expires_at": row[1].isoformat(),
        "instructions_version": PACK.instructions_version,
        "rules_version": PACK.instructions_version,
        "rules": {"from": "Tivor server you connected", "items": PACK.core_rules},
    }
