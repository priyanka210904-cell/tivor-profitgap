"""The Tivor MCP server object: catalogue-driven tools, role filtering, one error envelope, audit on every call.

    from services.mcp.server import mcp

    @mcp.catalog_tool
    def pg_whoami() -> WhoAmI: ...

`catalog_tool` takes the tool's title, description, annotations and _meta from the served pack
(13 §7.3), so the model sees exactly the catalogue text. A tool not in the catalogue cannot be registered.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any, Callable, TypeVar

from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent, Tool, ToolAnnotations

from pg.audit import append_now
from pg.core.errors import TivorError
from services.mcp import limits, panels, ratelimit, settings
from services.mcp.auth import OAuthTokenVerifier
from services.mcp.caller import Caller, current_caller
from services.mcp.pack import PACK
from services.mcp.visibility import visible

F = TypeVar("F", bound=Callable[..., Any])


def _annotations(entry: dict[str, Any]) -> ToolAnnotations:
    a = entry["annotations"]
    return ToolAnnotations(read_only_hint=a["readOnlyHint"], destructive_hint=a["destructiveHint"],
                           open_world_hint=a["openWorldHint"], idempotent_hint=a["idempotentHint"])


def _error_result(err: TivorError) -> CallToolResult:
    envelope = err.to_envelope()
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(envelope))], is_error=True)


def _sha(value: Any) -> bytes:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).digest()


def refused_role(name: str) -> TivorError:
    return TivorError("refused", "REFUSED_ROLE", "Your role in Tivor cannot use this.",
                      "Ask an admin if you need this, or do it in the Tivor web app.")


def refused_maker_checker(name: str) -> TivorError:
    return TivorError("refused", "REFUSED_MAKER_CHECKER",
                      "You cannot sign off this job: a different person must check work they did not make.",
                      "Ask an eligible reviewer or admin to start sign-off.")


# 03 AI-23: a person outside the approver roles who calls sign-off learns the maker-checker reason, not a role error.
REFUSAL_FOR_HIDDEN = {"pg_signoff_start": refused_maker_checker}


class TivorMCP(MCPServer):
    def catalog_tool(self, fn: F) -> F:
        entry = PACK.tools.get(fn.__name__)
        if entry is None:
            raise ValueError(f"{fn.__name__} is not in the tool catalogue (build/mcp/tool-descriptions.team.yaml)")
        self.add_tool(fn, name=entry["name"], title=entry["title"], description=entry["description"],
                      annotations=_annotations(entry), meta=entry.get("_meta") or None)
        return fn

    def advertise_input(self, name: str, input_schema: dict[str, Any]) -> None:
        """Show the model this exact input schema (a submit tool's contract, 04 §6.7). The tool's own Python
        arguments stay loose so the submit pipeline, not the SDK, judges the shape (one free re-ask)."""
        tool = self._tool_manager.get_tool(name)
        if tool is None:
            raise ValueError(f"{name} is not registered")
        tool.parameters = input_schema

    async def list_tools(self) -> list[Tool]:
        caller = current_caller()
        tools = [t for t in await super().list_tools()
                 if t.name in PACK.tools and visible(PACK.tools[t.name], caller.roles)]
        return sorted(tools, key=lambda t: (PACK.tools[t.name]["number"], t.name))

    async def read_resource(self, uri, context=None):
        """A panel (03 §9.6) is read fresh each time, with its CSP for this deployment's API host."""
        from mcp.server.lowlevel.helper_types import ReadResourceContents

        if panels.is_panel(str(uri)):
            return [ReadResourceContents(content=panels.html(str(uri)), mime_type=panels.MIME,
                                         meta=panels.ui_meta())]
        return await super().read_resource(uri, context)

    async def call_tool(self, name: str, arguments: dict[str, Any], context=None):
        try:
            caller = current_caller()
        except TivorError as err:
            return _error_result(err)
        audit = dict(actor_kind="ai_session", channel="mcp", action=f"tool.{name}", user_id=caller.user_id,
                     vendor=caller.vendor, oauth_client_id=caller.oauth_client_id,
                     input_sha256=_sha(arguments), task_id=_task_id(arguments))
        wait = ratelimit.LIMITER.hit(caller.user_id)            # 600 calls a minute per person (03 §4.8)
        if wait is not None:
            err = ratelimit.rate_limited(wait)
            append_now(**audit, outcome="refused", reason=err.reason)
            return _error_result(err)
        entry = PACK.tools.get(name)
        if entry is None or not visible(entry, caller.roles):
            err = REFUSAL_FOR_HIDDEN.get(name, refused_role)(name)
            append_now(**audit, outcome="refused", reason=err.reason)
            return _error_result(err)
        try:
            result = await super().call_tool(name, arguments, context)
        except Exception as exc:          # unwrap the SDK's wrapper to find our own refusal
            err = _find_tivor_error(exc)
            if err is None:
                append_now(**audit, outcome="error", reason=type(exc).__name__)
                raise
            append_now(**audit, outcome="refused" if err.code == "refused" else "error", reason=err.reason)
            return _error_result(err)
        too_big = limits.check_output(result)                   # at most ~20k tokens per answer (03 §4.8)
        if too_big is not None:
            append_now(**audit, outcome="error",
                       reason=f"INTERNAL: output too large ({too_big.details['output_tokens_estimate']} tokens)")
            return _error_result(too_big)
        if not getattr(result, "is_error", False):
            panel = panels.token_meta(name, entry, arguments, caller)     # the panel's detail path (03 §9.4)
            if panel is not None:
                result.meta = {**(result.meta or {}), "pg/panel": panel}
        append_now(**audit, outcome="ok")
        return result


def _task_id(arguments: dict[str, Any]) -> str | None:
    """The task a W tool acts on, for the audit row (S4). Only a well-formed uuid is recorded."""
    try:
        return str(uuid.UUID(str(arguments.get("task_id"))))
    except (ValueError, TypeError):
        return None


def _find_tivor_error(exc: BaseException | None) -> TivorError | None:
    seen = 0
    while exc is not None and seen < 10:
        if isinstance(exc, TivorError):
            return exc
        exc, seen = exc.__cause__ or exc.__context__, seen + 1
    return None


mcp = TivorMCP(
    "Tivor",
    version=PACK.descriptions_version,
    instructions=PACK.instructions,
    token_verifier=OAuthTokenVerifier(),
    auth=AuthSettings(
        issuer_url=settings.issuer_url(),
        resource_server_url=settings.public_url(),
        required_scopes=["pg.read"],
        validate_token_resource=False,   # OAuthTokenVerifier checks the audience itself (03 §4.2)
    ),
)

panels.register(mcp)

__all__ = ["mcp", "Caller", "current_caller"]
