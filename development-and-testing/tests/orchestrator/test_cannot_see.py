"""Step 5: a value the tester could not see (04 §4.6 point 5, §4.7). Found 2026-11-05: the gate only waited, with no card,
so the job could never move, and the grid picture itself let long descriptions run over the amount beside them."""

import io

import pytest
from PIL import Image

from pg.parsers_b.images import font, render_block
from services.orchestrator.gate_step import settle_unseen

CSV = b"Date,Description,Amount\n01/01/2022,CHECK 1001,\"-3,200.00\"\n01/02/2022,DEPOSIT,\"2,950.00\"\n"
INV = {"cells": {"C1": {"printed_text": "-3,200.00", "locator": {"kind": "csv", "line": 2, "field": 3}},
                 "C2": {"printed_text": "9,950.00", "locator": {"kind": "csv", "line": 3, "field": 3}}}}
EXT = {"controls": {}, "records": [{"record_id": "R-0001", "amount": "-3200.00", "cells": {"amount": "C1"}},
                                   {"record_id": "R-0002", "amount": "9950.00", "cells": {"amount": "C2"}},
                                   {"record_id": "R-0003", "amount": "5.00", "cells": {}}]}


def test_the_third_read_settles_a_value_the_file_holds():
    settled, open_ = settle_unseen(["R-0001.amount"], EXT, INV, CSV, "csv")
    assert open_ == [] and settled == [{"value_id": "R-0001.amount", "result": "match", "page_shows": "-3,200.00",
                                        "third_method": "python csv"}]


def test_a_value_the_third_read_contradicts_stays_with_a_person():
    assert settle_unseen(["R-0002.amount"], EXT, INV, CSV, "csv") == ([], ["R-0002.amount"])


@pytest.mark.parametrize("value, data", [("R-0003.amount", CSV), ("R-0001.amount", None)])
def test_no_cell_or_no_file_is_never_settled(value, data):
    assert settle_unseen([value], EXT, INV, data, "csv") == ([], [value])


def _ink_in(png: bytes, box: tuple) -> bool:
    return Image.open(io.BytesIO(png)).convert("L").crop(box).getextrema()[0] < 128


def test_a_long_description_is_shown_whole_and_stays_out_of_the_next_column():
    long_text = "ACH PAYROLL RUN WWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWW END"
    png = render_block(None, [(1, [long_text, ""])])
    start = 60 + 4
    edge = start + font(14).getlength(long_text)          # the face the grid is drawn with (82b61e4)
    assert Image.open(io.BytesIO(png)).width > edge            # the whole text fits, nothing is cut
    assert _ink_in(png, (int(edge) - 12, 30, int(edge), 52))   # the end of the text is really drawn
    assert not _ink_in(png, (int(edge) + 3, 34, int(edge) + 12, 50))      # and nothing runs on past its column
