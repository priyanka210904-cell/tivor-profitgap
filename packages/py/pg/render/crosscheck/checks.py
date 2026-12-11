"""Step 13's code checks (Task G; 04 §15; 02 §12.3 cross-artefact check): O1, N-1, O4, S-1, S-4…S-8 and G6-1…G6-6.

Every check works on the shared render map (what the renderer recorded for each substitution, `render_map.json`) and
on each artefact's text as step 13's own readers read it (pg.render.crosscheck.readers). The comparison never goes
through the step-12 resolver or pg.render.readback. Each check returns rows {check_id, pass, note}; a check that
cannot run here (a tool or a part not built) is returned in `pending` with the reason, never as a pass.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable, Mapping

from pg.render.crosscheck import values as V
from pg.render.crosscheck.readers import plain

STRENGTH_RANK = {"strong": 0, "moderate": 1, "weak": 2}
FIGURE_KINDS_WITH_NOTES = ("m", "tg", "d", "f")          # figures whose V/D/A note follows them in the text


class At(str):
    """A failure that belongs to one section of the playbook (or to the panel): step 13 sends only that section back
    to be written again. A failure about whole files stays a plain string (owner, 2026-11-25)."""
    section: str | None = None


def placed(section: Any, text: str) -> str:
    out = At(text)
    out.section = str(section) if section else None
    return out


def by_section(md: str, titles: Mapping[str, str]) -> list[tuple[str | None, str]]:
    """(section id, body) in order; the id is None for a heading that is not a fixed section's."""
    ids = {t: sid for sid, t in titles.items()}
    return [(ids.get(h[3:].strip()), b) for h, b in _sections(md)]


@dataclass
class Report:
    checks: list[dict] = field(default_factory=list)
    pending: list[dict] = field(default_factory=list)

    def add(self, check_id: str, failures: list[str], ok_note: str) -> None:
        from pg.render.crosscheck.sources import require

        require(check_id)                                 # 06 X-11: no check without its independent source
        if failures:
            kept, named = failures[:20], {getattr(f, "section", None) for f in failures[:20]}
            for f in failures[20:]:                                   # no failing section is lost to the limit
                if getattr(f, "section", None) not in named | {None}:
                    named.add(f.section)
                    kept = kept + [f]
            for f in kept:
                row = {"check_id": check_id, "pass": False, "note": str(f)[:300]}
                if getattr(f, "section", None):
                    row["section"] = f.section
                self.checks.append(row)
        else:
            self.checks.append({"check_id": check_id, "pass": True, "note": ok_note})

    def wait(self, check_id: str, why: str) -> None:
        from pg.render.crosscheck.sources import require

        require(check_id)
        self.pending.append({"check_id": check_id, "why": why})

    @property
    def failed(self) -> list[dict]:
        return [c for c in self.checks if not c["pass"]]


def figure_entries(render_map: Mapping[str, Any]) -> list[dict]:
    return [e for e in render_map.get("entries") or [] if e.get("raw") != "code"]


def code_texts(render_map: Mapping[str, Any]) -> list[str]:
    return [e.get("text") or "" for e in render_map.get("entries") or [] if e.get("raw") == "code"]


def _sections(md: str) -> list[tuple[str, str]]:
    """(level-2 heading, body) in order."""
    parts = re.split(r"(?m)^(## .*)$", md or "")
    return [(parts[i].strip(), parts[i + 1]) for i in range(1, len(parts) - 1, 2)]


def _slot_regex(template: str) -> re.Pattern:
    out, pos = "", 0
    for m in re.finditer(r"‹[a-z_]+›", template):
        out += re.escape(template[pos:m.start()]) + ".+?"
        pos = m.end()
    return re.compile(out + re.escape(template[pos:]))


# --- O1: every displayed figure is the locked model's value, worked out again here --------------------------------

def o1(render_map, model, defs, currency) -> tuple[list[str], int, int]:
    fails, checked, elsewhere = [], 0, 0
    for e in figure_entries(render_map):
        kind, allowed, why = V.expected(e["raw"], model, defs, currency)
        if allowed is None:
            elsewhere += 1
            continue
        checked += 1
        if e.get("text") not in allowed:
            fails.append(placed(e["section"], f"{e['raw']} in {e['section']}: printed {e.get('text')!r}, the locked "
                                          f"model gives {sorted(allowed) or why}"))
    return fails, checked, elsewhere


def o1_stray(texts: Mapping[str, str], filled_md: str, playbook_md: str, render_map) -> list[str]:
    """Figures code did not fill: a percentage printed more often, in any copy, than the recorded substitutions, the
    parts code wrote and the writer's own text (which N-1 scans) give; and a code-ticked figure of the filled text
    (counts, days, ratios) that is none of them. Money is G6-2's."""
    from pg.render.crosscheck.readers import code_spans

    written = re.sub(r"\{\{[^{}]*\}\}", " ", playbook_md or "")
    parts = [e.get("text") or "" for e in figure_entries(render_map)] + code_texts(render_map) + [written]
    allowed, spans = Counter(), Counter(plain(e.get("text") or "") for e in figure_entries(render_map))
    for t in parts:
        allowed.update(V.percent_tokens(plain(t)))
        spans.update(code_spans(t))
    fails = []
    for name, text in texts.items():
        for token, n in sorted(Counter(V.percent_tokens(plain(text))).items()):
            if n > allowed[token]:
                fails.append(f"{name}: the percentage {token!r} does not come from any placeholder or code part")
    for s, n in sorted(Counter(code_spans(filled_md)).items()):
        if n > spans[s]:
            fails.append(f"playbook text: the figure {s!r} does not come from any placeholder or code part")
    return fails


def o1_panel(panel: Mapping[str, Any], model, defs, currency) -> list[str]:
    """The stored Solution panel (`stored` text) is what its accepted text gives now (`fresh`, its `problems` and the
    `figures` filled in it), and every figure in it is the locked model's value, worked out again here."""
    fails = [f"panel: {p}" for p in panel.get("problems") or []]
    if panel.get("accepted") != panel.get("stored_markdown"):
        fails.append("the stored Solution panel is not the accepted panel text: render again")
    if not fails and panel.get("fresh") != panel.get("stored"):
        fails.append("the stored Solution panel is not what the locked model gives now: render again")
    return fails + o1({"entries": panel.get("figures") or []}, model, defs, currency)[0]


# --- N-1: no typed numbers in the AI-written text ------------------------------------------------------------------

def metric_names(defs: Mapping[str, Any]) -> list[str]:
    """The registry display names: code's fixed text, so a number word inside one ("Money possibly paid twice") is not
    a typed number. Step 12 allows them (pg.render._metric_names, MVP demo 2026-11-19); step 13 applies the same rule
    to the same text (J-2026-41D95A, 2026-12-05: N-1 failed on a name step 12 had accepted)."""
    names = [str(d.get("display_name")) for d in (defs or {}).values() if isinstance(d, Mapping) and d.get("display_name")]
    return sorted({v for n in names for v in (n, n.replace("'", "’"))}, key=len, reverse=True)


def n1(playbook_md: str, copy: Mapping[str, str], titles: Mapping[str, str], quote_corpus=(),
       names: Iterable[str] = ()) -> list[str]:
    from pg.render.numeral_scan import scan                         # the one 04 §14.3 rule

    code_titles = set(titles.values())
    fixed = [copy["playbook_disclaimer"], copy["s12_none"], *names]
    fails = []
    ids = {t: sid for sid, t in titles.items()}
    for head, body in _sections(playbook_md):
        sid = ids.get(head[3:].strip())
        if sid == "s2a":                                              # section 2a: code prints it whole
            continue
        text = "\n".join(line for line in body.splitlines() if not line.startswith("## "))
        hits = scan(text, quote_corpus=quote_corpus, fixed_texts=fixed + list(code_titles))
        fails += [placed(sid, f"{head}: typed number {h.token!r} (line {h.line})") for h in hits]
    return fails


# --- O4 and S-1: notes and headlines on the rendered text ---------------------------------------------------------

def n1_panel(panel: Mapping[str, Any], names: Iterable[str] = ()) -> list[str]:
    """N-1 on the accepted panel text (04 §14.3: every AI-written text), registry names as at step 12."""
    from pg.render.numeral_scan import scan

    return [placed("panel", f"panel: typed number {h.token!r} (line {h.line})")
            for h in scan(panel.get("accepted") or "", fixed_texts=list(names))]


def _note_for(tag, copy):
    return {"D": copy["figure_note_derived"], "A": copy["figure_note_assumption"]}.get(tag, "")


def o4(filled_md: str, render_map, copy) -> list[str]:
    """No A figure in a headline (a heading or a bold lead line) without its caveat (04 §14.4, E2E F2)."""
    fails = []
    heads = [ln for ln in (filled_md or "").splitlines() if ln.startswith("#") or ln.startswith("**")]
    for e in figure_entries(render_map):
        if e.get("tag") != "A":
            continue
        shown = e.get("text") or ""
        for ln in heads:
            p = plain(ln)
            at = p.find(shown)
            if at >= 0 and not p[at + len(shown):].lstrip().startswith(copy["figure_note_assumption"]):
                fails.append(placed(e.get("section"), f"{e['raw']}: an assumption in a headline without its caveat: "
                                                  f"{ln.strip()[:120]!r}"))
    return fails


def s1(filled_md: str, render_map, copy) -> list[str]:
    """Each figure prints the status words its tag gives it (registry copy), and nothing else."""
    text, pos, fails = plain(filled_md), 0, []
    notes = {copy["figure_note_derived"], copy["figure_note_assumption"]}
    for e in figure_entries(render_map):
        parsed = V.parse(e["raw"])
        if parsed is None or (parsed[0] not in FIGURE_KINDS_WITH_NOTES
                              and not e["raw"].startswith("{{block:target_and_date:")):
            continue
        shown = e.get("text") or ""
        at = text.find(shown, pos)
        if at < 0:
            continue                                                   # G6-2 reports a figure that is missing
        after = text[at + len(shown):].lstrip()
        want = _note_for(e.get("tag"), copy)
        got = next((n for n in notes if after.startswith(n)), "")
        if got != want:
            fails.append(placed(e.get("section"), f"{e['raw']}: printed with {got or 'no status words'!r}, its tag "
                                              f"{e.get('tag')} gives {want or 'none'!r}"))
        pos = at + len(shown)
    return fails


# --- S-4…S-8 -----------------------------------------------------------------------------------------------------

def s4(playbook_md: str, filled_md: str, copy, titles: Mapping[str, str] | None = None) -> list[str]:
    def counts(md: str, filled: str) -> tuple[int, int]:
        return (len(re.findall(r"\{\{block:target_and_date:[^}]+\}\}", md or "")),
                sum(len(_slot_regex(copy[k]).findall(filled or "")) for k in ("target_and_date", "target_unset")))
    wanted, got = counts(playbook_md, filled_md)
    if got >= wanted:
        return []
    text = "{} actions, but only {} show an owner with a target and date (or the owner who sets them at review)"
    shown: dict[str | None, str] = {}
    for sid, body in by_section(filled_md, titles or {}):
        shown[sid] = shown.get(sid, "") + body
    short = [(sid, *counts(body, shown.get(sid, ""))) for sid, body in by_section(playbook_md, titles or {}) if sid]
    return [placed(sid, text.format(w, g)) for sid, w, g in short if g < w] or [text.format(wanted, got)]


def s5(texts: Mapping[str, str], copy, account_numbers, titles: Mapping[str, str] | None = None) -> list[str]:
    fails = []
    for name, text in texts.items():
        if copy["playbook_disclaimer"] not in plain(text):
            fails.append(f"{name}: the \"not an audit\" disclaimer is missing")
        for acc in account_numbers or ():
            digits = re.sub(r"\D", "", str(acc))
            if len(digits) < 6:
                continue
            rx = r"(?<!\d)" + r"[\s-]?".join(digits) + r"(?!\d)"
            if re.search(rx, text):
                said = f"{name}: an account number is printed in full (ending {digits[-4:]})"
                where = [sid for sid, body in by_section(text, titles or {}) if sid and re.search(rx, body)]
                fails += [placed(sid, said) for sid in where] or [said]
    return fails


def s6(playbook_md: str, actions: Mapping[str, Any] | None, titles: Mapping[str, str] | None = None) -> list[str]:
    place = {aid: sid for sid, body in by_section(playbook_md, titles or {})
             for aid in re.findall(r"\{\{block:target_and_date:([^}]+)\}\}", body)}
    ids = list(dict.fromkeys(re.findall(r"\{\{block:target_and_date:([^}]+)\}\}", playbook_md or "")))
    fails = []
    rows = actions or {}
    for aid in ids:
        row = rows.get(aid)
        if row is None or getattr(row, "status", None) != "shown":
            fails.append(placed(place.get(aid), f"action {aid}: no confirmed recommendation (Why, Proof, strength)"))
    shown = [rows[a] for a in ids if a in rows and getattr(rows[a], "status", None) == "shown"]
    ranks = [r.rank for r in shown]
    if any(r is None for r in ranks):
        fails.append("an action has no rank")
    elif ranks != sorted(ranks):
        fails.append(f"actions are not printed strongest first (ranks {ranks})")
    by_rank = sorted((r for r in rows.values() if getattr(r, "status", None) == "shown" and r.rank is not None),
                     key=lambda r: r.rank)
    strengths = [STRENGTH_RANK.get(r.strength, 9) for r in by_rank]
    if strengths != sorted(strengths):
        fails.append("the action ranks do not follow strength (strongest first)")
    return fails


def s7(filled_md: str, render_map, titles, selling_terms) -> list[str]:
    fails = []
    ids = {t: sid for sid, t in titles.items()}
    for head, body in _sections(filled_md):
        sid = ids.get(head[3:].strip())
        if sid == "s12":
            continue
        for term in selling_terms:
            if re.search(rf"(?i)(?<![A-Za-z]){re.escape(term)}(?![A-Za-z])", body):
                fails.append(placed(sid, f"{head}: selling word {term!r} outside section 12"))
    for e in figure_entries(render_map):
        if e["raw"].startswith("{{pj:") and not str(e.get("section") or "").startswith("s12"):
            fails.append(placed(e.get("section"), f"{e['raw']}: a projection outside section 12 ({e.get('section')})"))
    return fails


def s7_panel(panel: Mapping[str, Any], selling_terms, solutions) -> list[str]:
    """S-7 on the Solution panel: no selling word, and no link but code's own quiet one, shown only when a solution
    is confirmed (04 §15 S-7)."""
    from pg.prescribe.handoff import QUIET_LINK

    text, link = str(panel.get("stored") or ""), panel.get("quiet_link")
    fails = [placed("panel", f"panel: selling word {t!r}") for t in selling_terms
             if re.search(rf"(?i)(?<![A-Za-z]){re.escape(t)}(?![A-Za-z])", text)]
    if link not in (None, QUIET_LINK):
        fails.append("panel: its link is not code's quiet link")
    if link and not any(s.client_visible for s in (solutions or {}).values()):
        fails.append("panel: it links to the fixes but no solution is confirmed")
    return fails


def s8(filled_md: str, render_map, solutions, copy, titles, radar) -> list[str]:
    """Section 12 shows only builder-confirmed, tested solutions, each with "Projection, not a promise…"; the radar
    part shows only items that passed G10a."""
    fails = []
    shown = sorted({str(e["section"])[4:] for e in render_map.get("entries") or []
                    if str(e.get("section") or "").startswith("s12_") and e["section"] not in ("s12_intro",
                                                                                                "s12_none")})
    for sid in shown:
        sol = (solutions or {}).get(sid)
        if sol is None or not sol.client_visible or sol.test_verdict != "pass":
            fails.append(f"section 12 shows {sid}, which a builder has not confirmed (or which did not pass its test)")
    if shown:
        head = plain(copy["projection_note"].split("‹", 1)[0])
        s12 = next((b for h, b in _sections(filled_md) if h[3:].strip() == titles.get("s12")), "")
        if plain(s12).count(head) < len(shown):
            fails.append(f"section 12 shows {len(shown)} solution(s) but not each with \"{head}…\"")
    for item in (radar or {}).get("items") or []:
        if item.get("status") != "shown":
            fails.append(f"radar item {item.get('candidate_id') or item.get('order')} did not pass G10a")
    return fails


# --- G6 -----------------------------------------------------------------------------------------------------------

def g6_1(hashes: Mapping[str, str | None]) -> list[str]:
    found = {k: v for k, v in hashes.items() if v}
    values = set(found.values())
    fails = [f"{k}: no data fingerprint found" for k, v in hashes.items() if not v]
    if len(values) > 1:
        fails.append("the data fingerprints differ: " + ", ".join(f"{k}={v[:12]}…" for k, v in sorted(found.items())))
    return fails


def g6_2(texts: Mapping[str, str], render_map, dashboard: Mapping[str, Any] | None = None,
         defs: Mapping[str, Mapping[str, Any]] | None = None) -> list[str]:
    """Same numbers (04 §15 G6-2): (a) in every playbook copy each recorded substitution prints, in order, the string
    the render map holds, so a (metric, period, format) printed in two copies is the same string; (b) every
    money-shaped token in a copy maps back to a recorded substitution or a part code wrote; (c) the dashboard's
    figure for the same (metric, period, format) is the same string."""
    entries = figure_entries(render_map)
    allowed = Counter()
    for e in entries:
        allowed.update(V.money_tokens(e.get("text") or ""))
    for t in code_texts(render_map):
        allowed.update(V.money_tokens(t))
    fails = []
    for name, text in texts.items():
        p, pos = plain(text), 0
        for e in entries:
            shown = plain(e.get("text") or "")
            if not shown:
                continue
            at = p.find(shown, pos)
            if at < 0:
                fails.append(f"{name}: {e['raw']} ({e['section']}) should print {shown!r} here, but it is not there")
                continue
            pos = at + len(shown)
        got = Counter(V.money_tokens(p))
        for token, n in sorted(got.items()):
            if n > allowed[token]:
                fails.append(f"{name}: the money figure {token!r} does not come from any placeholder or code part")
    if dashboard is not None:
        figs = dashboard.get("figures") or {}
        for e in entries:
            parsed = V.parse(e["raw"])
            if parsed is None or parsed[0] != "m":
                continue
            if parsed[1]["options"].get("alt"):
                continue                                     # an alternative value is not a figure of data.json
            ref, twins = f"{parsed[1]['id']}@{parsed[1].get('period')}", dashboard_twins(figs, parsed[1])
            if not twins:
                fails.append(f"{DASHBOARD}{ref} is in the playbook but not in data.json")
                continue
            for f in twins:
                fails += [f"{DASHBOARD}{ref} {why}" for why in V.wrong_strings(f, defs or {})]
            shown = {V.dashboard_display(f, e["raw"], defs or {}) for f in twins} - {None}
            if shown and e.get("text") not in shown:
                fails.append(f"{DASHBOARD}{ref} shows {' or '.join(map(repr, sorted(shown)))}, the playbook shows "
                             f"{e.get('text')!r}")
    return list(dict.fromkeys(fails))


DASHBOARD = "dashboard: "                       # how a failure the dashboard caused starts (step 13 sends it to 12b)


def dashboard_twins(figs: Mapping[str, Any], parsed: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """data.json's figure for a placeholder; for LATESTQ every quarter of the metric (O1's rule)."""
    mid, pid = parsed["id"], parsed.get("period")
    if pid == "LATESTQ":
        return [f for f in figs.values() if f.get("id") == mid and V.QUARTER.match(str(f.get("period") or ""))]
    fig = figs.get(f"{mid}@{pid}")
    return [fig] if fig is not None else []


def o1_data(dashboard: Mapping[str, Any], model: Mapping[str, Any]) -> list[str]:
    """04 §15 O1 on data.json: a figure that is a row of the locked model has that row's exact amount. A figure that
    is not one is a cell of a locked table (pg.prescribe.chartdata), which 12b works out."""
    rows = {f"{m.get('id')}@{m.get('period')}": m.get("value") for m in model.get("metrics") or []}
    fails = []
    for ref, f in sorted((dashboard.get("figures") or {}).items()):
        if ref not in rows:
            continue
        got, want = f.get("amount"), rows[ref]
        try:
            same = got == want if got is None or want is None else Decimal(str(got)) == Decimal(str(want))
        except InvalidOperation:
            same = False
        if not same:
            fails.append(f"{DASHBOARD}{ref} holds {got!r}, the locked model {want!r}")
    return fails


def o3_data(dashboard: Mapping[str, Any]) -> list[str]:
    """04 §19.4: every figure of data.json has a known tag and an entry in provenance.json."""
    entries = (dashboard.get("provenance") or {}).get("entries") or {}
    fails = []
    for ref, f in sorted((dashboard.get("figures") or {}).items()):
        if f.get("amount") is not None and f.get("tag") not in ("V", "D", "A"):
            fails.append(f"{DASHBOARD}{ref} has no known tag")
        if f.get("prov") not in entries:
            fails.append(f"{DASHBOARD}{ref} has no entry in provenance.json")
    return fails or ([] if entries else [f"{DASHBOARD}data.json or provenance.json is empty"])


def o10_texts(texts: Mapping[str, str], words: list[str], exceptions: list[str] = ()) -> list[str]:
    """O10 on the playbook's copies and the Solution panel: none holds a preview-only string (o10_data's rule)."""
    if not words:
        return ["registry/copy.yaml has no preview_only list: nothing can be checked"]
    ordinary = re.compile("|".join(rf"\b{re.escape(e)}\b" for e in exceptions)) if exceptions else None
    fails = []
    for name, text in texts.items():
        shown = " ".join((text or "").split())
        shown = ordinary.sub("\x00", shown) if ordinary else shown
        fails += [f"{name}: holds {w!r}, a preview-only text" for w in words if w in shown]
    return fails


def o10_data(dashboard: Mapping[str, Any], words: list[str], exceptions: list[str] = ()) -> list[str]:
    """04 §15 O10 on the page's stored files: no text in them holds a preview-only string (exact, white space joined).
    An ordinary phrase on the exceptions list (whole words) is not a hit; the rest of the text is still read."""
    if not words:
        return ["registry/copy.yaml has no preview_only list: nothing can be checked"]
    fails = []
    ordinary = re.compile("|".join(rf"\b{re.escape(e)}\b" for e in exceptions)) if exceptions else None

    def walk(node: Any, where: str) -> None:
        if isinstance(node, Mapping):
            for k, v in node.items():
                walk(v, f"{where}.{k}")
        elif isinstance(node, (list, tuple)):
            for n, v in enumerate(node):
                walk(v, f"{where}[{n}]")
        elif isinstance(node, str):
            text = " ".join(node.split())
            if ordinary:
                text = ordinary.sub("\x00", text)
            fails.extend(f"{DASHBOARD}{where} holds {w!r}, a preview-only text" for w in words if w in text)

    for key, name in (("page", "spec.json"), ("data", "data.json"), ("provenance", "provenance.json")):
        walk(dashboard.get(key) or {}, name)
    return fails


def _item(item: Any) -> str:
    """The words of one item of block 5b (read here, not by step 12's renderer)."""
    if not isinstance(item, Mapping):
        return str(item)
    for key in ("text", "label", "line", "title", "reason"):
        if item.get(key):
            return str(item[key])
    return ", ".join(v for v in item.values() if isinstance(v, str))


def _cells(row: str) -> list[str]:
    return [plain(c.replace("\\|", "|")) for c in re.split(r"(?<!\\)\|", row.strip())[1:-1]]


def g6_6_data(filled_md: str, dashboard: Mapping[str, Any], copy: Mapping[str, str], titles: Mapping[str, str]
              ) -> list[str]:
    """G6-6 (04 §15) on the page's stored files: block 5b in spec.json and the playbook's printed section 2a hold the
    same forecasts, forecast effects and reasons, string for string, none more and none less."""
    body = next((b for h, b in _sections(filled_md) if h == f"## {titles['s2a']}"), None)
    wc = (dashboard.get("page") or {}).get("whats_coming")
    if not isinstance(wc, Mapping) or wc.get("state") not in ("ok", "off"):
        return [f"{DASHBOARD}spec.json holds no block 5b"]
    if body is None:
        return ["the playbook has no section 2a"]
    block = wc.get("block") if wc["state"] == "ok" else {}
    if not isinstance(block, Mapping):
        return [f"{DASHBOARD}block 5b is on but holds nothing"]

    parts: dict[str, list[str]] = {"": []}
    name = ""
    for line in body.splitlines():
        if line.startswith("### "):
            name = line[4:].strip()
            parts[name] = []
        else:
            parts[name].append(line)

    def same(what: str, page: list, printed: list) -> list[str]:
        if page == printed:
            return []
        extra = [x for x in page if x not in printed] or [x for x in printed if x not in page] or page
        return [f"{DASHBOARD}{what} differ between block 5b ({len(page)}) and section 2a ({len(printed)}): "
                f"{str(extra[0])[:120]!r}"]

    def lines(key: str) -> list[str]:
        return [plain(ln) for ln in parts.get(copy[key], []) if ln.strip()]

    foot = [plain(_item(block["foot"]))] if block.get("foot") else []        # the note ends section 2a's last part
    cols = ("label", "range_summary", "track_record", "method_line")
    rows = [ln for ln in parts.get(copy["section_2a_forecasts_heading"], []) if ln.startswith("|")][2:]
    fails = same("the forecasts", [[plain(_item(s.get(k) or "")) for k in cols] for s in block.get("series") or []],
                 [_cells(r) for r in rows])
    cant = []
    for x in block.get("cant_forecast") or []:          # 15 §8.6: what, the reason and what would fix it
        t = _item(x.get("label") or x) if isinstance(x, Mapping) else _item(x)
        if isinstance(x, Mapping) and x.get("reason_text"):
            t += f": {x['reason_text']}"
        if isinstance(x, Mapping) and x.get("fix"):
            t += f" {x['fix']}"
        cant.append(plain(f"- {t}"))
    fails += same("the series with no forecast", cant,
                  [ln for ln in lines("section_2a_cant_heading") if ln.startswith("- ")])
    lc = block.get("lastcheck")
    last = []                                           # 15 §8.7: summary, one line per checked item, note
    if isinstance(lc, Mapping):
        last += [plain(str(lc["summary"]))] if lc.get("summary") else []
        last += [plain(f"- {x['line']}") for x in [*(lc.get("forecasts") or []), *(lc.get("impacts") or [])]
                 if isinstance(x, Mapping) and x.get("line")]
        last += [plain(str(lc["note"]))] if lc.get("note") else []
    elif lc:
        last = [plain(_item(lc))]
    fails += same("the checks of the last forecast", last,
                  [ln for ln in lines("section_2a_lastcheck_heading") if ln not in foot])
    if wc["state"] == "ok":
        tail = [plain(ln) for ln in body.splitlines() if ln.strip()][-1:]
        # no forecast shown: neither side prints the note, and section 2a ends on a line compared above
        if not foot and tail and (tail[0] in cant or tail[0] in last):
            tail = []
        fails += same("the notes", foot, tail)

    chunks = re.split(r"(?m)^#### ", "\n".join(parts.get(copy["section_2a_impacts_heading"], [])))[1:]
    impacts = block.get("impacts") or []
    fails += same("the forecast effects", [plain(i.get("label") or "") for i in impacts],
                  [plain(c.split("\n", 1)[0]) for c in chunks])
    if len(chunks) != len(impacts):
        return fails
    for imp, chunk in zip(impacts, chunks):
        facts = imp.get("facts") or {}
        sev = f"{imp['severity_label']} · " if imp.get("severity_label") else ""
        want = [f"{sev}{copy['section_2a_forecast_word']}. {imp.get('headline') or ''}"]
        want += [f"- {copy['section_2a_' + k]}: {_item(facts[k])}" for k in ("when", "how_likely", "how_big")
                 if facts.get(k)]
        if imp.get("why"):
            want.append(f"{copy['section_2a_why']}: {_item(imp['why'])}")
        if imp.get("proof"):
            want.append(f"{copy['section_2a_proof']}: " + "; ".join(_item(p) for p in imp["proof"]))
        if imp.get("assumptions"):
            want += [f"{copy['section_2a_assumptions']}:"] + [f"- {_item(a)}" for a in imp["assumptions"]]
        if imp.get("actions"):
            want.append(f"{copy['section_2a_actions']}:")
        for n, a in enumerate(imp.get("actions") or [], start=1):
            bits = [_item(a.get("text") or "")]
            for key, slot in (("who", "‹who›"), ("by", "‹by›")):
                if a.get(key):
                    bits.append(copy[f"section_2a_{key}"].replace(slot, str(a[key])))
            if a.get("effect"):
                bits.append(_item(a["effect"]))
            if a.get("strength"):
                bits.append(copy["section_2a_recommendation"].replace("‹strength›", str(a["strength"])))
            want.append(f"{n}. " + " ".join(bits))
        if imp.get("all_done"):
            want.append(_item(imp["all_done"]))
        printed = [plain(ln) for ln in chunk.split("\n")[1:] if ln.strip()]
        fails += same(f"the texts of {imp.get('label')!r}", [plain(w) for w in want],
                      [ln for ln in printed if ln not in foot])
    return fails


def block5b_strings(block: Mapping[str, Any]) -> list[tuple[str, str]]:
    """Block 5b's served values in the order the page draws them, keyed as the page marks them (`data-fc`): exactly
    the strings section 2a prints for each (pg.render.document._txt). G6-6 on the drawn page compares the browser's
    text with this list and with section 2a."""
    out: list[tuple[str, str]] = []

    def add(key: str, v: Any) -> None:
        t = plain(_item(v)) if v not in (None, "") else ""
        if t:
            out.append((key, t))

    lc = block.get("lastcheck")
    if isinstance(lc, Mapping):
        add("lastcheck", lc.get("title"))
        add("lastcheck.summary", lc.get("summary"))
        for x in [*(lc.get("forecasts") or []), *(lc.get("impacts") or [])]:
            add("lastcheck.result", x.get("line") if isinstance(x, Mapping) else x)
        add("lastcheck.note", lc.get("note"))
    elif lc:
        add("lastcheck", lc)
    for s in block.get("series") or []:
        for k in ("label", "range_summary", "track_record", "method_line"):
            add(f"series.{k}", s.get(k))
    for imp in block.get("impacts") or []:
        facts = imp.get("facts") or {}
        add("impact.label", imp.get("label"))
        add("impact.severity_label", imp.get("severity_label"))
        add("impact.headline", imp.get("headline"))
        for k in ("when", "how_likely", "how_big"):
            add(f"impact.{k}", facts.get(k))
        add("impact.why", imp.get("why"))
        for pr in imp.get("proof") or []:
            add("impact.proof", (pr.get("printed") or pr.get("printed_value") or pr.get("display"))
                if isinstance(pr, Mapping) else pr)
        for a in imp.get("assumptions") or []:
            add("impact.assumption", a)
        for a in imp.get("actions") or []:
            for k in ("text", "who", "by", "effect", "strength"):
                add(f"action.{k}", a.get(k))
        add("impact.all_done", imp.get("all_done"))
    for c in block.get("cant_forecast") or []:
        if isinstance(c, Mapping):
            add("cant", c.get("label") or c)
            add("cant.reason", c.get("reason_text"))
            add("cant.fix", c.get("fix"))
        else:
            add("cant", c)
    add("foot", block.get("foot"))
    return out


def g6_6_drawn(filled_md: str, page: Mapping[str, Any], drawn: list[tuple[str, str]] | None,
               titles: Mapping[str, str]) -> list[str]:
    """G6-6 (04 §15; 15 §18) on the page drawn in the browser (plan 2026-11-27 gap 3.3): block 5b as drawn shows
    the very strings spec.json holds for it, in order, none more and none less, and each of them is printed in the
    playbook's section 2a. A block 5b the page did not draw fails; one drawn while it is off fails."""
    wc = page.get("whats_coming")
    block = wc.get("block") if isinstance(wc, Mapping) and wc.get("state") == "ok" else None
    if not isinstance(block, Mapping):
        return [f"the page draws block 5b ({len(drawn)} forecast texts), but it is off"] if drawn else []
    if drawn is None:
        return ["the page did not draw block 5b, but it holds forecasts"]
    want = block5b_strings(block)
    got = [(k, plain(t)) for k, t in drawn]
    fails = []
    if got != want:
        i = next((n for n, (a, b) in enumerate(zip(got, want)) if a != b), min(len(got), len(want)))
        w = f"{want[i][0]} {want[i][1][:100]!r}" if i < len(want) else "nothing more"
        g = f"{got[i][0]} {got[i][1][:100]!r}" if i < len(got) else "nothing more"
        fails.append(f"block 5b as drawn differs from spec.json ({len(got)} texts drawn, {len(want)} held): at text "
                     f"{i + 1} the page shows {g} where spec.json holds {w}")
    body = next((b for h, b in _sections(filled_md) if h == f"## {titles['s2a']}"), None)
    if body is None:
        return fails + ["the playbook has no section 2a"]
    hay = " ".join(plain(body.replace("\\|", "|")).split())
    missing = [f"{k} {t[:100]!r}" for k, t in dict.fromkeys(got) if " ".join(t.split()) not in hay]
    if missing:
        fails.append(f"{len(missing)} text(s) drawn in block 5b are not printed in section 2a, first: {missing[0]}")
    return fails


SCENARIOS = ("cautious", "expected", "ambitious")
PROJECTION_ROWS = ("problem", "gain", "revenue", "cash_once", "hours")      # section 12's table, in its order


def _projection_cells(view: Mapping[str, Any], copy: Mapping[str, str]) -> list[list[str]]:
    """The cells section 12's table must print for one solution, worked out from block 7's own client view in
    spec.json at the three presets (read here, not by step 12's renderer): before → after on the problem row,
    "= N full-time people" after the hours, "Can't work this out" where block 7 shows no figure."""
    proj = view.get("projection") or {}

    def out(sc: str, oid: str) -> Mapping[str, Any] | None:
        return next((o for o in (proj.get(sc) or {}).get("outputs") or [] if o.get("id") == oid), None)

    def text(o: Mapping[str, Any] | None, sc: str, oid: str) -> str:
        if o is None or o.get("internal"):
            return copy["cannot_compute"]
        if o.get("state") != "ok" or not o.get("display"):
            return copy.get(o.get("copy_key") or "") or copy["cannot_compute"]
        t = str(o["display"])
        if oid == "problem" and o.get("before_display"):
            t = f"{o['before_display']} → {t}"
        people = out(sc, "people") if oid == "hours" else None
        if people and people.get("state") == "ok" and people.get("display"):
            t = f"{t} = {people['display']}"
        return t

    rows = []
    for oid in PROJECTION_ROWS:
        outs = [out(sc, oid) for sc in SCENARIOS]
        if any(o is not None for o in outs):
            rows.append([plain(text(o, sc, oid)) for o, sc in zip(outs, SCENARIOS)])
    return rows


def g6_5_data(filled_md: str, dashboard: Mapping[str, Any], copy: Mapping[str, str], titles: Mapping[str, str]
              ) -> list[str]:
    """G6-5 (04 §15) on the page's stored files: for every solution shown, the playbook's static three-scenario table
    in section 12 equals block 7's projection in spec.json at Cautious, Expected and Ambitious, string for string, and
    section 12 and block 7 show the same solutions (by their tab words, 10 §2.2)."""
    fixes = (dashboard.get("page") or {}).get("fixes")
    if not isinstance(fixes, Mapping) or fixes.get("state") not in ("tabs", "none"):
        return [f"{DASHBOARD}spec.json holds no block 7"]
    tabs = list(fixes.get("tabs") or []) if fixes["state"] == "tabs" else []
    body = next((b for h, b in _sections(filled_md) if h == f"## {titles['s12']}"), None)
    if body is None:
        return [f"{DASHBOARD}block 7 shows {len(tabs)} solution(s) and the playbook has no section 12"] if tabs else []
    head = [plain(copy[f"projection_col_{s}"]) for s in SCENARIOS]

    def tables(md: str) -> list[list[list[str]]]:
        found, lines = [], md.splitlines()
        for i, ln in enumerate(lines):
            if ln.startswith("|") and _cells(ln)[1:] == head:
                rows = []
                for row in lines[i + 2:]:
                    if not row.startswith("|"):
                        break
                    rows.append(_cells(row)[1:])
                found.append(rows)
        return found

    parts = re.split(r"(?m)^### (.*)$", body)
    by_tab = {plain(parts[i].strip()): parts[i + 1] for i in range(1, len(parts) - 1, 2)}
    fails = []
    labels = [plain(str(t.get("label") or "")) for t in tabs]
    if any(not lb for lb in labels):
        if len(tabs) != 1:
            return [f"{DASHBOARD}a block 7 tab has no words, so its projection cannot be matched to section 12"]
        printed = {"": body}
        labels = [""]
    else:
        printed = {k: v for k, v in by_tab.items() if tables(v)}
        fails += [f"section 12 shows a solution block 7 does not: {k!r}" for k in printed if k not in labels]
    for tab, label in zip(tabs, labels):
        if label not in printed:
            fails.append(f"{DASHBOARD}block 7 shows a solution section 12 does not: {label or tab.get('solution_id')!r}")
            continue
        found = tables(printed[label])
        if len(found) != 1:
            fails.append(f"section 12 prints {len(found)} projection tables for {label!r}, not one")
            continue
        want = _projection_cells(tab.get("view") or {}, copy)
        if want != found[0]:
            diff = next(((r, c) for r, (w, f) in enumerate(zip(want, found[0])) for c, (x, y) in
                         enumerate(zip(w, f)) if x != y), None)
            where = (f"row {diff[0] + 1}, {SCENARIOS[diff[1]].title()}: block 7 {want[diff[0]][diff[1]]!r}, "
                     f"section 12 {found[0][diff[0]][diff[1]]!r}") if diff else \
                f"block 7 has {len(want)} rows, section 12 {len(found[0])}"
            fails.append(f"{DASHBOARD}the projection of {label or tab.get('solution_id')!r} differs: {where}")
    return fails


def g6_3(render_map, dashboard: Mapping[str, Any]) -> list[str]:
    figs = dashboard.get("figures") or {}
    fails = []
    for e in figure_entries(render_map):
        parsed = V.parse(e["raw"])
        if parsed is None or parsed[0] != "m" or parsed[1]["options"].get("alt"):
            continue
        tags = {f.get("tag") for f in dashboard_twins(figs, parsed[1])}
        if tags and e.get("tag") not in tags:
            fails.append(f"{DASHBOARD}{parsed[1]['id']}@{parsed[1].get('period')} is labelled "
                         f"{' or '.join(map(str, sorted(tags, key=str)))}, the playbook labels it {e.get('tag')}")
    return fails


# the PDF contents page prints "<title> ........ <page>" (document._CSS `nav.toc a::after`); Word's contents field
# holds the titles only (Word adds the numbers when it updates the field): the leader and the number are pagination
LEADER = re.compile(r"[ \t]*\.{3,}[ \t.]*\d+[ \t]*$")


def _lines(text: str) -> list[str]:
    return re.split(r"\r\n|\r|\n", text)


def _without_leaders(page: str) -> str:
    """A contents page (at least half its lines end in a dot leader and a number) without them; any other page as
    it is."""
    lines = [ln for ln in _lines(page) if ln.strip()]
    hits = sum(1 for ln in lines if LEADER.search(ln))
    if not hits or hits * 2 < len(lines):
        return page
    return "\n".join(LEADER.sub("", ln) for ln in _lines(page))


def g6_4(docx_text: str, pdf_text: str, drop: list[str]) -> list[str]:
    """DOCX ≡ PDF apart from pagination: the texts without white space, page numbers, the running footer (wherever
    the PDF wraps its lines) and the contents page's dot leaders and page numbers (the PDF's pages are split at form
    feeds, readers.pdf_text). Every other character must be the same."""
    gaps = [re.compile(r"\s*".join(re.escape(ch) for ch in re.sub(r"\s+", "", d))) for d in drop if d.strip()]

    def squash(t: str) -> str:
        for g in gaps:
            t = g.sub("", t)
        t = "\n".join(_without_leaders(p) for p in t.split("\f"))
        t = re.sub(r"(?m)^\s*\d+\s*$", "", t)
        return re.sub(r"\s+", "", plain(t))
    # A list's bullets are list formatting in Word (no character in the text) but drawn glyphs in the PDF, which the
    # PDF reader returns together at the end of each page (J-2026-41D95A, 2026-12-05: "unchecked.•••••••Ask"). A line
    # holding only a bullet glyph is list formatting, so it is left out of the PDF side, as Word leaves it out.
    pdf_text = re.sub(r"(?m)^[ \t]*[•◦▪‣][ \t]*\r?$", "", pdf_text or "")
    a, b = squash(docx_text), squash(pdf_text)
    if a == b:
        return []
    i = next((n for n, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    return [f"the Word and PDF texts differ at character {i}: {a[max(0, i - 30):i + 30]!r} vs "
            f"{b[max(0, i - 30):i + 30]!r}"]


# --- O2: the registry's declarations hold on the locked model (Task G2) --------------------------------------------

def o2(model: Mapping[str, Any], defs: Mapping[str, Mapping[str, Any]],
       rows: Mapping[str, Mapping[str, Any]] | None = None) -> list[str]:
    """Every figure of the locked model is a registered metric of the registry's type, with a known status, the tag
    that status gives, and its value stored as the model contract says (04 §10.3, §10.4 rule 2, §7.3). `rows` are the
    registry's aliases and table rows, as the input gate reads them (crosscheck.registry_rows, Task G3)."""
    rows = rows or {}
    from pg.analysis.input_gate import contract

    fails = []
    for row in model.get("metrics") or []:
        if not isinstance(row, Mapping):
            fails.append("a model entry is not an object")
            continue
        mid, pid = row.get("id"), row.get("period")
        name = f"{mid}@{pid}"
        base = str(mid or "").split("[", 1)[0]
        d = defs.get(mid) if mid in defs else defs.get(base)
        if d is None:
            d = rows.get(str(mid)) or rows.get(f"{base}[*]")
        if d is None:
            fails.append(f"{name}: not a metric in the registry")
            continue
        if d.get("type") and row.get("type") != d.get("type"):
            fails.append(f"{name}: the model says type {row.get('type')!r}, the registry {d.get('type')!r}")
            continue
        if row.get("status") not in contract.STATUS_TAG:
            fails.append(f"{name}: unknown status {row.get('status')!r}")
            continue
        if row.get("tag") != contract.STATUS_TAG[row["status"]]:
            fails.append(f"{name}: tagged {row.get('tag')!r}, status {row['status']} gives "
                         f"{contract.STATUS_TAG[row['status']]!r}")
            continue
        problem = contract.value_problem(str(row.get("type") or ""), row["status"], row.get("value"))
        if problem:
            fails.append(f"{name}: {problem}")
    return fails


def o2_record(model: Mapping[str, Any], record: Mapping[str, Any]) -> list[str]:
    """The model is the one that was locked: its fingerprint, worked out from its content, is its own and the job's
    current version's; it was built with the job's metric registry (as its version row and its own text say)."""
    from pg.analysis.input_gate.contract import model_sha256

    sha, fails = model_sha256(dict(model)), []
    if sha != model.get("efm_sha256") or sha != record.get("efm_sha256"):
        fails.append("the locked model's fingerprint does not match its content or the job's current version")
    own = str((model.get("built_from") or {}).get("registry") or "").rsplit(":", 1)[-1]
    if not record.get("job_registry_sha"):
        fails.append("the job does not record which metric registry it uses")
    elif not (record["job_registry_sha"] == record.get("registry_sha") == own):
        fails.append("the locked model was built with another metric registry than the job's")
    return fails


def o6_docx(docx_path, filled_md: str) -> list[str]:
    """Every heading of the filled text is a heading of the Word file, in order, and it has every table."""
    from pg.render.crosscheck import readers

    got = iter(readers.docx_headings(docx_path))
    lost = [h for h in readers.markdown_headings(filled_md) if not any(h == g for g in got)]
    fails = [f"headings missing or out of order in the Word file: {'; '.join(lost[:3])}"] if lost else []
    have, want = readers.docx_table_count(docx_path), readers.markdown_table_count(filled_md)
    if have < want:
        fails.append(f"the Word file has {have} table(s), the playbook {want}")
    return fails


STEP8_TABLES = ("category_out", "category_in", "month_wise")
STEP8_PART = "the step-8 identities (X-01 to X-05) and blocking X-tests"


def o2_xtests(model: Mapping[str, Any]) -> tuple[list[str], str | None, int]:
    """O2's second part (Task G3; default reading, owner can change): on the final model, (a) every blocking X-test
    row step 8 recorded is settled by G8's own rule (pg.xtests.xtest_settled), and (b) step 8's identities are run
    again with step 8's own code (pg.xtests.identity_rows): categories = money out, the splits, sales by month,
    sources = uses (opening + in - out = closing) and closing = next opening. Returns (failures, pending reason or
    None, rows run again). The go-ahead answers for years with no bank records are the ones step 8 recorded in the
    model's rows; the operating categories are the labels registry's."""
    from pg.labels.registry import load_labels
    from pg.xtests import GO_AHEAD, identity_rows, xtest_settled

    stored = [x for x in model.get("xtests") or [] if isinstance(x, Mapping) and x.get("type") == "block"]

    def g8_ok(x) -> bool:
        """G8's own rule (pg.efm.step8.gate8): X-01, X-04 and X-05 settled; every other blocking row not failed (a
        row not measurable for want of records stays listed for sign-off, as at step 8). Person's approval
        2026-12-05, J-2026-41D95A; PROGRESS D167, owner to confirm."""
        return xtest_settled(x) if x.get("id") in ("X-01", "X-04", "X-05") else x.get("result") != "fail"

    fails = [f"blocking X-test {x.get('id')}@{x.get('period')} in the final model is {x.get('result')!r}, not settled"
             for x in stored if not g8_ok(x)]
    tables = model.get("tables") or {}
    missing = [t for t in STEP8_TABLES if not isinstance(tables.get(t), Mapping)]
    if missing:
        return fails, (f"the final model holds no step-8 table {', '.join(missing)}, so X-01 to X-05 cannot be run "
                       "again on it"), 0
    fys = [p for p in model.get("periods") or [] if p in tables["category_out"] and p != "ALL"]
    metrics = {(m.get("id"), m.get("period")): m for m in model.get("metrics") or [] if isinstance(m, Mapping)}
    job = "final-model"
    facts = [{"kind": "question_answer", "status": "active", "recorded_by": "step 8", "job_id": job,
              "subject": f"xtest:no_bank_records@{y}", "value": {"v": GO_AHEAD}, "fact_id": fid}
             for x in stored for y, fid in zip(x["detail"].get("years_without_bank_records") or [],
                                               x["detail"].get("go_ahead_facts") or [])]
    operating = {k for k, c in load_labels().categories.items() if c.operating}
    try:
        rows = identity_rows(metrics, dict(tables), fys, facts, operating=operating, job_id=job)
    except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
        return fails + [f"the step-8 identities could not be run again on the final model ({type(exc).__name__}: "
                        f"{exc})"], None, 0
    recorded = {(x.get("id"), x.get("period")): x.get("result") for x in stored}
    for x in rows:
        if x["type"] != "block":
            continue
        key = (x["id"], x["period"])
        if not g8_ok(x):
            shown = {k: v for k, v in x["detail"].items() if k != "reason"}
            fails.append(f"step-8 identity {x['id']}@{x['period']} run again on the final model: {x['result']} "
                         f"{shown}")
        elif key in recorded and recorded[key] != x["result"]:
            fails.append(f"step-8 identity {x['id']}@{x['period']}: step 8 recorded {recorded[key]!r}, the final "
                         f"model gives {x['result']!r}")
    return fails, None, len(rows)


# --- O3: every printed figure carries its V/D/A tag (the playbook part; the dashboard DOM part is pending) ---------

def o3(render_map, model: Mapping[str, Any]) -> list[str]:
    """Each figure the playbook prints has a V, D or A tag in the render map, and a metric figure's tag is the one
    its status in the locked model gives."""
    from pg.analysis.input_gate import contract

    rows = {(m.get("id"), m.get("period")): m for m in model.get("metrics") or [] if isinstance(m, Mapping)}
    fails = []
    for e in figure_entries(render_map):
        parsed = V.parse(e["raw"])
        is_target = e["raw"].startswith("{{block:target_and_date:")
        if not is_target and (parsed is None or parsed[0] not in FIGURE_KINDS_WITH_NOTES):
            continue
        if parsed is not None and parsed[0] == "m":
            row = rows.get((parsed[1]["id"], parsed[1].get("period")))
            if row is not None and row.get("status") == "not_measurable":
                continue                                               # prints the "not measurable" words, no number
            if row is not None and not parsed[1]["options"].get("alt"):
                want = contract.STATUS_TAG.get(row.get("status"))
                if e.get("tag") != want:
                    fails.append(placed(e["section"], f"{e['raw']} in {e['section']}: tagged {e.get('tag')!r}, the "
                                                  f"locked model's status {row.get('status')} gives {want!r}"))
                    continue
        if e.get("tag") not in ("V", "D", "A"):
            fails.append(placed(e["section"], f"{e['raw']} in {e['section']}: printed without a V, D or A tag"))
    return fails


# --- O8: red-team status clear on the current locked model (04 §13.4) ---------------------------------------------

RED_TEAM_CLOSED = ("fixed_verified", "caveat_printed", "judged")


def o8(red_team: Mapping[str, Any], efm_sha256: str) -> list[str]:
    """Step 11 passed on this locked model; no blocker or major issue is open or replied; every judgment issue was
    judged by a person; every issue is in a known state. Minor issues stay logged (G11 lets them pass)."""
    from pg.attack.ledger import BLOCKING

    step = red_team.get("step") or {}
    if not step:
        return ["the red team (step 11) has not run on this job"]
    fails = []
    if step.get("status") != "passed":
        fails.append(f"the red team (step 11) is {step.get('status')!r}, not passed")
    if step.get("efm_sha256") != efm_sha256:
        fails.append("the red team (step 11) checked another version of the locked model")
    for i in red_team.get("issues") or []:
        st = i.get("status")
        label = f"{i.get('id')} ({i.get('severity')}, {i.get('finding_kind')})"
        if st not in ("open", "replied") + RED_TEAM_CLOSED:
            fails.append(f"{label}: unknown state {st!r}")
        elif i.get("severity") in BLOCKING and st in ("open", "replied"):
            fails.append(f"{label} is still {st}")
        elif i.get("kind") == "judgment" and st in ("open", "replied"):
            fails.append(f"{label}: a judgment issue no person has judged")
    return fails


# --- O9: no open blocking question (unanswered ones became assumptions; 04 §11.3, item 92) -------------------------

def o9(questions) -> list[str]:
    from pg.db.queries.analysis_input_gate import OPEN_QUESTION

    return [f"question {q.get('ordinal') or q.get('id')} ({q.get('kind')}) is still {q.get('status')}: "
            "it is neither answered nor turned into an assumption"
            for q in questions or [] if q.get("status") in OPEN_QUESTION]


# --- block 6 against the playbook's radar part (plan 2026-11-27 gap 3.6; 11 §3.11) -------------------------------

def block6_of(page: Mapping[str, Any], items: list[Mapping[str, Any]] | None = None) -> dict | None:
    """spec.json's block 6 as `content.radar_problems` reads block 6: included when it shows items, "no_items" when
    it is empty, left out when the radar was off. `items` replaces the spec's items (the drawn ones)."""
    rad = page.get("radar") if isinstance(page, Mapping) else None
    if not isinstance(rad, Mapping) or rad.get("state") == "off":
        return None if not isinstance(rad, Mapping) else {"include": False, "reason": rad.get("reason") or "radar_off",
                                                          "items": []}
    if items is None:
        items = [dict(i, order=str(n)) for n, i in enumerate(rad.get("items") or [], 1)]
    return {"include": bool(items), "reason": None if items else "no_items", "items": list(items)}


def radar_data(filled_md: str, dashboard: Mapping[str, Any], copy: Mapping[str, str],
               titles: Mapping[str, str]) -> list[str]:
    """spec.json's block 6 (what the page draws) shows exactly the playbook's radar part: the same items in the same
    order, each with its headline, figure, proof values and next step."""
    from pg.render import content

    return [p.message for p in content.radar_problems(filled_md, block6_of(dashboard.get("page") or {}), copy,
                                                      titles["s2"])]


def radar_drawn(filled_md: str, page: Mapping[str, Any], drawn_items: list[Mapping[str, Any]] | None,
                copy: Mapping[str, str], titles: Mapping[str, str]) -> list[str]:
    """Block 6 as the browser drew it shows exactly the playbook's radar part. A spec block 6 with items that the page
    did not draw fails; a drawn block 6 with the radar off fails."""
    from pg.render import content

    spec = block6_of(page)
    if spec is None or not spec.get("include"):
        if drawn_items:
            return [f"the page draws {len(drawn_items)} radar item(s), but block 6 holds none"]
        return [p.message for p in content.radar_problems(filled_md, spec, copy, titles["s2"])]
    if drawn_items is None:
        return ["the page did not draw block 6, but it holds radar items"]
    return [p.message for p in content.radar_problems(filled_md, block6_of(page, drawn_items), copy, titles["s2"])]


def x16_storyline(playbook_md: str, model: Mapping[str, Any], render_map: Mapping[str, Any] | None = None) -> list[str]:
    """X-16, steps 12-13's part (04 §10.5, lesson 14): for every period where step 8 found a net loan repayment and
    tied its sources-and-uses table (an X-16 row that passed with a finding), the playbook says what funded it: it
    cites that period's table, `{{t:sources_uses@<period>}}`, which is how the code-written finding prints the table
    (pg.xtests.x16_finding). A period whose X-16 row is not measurable or failed is step 8's to block, not this
    check's."""
    import json
    import re

    # the table printed in the text ({{t:sources_uses@P}}) or cited by a claim the render map recorded
    cited = set(re.findall(r"t:sources_uses@([A-Za-z0-9_-]+)", playbook_md + json.dumps(render_map or {})))
    missing = []
    for row in model.get("xtests") or []:
        if row.get("id") != "X-16" or row.get("result") != "pass":
            continue
        detail = row.get("detail") or row
        if not detail.get("finding"):
            continue
        if row.get("period") not in cited:
            missing.append(f"{row.get('period')}: loan repayments were larger than new borrowing, but the playbook "
                           f"does not say what paid for them (cite {{{{t:sources_uses@{row.get('period')}}}}})")
    return missing
