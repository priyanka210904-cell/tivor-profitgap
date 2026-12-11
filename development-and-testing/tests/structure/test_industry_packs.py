"""Industry-pack registry lint (09 §10.4 item 1, §10.5 DTP-01 to DTP-09) and the pack-choice and missing-record rules
(09 §4.5; 11 §5.3 MR-02). Pure file checks: no database, no network. DTP-09 runs the design-spec validator with node
when node is on the path."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
REG = ROOT / "registry"
PACK_FILES = sorted((REG / "industries").glob("*.yaml"))
PACK_IDS = [p.stem for p in PACK_FILES]
EXPECTED = {"agro_exports", "textiles", "manufacturing", "wholesale", "restaurants", "retail_ecom", "hospitality",
            "healthcare", "services", "construction", "logistics", "saas", "generic"}
LAYOUTS = {"classic", "cockpit", "split", "story", "board"}
PRIORITIES = {"required", "strongly_recommended", "optional"}


def _yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


PACKS = {p.stem: _yaml(p) for p in PACK_FILES}
MODULES = _yaml(REG / "modules.yaml")
MOD_BY_ID = {m["id"]: m for m in MODULES["modules"]}
METRICS = _yaml(REG / "metrics.yaml")


def _metric_ids() -> set[str]:
    ids = {m["id"] for m in METRICS.get("metrics") or []}
    ids |= {m["id"] for m in METRICS.get("draft_metrics") or [] if isinstance(m, dict)}
    ids |= {m["id"] for m in METRICS.get("metrics_needed") or [] if isinstance(m, dict)}
    ids |= set((METRICS.get("aliases") or {}).keys())
    ids |= {m["id"] for m in MODULES.get("metrics_needed") or [] if isinstance(m, dict) and m.get("id")}
    return ids


def _renderer_types() -> set[str]:
    src = (ROOT / "apps" / "dashboard" / "src" / "modules" / "index.ts").read_text(encoding="utf-8")
    body = src.split("export const RENDERERS", 1)[1].split("};", 1)[0].split("{", 1)[1]
    names = set()
    for part in body.split(","):
        m = re.match(r"\s*([a-z_]+)\s*(?::|$)", part)
        if m:
            names.add(m.group(1))
    return names


# ---- DTP-01 files parse and follow conventions ------------------------------------------------------------------

def test_dtp01_thirteen_packs_parse_with_header():
    assert set(PACK_IDS) == EXPECTED
    for pid, p in PACKS.items():
        assert p.get("schema_version"), pid
        assert p.get("status") in ("draft", "approved"), pid
        assert p.get("id") == pid, f"{pid}: id must equal the file name"


def test_dtp01_no_floats_anywhere():
    def walk(o, where):
        if isinstance(o, float):
            pytest.fail(f"{where}: a float; decimals are quoted strings")
        if isinstance(o, dict):
            for k, v in o.items():
                walk(v, f"{where}.{k}")
        elif isinstance(o, list):
            for i, v in enumerate(o):
                walk(v, f"{where}[{i}]")
    for pid, p in PACKS.items():
        walk(p, pid)
    walk(MODULES, "modules.yaml")


# ---- DTP-02 types match the renderers ---------------------------------------------------------------------------

def test_dtp02_types_equal_renderers_and_each_is_used():
    types = {t["id"] for t in MODULES["types"]}
    assert types == _renderer_types()
    used = {m.get("type") for m in MODULES["modules"]} | {t["id"] for t in MODULES["types"] if t.get("frame_only")}
    assert types <= used, f"types no module uses: {sorted(types - used)}"


# ---- DTP-03 module entries --------------------------------------------------------------------------------------

def test_dtp03_modules_well_formed():
    ids = [m["id"] for m in MODULES["modules"]]
    assert len(ids) == len(set(ids)), "duplicate module ids"
    for m in MODULES["modules"]:
        prefix = m["id"].split(".", 1)[0]
        want = prefix in EXPECTED if m.get("tier") == "pack" else prefix == m.get("tier")
        assert want, f"{m['id']}: id must start with its tier (a pack module with its pack id)"
        packs = m.get("packs")
        assert packs == "all" or (isinstance(packs, list) and set(packs) <= EXPECTED), m["id"]
        if m.get("composable"):
            assert m.get("empty") and m.get("width_default"), f"{m['id']}: composable needs empty and width_default"


# ---- DTP-04 every metric a pack or module draws is known --------------------------------------------------------

def test_dtp04_metrics_known():
    known = _metric_ids()
    missing = set()
    for pid, p in PACKS.items():
        for k in p.get("kpis") or []:
            if k["metric"] not in known:
                missing.add(f"{pid}: kpi {k['metric']}")
        for b in p.get("benchmarks") or []:
            if b["metric"] not in known:
                missing.add(f"{pid}: benchmark {b['metric']}")
    for m in MODULES["modules"]:
        refs = (m.get("draws") or {}).get("metrics") or []
        for ref in [refs] if isinstance(refs, str) else refs:
            if ref.startswith(("pack:", "param:")) or " " in ref:   # bound per pack or per job, or a note       # bound per pack: the pack's KPIs or a pool entry's params
                continue
            base = ref.split("[", 1)[0]
            if ref not in known and base not in known and f"{base}[*]" not in known:
                missing.add(f"{m['id']}: {ref}")
    assert not missing, sorted(missing)


# ---- DTP-05 words -----------------------------------------------------------------------------------------------

def _banned() -> tuple[str, ...]:
    """BANNED_WORDS of pg.prescribe.radar (05 §3.2), read from the source so the test needs no database driver."""
    import ast
    tree = ast.parse((ROOT / "packages" / "py" / "pg" / "prescribe" / "radar.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "BANNED_WORDS" for t in node.targets):
            return tuple(ast.literal_eval(node.value))
    raise AssertionError("BANNED_WORDS not found")


# Found by this test on 2026-12-01 in owner-approved text; listed for the owner to reword (C7 #31). Any other entry
# fails, and an entry here that no longer occurs fails too, so the list only shrinks.
DTP05_KNOWN: set[str] = set()      # the four found on 2026-12-01 were reworded the same day


def test_dtp05_no_digits_or_banned_words():
    banned = _banned()
    bad = []

    def check(where: str, text):
        if not isinstance(text, str):
            return
        low = f" {text.lower()} "
        if re.search(r"\d", text):
            bad.append(f"{where}: digit")
        for w in banned:
            if re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", low):
                bad.append(f"{where}: banned word {w!r}")
    for m in MODULES["modules"]:
        check(f"{m['id']}.title_default", m.get("title_default"))
        check(f"{m['id']}.description", m.get("description"))
    for pid, p in PACKS.items():
        for k in p.get("kpis") or []:
            check(f"{pid}.kpi.{k['metric']}.label", k.get("label"))
        for key, val in (p.get("vocabulary") or {}).items():
            check(f"{pid}.vocabulary.{key}", val)
    assert set(bad) == DTP05_KNOWN, {"new": sorted(set(bad) - DTP05_KNOWN), "fixed": sorted(DTP05_KNOWN - set(bad))}


# ---- DTP-06 pack pools ------------------------------------------------------------------------------------------

def test_dtp06_pools_use_allowed_modules_of_the_right_type():
    bad = []
    for pid, p in PACKS.items():
        hero_mods = set((p["look"].get("hero") or {}).get("modules") or [])
        for e in p.get("module_pool") or []:
            mod = MOD_BY_ID.get(e["module"])
            if mod is None:
                bad.append(f"{pid}: {e['module']} not registered")
                continue
            if mod["packs"] != "all" and pid not in mod["packs"]:
                bad.append(f"{pid}: {e['module']} not allowed for this pack")
            if e.get("type") and e["type"] != mod.get("type"):
                bad.append(f"{pid}: {e['section']} is {e['type']}, module is {mod.get('type')}")
            if e.get("hero") and e["module"] not in hero_mods:
                bad.append(f"{pid}: {e['section']} marked hero but not in look.hero.modules")
        for mid in p.get("also_allowed") or []:
            if mid not in MOD_BY_ID:
                bad.append(f"{pid}: also_allowed {mid} not registered")
    assert not bad, bad


# ---- DTP-07 uniqueness (09 §4.8) --------------------------------------------------------------------------------

def test_dtp07_each_pack_looks_different():
    seen: dict[str, dict] = {"hero": {}, "pattern": {}, "glyph": {}, "layout_hero": {}}
    dupes = []
    for pid, p in PACKS.items():
        look = p["look"]
        assert look["layout"] in LAYOUTS, pid
        keys = {"hero": look["hero"]["type"], "pattern": look["motif"]["pattern"], "glyph": look["motif"]["glyph"],
                "layout_hero": (look["layout"], look["hero"]["type"])}
        for kind, val in keys.items():
            if kind == "pattern" and val in (None, "none"):
                continue
            if val in seen[kind]:
                dupes.append(f"{kind} {val}: {seen[kind][val]} and {pid}")
            seen[kind][val] = pid
    assert not dupes, dupes


def test_dtp07_kpi_sets_overlap_at_most_three():
    sets = {pid: {k["metric"] for k in p.get("kpis") or []} for pid, p in PACKS.items()}
    over = [(a, b, len(sets[a] & sets[b])) for i, a in enumerate(PACK_IDS) for b in PACK_IDS[i + 1:]
            if len(sets[a] & sets[b]) > 3]
    assert not over, over


def test_dtp07_four_to_six_kpis():
    for pid, p in PACKS.items():
        assert 4 <= len(p.get("kpis") or []) <= 6, pid


# ---- DTP-08 cross-references ------------------------------------------------------------------------------------

def test_dtp08_records_benchmarks_and_rules():
    rule_ids = {r["id"] for r in _yaml(REG / "radar_rules.yaml").get("rules") or []}
    selftests = {t for m in MODULES["modules"] for t in m.get("selftest") or []} | \
                {t for t in MODULES.get("types") or [] for t in t.get("selftest") or []}
    bad = []
    for pid, p in PACKS.items():
        ids = [r["record_id"] for r in p.get("records_needed") or []]
        if len(ids) != len(set(ids)):
            bad.append(f"{pid}: duplicate record ids")
        for r in p.get("records_needed") or []:
            if r.get("priority") not in PRIORITIES:
                bad.append(f"{pid}: {r['record_id']} priority {r.get('priority')!r}")
            if not r.get("two_versions"):
                bad.append(f"{pid}: {r['record_id']} names no version")
        kpis = {k["metric"] for k in p.get("kpis") or []}
        for b in p.get("benchmarks") or []:
            if not str(b.get("source") or "").startswith("http"):
                bad.append(f"{pid}: benchmark {b['metric']} cites no URL")
            if b["metric"] not in kpis:
                bad.append(f"{pid}: benchmark {b['metric']} is not one of its key numbers")
        radar = p.get("radar") or {}
        for row in (radar.get("research_rows") or []) if isinstance(radar, dict) else []:
            rid = row.get("related_rule")
            if rid and rid not in rule_ids:
                bad.append(f"{pid}: related_rule {rid} not in radar_rules.yaml")
    assert not bad, bad
    assert selftests, "no self-test ids registered"


# ---- DTP-09 pack <-> design spec --------------------------------------------------------------------------------

DESIGN = ROOT / "development-and-testing" / "design" / "dashboards"


@pytest.mark.parametrize("pid", sorted(EXPECTED))
def test_dtp09_pack_matches_design_spec(pid):
    spec = (DESIGN / "specs" / f"{pid}.js").read_text(encoding="utf-8")
    p = PACKS[pid]
    assert p["label"] in spec, f"{pid}: label not in the design spec"
    assert p["look"]["layout"] in spec, f"{pid}: layout not in the design spec"
    assert p["sample_client"]["name"] in spec, f"{pid}: sample client not in the design spec"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not on the path")
def test_dtp09_design_validator_passes():
    run = subprocess.run(["node", "tools/validate.js"], cwd=DESIGN, capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stdout[-2000:] + run.stderr[-2000:]


# ---- 09 §4.5 the suggested dashboard style ----------------------------------------------------------------------

def _spec_module():
    import sys
    sys.path.insert(0, str(ROOT / "packages" / "py"))
    from pg.prescribe import dashboard_spec
    return dashboard_spec


@pytest.mark.parametrize("group,note,want", [
    ("Consumer", "spice exports", "agro_exports"),
    ("Consumer", "restaurant and bakery", "restaurants"),
    ("Technology, Media & Telecom", "B2B software subscription", "saas"),
    ("Travel, Logistics & Infrastructure", "trucking and freight", "logistics"),
    ("Insurance", "", "generic"),                       # no keyword: generic
    ("Consumer", "", "generic"),                        # several packs, no keyword: generic
    ("Consumer", "software", "generic"),                # keyword of a pack outside the group: not suggested
    ("agro_exports", None, "agro_exports"),             # a group given as a pack id
])
def test_suggest_pack(group, note, want):
    assert _spec_module().suggest_pack(group, note) == want


def test_every_form_industry_maps_to_a_group_key():
    copy = (ROOT / "apps" / "web" / "src" / "copy.en.ts").read_text(encoding="utf-8")
    block = copy.split("industries: [", 1)[1].split("]", 1)[0]
    labels = re.findall(r'"([^"]+)"', block)
    ds = _spec_module()
    keys = {g for p in PACKS.values() for g in (p.get("selection") or {}).get("suggest_for_groups") or []}
    assert len(labels) == 10
    for label in labels:
        assert ds.group_key(label) in keys, label


def test_dashboard_styles_lists_all_thirteen_generic_last():
    styles = _spec_module().dashboard_styles()
    assert {s["id"] for s in styles} == EXPECTED and styles[-1]["id"] == "generic"


# ---- 11 §5.3 MR-02 missing required records ---------------------------------------------------------------------

def _records():
    import sys
    sys.path.insert(0, str(ROOT / "packages" / "py"))
    from pg.intake import records
    return records


def test_mr02_asks_for_required_records_not_sent():
    rec = _records()
    pack = {"records_needed": [
        {"record_id": "bank", "label": "Bank statements", "doc_types": ["bank_statement"], "priority": "required",
         "two_versions": ["PDF", "Excel"]},
        {"record_id": "pl_bs", "label": "Profit and loss and balance sheet", "priority": "required",
         "doc_types": ["profit_and_loss", "balance_sheet"], "two_versions": ["PDF", "Excel"]},
        {"record_id": "pos", "label": "POS summary", "doc_types": [], "priority": "required", "two_versions": ["CSV"]},
        {"record_id": "pay", "label": "Payroll", "doc_types": ["payroll_register"], "priority": "optional",
         "two_versions": ["CSV"]}]}
    assert [r["record_id"] for r in rec.missing_required(pack, {"bank_book"})] == ["pl_bs"]
    assert rec.missing_required(pack, {"bank_statement", "financial_statements"}) == []
    got = rec.missing_required(pack, {"bank_statement", "profit_and_loss"})
    assert got[0]["missing"] == ["balance_sheet"]
    assert "(PDF and Excel)" in rec.ask_text(got[0])
    assert not re.search(r"\d", rec.ask_text(got[0]))


def test_mr02_every_pack_has_required_records_it_can_ask_for():
    rec = _records()
    for pid, p in PACKS.items():
        assert rec.missing_required(p, set()), f"{pid}: no required record with a known doc type"
