"""The R-096 checks of step 13 (Task G2; 04 §15 "R-096 checks", §10.2, §19.2; ledger R-096).

R-096 lists five known dashboard defects. Four can be checked here, on the metric registry and on the playbook:

    debt_good        a debt metric that grew is never called good (polarity up_bad; the words of a sentence that cites
                     it)
    owner_profit     owner transfers are never labelled "profit" (a metric that adds owner-transfer categories: its
                     display name, and every sentence that cites it)
    op_net_loans     no "operating net" subtracts loan repayments (the operating-net metrics' formulas; a sentence
                     that names an operating net and cites a loan-repayment metric)
    zero_with_data   no zero shown where data exists (each printed figure against the locked model: a zero printed for
                     a not-measurable figure, a zero printed for a non-zero value, or a zero count or quantity whose
                     row has records behind it)

The fifth, "deployed bundle hash = latest render (no stale deploy)", needs the deployed dashboard; it stays pending
(crosscheck.run). The same rules on the page the browser drew: `page_problems` (step 13's "R-096 (dashboard
drawing)", on pageshot.Drawn.page_html; pending where nothing is drawn).

The word, metric and category lists come from registry/final_checks.yaml (draft; owner can change).
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from typing import Any, Mapping

from pg.render.crosscheck import values as V

_METRIC_REF = re.compile(r"([+\-]?)\s*metric\((\w+)\)")
_CATEGORY_EQ = re.compile(r"(?<!not )category\s*=\s*(\w+)")
_CATEGORY_IN = re.compile(r"(?<!not )category in \[([^\]]*)\]")
_PLACEHOLDER = re.compile(r"\{\{[^{}]*\}\}")
_ZERO = re.compile(r"^[−-]?[$₹]?\s?0(?:\.0+)?\s?(?:%|L|Cr|K|M|days?)?$")


@lru_cache(maxsize=1)
def rules() -> dict:
    from pg.core.registry import load_yaml

    return load_yaml("final_checks.yaml")


def _words(names) -> re.Pattern | None:
    names = [str(n) for n in names or [] if str(n).strip()]
    if not names:
        return None
    return re.compile(r"(?i)(?<![\w.])(?:" + "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
                      + r")(?!\w)")


def _positive_categories(formula: str) -> set[str]:
    out = set(_CATEGORY_EQ.findall(formula or ""))
    for group in _CATEGORY_IN.findall(formula or ""):
        out |= {c.strip() for c in group.split(",") if c.strip()}
    return out


def _refs(formula: str) -> list[tuple[str, str]]:
    """(sign, metric id) for each metric(...) in the formula; the first term has sign '+'."""
    return [(s or "+", mid) for s, mid in _METRIC_REF.findall(formula or "")]


def _closure(defs: Mapping[str, Mapping[str, Any]], seeds_categories: set[str], seed_ids: set[str]) -> set[str]:
    """Metrics that add one of the categories, or add (with a plus sign) a metric that does, or are a seed id."""
    found = {mid for mid, d in defs.items() if _positive_categories(str(d.get("formula") or "")) & seeds_categories}
    found |= {mid for mid in seed_ids if mid in defs}
    while True:
        more = {mid for mid, d in defs.items() if mid not in found
                and any(s == "+" and ref in found for s, ref in _refs(str(d.get("formula") or "")))}
        if not more:
            return found
        found |= more


def classes(defs: Mapping[str, Mapping[str, Any]]) -> dict[str, set[str]]:
    r = rules()
    return {
        "owner": _closure(defs, set(r.get("owner_transfer_categories") or []), set()),
        "loan": _closure(defs, set(r.get("loan_repayment_categories") or []),
                         set(r.get("loan_repayment_metrics") or [])),
        "op_net": {mid for mid, d in defs.items()
                   if mid in set(r.get("operating_net_ids") or [])
                   or (_words(r.get("operating_net_names")) or re.compile(r"(?!)")).search(str(d.get("display_name")
                                                                                              or ""))},
    }


# --- the registry part ----------------------------------------------------------------------------------------------

def registry_problems(defs: Mapping[str, Mapping[str, Any]], tables=()) -> list[str]:
    """The registry part: debt metrics are up_bad; no owner-transfer metric is named profit; no operating net (a
    metric, or a column of a registry table) uses loan repayments."""
    r, cl = rules(), classes(defs)
    fails = []
    for mid in sorted(r.get("debt_metrics") or {}):
        d = defs.get(mid)
        if d is not None and d.get("polarity") is not None and d.get("polarity") != "up_bad":
            fails.append(f"debt_good: the debt metric {mid} has polarity {d.get('polarity')!r}, not 'up_bad' "
                         "(debt rising would be drawn as good)")
    profit = _words(r.get("profit_words"))
    for mid in sorted(cl["owner"]):
        name = str(defs[mid].get("display_name") or "")
        if profit is not None and profit.search(name):
            fails.append(f"owner_profit: {mid} adds owner transfers but is named {name!r}")
    for mid in sorted(cl["op_net"]):
        loans = [ref for _s, ref in _refs(str(defs[mid].get("formula") or "")) if ref in cl["loan"]]
        cats = _positive_categories(str(defs[mid].get("formula") or "")) & set(r.get("loan_repayment_categories")
                                                                               or [])
        if loans or cats:
            fails.append(f"op_net_loans: the operating net {mid} uses loan repayments "
                         f"({', '.join(sorted(set(loans) | cats))})")
    op_ids = set(r.get("operating_net_ids") or [])
    for t in tables or []:
        for col in t.get("columns") or []:
            if col.get("id") not in op_ids:
                continue
            formula = str(col.get("formula") or "")
            used = {ref for _s, ref in _refs(formula) if ref in cl["loan"]}
            used |= _positive_categories(formula) & set(r.get("loan_repayment_categories") or [])
            if used:
                fails.append(f"op_net_loans: the column {col.get('id')} of the table {t.get('id')} uses loan "
                             f"repayments ({', '.join(sorted(used))})")
    return fails


# --- the playbook part ----------------------------------------------------------------------------------------------

def _sentences(md: str) -> list[str]:
    text = re.sub(r"(?i)\bop\.\s+net\b", "op net", md or "")
    return [s for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


def _cited(sentence: str) -> list[tuple[str, str | None]]:
    out = []
    for raw in _PLACEHOLDER.findall(sentence):
        parsed = V.parse(raw)
        if parsed is not None and parsed[0] == "m":
            out.append((parsed[1]["id"], parsed[1].get("period")))
    return out


def _value(model, mid, pid) -> Decimal | None:
    row = next((m for m in model.get("metrics") or [] if m.get("id") == mid and m.get("period") == pid), None)
    if row is None or row.get("value") is None or isinstance(row.get("value"), float):
        return None
    try:
        return Decimal(str(row["value"]))
    except InvalidOperation:
        return None


def _grew(kind: str, values: list[Decimal]) -> bool:
    if not values:
        return False
    if kind == "level":
        return len(values) > 1 and values[-1] > values[0]
    return any(v > 0 for v in values)


def playbook_problems(playbook_md: str, model: Mapping[str, Any], defs: Mapping[str, Mapping[str, Any]]) -> list[str]:
    r, cl = rules(), classes(defs)
    good, profit = _words(r.get("good_words")), _words(r.get("profit_words"))
    op_names = _words(r.get("operating_net_names"))
    debt = dict(r.get("debt_metrics") or {})
    fails = []
    for s in _sentences(playbook_md):
        cited = _cited(s)
        if not cited:
            continue
        words = _PLACEHOLDER.sub(" ", s)
        short = s.strip()[:140]
        for mid, kind in debt.items():
            vals = [v for c, p in cited if c == mid for v in [_value(model, c, p)] if v is not None]
            if good is not None and _grew(kind, vals) and good.search(words):
                fails.append(f"debt_good: the debt grew ({mid}) and the sentence calls it good: {short!r}")
        if profit is not None and profit.search(words):
            owners = sorted({c for c, _p in cited if c in cl["owner"]})
            if owners:
                fails.append(f"owner_profit: owner transfers ({', '.join(owners)}) called profit: {short!r}")
        if op_names is not None and op_names.search(words):
            loans = sorted({c for c, _p in cited if c in cl["loan"]})
            if loans:
                fails.append(f"op_net_loans: an operating net shown with loan repayments ({', '.join(loans)}): "
                             f"{short!r}")
    return fails


# --- the drawn page (04 §15 "R-096 checks", AT-7.4; plan 2026-11-27 gap 3.4) ----------------------------------------

_BLOCK = frozenset({"p", "div", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "header",
                    "footer", "aside", "nav", "main", "tr", "td", "th", "table", "dt", "dd", "figcaption", "summary",
                    "details", "br", "hr"})
_VOID = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track",
                   "wbr"})
_SKIP = frozenset({"script", "style", "template", "noscript", "svg"})


def page_text(html: str) -> tuple[str, list[dict]]:
    """The drawn page as plain text, read here (never by the dashboard's own code): each printed figure
    (`data-figure` with `data-ref="<metric>@<period>"`) is put back as its placeholder `{{m:<metric>@<period>}}`, so
    the playbook's sentence rules read the page the same way; every block element ends a line. Also one entry per
    printed figure, {raw, text, section: "dashboard"}, for the zero check (the value as drawn, its V/D/A badge
    left out)."""
    from html.parser import HTMLParser

    out: list[str] = []
    entries: list[dict] = []

    class P(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.stack: list[tuple[str, str]] = []     # (tag, role): role skip | fig | quiet | ""
            self.fig: dict | None = None

        def _hidden(self) -> bool:
            return any(r in ("skip", "quiet") for _t, r in self.stack)

        def handle_starttag(self, tag, attrs):
            a = dict(attrs)
            if tag in _BLOCK and self.fig is None:
                out.append("\n")
            if tag in _VOID:
                return
            role = ""
            cls = f" {a.get('class') or ''} "
            if tag in _SKIP:
                role = "skip"
            elif self.fig is None and a.get("data-figure") and a.get("data-ref"):
                role = "fig"
                self.fig = {"raw": "{{m:" + str(a["data-ref"]) + "}}", "text": "", "section": "dashboard",
                            "depth": len(self.stack)}
                out.append(" " + self.fig["raw"] + " ")
            elif a.get("aria-hidden") == "true" or " sr-only " in cls or a.get("hidden") is not None:
                role = "quiet"
            self.stack.append((tag, role))

        def handle_endtag(self, tag):
            if tag in _VOID:
                return
            while self.stack:
                t, role = self.stack.pop()
                if role == "fig" and self.fig is not None:
                    self.fig["text"] = re.sub(r"\s+", " ", self.fig["text"]).strip()
                    entries.append({k: v for k, v in self.fig.items() if k != "depth"})
                    self.fig = None
                if t == tag:
                    break
            if tag in _BLOCK and self.fig is None:
                out.append("\n")

        def handle_data(self, data):
            if self._hidden():
                return
            if self.fig is not None:
                self.fig["text"] += data
            else:
                out.append(data)

    p = P()
    p.feed(html or "")
    p.close()
    lines = [re.sub(r"[ \t ]+", " ", ln).strip() for ln in "".join(out).split("\n")]
    return "\n".join(ln for ln in lines if ln), entries


def page_problems(html: str, model: Mapping[str, Any], defs: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """R-096 on the drawn page: the playbook's sentence rules (debt rising never called good, owner transfers never
    called profit, no operating net shown with loan repayments), the "Op. Net" label, and no zero drawn where data
    exists. Every failure is the dashboard's (step 13 sends it back to 12b)."""
    text, entries = page_text(html)
    if not text.strip():
        return ["the drawn page holds no text to read"]
    fails = playbook_problems(text, model, defs)
    op = re.search(r"(?i)\bop\.?\s*net\b", text)
    if op:
        fails.append(f"op_net_label: the page uses the label {op.group(0)!r}")
    fails += zero_problems({"entries": entries}, model)
    return fails


def zero_problems(render_map: Mapping[str, Any], model: Mapping[str, Any]) -> list[str]:
    from pg.render.crosscheck.checks import placed

    fails = []
    for e in render_map.get("entries") or []:
        if e.get("raw") == "code" or not _ZERO.match((e.get("text") or "").strip()):
            continue
        parsed = V.parse(e.get("raw") or "")
        if parsed is None or parsed[0] != "m" or parsed[1]["options"].get("alt"):
            continue
        mid, pid = parsed[1]["id"], parsed[1].get("period")
        row = next((m for m in model.get("metrics") or [] if m.get("id") == mid and m.get("period") == pid), None)
        if row is None:
            continue
        where = f"{mid}@{pid} in {e.get('section')}"
        if row.get("status") == "not_measurable":
            fails.append(placed(e.get("section"), f"zero_with_data: {where} prints {e.get('text')!r} but is not "
                                              "measurable (print the 'not measurable' line)"))
            continue
        v = _value(model, mid, pid)
        if v is not None and v != 0:
            fails.append(placed(e.get("section"), f"zero_with_data: {where} prints {e.get('text')!r}, the locked model "
                                              f"holds {row['value']}"))
            continue
        count = (row.get("provenance") or {}).get("record_count") if isinstance(row.get("provenance"), dict) else None
        if row.get("type") in ("count", "quantity") and str(count or "0") not in ("0", ""):
            fails.append(placed(e.get("section"), f"zero_with_data: {where} prints a zero count with {count} records "
                                              "behind it"))
    return fails
