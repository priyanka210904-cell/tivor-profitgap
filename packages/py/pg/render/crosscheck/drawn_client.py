"""Step 13's O3 and O10 on the dashboard as the browser drew it (04 §15; 09 §7.9): read here from the drawn page's
body (pageshot.Drawn.page_html), never by the dashboard's own code, and compared with 12b's stored files.

O3 (dashboard drawing): every figure the page draws carries its V, D or A badge and a provenance link that
provenance.json holds; a drawn figure that names a figure of data.json carries that figure's own tag and provenance
id. A file-place proof value (04 §6.8: the characters read in the client's file, no tag) still needs its link. A
printed figure with no link at all fails.

O10 (dashboard drawing): the drawn page holds none of the `preview_only` strings of registry/copy.yaml (its text,
the words read out to screen readers and the labels in title, aria-label, alt and placeholder), and none of the
design engine's edit or layout controls (development-and-testing/design/dashboards/assets/engine.js: the edit
toolbar `pgd-editbar`, the per-section `pgd-edit` group with its `data-act` buttons, the layout picker
`pgd-layoutsel` / `select[data-layout]`, and editable text), which 09 §7.9 keeps out of client mode."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import Any, Mapping

TAGS = ("V", "D", "A")
SKIP = ("script", "style", "template")
VOID = ("area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr")
LABEL_ATTRS = ("title", "aria-label", "alt", "placeholder")
EDIT_CLASSES = ("pgd-editbar", "pgd-edit", "pgd-layoutsel")      # engine.js: edit toolbar, section edit group, picker


class _Reader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[dict] = []
        self.figs: list[dict] = []
        self.loose: list[str] = []          # pgd-fig elements with no data-figure: a printed value with no link
        self.text: list[str] = []
        self.controls: list[str] = []

    def _skip(self) -> bool:
        return any(e["skip"] for e in self.stack)

    def handle_starttag(self, tag, attrs):
        a = {k: (v if v is not None else "") for k, v in attrs}
        cls = (a.get("class") or "").split()
        skip = tag in SKIP
        if not skip and not self._skip():
            self.text += [" ", *(a[k] for k in LABEL_ATTRS if a.get(k)), " "]
            hits = [c for c in EDIT_CLASSES if c in cls]
            if hits:
                self.controls.append(f"<{tag} class={'/'.join(hits)}>")
            if "data-act" in a:
                self.controls.append(f"<{tag} data-act={a['data-act']!r}>")
            if tag == "select" and "data-layout" in a:
                self.controls.append("<select data-layout>")
            if "contenteditable" in a and a["contenteditable"].lower() != "false":
                self.controls.append(f"<{tag} contenteditable>")
        fig = None
        if not skip and not self._skip() and not any(e["fig"] is not None for e in self.stack):
            if a.get("data-figure"):
                fig = {"kind": a["data-figure"], "tag": a.get("data-tag", ""), "prov": a.get("data-prov", ""),
                       "ref": a.get("data-ref") or "", "badge": None, "text": ""}
            elif "pgd-fig" in cls:
                fig = {"kind": "loose", "text": ""}
        inside = next((e["fig"] for e in reversed(self.stack) if e["fig"] is not None), None)
        if inside is not None and tag == "span" and "tag" in cls and inside.get("badge") is None:
            inside["badge"] = next((c[5:].upper() for c in cls if c.startswith("tag--")), "")
        if tag in VOID:
            return
        quiet = a.get("aria-hidden") == "true" or "sr-only" in cls     # the badge's letter and read-out words
        self.stack.append({"tag": tag, "skip": skip, "fig": fig, "quiet": quiet})

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        while self.stack:
            e = self.stack.pop()
            if e["fig"] is not None:
                f = e["fig"]
                f["text"] = " ".join(f["text"].split())
                (self.loose.append(f["text"]) if f["kind"] == "loose" else self.figs.append(f))
            if e["tag"] == tag:
                break

    def handle_data(self, data):
        if self._skip():
            return
        self.text.append(data)
        if any(e["quiet"] for e in self.stack):
            return
        for e in self.stack:
            if e["fig"] is not None:
                e["fig"]["text"] += data


def read(html: str) -> _Reader:
    r = _Reader()
    r.feed(html or "")
    r.close()
    return r


def o3_problems(html: str, figures: Mapping[str, Any], provenance: Mapping[str, Any]) -> list[str]:
    """O3 on one drawn page. `figures` is data.json's figures (keyed "<metric>@<period>"), `provenance` is
    provenance.json. A page that draws no figure at all fails: it never passes by reading nothing."""
    entries = (provenance or {}).get("entries") or {}
    r = read(html)
    fails: list[str] = []
    drawn = [f for f in r.figs if f["kind"] in ("1", "place")]
    if not drawn and not r.loose:
        return ["no figure was found on the drawn page, so O3 cannot be checked on it"]
    for f in drawn:
        name = f"{f['text'] or '(blank)'!r}" + (f" ({f['ref']})" if f["ref"] else "")
        if f["kind"] == "1":
            if f["tag"] not in TAGS:
                fails.append(f"{name} is drawn without a V, D or A tag")
            elif f["badge"] != f["tag"]:
                fails.append(f"{name} is tagged {f['tag']} but its badge shows {f['badge'] or 'nothing'}")
        if not f["prov"]:
            fails.append(f"{name} is drawn without a link to where it came from")
        elif f["prov"] not in entries:
            fails.append(f"{name} links to {f['prov']!r}, which provenance.json does not hold")
        held = figures.get(f["ref"]) if f["ref"] else None
        if f["kind"] == "1" and isinstance(held, Mapping):
            if f["tag"] in TAGS and held.get("tag") in TAGS and held["tag"] != f["tag"]:
                fails.append(f"{name} is drawn tagged {f['tag']}, data.json tags it {held['tag']}")
            if held.get("prov") and f["prov"] and held["prov"] != f["prov"]:
                fails.append(f"{name} links to {f['prov']!r}, data.json gives {held['prov']!r}")
    fails += [f"{t or '(blank)'!r} is printed as a figure with no tag and no link to where it came from"
              for t in r.loose]
    return list(dict.fromkeys(fails))


def ui_d02_problems(html: str, model: Mapping[str, Any], figures: Mapping[str, Any]) -> list[str]:
    """06 UI-D02 on one drawn page: every drawn figure equals the locked model's value for its id and period. A figure
    that names a row of the model must print that row's value as code formats it (pg.core.format, in full or short
    form); a row the model has as not measurable is never drawn as a figure. A figure that is a cell of a locked table
    (not a model row) must print data.json's string for it (its amount is checked against the model by O1 (data.json)
    for model rows only). A figure held by neither fails, and a page with no figure fails."""
    from types import SimpleNamespace

    from pg.prescribe.dashboard_spec import Figures
    from pg.prescribe.dashspec import figure

    figs = Figures.from_doc(dict(model or {}))
    ctx, currency = SimpleNamespace(figs=figs), (model or {}).get("currency")
    drawn = [f for f in read(html).figs if f["kind"] == "1"]
    if not drawn:
        return ["no figure was found on the drawn page, so UI-D02 cannot be checked on it"]
    fails: list[str] = []
    for f in drawn:
        name = f"{f['text'] or '(blank)'!r}" + (f" ({f['ref']})" if f["ref"] else "")
        metric_id, _, period = f["ref"].partition("@")
        row = figs.by_ref.get((metric_id, period)) if f["ref"] else None
        if row is not None:
            want = figure(ctx, metric_id, period, currency)
            if want["status"] == "not_measurable":
                fails.append(f"{name} is drawn as a figure, but the locked model has it as not measurable")
            elif f["text"] not in (want["display"], want["displayShort"]):
                fails.append(f"{name} is drawn, but the locked model gives {want['display']!r}")
            continue
        held = figures.get(f["ref"]) if f["ref"] else None
        if not isinstance(held, Mapping):
            fails.append(f"{name} is drawn, but neither the locked model nor data.json holds it")
        elif f["text"] not in (held.get("display"), held.get("displayShort")):
            fails.append(f"{name} is drawn, but data.json gives {held.get('display')!r}")
    return list(dict.fromkeys(fails))


def o10_problems(html: str, words: list[str], exceptions: list[str] = ()) -> list[str]:
    """O10 on one drawn page: no preview-only string (white space joined; an ordinary phrase on the exceptions list,
    whole words, is not a hit) and no edit or layout control."""
    if not words:
        return ["registry/copy.yaml has no preview_only list: nothing can be checked"]
    r = read(html)
    shown = " ".join("".join(r.text).split())
    if not shown:
        return ["the drawn page's text was not read, so O10 cannot be checked on it"]
    if exceptions:
        shown = re.sub("|".join(rf"\b{re.escape(e)}\b" for e in exceptions), "\x00", shown)
    fails = [f"the drawn page shows {w!r}, a preview-only text" for w in words if w in shown]
    fails += [f"the drawn page has an edit or layout control: {c}" for c in dict.fromkeys(r.controls)]
    return fails
