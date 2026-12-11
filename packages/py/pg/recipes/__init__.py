"""Recipes: a JSON description of a file's layout (04 §6.5). Which column is which field, the sign convention,
the scale, which rows are records / totals / not records, what each total covers, where the balances are.
A recipe never contains a number or a client name.

Writing and confirming recipes is step 3. Until then, recipe pairs (A + B) are written by hand in templates/<name>.json.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

TEMPLATES = Path(__file__).parent / "templates"
KEYS = {"schema", "recipe_id", "version", "format", "doc_type", "format_fingerprint", "regions", "columns", "sign",
        "scale", "date_blocks", "row_classes", "foots", "controls", "voucher_series", "skip", "text",
        "confirmed_by", "tester_checklist_ref", "context", "continuation", "line_patterns", "wide", "control_rows",
        "year", "constants", "pdf"}
# The only numbers a recipe may hold: positions and counts. table_index, pages (a region's place) and
# format_fingerprint.column_count are recipe.v1's own integers; without them a step-5 diagnosis patch on a plan that
# holds one was refused as "holding a number" (J-2026-844864, 2026-12-09: a CSV plan with where.table_index 0).
COUNTS = {"col", "version", "header_lines", "nth", "table_index", "pages", "column_count"}
FORMATS = {"csv", "pdf", "xlsx", "docx"}
REQUIRED = {"schema", "recipe_id", "version", "format", "doc_type", "columns", "sign", "row_classes"}
SIGNS = {"signed_amount", "in_out_columns", "dr_cr_columns"}
SCALES = {"units", "thousands", "millions", "lakhs", "crores"}
CLASSES = {"record", "total", "subtotal", "not_a_record", "informational", "header", "bf_echo"}


def with_extensions(recipe: dict, extensions: dict | None) -> dict:
    """The recipe plus the optional `recipe_extensions` an AI submitted beside it (the MCP contract lock keeps the
    `recipe` input field unchanged, so new layout keys travel next to it). `column_output: {name: false}` sets that
    column's "output"; `column_keys: {name: {settings}}` adds the column settings recipe.v1's columns do not list
    (`line`, `from` + `extract_regex`, a date `format` outside its list), creating a derived column that has no `col`.
    Returns a new dict; the recipe itself is not touched."""
    if not extensions:
        return recipe
    merged = json.loads(json.dumps(recipe))
    for key, value in extensions.items():
        if key == "column_output":
            for name, keep in value.items():
                if name in merged.get("columns", {}):
                    merged["columns"][name]["output"] = keep
        elif key in ("column_keys", "column_settings"):   # column_settings: the 2026-11-30 name of column_keys, still
            columns = merged.setdefault("columns", {})     # accepted (the MCP contract is add-only)
            for name, settings in value.items():
                columns[name] = {**columns.get(name, {}), **json.loads(json.dumps(settings))}
        elif key == "regions" and isinstance(value, list):   # region layout keys recipe.v1 cannot hold (set,
            by_id = {r.get("id"): r for r in merged.get("regions") or [] if isinstance(r, dict)}  # start_regex,
            for ext in value:                                 # columns, kind ...): merged into the region of the same
                if not isinstance(ext, dict):                 # id, or added as a new region
                    continue
                if ext.get("id") in by_id:
                    base = by_id[ext["id"]]
                    if isinstance(ext.get("columns"), dict):
                        # the extension adds column settings to what the region already reads (its own columns, or
                        # the plan's columns when it has none); it never drops them. J-2026-844864 (2026-12-10): a
                        # region extension giving only period_start's quarter format left the region with that one
                        # column, every row read as empty and was skipped, and the plan read 0 records.
                        have = json.loads(json.dumps(base.get("columns") or merged.get("columns") or {}))
                        for name, settings in ext["columns"].items():
                            have[name] = {**have.get(name, {}), **json.loads(json.dumps(settings))}
                        ext = {**ext, "columns": have}
                    base.update(ext)
                else:
                    merged.setdefault("regions", []).append(ext)
        else:
            merged[key] = value
    return merged


def placed_columns(recipe: dict) -> dict:
    """A PDF recipe's columns with their places on the page. `pdf.column_x` gives a field's x range; the field's
    entry in `columns`, when it has one, adds its settings (format, as + currency, carry_down, output) and its own
    `col` gives way to the x range. recipe.v1 has no x place inside `columns`, so a submitted plan could not say
    both where a currency column is and which currency it holds (J-2026-DE66FC, export register EUR / USD / INR).
    Any other recipe is returned as it is."""
    xs = (recipe.get("pdf") or {}).get("column_x") or []
    if recipe.get("format") != "pdf" or not xs:
        return recipe
    columns = dict(recipe.get("columns", {}))
    for c in xs:
        columns[c["field"]] = {**columns.get(c["field"], {}), "col": {"x": [c["x0"], c["x1"]]}}
    return {**recipe, "columns": columns}


def split_extensions(recipe: dict) -> tuple[dict, dict]:
    """The other way round of with_extensions: (the part recipe.v1 describes, the recipe_extensions). A stored plan
    holds both merged; a check against the frozen schema must see only the first (the hand map refused every plan
    that had extensions: "Additional properties are not allowed ('constants', 'continuation', ...)")."""
    from pg.schemas import bundled
    schema = bundled("recipe.v1")
    allowed = set(schema["properties"])
    column_def = schema["$defs"]["column"]["properties"]
    date_formats = set(column_def["format"]["enum"])
    core = {k: json.loads(json.dumps(v)) for k, v in recipe.items() if k in allowed}
    ext = {k: json.loads(json.dumps(v)) for k, v in recipe.items() if k not in allowed}
    columns = core.get("columns") or {}
    for name, col in list(columns.items()):
        if not isinstance(col, dict):
            continue
        if "output" in col:
            ext.setdefault("column_output", {})[name] = col.pop("output")
        if "col" not in col:               # a derived column (`from`): recipe.v1 requires col, so it travels whole
            ext.setdefault("column_keys", {})[name] = columns.pop(name)
            continue
        moved = {k: col.pop(k) for k in list(col) if k not in column_def
                 or (k == "format" and col[k] not in date_formats)}
        if moved:
            ext.setdefault("column_keys", {})[name] = moved
    region_keys = set(schema["$defs"]["region"]["properties"])
    for region in core.get("regions") or []:   # region keys recipe.v1 cannot hold travel in recipe_extensions.regions
        extra = {k: region.pop(k) for k in list(region) if k not in region_keys} if isinstance(region, dict) else {}
        if extra:
            ext.setdefault("regions", []).append({"id": region.get("id"), **extra})
    return core, ext


class RecipeError(ValueError):
    pass


def _numbers(value, path: str = "") -> list[str]:
    """Paths of any numbers in the recipe. Only positions and counts (COUNTS) may be numbers."""
    if isinstance(value, dict):
        return [p for k, v in value.items() if k not in COUNTS for p in _numbers(v, f"{path}/{k}")]
    if isinstance(value, list):
        return [p for i, v in enumerate(value) for p in _numbers(v, f"{path}/{i}")]
    return [path] if isinstance(value, (int, float)) and not isinstance(value, bool) else []


def validate(recipe: dict) -> dict:
    """The recipe, or RecipeError with a plain reason."""
    def fail(reason: str):
        raise RecipeError(reason)

    if not isinstance(recipe, dict):
        fail("a recipe must be a JSON object")
    if unknown := set(recipe) - KEYS:
        fail(f"unknown keys: {sorted(unknown)}")
    recipe = placed_columns(recipe)                      # 04 §6.3: a PDF's places are given as pdf.column_x
    if missing := REQUIRED - set(recipe):
        fail(f"missing keys: {sorted(missing)}")
    if recipe["schema"] != "pg.recipe.v1":
        fail("schema must be 'pg.recipe.v1'")
    if recipe["format"] not in FORMATS:
        fail(f"format must be one of {sorted(FORMATS)}")
    if numbers := _numbers(recipe):
        fail(f"a recipe describes layout only and may not contain numbers: {numbers}")
    if recipe["sign"].get("convention") not in SIGNS:
        fail(f"sign.convention must be one of {sorted(SIGNS)}")
    if recipe.get("scale", {}).get("default", "units") not in SCALES:
        fail(f"scale.default must be one of {sorted(SCALES)}")
    if not recipe["row_classes"] or recipe["row_classes"][-1] != {"class": "record", "when": "default"}:
        fail('the last row class must be {"class": "record", "when": "default"}')
    if bad := [rc.get("class") for rc in recipe["row_classes"] if rc.get("class") not in CLASSES]:
        fail(f"unknown row classes: {bad}")
    columns = [(field, spec) for cols in [recipe["columns"]] + [r["columns"] for r in recipe.get("regions", []) if "columns" in r]
               for field, spec in cols.items()]
    names = {field for field, _ in columns}
    for target in {spec["as"] for _, spec in columns if spec.get("as")}:   # D115: one field in several currency columns
        alts = [spec.get("currency") for _, spec in columns if spec.get("as") == target]
        if target in names or not all(isinstance(c, str) and re.fullmatch(r"[A-Z]{3}", c) for c in alts)                 or len(set(alts)) != len(alts):
            fail(f"currency columns of {target!r}: each needs its own 3-letter currency code, and {target!r} "
                 "may not also be a column")
    for field, spec in columns:
        if "from" in spec:  # a field cut out of another column's text (CSV and Excel)
            if recipe["format"] == "pdf" or spec["from"] not in names or not spec.get("extract_regex"):
                fail(f"column {field!r}: 'from' needs another column of this recipe and an extract_regex "
                     "(CSV and Excel only)")
            continue
        col = spec.get("col")
        by_name = isinstance(col, dict) and "header_regex" in col
        if recipe["format"] == "pdf":
            x = col.get("x") if isinstance(col, dict) else None
            by_x = isinstance(x, list) and len(x) == 2 and all(isinstance(v, str) and re.fullmatch(r"\d+(\.\d+)?", v)
                                                              for v in x)
            if not (by_name or by_x):
                fail(f"column {field!r}: col must be {{'x': ['x0', 'x1']}} (points, as text) or {{'header_regex': ...}}")
        elif not (isinstance(col, int) and col >= 1) and not by_name \
                and not (isinstance(col, str) and re.fullmatch(r"[A-Za-z]{1,3}", col)):   # "D": a sheet's letters
            fail(f"column {field!r}: col must be a position (1, 2, ... or a column letter) or {{'header_regex': ...}}")
    for rx in re.findall(r'"[a-z_]*regex": "((?:[^"\\]|\\.)*)"', json.dumps(recipe)):
        try:
            re.compile(json.loads(f'"{rx}"'))
        except re.error as e:
            fail(f"bad pattern {rx!r}: {e}")
    return recipe


def templates() -> dict[str, tuple[dict, dict]]:
    """Saved recipe pairs: {name: (recipe A, recipe B)}."""
    pairs = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(TEMPLATES.glob("*.json"))}
    return {name: (validate(pair["recipe_a"]), validate(pair["recipe_b"])) for name, pair in pairs.items()}


def find_template(row_texts: list[str], fmt: str = "csv") -> tuple[dict, dict] | None:
    """The saved pair for this format whose header pattern matches one of the file's first rows."""
    family = {"tsv": "csv", "txt": "csv", "xlsm": "xlsx", "xls": "xlsx", "doc": "docx"}.get(fmt, fmt)
    # a plan made for one exact layout before a broad `generic_` one (recipe templates batch 3)
    for _name, (recipe_a, recipe_b) in sorted(templates().items(), key=lambda kv: (kv[0].startswith("generic_"), kv[0])):
        if recipe_a["format"] != family:
            continue
        header = re.compile(recipe_a["format_fingerprint"]["header_regex"])
        if any(header.search(t) for t in row_texts[:60]):
            return recipe_a, recipe_b
    return None
