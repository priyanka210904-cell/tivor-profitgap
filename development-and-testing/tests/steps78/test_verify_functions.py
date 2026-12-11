"""pg_verify's typed functions of 04 §13.3 on the committed sample, through the hook's model (pg.efm.verify.JobModel):
`records` with cursor pagination, `controls`, `open_locator`, `sources_uses`; money in rows as {amount, display};
at most 20 rows per call; blind mode never shows a locked-model value.

Independent truth: the sample's own source files (the printed controls in its extraction envelopes, the CSV lines
of the stored originals) and plain sums written here, never an output of the code under test.
"""

from __future__ import annotations

import csv
import json
from decimal import Decimal

import pytest

from helpers import SAMPLE, job_through_step7
from pg.efm.step8 import run_step8
from pg.efm.verify import JobModel
from pg.verify import MAX_ROWS, VerifyError, control_rows

REPLAY = SAMPLE / "replay"


@pytest.fixture(scope="module")
def model(tmp_path_factory):
    job_dir, _, _, r7 = job_through_step7(tmp_path_factory.mktemp("verify_fns"))
    assert r7["status"] == "passed"
    assert run_step8(job_dir, replay_dir=REPLAY)["status"] == "passed"
    return JobModel(job_dir), job_dir


def _env(file_id: str) -> dict:
    return json.loads((SAMPLE / "proved" / f"{file_id}.extraction.json").read_text(encoding="utf-8"))


def _is_money(m) -> bool:
    return isinstance(m, dict) and set(m) == {"amount", "display"} and isinstance(m["amount"], str) \
        and Decimal(m["amount"]) == Decimal(m["amount"]) and isinstance(m["display"], str) and m["display"]


# ---------------------------------------------------------------- records: money form, ≤ 20 rows, cursor

def test_records_pages_through_every_line_20_at_a_time_without_gaps(model):
    jm, _ = model
    v = jm.verifier(None, blind=False)
    args = {"filter": {"file_id": "F1"}, "order": "date_asc"}
    seen, cursor, pages = [], None, 0
    while True:
        out = v.query("records", dict(args, cursor=cursor) if cursor else args)
        assert len(out["rows"]) <= MAX_ROWS
        assert all(_is_money(r["amount"]) for r in out["rows"])
        seen += [r["record_id"] for r in out["rows"]]
        pages += 1
        cursor = out["next_cursor"]
        assert out["truncated"] is (cursor is not None)
        if cursor is None:
            break
    want = [r["record_id"] for r in _env("F1")["records"]]          # the sample's own bank lines
    assert sorted(seen) == sorted(want) and len(seen) == len(set(seen))
    assert pages == -(-len(want) // MAX_ROWS) and pages > 1


def test_a_cursor_is_bound_to_its_query(model):
    jm, _ = model
    v = jm.verifier(None, blind=False)
    first = v.query("records", {"filter": {"file_id": "F1"}, "order": "date_asc"})
    with pytest.raises(VerifyError, match="different query"):
        v.query("records", {"filter": {"file_id": "F2"}, "order": "date_asc", "cursor": first["next_cursor"]})
    with pytest.raises(VerifyError, match="not one this tool gave"):
        v.query("records", {"filter": {"file_id": "F1"}, "cursor": "not-a-cursor"})


def test_records_by_period_and_amount_order(model):
    jm, _ = model
    fy = jm.latest_fy
    first, last = jm.period_range(fy)
    rows = jm.verifier(None, blind=False).query("records", {"filter": {"period_id": fy}, "order": "amount_desc"})["rows"]
    assert rows and all(first.isoformat() <= r["date"] <= last.isoformat() for r in rows)
    amounts = [Decimal(r["amount"]["amount"]) for r in rows]
    assert amounts == sorted(amounts, reverse=True)
    with pytest.raises(VerifyError, match="cannot be filtered by"):
        jm.verifier(None, blind=False).query("records", {"filter": {"name": "x"}})


# ---------------------------------------------------------------- controls

def test_controls_list_each_printed_control_and_whether_the_lines_tie(model):
    jm, _ = model
    rows = jm.verifier(None, blind=False).query("controls", {"file_id": "F1"})["rows"]
    env = _env("F1")
    printed = {r["control"]: r["printed"]["amount"] for r in rows}
    assert printed["opening_balance"] == env["controls"]["opening_balance"]
    assert printed["closing_balance"] == env["controls"]["closing_balance"]
    closing = next(r for r in rows if r["control"] == "closing_balance")
    moved = sum((Decimal(r["amount"]) for r in env["records"]), Decimal(0))     # the sample's own lines
    assert Decimal(closing["from_lines"]["amount"]) == Decimal(env["controls"]["opening_balance"]) + moved
    assert closing["tied"] is True and Decimal(closing["difference"]["amount"]) == 0
    assert all(_is_money(r["printed"]) for r in rows)


def test_a_control_that_does_not_tie_shows_the_difference_never_a_plug():
    f = {"file_id": "FX", "doc_type": "sales_register", "controls": {"printed_grand_total": "100.00"}}
    [row] = control_rows(f, [{"amount": Decimal("60.00"), "date": "2024-01-02"},
                             {"amount": Decimal("39.99"), "date": "2024-01-03"}])
    assert row["tied"] is False and Decimal(row["difference"]) == Decimal("-0.01")


# ---------------------------------------------------------------- open_locator

def test_open_locator_reads_the_stored_original_at_a_record_locator(model):
    jm, job_dir = model
    rec = jm.verifier(None, blind=False).query("records", {"filter": {"file_id": "F1"}, "limit": 1})["rows"][0]
    loc = rec["locator"]
    out = jm.verifier(None, blind=False).query("open_locator", {"file_id": "F1", "locator": loc})["rows"][0]
    doc = next(f["doc"] for f in jm.inputs.manifest["files"] if f["file_id"] == "F1")
    with open(job_dir / "files" / doc, encoding="utf-8", newline="") as fh:
        lines = list(csv.reader(fh))
    want = lines[loc["line"] - 1]
    if "field" in loc:
        assert out["found"] and out["printed"] == want[loc["field"] - 1]
    else:
        assert out["found"] and out["cells"] == want
    line_only = {"kind": "csv", "line": loc["line"]}
    whole = jm.verifier(None, blind=False).query("open_locator", {"file_id": "F1", "locator": line_only})["rows"][0]
    assert whole["cells"] == want
    nowhere = jm.verifier(None, blind=False).query(
        "open_locator", {"file_id": "F1", "locator": {"kind": "csv", "line": 10 ** 6}})["rows"][0]
    assert nowhere["found"] is False and nowhere["cells"] is None                  # never a guess


# ---------------------------------------------------------------- sources_uses, blind mode

def test_sources_uses_rows_tie_and_carry_money(model):
    jm, _ = model
    out = jm.verifier(None, blind=False).query("sources_uses", {"period_id": jm.latest_fy})
    rows = out["rows"]
    assert rows and {r["side"] for r in rows} == {"source", "use"}
    assert all(r["amount"] is None or _is_money(r["amount"]) for r in rows)
    if all(r["amount"] is not None for r in rows) and out["next_cursor"] is None:
        net = sum((Decimal(r["amount"]["amount"]) * (1 if r["side"] == "source" else -1) for r in rows), Decimal(0))
        assert net == 0                                                             # opening + in = out + closing


def test_blind_mode_shows_no_locked_model_value(model):
    jm, _ = model
    v = jm.verifier("T8-TEST-A1", blind=True)
    assert v.mode == "blind"
    metric = jm.headline[0]
    rec = v.query("recompute", {"metric_id": metric, "period_id": jm.latest_fy})
    assert set(rec["rows"][0]) == {"sql_value", "status"} and rec["efm_sha256"] is None
    su = v.query("sources_uses", {"period_id": jm.latest_fy})
    assert su["efm_sha256"] is None and su["rows"]                                  # built from the SQL path
    normal = jm.verifier(None, blind=False).query("recompute", {"metric_id": metric, "period_id": jm.latest_fy})
    assert "efm_value" in normal["rows"][0]
