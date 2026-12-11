"""Build a job folder that is ready for step 8, using the ANSWER KEY's labels (not step 7's).

For engine authors: lets each compute engine be tested against the independent key before or without
step 7. The real flow (python app.py sample) uses step 7's labels instead.

    python development-and-testing/testdata/sample78/engine_fixture.py <out_dir>      # default: data/engine_fixture
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT / "packages" / "py")]

import pyarrow as pa  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402

from pg.freeze.store import freeze, read_records  # noqa: E402
from pg.labels.names import apply_aliases, assign_party_keys, extract_name, normalise  # noqa: E402
from pg.labels.registry import load_labels  # noqa: E402

LABELS_SCHEMA = pa.schema([("record_id", pa.string()), ("file_id", pa.string()), ("party_key", pa.string()),
                           ("category", pa.string()), ("label_source", pa.string()), ("tag", pa.string()),
                           ("hold", pa.string()), ("account_class", pa.string()), ("as_at", pa.string())])


def build(out: Path) -> Path:
    if out.exists():
        shutil.rmtree(out)
    envs = [json.loads((HERE / "proved" / f"{fid}.extraction.json").read_text(encoding="utf-8")) for fid in ("F1", "F2")]
    job = json.loads((HERE / "job.json").read_text(encoding="utf-8"))
    (out / "job.json").parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(HERE / "job.json", out / "job.json")
    store = out / "step6" / "fact_store" / "v1"
    freeze(store, envs, job_id=job["job_id"], trust={"F1": "single", "F2": "single"})
    key = json.loads((HERE / "key.json").read_text(encoding="utf-8"))
    facts = json.loads((HERE / "facts.json").read_text(encoding="utf-8"))
    reg = load_labels()
    aliases = {normalise(f["subject"], reg): normalise(f["value"]["v"], reg) for f in facts if f["kind"] == "alias"}
    bank = read_records(store / "records" / "F1.parquet")
    sales = read_records(store / "records" / "F2.parquet")
    bank_names = {r["record_id"]: apply_aliases(normalise(extract_name(r["description"], reg), reg), aliases) for r in bank}
    sales_names = {r["record_id"]: apply_aliases(normalise(r["customer"], reg), aliases) for r in sales}
    pk = assign_party_keys(set(bank_names.values()) | set(sales_names.values()))
    rows = []
    for r in bank:
        cat = key["categories"][r["record_id"]]
        hold = "yes" if cat == "customer_receipts" and "ADVANCE" in r["description"] else "no"
        rows.append({"record_id": r["record_id"], "file_id": "F1", "party_key": pk[bank_names[r["record_id"]]],
                     "category": cat, "label_source": "answer_key", "tag": "V", "hold": hold,
                     "account_class": "n/a", "as_at": ""})
    for r in sales:
        rows.append({"record_id": r["record_id"], "file_id": "F2", "party_key": pk[sales_names[r["record_id"]]],
                     "category": "n/a", "label_source": "not_labelled", "tag": "V", "hold": "no",
                     "account_class": "n/a", "as_at": ""})
    path = out / "step7" / "labels.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(sorted(rows, key=lambda x: x["record_id"]), schema=LABELS_SCHEMA), path)
    return out


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data" / "engine_fixture"
    print("engine fixture ready:", build(target))
