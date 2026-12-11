"""D178: a series with no value in any month of its span is not "missing some months"."""
import json

from pg.prescribe.whats_coming_view import _all_missing


def _stored(months):
    return json.dumps({"params": {"missing": ", ".join(months)}, "text": "the missing months of records"}).encode()


def test_every_month_missing_is_all_missing():
    assert _all_missing(_stored(["M2024-11", "M2024-12", "M2025-01"]), "M2024-11", "M2025-01")


def test_some_months_missing_is_not_all_missing():
    assert not _all_missing(_stored(["M2024-12"]), "M2024-11", "M2025-01")


def test_no_params_or_span_is_not_all_missing():
    assert not _all_missing(None, "M2024-11", "M2025-01")
    assert not _all_missing(_stored(["M2024-11"]), None, None)
    assert not _all_missing(b"plain old text", "M2024-11", "M2024-11")
