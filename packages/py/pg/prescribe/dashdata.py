"""The files the dashboard page reads: data.json, provenance.json and spec.json (04 §19.3; CLAUDE.md §9.2 item 89, S7).

    files, problems = make(conn, job, ctx, built)       # {"data.json": bytes, ...}; nothing is written
    write(conn, job, efm_version, files)                # jobs/<job>/dashboard/v<n>/out/<name>, client's key
    files = read(conn, job, efm_version)                # {"data.json": bytes, ...} or None when one is missing
    crosscheck_input(files)                             # the dashboard side of pg.render.crosscheck

Every figure is made by code from the locked model (`dashspec.figure`); no AI text is read here. Provenance joins each
figure's source-reference file (step 8, next to the model) to the file name and the place of every record. A figure
read from records whose places cannot be found is a problem: the caller does not pass. The shapes are drafts
(`build/notes/dashboard-page-shapes-ours-2026-11-24.md`); `schemas/api/dashboard.data.v1.json` does not exist yet.
"""

from __future__ import annotations

import json
from typing import Any, Callable, Mapping

from pg.prescribe.dashspec import figure, page_figures

FILES = ("data.json", "provenance.json", "spec.json")
RENDER_KINDS = {"data.json": "dashboard_json", "provenance.json": "provenance_json", "spec.json": "dashboard_spec"}
INTERNAL = ("build_problems", "not_built", "places")  # team notes and file ids in the built page; never served
CHECKED_TWICE = "Worked out twice from the locked records, by two separate calculations that gave the same figure."
ASSUMED = "An assumption: it is not proved by the files."
NOT_THERE = "Not measurable from these files."
PRINTED_HERE = "Printed in your file exactly as shown here."
READ_AGAIN = "Read again by code at this place in your file before the recommendation was shown."


def out_prefix(job_id: str, efm_version: int) -> str:
    return f"jobs/{job_id}/dashboard/v{efm_version}/out"


def file_key(job_id: str, efm_version: int, name: str) -> str:
    return f"{out_prefix(job_id, efm_version)}/{name}"


def canonical(body: Any) -> bytes:
    return json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def data_json(ctx, built: Mapping[str, Any]) -> dict:
    """Every figure of the locked model, plus the not-measurable ones the page names, in one flat list."""
    cur = built.get("currency")
    metrics = {f"{mid}@{per}": figure(ctx, mid, per, cur) for mid, per in ctx.figs.by_ref}
    for f in page_figures(built):
        if f.get("id") and f.get("period") and f.get("amount") is None:
            metrics.setdefault(f"{f['id']}@{f['period']}", figure(ctx, f["id"], f["period"], cur))
    from pg.prescribe import chartdata

    # table cells the page prints: worked out again from the locked model's table, never copied from the page
    cells = chartdata.cells_of(ctx.figs, cur)
    for f in page_figures(built):
        ref = f"{f.get('id')}@{f.get('period')}"
        if ref in cells:
            metrics.setdefault(ref, cells[ref].figure)
    return {"efm_sha256": built["efm_sha256"], "metrics": [metrics[k] for k in sorted(metrics)]}


def spec_json(built: Mapping[str, Any]) -> dict:
    return {k: v for k, v in built.items() if k not in INTERNAL}


def provenance_json(ctx, figures: list[dict], defs: Mapping[str, Mapping[str, Any]], engines_equal: bool,
                    places_of: Callable[[dict], list[dict]], cells: Mapping[str, Any] | None = None
                    ) -> tuple[dict, list[str]]:
    """`places_of(metric row)` gives the places of the records a figure was read from; `places_of(row, where)` those
    of a table cell, a part of its year's records (chartdata.Cell)."""
    entries: dict[str, dict] = {}
    problems: list[str] = []
    for f in figures:
        ref = f["prov"]
        row = ctx.figs.by_ref.get((f["id"], f["period"])) or {}
        d = defs.get(f["id"]) or defs.get(str(f["id"]).split("[", 1)[0]) or {}
        definition = " ".join(str(d.get(k) or "").strip() for k in ("definition", "includes", "excludes")).strip()
        definition = definition or str(d.get("label") or f["id"])
        if row.get("depends_on"):
            definition += " Worked out from: " + ", ".join(map(str, row["depends_on"])) + "."
        cell = (cells or {}).get(f"{f['id']}@{f['period']}") if not row else None
        if cell is not None:
            parts = [defs.get(m) or {} for m in cell.metrics]
            definition = "One cell of a locked table. " + " ".join(str(d.get("definition") or "").strip() for d in parts)
        records: list[dict] = []
        check = NOT_THERE if f["status"] == "not_measurable" else ASSUMED if f["tag"] == "A" else CHECKED_TWICE
        if check == CHECKED_TWICE and not engines_equal:
            problems.append(f"{ref}: no record that the two calculations agree")
        want = int((row.get("provenance") or {}).get("record_count") or 0)
        if want and f["status"] != "not_measurable":
            try:
                records = places_of(row)
                if len(records) != want:
                    problems.append(f"{ref}: {len(records)} places found for {want} records")
            except (OSError, KeyError, ValueError) as exc:
                problems.append(f"{ref}: its places in the files could not be read ({type(exc).__name__})")
        if cell is not None:
            try:
                for m in cell.metrics:
                    records += places_of(ctx.figs.by_ref[(m, cell.year)], cell.where)
                if not records:
                    problems.append(f"{ref}: no place found for its records")
            except (OSError, KeyError, ValueError) as exc:
                problems.append(f"{ref}: its places in the files could not be read ({type(exc).__name__})")
        entries[ref] = {"definition": definition, "records": records, "check": check}
    return {"entries": entries}, problems


def place_entries(places: Mapping[str, Mapping[str, Any]], name_of: Callable[[str], str]) -> tuple[dict, list[str]]:
    """provenance.json entries for the Solution panel's file-place proof items (plan 2026-11-27 gap 3.5, owner's
    choice (a)): the original file's name, the place, the printed characters code read there (recommend.confirm)."""
    entries: dict[str, dict] = {}
    problems: list[str] = []
    for prov, pl in sorted(places.items()):
        link = dict(pl.get("link") or {})
        try:
            name = name_of(str(link.get("file_id")))
        except (KeyError, OSError, ValueError) as exc:
            problems.append(f"{prov}: the file of a proof item could not be named ({type(exc).__name__})")
            continue
        place = {k: str(v) for k, v in link.items() if k != "file_id"}
        if pl.get("printed"):
            place["printed"] = str(pl["printed"])
        entries[prov] = {"definition": PRINTED_HERE, "records": [{"file": name, **place}], "check": READ_AGAIN}
    return entries, problems


def _registry_defs() -> dict[str, dict]:
    from pg.render import crosscheck

    return {**crosscheck.registry_rows(), **crosscheck.registry_defs()}


class _Places:
    """The places of one figure's records: its stored source-reference file, each entry with its own locator or, for
    an entry that only names its record, the frozen record's. File names come from the original's fingerprint."""

    def __init__(self, conn, job: Mapping[str, Any]):
        self.conn, self.job = conn, job
        row = conn.execute("""SELECT e.r2_key, e.client_id::text, e.engines_equal FROM jobs j
                              JOIN efm_versions e ON e.id = j.current_efm_id WHERE j.id = %s""",
                           (job["id"],)).fetchone()
        self.model_key, self.client_id, self.engines_equal = row[0], row[1], bool(row[2])
        self._names: dict[str, str] | None = None
        self._frozen: dict[str, dict] | None = None
        self._about: dict[str, dict] | None = None

    def name(self, sha: str) -> str:
        from pg.crypto.files import read_name

        if self._names is None:
            self._names = {bytes(s).hex(): read_name(self.conn, self.client_id, fid, enc)
                           for fid, s, enc in self.conn.execute(
                               "SELECT id::text, sha256, original_name_enc FROM files WHERE job_id = %s",
                               (self.job["id"],)).fetchall()}
        return self._names[sha]

    def name_of_file(self, file_id: str) -> str:
        """The original name of one of this job's files, by its id (KeyError when it is not this job's)."""
        from pg.crypto.files import read_name

        row = self.conn.execute("SELECT original_name_enc FROM files WHERE id::text = %s AND job_id = %s",
                                (file_id, self.job["id"])).fetchone()
        if row is None:
            raise KeyError(file_id)
        return read_name(self.conn, self.client_id, file_id, row[0])

    def frozen(self, record_id: str) -> dict:
        if self._frozen is None:
            from pg.efm.verify import job_dir_of
            from pg.render.load import _frozen

            self._frozen = {p["record_id"]: p["locator"] for p in _frozen(job_dir_of(self.conn, self.job["id"]))[0]}
        return self._frozen[record_id]

    def about(self, record_id: str) -> dict:
        """A frozen record's month (its locked date) and party (its locked label)."""
        if self._about is None:
            import pyarrow.parquet as pq

            from pg.compute.inputs import latest_fact_store
            from pg.core import canonical
            from pg.core.periods import month_id
            from pg.efm.verify import job_dir_of
            from pg.freeze.store import read_records

            job_dir = job_dir_of(self.conn, self.job["id"])
            store = latest_fact_store(job_dir)
            labels = pq.read_table(job_dir / "step7" / "labels.parquet",
                                   columns=["record_id", "party_key", "category"]).to_pylist()
            party = {r["record_id"]: r["party_key"] for r in labels}
            category = {r["record_id"]: r["category"] for r in labels}
            self._about = {}
            for f in canonical.read(store / "manifest.json")["files"]:
                for r in read_records(store / "records" / f"{f['file_id']}.parquet"):
                    d = r.get("date")
                    self._about[r["record_id"]] = {"month": month_id(d) if d else None,
                                                   "party": party.get(r["record_id"]),
                                                   "category": category.get(r["record_id"])}
        return self._about[record_id]

    def _part(self, record_id: str, where: Mapping[str, Any]) -> bool:
        if "record" in where:
            return record_id == where["record"]
        a = self.about(record_id)
        if "month" in where:
            if a["month"] is None:
                raise ValueError("a record with no date cannot be placed in a month")
            return a["month"] == where["month"]
        if "party" in where:
            return a["party"] == where["party"]
        if "category" in where:                          # a sources-and-uses group (chartdata._sources_uses)
            return a["category"] == where["category"]
        return a["party"] not in where["not_parties"]

    def __call__(self, metric: Mapping[str, Any], where: Mapping[str, Any] | None = None) -> list[dict]:
        from pg.analysis.input_gate import contract
        from pg.analysis.input_gate.evidence import _read

        raw, error = _read(contract.provenance_key(self.model_key, metric["provenance"]["locators_ref"]),
                           self.conn, self.client_id)
        if raw is None:
            raise FileNotFoundError(error)
        out = []
        for e in json.loads(raw):
            if where is not None and not self._part(e["record_id"], where):
                continue
            loc = e.get("locator") or self.frozen(e["record_id"])
            # every value as text: CLAUDE.md §9.2 item 97 allows integers only on structural keys
            place = {k: str(v) for k, v in loc.items() if k not in ("file_id", "kind") and isinstance(v, (str, int))}
            out.append({"file": self.name(e["file_sha256"]), **place})
        return out


def make(conn, job: Mapping[str, Any], ctx, built: Mapping[str, Any]) -> tuple[dict[str, bytes], list[str]]:
    from pg.prescribe import chartdata

    places = _Places(conn, job)
    data = data_json(ctx, built)
    prov, problems = provenance_json(ctx, data["metrics"], _registry_defs(), places.engines_equal, places,
                                     chartdata.cells_of(ctx.figs, built.get("currency")))
    extra, more = place_entries(built.get("places") or {}, places.name_of_file)
    prov["entries"].update(extra)
    problems += more
    known = {f"{f['id']}@{f['period']}": f for f in data["metrics"]}
    for f in page_figures(built):
        twin = known.get(f"{f.get('id')}@{f.get('period')}")
        if twin is None or (twin["amount"], twin["display"]) != (f.get("amount"), f.get("display")):
            problems.append(f"{f.get('id')}@{f.get('period')}: the page's figure is not the one in data.json")
    return {"data.json": canonical(data), "provenance.json": canonical(prov),
            "spec.json": canonical(spec_json(built))}, problems


def write(conn, job: Mapping[str, Any], efm_version: int, files: Mapping[str, bytes]) -> None:
    """Stored encrypted with the client's key (provenance.json holds file names)."""
    from pg.crypto.envelope import encrypt_object
    from pg.crypto.keys import client_dek
    from pg.storage import put_bytes

    dek, key_version = client_dek(conn, job["client_id"])
    for name, data in files.items():
        key = file_key(job["id"], efm_version, name)
        put_bytes(key, encrypt_object(dek, data, key_version=key_version, bind=key))


def read(conn, job: Mapping[str, Any], efm_version: int) -> dict[str, bytes] | None:
    from pg.crypto.envelope import decrypt_object
    from pg.crypto.keys import client_dek
    from pg.storage import get_bytes

    out: dict[str, bytes] = {}
    try:
        for name in FILES:
            key = file_key(job["id"], efm_version, name)
            blob = get_bytes(key)
            out[name] = decrypt_object(client_dek(conn, job["client_id"], create=False)[0], blob, bind=key)
    except FileNotFoundError:
        return None
    return out


def crosscheck_input(files: Mapping[str, bytes]) -> dict:
    """The dashboard side of the step-13 checks, from the stored bytes."""
    data, spec = json.loads(files["data.json"]), json.loads(files["spec.json"])
    return {"figures": {f"{f['id']}@{f['period']}": f for f in data["metrics"]},
            "manifest": {"efm_sha256": data.get("efm_sha256")}, "spec": {"efm_sha256": spec.get("efm_sha256")},
            "provenance": json.loads(files["provenance.json"]), "page": spec, "data": data}
