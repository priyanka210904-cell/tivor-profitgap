"""Every tester rule step 7 applies is written to the audit log (CLAUDE.md S4; 02 §8; 04 §9.4 D-45).

The row has exactly the `audit_events` columns, is hash-chained, and holds ids and hashes only: the rule text (which
can quote client narration) and the changed records go in as hashes, never as text.
"""

import copy
import json

import pytest

from pg import audit
from pg.core import canonical
from pg.freeze.store import read_records
from pg.labels import tasks as T
from scripts import sample_steps as S

RULE = "description contains 'ach' => rent"


class ReplayWithFindings:
    """The recorded replay, with the label tester's findings replaced."""

    def __init__(self, findings):
        self.base = T.ReplayProvider(S.SAMPLE / "replay")
        self.findings = findings

    def submit(self, task):
        session, sub = self.base.submit(task)
        if task["kind"] == "label_test":
            sub = dict(copy.deepcopy(sub), findings=self.findings)
        return session, sub


def _finding(fid, rule):
    # test_findings.v1 (04 §6.7; rule = {statement, test}, 04 §4.5): a rule finding names no single printed place
    return {"finding_id": fid, "severity": "blocking", "kind": "label", "locator": None,
            "printed_value": None, "extracted_value": None, "record_ids": [],
            "rule": {"statement": "these lines are a different category", "test": rule}, "text": "pattern"}


def _job(tmp_path, findings):
    job_dir, job = S.prepare(regenerate=False, data_dir=tmp_path)
    S.step6(job_dir, job)
    r7 = S.step7(job_dir, job, data_dir=tmp_path, provider=ReplayWithFindings(findings))
    return job_dir, job, r7


def _out_lines_containing(job_dir, text):
    """Worked out here from the locked records, independently of step 7."""
    store = sorted((job_dir / "step6" / "fact_store").glob("v*"))[-1]
    return sorted(r["record_id"] for r in read_records(store / "records" / "F1.parquet")
                  if text in r["description"].lower() and r["amount"] < 0)


def test_an_applied_rule_is_logged_with_its_id_count_task_session_and_outcome(tmp_path):
    job_dir, job, r7 = _job(tmp_path, [_finding("F1", RULE)])
    assert r7["status"] == "passed"
    rows = audit.read(job_dir)
    assert len(rows) == 1
    row = rows[0]
    expected = _out_lines_containing(job_dir, "ach")
    assert expected
    assert set(row) == set(audit.FIELDS) | {"seq", "prev_hash", "row_hash"}
    assert row["action"] == "labels.tester_rule.apply" and row["outcome"] == "ok"
    assert row["actor_kind"] == "code" and row["channel"] == "code"
    assert row["job_id"] == job["job_id"] and row["client_id"] == job["client_id"]
    assert row["task_id"] == "T7-TEST-A1" and row["attempt"] == 1
    assert row["reason"] == f"tester rule F1 from work session ws-replay-T7-TEST-A1 applied to {len(expected)} records"
    assert row["output_sha256"] == canonical.digest(expected)          # exactly the records the rule changed
    # the rule exactly as the tester submitted it (test_findings.v1: {statement, test}, 04 §4.5)
    assert row["input_sha256"] == canonical.digest({"finding_id": "F1", "rule": _finding("F1", RULE)["rule"]})
    assert row["at"].endswith("Z") and row["seq"] == 1
    assert audit.verify(job_dir) == []


def test_the_log_holds_no_client_text(tmp_path):
    job_dir, _, _ = _job(tmp_path, [_finding("F1", RULE)])
    text = audit.log_path(job_dir).read_text(encoding="utf-8")
    store = sorted((job_dir / "step6" / "fact_store").glob("v*"))[-1]
    descriptions = {r["description"] for r in read_records(store / "records" / "F1.parquet")}
    assert "description contains" not in text and "'ach'" not in text
    assert not any(d in text for d in descriptions)


def test_a_rule_that_cannot_be_applied_is_logged_as_refused(tmp_path):
    job_dir, _, _ = _job(tmp_path, [_finding("F2", "description contains 'ach' => not_a_category")])
    [row] = audit.read(job_dir)
    assert row["outcome"] == "refused"
    assert row["reason"] == ("tester rule F2 from work session ws-replay-T7-TEST-A1 not applied: "
                             "its category is not in labels.yaml")
    assert row["output_sha256"] == canonical.digest([])


def test_each_rule_gets_its_own_chained_row(tmp_path):
    job_dir, _, _ = _job(tmp_path, [_finding("F1", RULE), _finding("F3", "description contains 'wire fee' => bank_charges")])
    rows = audit.read(job_dir)
    assert [r["seq"] for r in rows] == [1, 2] and [r["reason"].split()[2] for r in rows] == ["F1", "F3"]
    assert rows[1]["prev_hash"] == rows[0]["row_hash"] and audit.verify(job_dir) == []


def test_the_log_survives_a_rerun_of_step_7(tmp_path):
    job_dir, job, _ = _job(tmp_path, [_finding("F1", RULE)])
    S.step7(job_dir, job, data_dir=tmp_path, provider=ReplayWithFindings([_finding("F1", RULE)]))
    assert [r["seq"] for r in audit.read(job_dir)] == [1, 2] and audit.verify(job_dir) == []


def test_no_tester_rule_means_no_row(tmp_path):
    job_dir, _, r7 = _job(tmp_path, [])
    assert r7["status"] == "passed" and audit.read(job_dir) == []


# ---- the log itself ----

def _row(**kw):
    return audit.event(action="x.y", actor_kind="code", channel="code", outcome="ok", at="2026-10-13T00:00:00.000000Z", **kw)


def test_editing_an_old_line_breaks_the_chain(tmp_path):
    for n in range(3):
        audit.append(tmp_path, _row(reason=f"event {n}"))
    path = audit.log_path(tmp_path)
    lines = path.read_text(encoding="utf-8").splitlines()
    first = json.loads(lines[0])
    first["reason"] = "edited"
    lines[0] = json.dumps(first, sort_keys=True, separators=(",", ":"))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    problems = audit.verify(tmp_path)
    assert problems and problems[0] == "line 1: row_hash does not match its content"


def test_deleting_a_line_breaks_the_chain(tmp_path):
    for n in range(3):
        audit.append(tmp_path, _row(reason=f"event {n}"))
    path = audit.log_path(tmp_path)
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join([lines[0], lines[2]]) + "\n", encoding="utf-8")
    assert any("line 2" in p for p in audit.verify(tmp_path))


@pytest.mark.parametrize("bad", [{"rule_text": "x"}, {"actor_kind": "robot"}, {"outcome": "maybe"}, {"channel": "fax"}])
def test_only_audit_events_columns_and_values_are_accepted(bad):
    kw = dict(action="x.y", actor_kind="code", channel="code", outcome="ok")
    kw.update(bad)
    with pytest.raises(audit.AuditError):
        audit.event(**kw)
