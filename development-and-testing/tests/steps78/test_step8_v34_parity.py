"""Contract v34: both engines, run independently on the same job holding all six new record types next to a bank
statement, give byte-equal canonical payloads (04 §10.4 rule 2; any difference blocks the lock, C-T05)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "golden"))

from pg.compute_py import engine as e1  # noqa: E402
from pg.compute_sql import engine as e2  # noqa: E402
from pg.core import canonical  # noqa: E402
import pytest  # noqa: E402

from v34_support import job  # noqa: E402


def test_both_engines_give_byte_equal_payloads_on_all_sixteen_types(tmp_path):
    inputs, _ = job(tmp_path)
    one, two = canonical.dumps(e1.run(inputs)), canonical.dumps(e2.run(inputs))
    assert one == two


def _edit(fid, n, **fields):
    def change(files):
        next(f for f in files if f[0] == fid)[3][n].update(fields)
    return change


@pytest.mark.parametrize("change", [_edit("F4", 1, net=None), _edit("F4", 1, gross="-5.00"),
                                    _edit("F4", 1, gross=None, pay_date=None)],
                         ids=["payroll_missing_net", "payroll_negative_gross", "payroll_missing_gross_no_pay_date"])
def test_both_engines_refuse_the_same_payroll_lines(tmp_path, change):
    """Owner decision 2026-11-14: the same validation outcome in both engines, no engine-specific reading."""
    inputs, _ = job(tmp_path, change)
    for engine in (e1, e2):
        with pytest.raises(Exception):
            engine.run(inputs)


def test_both_engines_agree_byte_for_byte_on_a_zero_net_pay(tmp_path):
    inputs, _ = job(tmp_path, _edit("F4", 1, net="0.00"))
    assert canonical.dumps(e1.run(inputs)) == canonical.dumps(e2.run(inputs))


def test_a_record_with_no_label_row_is_refused_by_both_engines_with_the_record_named(tmp_path):
    """Owner, 2026-11-14 (the purpose of the retargeted step-8 test): a frozen record step 7 gave no label stops both
    engines, each naming the record, never only a count. Moved here from test_efm_record_fields when step 7 began
    labelling payment registers, so the state it needs can no longer come from step 7."""
    import pyarrow.parquet as pq
    inputs, job_dir = job(tmp_path)
    path = job_dir / "step7" / "labels.parquet"
    table = pq.read_table(path)
    pq.write_table(table.filter([r != "F3-R0001" for r in table.column("record_id").to_pylist()]), path)
    for engine in (e1, e2):
        with pytest.raises(Exception, match="F3-R0001"):
            engine.run(inputs)
