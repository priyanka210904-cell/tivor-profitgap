"""Reader A's Excel engine (pg.parsers.xlsx_a) and the stand-in it replaces (pg.standins.xlsx_exact) were ported from
the same prototype; they must not drift apart further while both are in use (audit P1-5).

They already differ, on purpose or by accident, in three known ways, recorded per file in KNOWN below (about
1,370 cells in 17 files; most are date cells in two general ledgers):
  printed_date   a date cell's printed text: xlsx_a gives the ISO date, the stand-in what Excel's format shows
  text_number    a number stored as text: xlsx_a reads its value as money, the stand-in keeps it as text
  value / printed / flags   anything else that differs (flags: the 04 §6.4 codes put on the cell)
Which side is right is for the two owners to settle; until then this test fails on ANY change to these counts, so a
fix in one copy that the other lacks shows up here instead of in a client job. Update KNOWN only together with the
code change that explains it."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
FILES = sorted((ROOT / "development-and-testing/prototypes/exact/excel/fixtures").glob("*.xlsx")) + sorted((ROOT / "development-and-testing/testdata/synthetic").rglob("*.xlsx"))
ISO = re.compile(r"\d{4}-\d\d-\d\d")

KNOWN = {   # file (from the repo root) -> kind -> differing cells; measured 2026-10-28 at commit d5e238b
    "development-and-testing/prototypes/exact/excel/fixtures/f03_date1904.xlsx": {"printed_date": 1},
    "development-and-testing/prototypes/exact/excel/fixtures/f05_hidden.xlsx": {"flags": 4},
    "development-and-testing/prototypes/exact/excel/fixtures/f07_text_numbers.xlsx": {"flags": 5, "text_number": 6},
    "development-and-testing/prototypes/exact/excel/fixtures/f09_double_count.xlsx": {"flags": 1},
    "development-and-testing/prototypes/exact/excel/fixtures/f10_lonely_stray.xlsx": {"flags": 1},
    "development-and-testing/prototypes/exact/excel/fixtures/f11_scale.xlsx": {"flags": 2},
    "development-and-testing/prototypes/exact/excel/fixtures/f13_formats.xlsx": {"flags": 1, "printed": 1},
    "development-and-testing/prototypes/exact/excel/fixtures/f14_errors_volatile.xlsx": {"flags": 2},
    "development-and-testing/prototypes/exact/excel/fixtures/f17_date_order.xlsx": {"flags": 8},
    # G91 "TOTAL VALUE IN RS." adds across the row above: reader A no longer calls it a footing_mismatch (D115,
    # 2026-11-03); the stand-in engine still does
    "development-and-testing/testdata/synthetic/corpus/export_sales_register_fy2023-24.xlsx": {"flags": 1},
    "development-and-testing/testdata/synthetic/corpus/profit_and_loss_by_month_2023.xlsx": {"text_number": 19},
    "development-and-testing/testdata/synthetic/corpus/qb_general_ledger_2023.xlsx": {"printed_date": 582},
    "development-and-testing/testdata/synthetic/corpus/sales_register_2023.xlsx": {"flags": 3, "printed_date": 64},
    "development-and-testing/testdata/synthetic/corpus/trial_balance_2023.xlsx": {"text_number": 4},
    "development-and-testing/testdata/synthetic/variants/corpus/profit_and_loss_by_month_2023.xlsx": {"text_number": 19},
    "development-and-testing/testdata/synthetic/variants/corpus/qb_general_ledger_2023.xlsx": {"printed_date": 578},
    "development-and-testing/testdata/synthetic/variants/corpus/sales_register_2023.xlsx": {"flags": 3, "printed_date": 64},
    "development-and-testing/testdata/synthetic/variants/corpus/trial_balance_2023.xlsx": {"text_number": 4},
}


def differences(data: bytes) -> Counter:
    from pg.parsers.xlsx_a import inventory_xlsx
    from pg.standins.xlsx_exact import read

    a = inventory_xlsx(data, hashlib.sha256(data).hexdigest())
    b = read(data, {})
    cells_a = {(c["locator"]["sheet"], c["locator"]["cell"]): c for c in a["cells"].values()}
    cells_b = {(c.sheet, c.locator["cell"]): c for c in b.cells}
    out: Counter = Counter()
    for key in set(cells_a) | set(cells_b):
        if key not in cells_a or key not in cells_b:
            out["missing"] += 1
            continue
        ca, cb = cells_a[key], cells_b[key]
        va = Decimal(ca["value"]) if ca["kind"] == "money" and ca["value"] not in (None, "") else None
        if (va is None) != (cb.value is None) or (va is not None and va != cb.value):
            out["text_number" if cb.kind == "text" and va is not None else "value"] += 1
        if ca["printed_text"] != cb.printed:
            out["printed_date" if ISO.fullmatch(ca["printed_text"] or "") else "printed"] += 1
        if set(ca["flags"]) != set(cb.flags):
            out["flags"] += 1
    return out


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.relative_to(ROOT).as_posix())
def test_the_two_excel_engines_differ_only_as_recorded(path):
    assert dict(differences(path.read_bytes())) == KNOWN.get(path.relative_to(ROOT).as_posix(), {})


def test_every_recorded_file_is_still_read():
    assert set(KNOWN) <= {p.relative_to(ROOT).as_posix() for p in FILES}
