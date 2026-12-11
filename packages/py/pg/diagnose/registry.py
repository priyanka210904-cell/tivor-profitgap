"""Registry loader (registry/*.yaml). Read-only; content is domain knowledge approved by the owner (04 §12.4)."""
import functools
import os

import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
REG = os.path.join(ROOT, "registry")              # areas.yaml, analysis_questions.yaml, checks.yaml (moved from registry/diagnose/, 2026-12-02)
METRICS = os.path.join(ROOT, "registry", "metrics.yaml")   # the one metric registry (owner, 2026-12-02)


def _load(name):
    with open(os.path.join(REG, name), encoding="utf-8") as f:
        return yaml.safe_load(f)


@functools.lru_cache(maxsize=None)
def metrics_doc():
    """registry/metrics.yaml: the project's one metric registry. Until 2026-12-02 Diagnose kept its own copy
    (registry/diagnose/metrics.yaml), whose formulas had drifted; its metrics were ported there or listed as blocked."""
    with open(METRICS, encoding="utf-8") as f:
        return yaml.safe_load(f)


@functools.lru_cache(maxsize=None)
def metrics():
    """id -> definition. Keyed metrics (category_out) stay one entry with `keys`."""
    return {m["id"]: m for m in metrics_doc()["metrics"]}


@functools.lru_cache(maxsize=None)
def metric_ids():
    """Every addressable metric id, keyed ones expanded: category_out[rent] etc."""
    out = []
    for m in metrics_doc()["metrics"]:
        if m.get("keyed"):
            out += [f"{m['id']}[{k}]" for k in m["keys"]]
        else:
            out.append(m["id"])
    return tuple(out)


def split_key(mid):
    if "[" in mid and mid.endswith("]"):
        base, key = mid[:-1].split("[", 1)
        return base, key
    return mid, None


def metric_def(mid):
    base, key = split_key(mid)
    m = metrics().get(base)
    if m is None:
        return None
    if key is not None and (not m.get("keyed") or key not in m["keys"]):
        return None
    if key is None and m.get("keyed"):
        return None
    return m


def display_name(mid):
    base, key = split_key(mid)
    m = metrics()[base]
    if key:
        return m.get("display_name_by_key", {}).get(key, f"{m['display_name']}: {key}")
    return m["display_name"]


@functools.lru_cache(maxsize=None)
def areas():
    return {a["id"]: a for a in _load("areas.yaml")["areas"]}


@functools.lru_cache(maxsize=None)
def analysis_questions():
    return {q["id"]: q for q in _load("analysis_questions.yaml")["questions"]}


def mandatory_question_ids():
    return [q["id"] for q in analysis_questions().values() if q.get("mandatory")]


@functools.lru_cache(maxsize=None)
def checks():
    return _load("checks.yaml")


@functools.lru_cache(maxsize=None)
def industry_pack(pack_id):
    path = os.path.join(ROOT, "registry", "industries", f"{pack_id}.yaml")       # approved copy (owner, 2026-11-27)
    if not os.path.exists(path):
        path = os.path.join(ROOT, "build", "registry-drafts", "industries", f"{pack_id}.yaml")
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def benchmarks(pack_id):
    """Registered benchmark ids for a pack: bm_<pack>_<metric>."""
    out = {}
    for b in industry_pack(pack_id).get("benchmarks", []) or []:
        out[f"bm_{pack_id}_{b['metric']}"] = b
    return out
