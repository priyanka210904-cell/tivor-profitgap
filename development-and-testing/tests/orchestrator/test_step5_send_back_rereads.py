"""Step 5 after "Try once more" (send_back): the file is read again with the same two recipes, once per try, so a fix
to the readers shows in the new try instead of step 4's old reading being checked again (J-2026-C5111D, 2026-11-10)."""

from types import SimpleNamespace

from services.orchestrator import gate_step


def _ctx(rerun_reason, attempt=3):
    step = {"id": "s", "key": "5", "file_id": "f", "attempt": attempt, "rerun_reason": rerun_reason}
    return SimpleNamespace(conn=None, job={"id": "j"}, step=step, tasks=[])


def _fake_storage(monkeypatch):
    stored = {"extraction_a": {"v": "old"}, "extraction_b": {"v": "old"}, "inventory_a": {}, "inventory_b": {},
              "recipe_b": {"recipe": "B"}}
    reads = []
    monkeypatch.setattr(gate_step, "load", lambda job, file, name: stored.get(name))
    monkeypatch.setattr(gate_step, "save_readings", lambda job, file, **objs: stored.update(objs))
    monkeypatch.setattr(gate_step, "store_inventories", lambda conn, file, *invs: None)   # no database here
    monkeypatch.setattr(gate_step, "plans", lambda conn, job, file: {"recipe_a": {"recipe": "A"}})
    monkeypatch.setattr(gate_step, "source", lambda conn, file: {"format": "csv"})
    monkeypatch.setattr(gate_step, "reading_a", lambda src, r: reads.append(("a", r)) or ({}, {"v": "new"}))
    monkeypatch.setattr(gate_step, "reading_b", lambda src, r: reads.append(("b", r)) or ({}, {"v": "new"}))
    return stored, reads


def test_a_sent_back_try_reads_the_file_again_once(monkeypatch):
    stored, reads = _fake_storage(monkeypatch)
    ctx = _ctx("send_back")
    r = gate_step._readings(ctx)
    assert r["extraction_a"] == {"v": "new"} and r["extraction_b"] == {"v": "new"}
    assert reads == [("a", {"recipe": "A"}), ("b", {"recipe": "B"})]
    gate_step._readings(ctx)                              # the gate calls it again in the same try: no second read
    assert len(reads) == 2
    gate_step._readings(_ctx("send_back", attempt=4))     # the next try reads again
    assert len(reads) == 4


def test_an_ordinary_try_checks_step_4s_reading(monkeypatch):
    stored, reads = _fake_storage(monkeypatch)
    r = gate_step._readings(_ctx(None))
    assert r["extraction_a"] == {"v": "old"} and reads == []
