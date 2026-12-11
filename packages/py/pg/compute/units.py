"""Unit names and quantities printed as text, read once by shared code for both engines (contract v17 §2; part 4.4,
owner's answers of 2026-10-24).

04 §10.2 `units_sold_by_type[*]`: one id per printed unit, never converted (R-040). The unit id of a printed unit is:
Unicode NFKC, lower case, spaces collapsed, a final "." dropped, then one final "s" dropped when the result is longer
than 2 letters, does not end in "ss" and is not "nos" (drums -> drum, kgs -> kg, pcs -> pc, nos stays nos; "boxes"
-> "boxe", which stays apart from "box": split, never wrongly merged). `units_from_text` (04 §6.3, e.g. "(96 Drums)") is read only in the form
"(<number> <unit>)" or "<number> <unit>"; anything else is not read. The engines use these maps as given.
"""

from __future__ import annotations

import re
import unicodedata
from decimal import Decimal
from typing import Any

from pg.freeze.store import read_records

# owner, 2026-10-24: the one exception to the plural rule ("Nos." means "numbers" on Indian invoices)
KEEP = {"nos"}
_TEXT = re.compile(r"^\(?\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s+([^\W\d_][^\W\d_ .]*(?: [^\W\d_][^\W\d_ .]*)*)\.?\s*\)?$")


def unit_id(printed: str | None) -> str | None:
    """The unit id of a printed unit, or None when nothing is printed."""
    if printed is None:
        return None
    text = " ".join(unicodedata.normalize("NFKC", printed).lower().split()).removesuffix(".").strip()
    if not text:
        return None
    if len(text) > 2 and text.endswith("s") and not text.endswith("ss") and text not in KEEP:
        text = text[:-1]
    return text


def read_text(text: str | None) -> dict[str, str] | None:
    """A `units_from_text` string as {"qty": exact decimal string, "unit": unit id}, or None when it is not in the form
    "(<number> <unit>)" / "<number> <unit>". Thousands commas are removed; the number is never parsed through a float."""
    if not text:
        return None
    m = _TEXT.match(unicodedata.normalize("NFKC", text).strip())
    if not m:
        return None
    qty = Decimal(m.group(1).replace(",", ""))
    unit = unit_id(m.group(2))
    return {"qty": str(qty), "unit": unit} if unit else None


def read(inputs) -> dict[str, Any]:
    """{"unit_names": {printed unit: unit id or None}, "units_text": {printed text: {"qty", "unit"} or None}} over
    every sales-register record (and, contract v25, every purchase-register record) in the fact store."""
    names: dict[str, str | None] = {}
    texts: dict[str, dict[str, str] | None] = {}
    for f in inputs.manifest["files"]:
        path = inputs.fact_store_dir / "records" / f"{f['file_id']}.parquet"
        # sales lines (v17) and, from v25, purchase lines; a missing frozen file: step 8's own check says so
        if f["doc_type"] not in ("sales_register", "purchase_register") or not path.exists():
            continue
        for r in read_records(path):
            for ln in r.get("lines") or []:
                if ln.get("unit") is not None:
                    names[ln["unit"]] = unit_id(ln["unit"])
            if r.get("units_from_text"):
                texts[r["units_from_text"]] = read_text(r["units_from_text"])
    return {"unit_names": dict(sorted(names.items())), "units_text": dict(sorted(texts.items()))}
