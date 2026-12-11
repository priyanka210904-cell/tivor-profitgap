"""Contract v34, engine 2 only: the six record types step 8 did not read before (financial_statements, payment_register,
payroll_register, ageing, government_tables, sefa) are read, against the hand-worked key of testdata/sample_v34.
The other engine is not read or run here (04 §10.4 rule 2)."""

from __future__ import annotations

import pytest

from pg.compute_sql import engine
from v34_support import check_against_key, job


def test_all_sixteen_types_are_read_and_match_the_key(tmp_path):
    inputs, _ = job(tmp_path)
    assert check_against_key(engine.run(inputs)) == []


def _edit(fid, n, **fields):
    def change(files):
        rows = next(f for f in files if f[0] == fid)[3]
        rows[n].update(fields)
    return change


@pytest.mark.parametrize("change", [
    _edit("F2", 0, statement="notes"),                 # a statement 04 §6.3 does not name
    _edit("F3", 0, amount="-10.00"),                   # a negative payment-register line (choice A2)
    _edit("F4", 1, net=None),                          # a payroll line with no net pay (owner, 2026-11-14)
    _edit("F4", 1, gross="-5.00"),                     # a payroll line with a negative gross (owner, 2026-11-14)
    _edit("F4", 1, gross=None, pay_date=None),         # no gross, even with no pay date (owner, 2026-11-14)
], ids=["fs_unknown_statement", "payment_negative", "payroll_missing_net", "payroll_negative_gross",
        "payroll_missing_gross_no_pay_date"])
def test_malformed_records_are_refused(tmp_path, change):
    inputs, _ = job(tmp_path, change)
    with pytest.raises(Exception):
        engine.run(inputs)


def test_the_same_inputs_give_the_same_payload(tmp_path):
    from pg.core import canonical
    a, _ = job(tmp_path / "a")
    b, _ = job(tmp_path / "b")
    assert canonical.dumps(engine.run(a)) == canonical.dumps(engine.run(b))


def test_a_zero_net_pay_is_valid_and_kept_as_zero(tmp_path):
    """Owner, 2026-11-14: a net of zero is valid and is not the same as a missing net."""
    inputs, _ = job(tmp_path, _edit("F4", 1, net="0.00"))
    payload = engine.run(inputs)
    assert check_against_key(payload) == []            # gross, not net, is the payroll amount: the key is unchanged
