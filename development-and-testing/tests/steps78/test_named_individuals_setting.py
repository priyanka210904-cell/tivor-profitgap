"""S8-1 (2026-10-27): the `named_individuals` setting (05 Settings, D-63: payments to named people are grouped "unless
the client approves showing names") with the owner's answer of 2026-10-27: with `show_names`, the biggest payments name
confirmed people too, and `payments_to_individuals` lists the people's names beside each category's totals; no new
figure (the counts and amounts stay the engines'), and the names list must have exactly the engines' count.

The planted job of development-and-testing/tests/steps78/test_part46c_named_people.py (P1 a business, P2 and P3 people; P2's largest line an
own-account transfer). Expected names are worked out here from the planted lines.
"""

from __future__ import annotations

import json

import pyarrow.parquet as pq
import pytest

from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.efm.build import build_efm
from pg.efm.step8 import people_paid
from test_match_check import _job
from test_part46c_named_people import BANK, INV, _plant


def _model(tmp_path, show_names: bool, people=None):
    jd = _plant(_job(tmp_path, INV, BANK))
    inputs = load_inputs(jd)
    payload, provenance = engine_py.run_with_provenance(inputs)
    labels = {r["record_id"]: r for r in pq.read_table(inputs.labels_path).to_pylist()}
    job = json.loads((jd / "job.json").read_text(encoding="utf-8"))
    found = people_paid(inputs, labels, payload["periods"]) if people is None else people
    return build_efm(version=1, job=job, payload=payload, provenance=provenance, registry=inputs.registry,
                     labels=labels, manifest=inputs.manifest, facts_sha="0" * 64, registry_sha="0" * 64, xtests=[],
                     engine_payload_sha="0" * 64, period_range=inputs.period_range,
                     label_questions={"P3": "Q7-0003", "P2": "Q7-0002"},
                     show_names=show_names, people_paid=found if show_names else None)


def test_by_default_people_stay_grouped_and_unnamed(tmp_path) -> None:
    efm = _model(tmp_path, show_names=False)
    people = efm["tables"]["payments_to_individuals"]["FY2022"]
    assert all("names" not in r for r in people)
    payees = {r["payee_display"] for r in efm["tables"]["biggest_payments"]["FY2022"]}
    assert "{{p:P1}}" in payees and not payees & {"{{p:P2}}", "{{p:P3}}"}


def test_with_show_names_each_category_lists_its_people_and_the_figures_do_not_change(tmp_path) -> None:
    grouped = _model(tmp_path / "a", show_names=False)
    named = _model(tmp_path / "b", show_names=True)
    rows = {r["category"]: r for r in named["tables"]["payments_to_individuals"]["FY2022"]}
    assert rows["salaries"]["names"] == ["{{p:P2}}", "{{p:P3}}"]          # P1 is a business, never listed
    assert rows["unsorted_assumed"]["names"] == ["{{p:P3}}"]
    strip = lambda t: [{k: v for k, v in r.items() if k != "names"} for r in t]   # noqa: E731
    assert strip(named["tables"]["payments_to_individuals"]["FY2022"]) == \
        strip(grouped["tables"]["payments_to_individuals"]["FY2022"])             # no new figure
    assert named["metrics"] == grouped["metrics"]


def test_with_show_names_the_biggest_payments_name_confirmed_people_but_never_unconfirmed_ones(tmp_path) -> None:
    efm = _model(tmp_path, show_names=True)
    payees = {r["payee_display"] for r in efm["tables"]["biggest_payments"]["FY2022"]}
    assert {"{{p:P1}}", "{{p:P2}}", "{{p:P3}}"} <= payees
    assert not any("{{p:P4}}" in p for p in payees)


def test_the_own_account_transfer_does_not_make_anyone_a_person_paid(tmp_path) -> None:
    jd = _plant(_job(tmp_path, INV, BANK, ), kinds={"P1": "not_person", "P2": "person", "P3": "not_person"})
    inputs = load_inputs(jd)
    labels = {r["record_id"]: r for r in pq.read_table(inputs.labels_path).to_pylist()}
    found = people_paid(inputs, labels, ["FY2022"])
    assert found == {"FY2022": {"salaries": ["P2"]}}                      # P2's own transfer is left out


def test_a_names_list_that_does_not_match_the_engines_count_stops_the_build(tmp_path) -> None:
    with pytest.raises(ValueError, match="the engines count"):
        _model(tmp_path, show_names=True, people={"FY2022": {"salaries": ["P2"], "unsorted_assumed": ["P3"]}})


def test_step8_reads_the_setting(tmp_path) -> None:
    """End to end on the US sample: with `show_names` in the settings, step 8's model lists the person the sample's
    person vote confirmed (JORDAN RIVERS) by placeholder (the default is covered by the first test)."""
    import shutil
    from helpers import SAMPLE, job_through_step7
    from pg.core.registry import REGISTRY_DIR
    from pg.efm.step8 import run_step8
    reg = tmp_path / "registry"
    shutil.copytree(REGISTRY_DIR, reg)
    text = (reg / "settings.yaml").read_text(encoding="utf-8")
    assert text.count("default: group_unless_approved") == 1
    (reg / "settings.yaml").write_text(text.replace("default: group_unless_approved", "default: show_names"),
                                       encoding="utf-8")
    job_dir, _, _, r7 = job_through_step7(tmp_path / "job")
    assert r7["status"] == "passed"
    r8 = run_step8(job_dir, replay_dir=SAMPLE / "replay", registry_dir=reg)
    assert r8["status"] == "passed", r8["problems"]
    efm = json.loads(next((job_dir / "step8" / "efm").glob("v*/efm.json")).read_text(encoding="utf-8"))
    names = {pk.split(":")[1].rstrip("}") for rows in efm["tables"]["payments_to_individuals"].values()
             for r in rows for pk in r["names"]}
    person = next(n["party_key"] for n in json.loads((job_dir / "step7" / "names.json").read_text(encoding="utf-8"))
                  if n["name_as_printed"] == "JORDAN RIVERS")
    assert names == {person}
