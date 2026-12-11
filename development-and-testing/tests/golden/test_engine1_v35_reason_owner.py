"""Contract v35 §2.2 point 5, engine 1 only: `more_than_one_ageing` belongs to the metric whose own formula meets it,
whatever arithmetic surrounds the aggregate; a metric that meets it only through `metric(id)` gets
`depends_not_measurable`. The other engine is not read or run here (04 §10.4 rule 2)."""

from __future__ import annotations

from pg.compute.inputs import load_inputs
from pg.compute_py import engine
from v34_support import job

_EXTRA = """  - {id: ageing_in_less_out, display_name: "Ageing in less out", definition: "Ageing in minus ageing out.",
     includes: "ageing rows", excludes: "all else", sources_required: [ageing], if_missing: "No ageing.",
     polarity: neutral, type: money, display: money_short,
     formula: "sum(records where doc_type = ageing and direction = in) - sum(records where doc_type = ageing and direction = out)"}
  - {id: ageing_ref, display_name: "Ageing by reference", definition: "The metric above, referenced.",
     includes: "ageing rows", excludes: "all else", sources_required: [ageing], if_missing: "No ageing.",
     polarity: neutral, type: money, display: money_short, formula: "metric(ageing_in_less_out)"}
tables: []
"""


def _payload(tmp_path):
    _, job_dir = job(tmp_path)
    reg = tmp_path / "registry"
    path = reg / "metrics.yaml"
    text = path.read_text(encoding="utf-8")
    assert text.rstrip().endswith("tables: []")
    path.write_text(text.rstrip()[: -len("tables: []")] + _EXTRA, encoding="utf-8")
    payload = engine.run(load_inputs(job_dir, registry_dir=reg))
    return {f"{m['id']}@{m['period']}": m for m in payload["metrics"]}


def test_two_aggregates_over_two_ageing_files_give_the_metric_more_than_one_ageing(tmp_path):
    got = _payload(tmp_path)
    # G1, G2 and G3 are three ageing lists dated 2023-06-30, the last day of FY2023Q2: the `in` aggregate holds two
    # or more files, so the subtraction around it does not turn the reason into depends_not_measurable
    m = got["ageing_in_less_out@FY2023Q2"]
    assert (m["status"], m["reason"]) == ("not_measurable", "more_than_one_ageing")
    ref = got["ageing_ref@FY2023Q2"]
    assert (ref["status"], ref["reason"]) == ("not_measurable", "depends_not_measurable")
