"""Tivor Live: "Since last time" from two closed snapshots (change request A-14, slice 5; add-on F-11 §4 Live;
12-LIVE-EDITION L9b and §6.2 Plan app; `pl_plan_get` gains the additive field `since_last`).

    since = since_last(before_snapshot, after_snapshot, country="US", fy_start_month=1, currency="USD")

A closed snapshot is a locked model document (the same shape step 8 writes, with its `efm_sha256`). The comparison is
the Technology one, unchanged: same basis only (H-1), exact decimals on both engines (H-5, H-7), the word from the
sign and the polarity (H-8), shifted periods refused, restatements listed (H-3). Nothing is read from a database
or a file here; the Live edition's snapshot store hands both documents over. Live has no client_id column on its
copy (F-11 §6), so the entity set is the snapshot's own.

Honest state (2026-11-27): the Live edition (Plan app, snapshots, L9b trigger) is not built; this is the comparison it
will call, tested on its own.
"""

from __future__ import annotations

from typing import Any

from pg.analysis.input_gate import contract
from pg.rediagnosis import compare as C
from pg.rediagnosis import run as R
from pg.rediagnosis.compare_sql import both_engines
from pg.rediagnosis.view import PROJECTION_LINE, TITLE, VIEW_WORDS, WHAT_NOT_WHY, change_text, sentence


class SnapshotRefused(ValueError):
    """A snapshot is not closed, or does not match its fingerprint: nothing is compared."""


def _model(doc: dict, name: str) -> R.Model:
    sha = doc.get("efm_sha256")
    if not sha or contract.model_sha256(doc) != sha:
        raise SnapshotRefused(f"the {name} snapshot does not match its fingerprint")
    return R.Model(efm_version_id=f"snapshot:{sha}", sha256=bytes.fromhex(sha), doc=doc, defs={})


def since_last(before_doc: dict, after_doc: dict, *, country: str, fy_start_month: int,
               currency: str) -> dict[str, Any]:
    before, after = _model(before_doc, "earlier"), _model(after_doc, "newer")
    client = R.Client(f"live:{after.sha256.hex()[:12]}", country, fy_start_month, currency)
    figs_b, figs_a = R.figures(before, after, client), R.figures(after, before, client)
    q_pairs = R.pairs(client, before, after)
    pol = {f.metric_id: R.polarity_of(f.metric_id) for f in figs_b}
    fill = [f for f in figs_a if f.period in {p[1] for p in q_pairs}]
    result = C.compare_sets(fill + figs_b, figs_a, q_pairs, pol, country=country, fy_start_month=fy_start_month)
    rows = both_engines(result.rows)
    names = R._registry()[1]
    views: dict[str, list] = {}
    for r in rows:
        d = {"metric_id": r.metric_id, "view": r.view, "period_before": r.period_before,
             "period_after": r.period_after, "display_before": r.display_before, "display_after": r.display_after,
             "comparable": r.comparable, "reason": r.not_comparable_reason, "change_kind": r.change_kind,
             "change": r.change_dec, "pct_change": r.pct_change, "pct_note": r.pct_note, "direction": r.direction,
             "wording": r.wording}
        d["name"] = (names.get(r.metric_id) or {}).get("display_name") or r.metric_id
        d["change_text"] = change_text(d)
        d["sentence"] = sentence(d, d["name"])
        views.setdefault(r.view, []).append(d)
    return {"title": TITLE, "what_not_why": WHAT_NOT_WHY, "projection_line": PROJECTION_LINE,
            "fingerprints": {"before": before.sha256.hex(), "after": after.sha256.hex()},
            "views": [{"view": v, "title": VIEW_WORDS[v], "rows": views[v]} for v in VIEW_WORDS if v in views],
            "restatements": [r.__dict__ for r in result.restatements],
            "held": result.held}
