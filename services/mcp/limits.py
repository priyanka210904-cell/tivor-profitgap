"""Tool output size cap (03 §4.8, CLAUDE.md §3.3): a tool answer is at most ~20k tokens. Claude Code stops
reading at 25k, so a larger answer never leaves the server.

    from services.mcp.limits import check_output
    err = check_output(result)      # None, or the refusal to send instead

Text is estimated as characters / 4 and an image as width x height / 750, the same estimates the slices use
(queue/slices.py `token_estimate`, `image_tokens`).
The text blocks and the structured content usually carry the same answer twice, so the larger of the two
is measured, not their sum.

What the spec asks of a big answer is pagination (03 §12.1: "Output too large | Paginated; next_page"), not a
handle (handles are for work over 60 s, 03 §5.7). Every tool that can grow already pages its answer. This is
the safety net for one that does not: the answer is refused with `INTERNAL` (the closed reason list of
02 §19.4 has no size reason; an answer too big to send is a server fault) and advice to ask for a smaller
page. The tool has already run when its answer is measured, so a tool with side effects must keep its own
answer small (every W/H tool's answer is a short summary).
"""

from __future__ import annotations

import base64
import json
from typing import Any

from mcp.types import CallToolResult, ImageContent, TextContent

from pg.core.errors import TivorError
from services.orchestrator.queue.slices import MAX_SLICE_TOKENS, image_tokens, token_estimate

MAX_OUTPUT_TOKENS = MAX_SLICE_TOKENS      # 20,000 (03 §4.8)


def _block_text(block: Any) -> str:
    if isinstance(block, TextContent):
        return block.text
    return block.model_dump_json(by_alias=True, exclude_none=True)    # resources: their encoded size


def _is_png(block: Any) -> bool:
    return isinstance(block, ImageContent) and block.mime_type == "image/png"


def result_tokens(result: Any) -> int:
    """An image counts what it costs the model to look at (width x height / 750, `image_tokens`), the measure the
    slices and the phase-3 size test (AT-3.7) use; never the length of its base64 text, which made every page image
    too large to send (found 2026-11-03 on an intake check)."""
    if not isinstance(result, CallToolResult):
        return 0
    images = sum(image_tokens(base64.b64decode(b.data)) for b in result.content if isinstance(b, ImageContent))
    text = "".join(_block_text(b) for b in result.content if not isinstance(b, ImageContent))
    structured = json.dumps(result.structured_content, default=str) if result.structured_content else ""
    return images + max(token_estimate(text), token_estimate(structured))


def too_large(tokens: int) -> TivorError:
    return TivorError("server", "INTERNAL", "This answer was too long to send in one piece.",
                      "Ask for a smaller part: a smaller page, fewer rows or one item at a time.",
                      retryable=True, details={"output_tokens_estimate": tokens, "limit_tokens": MAX_OUTPUT_TOKENS})


def check_output(result: Any) -> TivorError | None:
    tokens = result_tokens(result)
    return too_large(tokens) if tokens > MAX_OUTPUT_TOKENS else None
