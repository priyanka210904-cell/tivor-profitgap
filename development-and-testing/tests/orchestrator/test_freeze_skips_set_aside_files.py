"""Step 6 never locks a file a person set aside (CLAUDE.md §9.2 items 55 and 90).

Found on J-2026-844864 (2026-12-10): the file passed step 5 in the morning; its plan was re-read in the afternoon,
step 4 failed, and a person chose "Mark it couldn't verify". Step 6 still locked it, from the morning's step-5
report and the new, empty reading, and step 8 then failed on a lock with no dates. A file a person left out
(exclude_file or mark_unproven at any per-file step) is now left out of the lock whatever an older report says.
"""

from types import SimpleNamespace

import services.orchestrator.freeze_step as F


class _Conn:
    def __init__(self, set_aside: list[str], files: list[tuple[str, str]]):
        self._set_aside, self._files = set_aside, files

    def execute(self, sql, params=None):
        if "FROM job_steps" in sql:                                   # engine.left_out_files
            return SimpleNamespace(fetchall=lambda: [(f,) for f in self._set_aside])
        return iter(self._files)                                     # the job's files


def _files(monkeypatch, set_aside):
    monkeypatch.setattr(F, "load", lambda job, fid, name: {"confidence": "CHECKED_ONE_SOURCE"} if name == "gate_report"
                        else {"records": []})
    monkeypatch.setattr(F.inventories, "load", lambda conn, fid, role: None)
    return F._files(_Conn(set_aside, [("f-1", "checked"), ("f-2", "checked")]), "j-1")


def test_a_file_marked_couldnt_verify_is_not_locked_despite_an_older_passed_report(monkeypatch):
    lock, left_out = _files(monkeypatch, ["f-1"])
    assert [f["file_id"] for f in lock] == ["f-2"]
    assert [x[0] for x in left_out] == ["f-1"]


def test_files_nobody_set_aside_are_locked_as_before(monkeypatch):
    lock, left_out = _files(monkeypatch, [])
    assert [f["file_id"] for f in lock] == ["f-1", "f-2"] and left_out == []
