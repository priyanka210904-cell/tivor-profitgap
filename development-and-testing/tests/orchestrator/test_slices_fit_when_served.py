"""Every slice the analysis steps make must fit pg_task_inputs' 20k-token answer once it is served (JSON-escaped,
fenced as client data). J-2026-F221E9, 2026-11-20: the step-11 analyst reply's claims package measured under the
limit as raw text but was served at about 22k tokens and refused, with no page 2."""

import json
import uuid

from services.mcp.briefs import wrap_client_document
from services.orchestrator import analyse_step
from services.orchestrator.queue.slices import MAX_SLICE_TOKENS, token_estimate


def _served(content: str) -> int:
    """pg_task_inputs' answer for a text slice, measured as services/mcp/limits.result_tokens measures it."""
    out = {"slice_id": str(uuid.uuid4()), "kind": "claims_package", "route": "claims_package", "page": 1,
           "pages": 1, "next_page": None, "content": wrap_client_document(str(uuid.uuid4()), "0" * 64, content)}
    return token_estimate(json.dumps(out))


def _package(n: int) -> str:
    """An indented JSON package like the claims package: many short quoted lines, some non-ASCII."""
    items = [{"issue_id": f"ISS-1-K-{i}", "text": "Customer “share” — the record says \"bank charges\"",
              "cites": [f"m:revenue_invoiced@FY25-26", f"F-{i:04d}"]} for i in range(n)]
    return json.dumps({"issues": items}, sort_keys=True, ensure_ascii=False, indent=1)


def _cut(monkeypatch, text: str) -> list[str]:
    made = []
    monkeypatch.setattr(analyse_step, "add_slice", lambda conn, **kw: made.append(kw["content"]) or str(len(made)))
    analyse_step._slices(None, "job", "claims_package", "claims_package", text)
    return made


def test_a_package_just_under_the_raw_limit_is_split_so_each_piece_fits_when_served(monkeypatch):
    text = _package(1)
    while token_estimate(text) < MAX_SLICE_TOKENS - 200:            # under the old raw check, over once served
        text = _package(text.count("ISS-1-K-") * 2)
    text = text[: (MAX_SLICE_TOKENS - 200) * 4]
    assert _served(text) > MAX_SLICE_TOKENS                          # the J-2026-F221E9 failure
    pieces = _cut(monkeypatch, text)
    assert len(pieces) >= 2 and all(_served(p) <= MAX_SLICE_TOKENS for p in pieces)
    assert "\n".join(pieces) == text                                  # nothing lost, nothing added


def test_a_large_package_is_cut_into_pieces_that_each_fit_when_served(monkeypatch):
    text = _package(3000)
    pieces = _cut(monkeypatch, text)
    assert all(_served(p) <= MAX_SLICE_TOKENS for p in pieces)
    assert "\n".join(pieces) == text


def test_a_small_package_stays_one_slice(monkeypatch):
    text = _package(5)
    assert _cut(monkeypatch, text) == [text]
