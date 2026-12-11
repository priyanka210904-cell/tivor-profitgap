"""The margin ladder (04 §10.2 `margin_ladder` table: "the rows `revenue_invoiced`, `contribution`, `operating_margin`,
`pl_after_interest` with their `_pct` ratios", dashboard section 6; audit fix 2, 2026-10-24).

Built by shared code from the metric values both engines agreed, never by an engine: every cell is a registry metric.
Revenue has no `_pct` ratio of its own, so its `pct` is None. The design draft's extra `per_unit` column
(build/registry-drafts/modules.yaml) is not in 04 and is not built.
"""

from __future__ import annotations

from typing import Any

ROWS = (("revenue_invoiced", None), ("contribution", "contribution_pct"),
        ("operating_margin", "margin_before_interest_pct"), ("pl_after_interest", "margin_after_interest_pct"))


def build(payload: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Period id -> rows `{row, amount, pct}` in the ladder's order, for the periods of the other tables (each fiscal
    year and all years). A value is the agreed string, or None when that metric is not measurable."""
    metrics = {(m["id"], m["period"]): m["value"] for m in payload["metrics"]}
    return {p: [{"row": mid, "amount": metrics.get((mid, p)), "pct": metrics.get((pid, p)) if pid else None}
                for mid, pid in ROWS]
            for p in sorted(payload["tables"]["category_out"])}
