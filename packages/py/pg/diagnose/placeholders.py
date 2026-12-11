"""Placeholder grammar (04 §14.2), the numeral scan (04 §14.3) and rendering through pg.core.format (04 §14.5).

Numbers reach an output only through placeholders. AI text is scanned after placeholders and the allowed phrases are
removed: any digit or number word left is a refusal (`typed_number`).
"""
import hashlib
import re

from . import registry
from .core.format import DEFAULT_FMT, FORMATS, fmt

PH_RE = re.compile(r"\{\{([a-z]+):([^{}]*)\}\}")
KINDS_DIAGNOSE = {"m", "t", "x", "p", "f", "src", "block"}

# A catalogue question named as a test ("test with aq:aq_m2_10"): the brief asks hypotheses for their tests by
# metric id or catalogue question, and those ids carry digits. Only ids in registry/analysis_questions.yaml are taken
# out before the scan; any other `aq:` text stays and is scanned (seed run J-2026-RIL001, 2026-11-27).
_AQ_REF = re.compile(r"\baq:([a-z][a-z0-9_]{0,60})\b")


def find(text):
    return [(m.group(1), m.group(2), m.group(0)) for m in PH_RE.finditer(text or "")]


def numeral_scan(text):
    """Return the typed numbers left in AI text (empty list = clean): the one numeral scan of 04 §14.3
    (pg.render.numeral_scan), so steps 2, 9 and 10 refuse exactly what step 12 refuses (D153; until 2026-12-01 this
    module kept a list of its own that let "paid twice" and "billed twice" through). A broken placeholder is refused
    too: it would reach the reader as code."""
    from pg.render.numeral_scan import scan, tokens

    if not text:
        return []
    text = _AQ_REF.sub(lambda m: " " if m.group(1) in registry.analysis_questions() else m.group(0), text)
    hits = tokens(scan(text))
    if "{" in PH_RE.sub(" ", text) or "}" in PH_RE.sub(" ", text):
        hits.append("broken placeholder")
    return hits


def figure_ids(text):
    """Figure ids named by m:/t:/x: placeholders, as m:<id>@<period> (format options dropped)."""
    out = []
    for kind, body, _ in find(text):
        if kind in ("m", "t", "x"):
            out.append(f"{kind}:{body.split('|', 1)[0]}")
    return out


def check(text, model, allowed=KINDS_DIAGNOSE, parties=None):
    """Return a list of problems with a template: unknown placeholder kinds, unresolvable figures, typed numbers."""
    probs = []
    for kind, body, raw in find(text):
        if kind not in allowed:
            probs.append(f"placeholder kind {kind!r} is not allowed here: {raw}")
            continue
        if kind in ("m", "t", "x"):
            fid, _, opts = body.partition("|")
            k, obj = model.resolve(f"{kind}:{fid}")
            if k is None:
                probs.append(f"unknown figure {raw}: {obj}")
            if opts:
                for o in opts.split("|"):
                    key, _, val = o.partition("=")
                    if key == "fmt" and val not in FORMATS:
                        probs.append(f"unknown format {val!r} in {raw}")
                    elif key not in ("fmt", "alt"):
                        probs.append(f"unknown option {key!r} in {raw}")
        if kind == "p" and parties is not None and body not in parties:
            probs.append(f"unknown party {raw}")
    nums = numeral_scan(text)
    if nums:
        probs.append("typed number(s) outside placeholders: " + ", ".join(sorted(set(nums))))
    return probs


TWO_LETTER_TRIES = 2048          # then three letters: a job with more parties than two letters can name still fits


def pseudonym(party_key, taken=()):
    """Letters-only pseudonym for AI tasks (CLAUDE.md §9.2 item 77): 'Payee <two letters>', unique in the job (D155,
    owner decision 2026-11-21 option (a)). The first choice comes from the key's hash, as it always did; an alias in
    `taken` (held by another party of the job) is stepped past by hashing the key with a counter, the same way every
    time, and after TWO_LETTER_TRIES with three letters."""
    taken = set(taken)
    for i in range(2 * TWO_LETTER_TRIES):
        h = int(hashlib.sha256((party_key if i == 0 else f"{party_key}#{i}").encode()).hexdigest(), 16)
        letters = 2 if i < TWO_LETTER_TRIES else 3
        alias = "Payee " + "".join(chr(65 + (h // 26 ** n) % 26) for n in range(letters))
        if alias not in taken:
            return alias
    raise ValueError("no free alias for this party")


def unique_aliases(party_keys, taken=()):
    """One alias per party key, none in `taken` and no two the same, given in party-key order (so the same keys always
    get the same aliases, whatever order they come in)."""
    held, out = set(taken), {}
    for k in sorted(set(party_keys)):
        out[k] = pseudonym(k, held)
        held.add(out[k])
    return out


def render_metric(m, opts=None, with_period=True, period_label=None, currency="USD", defs=None):
    """`defs`: where the display settings come from (metric id -> definition dict). Default: the Diagnose registry.
    The platform passes the product registry's (registry/metrics.yaml; owner decision 4 of 2026-12-01)."""
    if m is None:
        return "[unknown figure]"
    t = m["type"]
    f = (opts or {}).get("fmt") or DEFAULT_FMT.get(t, "money")
    d = (defs or registry.metric_def)(m["id"]) or {}  # an id the registry in use does not list: defaults
    unit = d.get("unit") or ("cover" if m["id"] == "avg_check" else ("hour" if m["id"] == "sales_per_labor_hour" else None))
    if m["value"] is None:
        s = "not measurable"
    else:
        s = fmt(m["value"], f, precision=int(d.get("display_precision", 1)), sign=bool(d.get("display_sign", False)), unit=unit,
                currency=currency)
    if with_period and period_label:
        s += f" ({period_label})"
    return s


def render(text, model, parties=None, mode="client", aliases=None, defs=None):
    """Fill placeholders. mode=client prints real party names; mode=ai prints pseudonyms: the job's stored alias
    (`aliases`, party_key -> alias, from the pseudonyms table step 7 wrote; D155) where one is given."""
    parties = parties or {}
    aliases = aliases or {}

    def sub(mt):
        kind, body = mt.group(1), mt.group(2)
        if kind == "m":
            fid, _, opts = body.partition("|")
            o = dict(x.partition("=")[::2] for x in opts.split("|") if x) if opts else {}
            mid, pid = fid.rsplit("@", 1)
            per = model.periods.get(pid, {}).get("label", pid)
            return render_metric(model.get(mid, pid), o, period_label=per, currency=model.efm.get("currency") or "USD",
                                 defs=defs)
        if kind == "t":
            tid, pid = body.rsplit("@", 1)
            return f"[table: {tid.replace('_', ' ')}, {model.periods.get(pid, {}).get('label', pid)}]"
        if kind == "x":
            return f"[check {body}]"
        if kind == "p":
            return parties.get(body, {}).get("display", body) if mode == "client" else (aliases.get(body) or pseudonym(body))
        return mt.group(0)

    return PH_RE.sub(sub, text or "")
