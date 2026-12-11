"""Contract v36 (owner 2026-11-14, B1): the registry accepts printed_total(<total>) only for the audited statements'
money totals, refuses it in a table cell, and counts it as reading audited-statement rows for the owner's rule that
audited statements are never read together with a P&L or balance sheet (test_registry_fs_apart)."""

import pytest

from pg.compute.registry import RegistryError
from test_registry_fs_apart import _with


@pytest.mark.parametrize("total", ["revenue", "net_income", "total_assets", "total_liabilities", "total_equity",
                                   "cash_beginning", "cash_ending", "net_cash_operating", "net_cash_investing",
                                   "net_cash_financing"])
def test_each_money_total_is_accepted(tmp_path, total):
    assert "zz" in _with(tmp_path, ("zz", f"printed_total({total})", ["financial_statements"])).metrics


@pytest.mark.parametrize("total", ["eps_basic", "eps_diluted", "grand_total", "net_change_in_cash"])
def test_any_other_name_is_refused(tmp_path, total):
    with pytest.raises(RegistryError, match="printed_total"):
        _with(tmp_path, ("zz", f"printed_total({total})", ["financial_statements"]))


def test_printed_total_is_never_a_table_cell(tmp_path):
    table = {"id": "zz_table", "group_by": "category", "rows": "records where doc_type = fs",
             "columns": [{"id": "total", "type": "money", "formula": "printed_total(revenue)"}],
             "share_of": None, "sort": ["-total"], "limit": None}
    with pytest.raises(RegistryError, match="never a table cell"):
        _with(tmp_path, tables=[table])


def test_printed_total_with_a_pl_figure_is_refused_by_the_owners_rule(tmp_path):
    with pytest.raises(RegistryError, match="owner's approval"):
        _with(tmp_path, ("zz", "printed_total(revenue) - metric(pl_income)", ["financial_statements"]))
