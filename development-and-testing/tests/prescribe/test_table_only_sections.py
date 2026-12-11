"""J-2026-41D95A (2026-12-04): when the only sections a job can use draw a table and no figures of their own, the
composer must still be able to submit them (three tries were refused by V-09)."""

from types import SimpleNamespace

from pg.prescribe.dashboard_spec import drop_own_table_refs


def test_a_section_naming_its_own_table_is_not_a_figure() -> None:
    reg = SimpleNamespace(modules={
        "base.sources_uses": {"draws": {"tables": ["sources_uses"]}},
        "base.month_wise_table": {"draws": {"metrics": ["operating_spend"], "tables": ["month_wise"]}},
        "base.related_party": {"draws": {"metrics": ["related_party_out"]}}})
    spec = {"modules": [
        {"module_id": "base.sources_uses", "metric_refs": ["sources_uses@FY25-26", "owner_draws@FY25-26"]},
        {"module_id": "base.month_wise_table", "metric_refs": ["month_wise@FY25-26", "money_in@FY25-26"]},
        {"module_id": "base.related_party", "metric_refs": ["related_party_out@FY25-26"]}]}
    drop_own_table_refs(spec, SimpleNamespace(reg=reg))
    assert spec["modules"][0]["metric_refs"] == []                           # table-only: shows no figure
    assert spec["modules"][1]["metric_refs"] == ["money_in@FY25-26"]         # a figure stays (V-09 judges it)
    assert spec["modules"][2]["metric_refs"] == ["related_party_out@FY25-26"]


def test_the_schema_allows_a_section_with_no_figures() -> None:
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    for version in ("v1", "v2"):                                              # v2 is what compose_dashboard@v2 uses
        schema = json.loads((root / f"schemas/ai/dashboard_spec.{version}.json").read_text(encoding="utf-8"))
        assert schema["properties"]["modules"]["items"]["properties"]["metric_refs"]["minItems"] == 0, version


def test_the_aliased_copy_swaps_names_inside_free_text() -> None:
    """J-2026-41D95A: a payee's real name inside a bank narration (voucher column) blocked 12b's separate check;
    a two-letter "name" read out of a narration ("TO") matched the word "to"."""
    from pg.prescribe.dashboard_spec import _is_name, _swap_names

    built = {"rows": [{"t": "CT00 TRANSFER TO 5220 Mrs. Asha  Rani K /"}, {"t": "Paid to Asha Rani K"}]}
    out = _swap_names(built, {"Asha Rani K": "Person AB"})
    assert out == {"rows": [{"t": "CT00 TRANSFER TO 5220 Mrs. Person AB /"}, {"t": "Paid to Person AB"}]}
    assert not _is_name("TO") and _is_name("Asha Rani K")
