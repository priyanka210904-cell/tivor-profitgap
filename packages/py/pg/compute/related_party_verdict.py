"""The related-party verdict (04 §10.2 `related_party_verdict`: "code-written phrase from `related_party_net` sign and
size; no AI text"; dashboard section 3) with the owner's answer of 2026-10-24: sign only, three phrases, no size limit.

Built by shared code from what both engines agreed, never by an engine. The related party is printed as a party
placeholder (`{{p:<party_key>}}`, CLAUDE.md §9.2 item 77), filled by code with the real name in client outputs and a
pseudonym in AI tasks. Readings (not in the owner's answer, flagged for the owner): a period with no related-party money
has no verdict, with the reason, rather than "balanced"; the parties named are those with related-party money in the
period, joined with "and"; money with no party key is named "the related party".
"""

from __future__ import annotations

from typing import Any

from pg.core.decimal_ctx import D


def _names(keys: list[str]) -> str:
    named = [f"{{{{p:{k}}}}}" for k in keys if k]
    return " and ".join(named) if named else "the related party"


def build(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Period id -> {verdict, related_party_net, parties, reason}, for each fiscal year and all years."""
    metrics = {(m["id"], m["period"]): m["value"] for m in payload["metrics"]}
    flows = payload["tables"]["related_party_flows"]
    out = {}
    for p in sorted(payload["tables"]["category_out"]):
        net = metrics.get(("related_party_net", p))
        keys = sorted(r["key"] for r in flows.get(p, []))
        row = {"related_party_net": net, "parties": keys, "verdict": None, "reason": None}
        if net is None:
            row["reason"] = "related-party money is not measurable for this period"
        elif not keys:
            row["reason"] = "no related-party money in this period"
        elif D(net) > 0:
            row["verdict"] = f"Funded by {_names(keys)}"
        elif D(net) < 0:
            row["verdict"] = f"Money went to {_names(keys)}"
        else:
            row["verdict"] = "Money in and out balanced"
        out[p] = row
    return out
