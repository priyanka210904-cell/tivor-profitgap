"""Part B1 (2026-10-26): X-10 with the owner's answers of 2026-10-26: the range comes from the client's industry
config (04 §10.7, `registry/industry/<industry pack id>.yaml`; only `agro_exports`, drums per 20-ft container 70-90,
confirmed by the owner); shipments are the container quantities printed on the period's sales-invoice lines
(`units_by_type`); nothing converted (R-040). A question check: out of range asks, never blocks.

Expected values are worked out here from the planted quantities, never read from the check.
"""

import copy
import hashlib
import json
from decimal import ROUND_HALF_EVEN, Decimal

import pytest

from helpers import SAMPLE, job_through_step7
from pg.core.registry import REGISTRY_DIR, industry_config
from pg.efm.step8 import run_step8
from test_xtests_x10_x13 import FYS, SAMPLE_TYPES, _gate, _rows, _run
from pg.xtests import run_xtests  # noqa: F401  (run through _run, as step 8 calls it)

AGRO = industry_config("agro_exports")[0]["physical_ranges"]


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    job_dir, _, _, r7 = job_through_step7(tmp_path_factory.mktemp("x10b"))
    assert r7["status"] == "passed"
    job = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    (job_dir / "job.json").write_text(json.dumps(dict(job, industry_pack_id="agro_exports")), encoding="utf-8")
    r8 = run_step8(job_dir, replay_dir=SAMPLE / "replay")
    efm = json.loads((job_dir / "step8" / "efm" / "v1" / "efm.json").read_text(encoding="utf-8"))
    payload = json.loads((job_dir / "step8" / "engine_py.json").read_text(encoding="utf-8"))
    facts = json.loads((job_dir / "facts.json").read_text(encoding="utf-8"))
    return r8, efm, payload, facts


def _with_units(payload, units):
    p = copy.deepcopy(payload)
    for fy in FYS:
        p["units_by_type"][fy]["rows"] = [{"unit": u, "units": q, "invoices": 1} for u, q in units.get(fy, {}).items()]
    return p


def _x10(payload, facts, units):
    from pg.core.decimal_ctx import D
    from pg.core.registry import settings
    from pg.labels.registry import load_labels
    st = settings()
    band = st["xtests"]["interest_band_us"]
    xt = run_xtests(_with_units(payload, units), fiscal_years=FYS, facts=facts,
                    tolerance=D(st["cross_metric_tolerance"]), interest_band=(D(band[0]), D(band[1])),
                    x07_drop=D(st["xtests"]["x07_interest_drop"]),
                    matched_share_floor=D(st["matching"]["question_below_matched_share"]),
                    operating={k for k, c in load_labels().categories.items() if c.operating},
                    step7_x17=[], doc_types=SAMPLE_TYPES, physical_ranges=AGRO)
    return xt, _rows(xt, "X-10")


def test_the_agro_config_holds_the_owners_range_and_names_itself() -> None:
    cfg, ref = industry_config("agro_exports")
    assert cfg["physical_ranges"] == [{"id": "drums_per_20ft_container", "min": "70", "max": "90", "unit": "drum",
                                       "per": "container", "source": "owner, 2026-09-28",
                                       "confirmed_by": "owner, 2026-10-26"}]
    sha = hashlib.sha256((REGISTRY_DIR / "industry" / "agro_exports.yaml").read_bytes()).hexdigest()
    assert ref == f"agro_exports@1:{sha}"
    assert industry_config(None) == (None, "none") and industry_config("wholesale") == (None, "none")


def test_inside_the_range_passes_outside_asks_and_never_blocks(sample) -> None:
    _, _, payload, facts = sample
    xt, rows = _x10(payload, facts, {"FY2022": {"drum": "160.000000", "container": "2.000000"},     # 80
                                     "FY2023": {"drum": "190.000000", "container": "2.000000"}})    # 95
    assert rows["FY2022"]["result"] == "pass" and rows["FY2023"]["result"] == "question"
    assert all(r["type"] == "question" for r in rows.values())
    assert rows["FY2022"]["detail"]["per_shipment"] == str((Decimal(160) / 2).quantize(Decimal("1e-10"), ROUND_HALF_EVEN))
    assert rows["FY2023"]["detail"]["range"] == ["70", "90"]
    assert not [p for p in _gate(xt)["problems"] if "X-10" in p]   # a question never blocks


def test_the_edges_count_as_inside(sample) -> None:
    _, _, payload, facts = sample
    _, rows = _x10(payload, facts, {"FY2022": {"drum": "140.000000", "container": "2.000000"},     # 70
                                    "FY2023": {"drum": "270.000000", "container": "3.000000"}})    # 90
    assert rows["FY2022"]["result"] == rows["FY2023"]["result"] == "pass"


def test_no_container_or_no_drum_quantity_is_not_measurable_and_nothing_is_converted(sample) -> None:
    _, _, payload, facts = sample
    _, rows = _x10(payload, facts, {"FY2022": {"drum": "160.000000"},
                                    "FY2023": {"container": "2.000000", "kg": "5000.000000"}})
    assert rows["FY2022"]["result"] == "not_measurable"
    assert rows["FY2022"]["detail"]["reason"] == "the sales lines of this period print no container quantity"
    assert rows["FY2023"]["result"] == "not_measurable"
    assert rows["FY2023"]["detail"]["reason"] == "the sales lines of this period print no drum quantity"


def test_step8_names_the_industry_config_and_runs_x10_on_the_sample(sample) -> None:
    r8, efm, _, _ = sample
    assert r8["status"] == "passed", r8["problems"]
    sha = hashlib.sha256((REGISTRY_DIR / "industry" / "agro_exports.yaml").read_bytes()).hexdigest()
    assert efm["built_from"]["industry_config"] == f"agro_exports@1:{sha}"
    rows = _rows(efm["xtests"], "X-10")
    assert sorted(rows) == FYS
    # the US sample's sales lines print no drum quantity: the range applies but cannot be measured
    assert all(r["result"] == "not_measurable" and r["detail"]["range_id"] == "drums_per_20ft_container"
               for r in rows.values())


def test_a_client_with_no_industry_config_keeps_none() -> None:
    assert industry_config("generic")[1] == "none"
