"""U-CONF-03 (06; R-030, X-29, CLAUDE.md N14): a file with no printed totals can never be "Fully checked"; it is at
most "Checked: one source". The platform's step-5 gate (`services/orchestrator/gate_step.py`) used to label a file
"Fully checked" whenever layer (c) passed, so two agreeing versions of a CSV with no totals were overstated (owner,
2026-12-02, F1: fix it). The rule is now the file-based gate's (`pg.checks.extraction_gate._confidence`): full only
when the two versions agree **and** the file prints a total or another control figure."""

from __future__ import annotations

import pytest

from services.orchestrator.gate_step import file_trust

NO_TOTALS = {"controls": {}}
TOTALS = {"controls": {"printed_totals": [{"key": "grand", "fields": ["amount"], "sums": "all"}]}}


def test_two_agreeing_versions_without_printed_totals_are_checked_one_source():
    assert file_trust("pass", NO_TOTALS) == ("single", "the file prints no totals to tie to")


def test_two_agreeing_versions_with_printed_totals_are_fully_checked():
    assert file_trust("pass", TOTALS) == ("full", "read twice, both versions match, totals add up")


@pytest.mark.parametrize("control", ["closing_balance", "new_balance", "accounts", "total_debit"])
def test_another_control_figure_counts_as_a_total(control):
    assert file_trust("pass", {"controls": {control: "100.00"}})[0] == "full"


@pytest.mark.parametrize("layer_c", ["n/a_single_format", None])
def test_without_an_agreeing_second_version_it_is_one_source(layer_c):
    assert file_trust(layer_c, TOTALS) == ("single", "only one version was sent, so we couldn't compare")
    assert file_trust(layer_c, NO_TOTALS) == ("single", "the file prints no totals to tie to")


def test_the_gate_labels_and_reports_with_the_rule_and_the_template_keeps_the_twin_result():
    """The gate writes the file's trust and the report's confidence from file_trust; the saved template's proof still
    says whether a second version agreed (item 10: a recipe pair proven on a full pass), which is a different fact."""
    import inspect

    from services.orchestrator import gate_step

    src = inspect.getsource(gate_step)
    assert 'trust = "full" if layers["c"]["result"] == "pass" else "single"' not in src
    assert "file_trust(layers[\"c\"][\"result\"], ext_a)" in src
    assert "_save_template(ctx, r, twin)" in src
