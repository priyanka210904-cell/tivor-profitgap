"""`dashspec.build` and the code half of the dashboard self-test, for step 12b (04 step 12b, §19.2b, §19.3, §19.4;
09 §3.7, §5.6; CLAUDE.md N1, N2, §9.2 items 24, 114, 116-118, 122).

    inputs = load_inputs(conn, job, ctx)         # the hand-off, the tested panel, the question, the fingerprint
    built = build(layout, ctx, inputs, version=1)   # the client-facing dashboard.spec.v1 instance (a dict)
    result = self_test(built, ctx)               # {"ran": [...], "not_run": [...], "passed": bool}

`build` is pure and deterministic (the same inputs give the same bytes; no clock, no randomness). It never writes a
number: every figure is a figure object made by code from the locked model (04 §19.3), and placeholders in the
AI-written titles, findings and chips are resolved by code into rich text (text runs and figure objects).

What is built here (honest state, 2026-11-20):
- every frame block, in the fixed order of 04 §19.2b (H, 1, 2, 3, 4, 5, 5b, 6, 7, 8, F);
- block 1 from step 12's tested Solution panel and the shown plan actions (pg.prescribe.handoff.writer_data);
- block 2 (the question, the chips), block 3 (key-number tiles), block 4 (money basics: the equation is checked);
- block 5: every module in order with its title, subtitle, finding (rich text), proof and the figure objects of its
  metric refs; each branch gap as "Not measurable from these files: ...";
- blocks 5b, 6, 7 and 8 from the hand-off (shown impacts, shown radar items, client-visible solutions, data notes).
NOT built (recorded in the instance and by the self-test as "not run", never as passed):
- the chart data of the sections pg.prescribe.chartdata has no rule for: `data.state = "not_built"`;
- `schemas/api/dashboard.spec.v1.json` is not in the repo, so the instance is not schema-validated;
- the browser run of `PG.selfTest()` (headless Chromium) and the rules that need the drawn page or chart data
  (SELF-03, SELF-20 to SELF-37, SELF-47, the client render-mode check of 09 §7.9).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Any

from pg.core.errors import TivorError

SCHEMA = "dashboard.spec.v1"
FRAME = ("header", "solutions_panel", "question", "key_numbers", "money_basics", "evidence", "whats_coming",
         "radar", "fixes", "notes", "footer")               # 04 §19.2b: H, 1, 2, 3, 4, 5, 5b, 6, 7, 8, F
# Quarterly re-check jobs only (change request 2026-11-22 A-8): block "1b Since last time", directly under block 1.
RECHECK_FRAME = FRAME[:2] + ("since_last_time",) + FRAME[2:]


def frame_for(built: dict) -> list[str]:
    return list(RECHECK_FRAME if built.get("since_last_time") else FRAME)
NOT_MEASURABLE = "Not measurable from these files: "
PARTLY = "Answered only in part from these files; to show the rest we need: "
# A branch answered in words by verified findings alone, whose answer is the list of records the files lack
# ("what the files cannot show", J-2026-41D95A try 15: "Proved in part" read weaker than its VERIFIED finding)
NOT_IN_FILES = "These files do not include: "
# Internal words AI text carried onto the client page (J-2026-41D95A try 15, plain_words), swapped for plain
# words of the same meaning; longest first so "code-run figure" is not cut by a shorter phrase
CLIENT_WORDS = (("no code-run figure", "no worked-out figure"), ("code-run figure", "worked-out figure"),
                ("code shows", "our checks show"), ("code found", "our checks found"),
                ("code checked", "our checks confirmed"), ("code confirmed", "our checks confirmed"),
                # try 16: process talk the client cannot act on; an unanswered label question leaves its payments
                # unsorted and counted as an assumption (CLAUDE.md item 92), which is what the client is told
                ("some label questions were not answered, so the cautious choice was used for them",
                 "some questions on how to sort payments were not answered, so those payments stay unsorted and "
                 "are counted as an assumption"),
                ("label questions", "questions on how to sort payments"),
                ("in the job", "in the files you sent"))
# Proof labels beside a figure that Money basics shows on a different basis (try 15: "Money out (bank)" sat
# beside the own-transfers-included total with no word on the difference)
PROOF_NAMES = {"money_out": "Money out (bank, own transfers left out)",
               "money_in": "Money in (bank, own transfers left out)"}
NOT_AN_AUDIT = "These figures come from the files you sent. This is not an audit."
OWNER_FORMULA_DIFFERS = ("{period}: the owner's own way of working out profit gives a different result from the "
                         "standard margin before interest.")       # 04 §8, R-103, 06 W-17: shown, never hidden


def _year_label(period_id: str) -> str:
    """A year in words for a note (CLAUDE.md §9.3): FY2025 -> "FY 2025", FY24-25 -> "FY 2024-25", ALL -> "All years"."""
    if period_id == "ALL":
        return "All years"
    m = re.fullmatch(r"FY(\d{4})", period_id or "")
    if m:
        return f"FY {m.group(1)}"
    m = re.fullmatch(r"FY(\d{2})-(\d{2})", period_id or "")
    return f"FY 20{m.group(1)}-{m.group(2)}" if m else (period_id or "")


def caveat_notes(caveats) -> list[str]:
    """Block 8's lines from the locked model's caveats, each once, in the model's order. The owner's own P/L
    differing from the standard margin is said with its period and without a figure (figures carry placeholders,
    R-096); every other caveat prints its code-written text."""
    out: list[str] = []
    for c in caveats or ():
        if c.get("kind") == "owner_formula_differs":
            line = OWNER_FORMULA_DIFFERS.format(period=_year_label(str(c.get("period") or "")))
        else:
            line = str(c.get("text") or "").strip()
        if line and line not in out:
            out.append(line)
    return out
CHIP_WORDS = {"proved": "Proved", "disproved": "Disproved", "cant_tell": "Can't tell from this data"}
CHIP_PART_WORDS = {"proved": "Proved in part", "disproved": "Disproved in part"}   # the branch also has a gap
TAGS = ("V", "D", "A")
TAG_OF = {"VERIFIED": "V", "DERIVED": "D", "ASSUMPTION": "A"}
_PH = re.compile(r"\{\{([a-z]+):([^{}]*)\}\}")
_TOKEN = re.compile(r"\{([a-z_]+)\}")
_DIGIT = re.compile(r"\d")
MONEY_BASICS = ("opening_cash", "money_in", "money_out", "closing_cash")
AFTER_INTEREST_INVOICED_ONLY = ("Profit after interest is shown on the invoiced basis only: the money actually received "
                                "from customers could not be matched to their invoices in these files, so the "
                                "cash-received figure is not measurable.")
CHART_DATA_NOTE = "The chart for this section is drawn by the dashboard page; its data is not built on the server yet."
# The self-test rules that need the drawn page or per-type chart data (09 §3.7). Recorded as not run.
NOT_RUN_RULES = {
    "SELF-03": "plan actions strongest first needs the panel's action ranks on the drawn page",
    "SELF-20..SELF-37": "the per-type chart data is not built on the server yet",
    "SELF-47": "the combined-years view is not built yet",
    "PAGE": "the page self-test in a browser (PG.selfTest at build and page load) did not run: no headless browser "
            "here",
    "CLIENT_MODE": "the client render-mode check (09 §7.9) needs the rendered page",
}


# =============================================================== inputs =======================================

@dataclass
class BuildInputs:
    """Everything `build` reads besides the layout and the validation context. Plain data, no connection."""
    job_ref: str
    efm_sha256: str
    registry_sha: str
    currency: str | None
    question: str
    client_name: str
    panel: dict                                   # step 12's solution_panel.json (tested)
    handoff: dict                                 # pg.prescribe.handoff.writer_data(conn, job_id)
    visible_solutions: list[dict] = field(default_factory=list)   # [{solution_id, problem_id}] client-visible
    tree_labels: dict[str, str] = field(default_factory=dict)     # node id -> label (issue tree)
    radar_cap: int = 3
    since_last: dict | None = None                # pg.rediagnosis.view.since_last_time (re-check jobs only)
    names: dict[str, str] = field(default_factory=dict)    # party key -> the name the client's page prints
    trust: str | None = None                      # full | single | look | unverified; None = not settled yet


TRUST_LABELS = {"full": "✓ Fully checked: two sources agree",               # 04 §7.2; U5
                "single": "✓ Checked: one source. Send a second version to make it fully checked.",
                "look": "! Needs a look", "unverified": "✕ Couldn't verify"}
TRUST_ORDER = ("full", "single", "look", "unverified")


def job_trust(conn, job_id: str) -> str | None:
    """04 §7.2: the weakest label among the job's in-scope files and areas. Scans and files a person left out are not
    in scope; a file a person marked couldn't verify is. None while a file has no label yet (never a guess)."""
    levels = [("unverified" if unproven else trust) for trust, unproven in conn.execute(
        """SELECT f.trust::text, EXISTS (SELECT 1 FROM job_steps s WHERE s.file_id = f.id
                                          AND s.status = 'excluded_unproven')
             FROM files f WHERE f.job_id = %s AND f.status NOT IN ('excluded', 'accepted_not_read')
              AND f.trust <> 'not_supported' AND NOT EXISTS (SELECT 1 FROM job_steps s WHERE s.file_id = f.id
                                                              AND s.status = 'excluded')""", (job_id,)).fetchall()]
    if not levels or any(x not in TRUST_ORDER for x in levels):
        return None
    if conn.execute("""SELECT 1 FROM job_steps WHERE job_id = %s AND area_key IS NOT NULL
                         AND status = 'passed_marked'""", (job_id,)).fetchone():
        levels.append("unverified")
    return max(levels, key=TRUST_ORDER.index)


def panel_key(job_id: str, efm_version: int) -> str:
    return f"jobs/{job_id}/write/v{efm_version}/out/solution_panel.json"   # write_step.out_prefix + the file name


def load_inputs(conn, job: dict, ctx, *, registry_sha: str) -> BuildInputs:
    """Reads the build inputs of one job. Raises TivorError INPUTS_NOT_READY when the tested panel is missing."""
    from pg.prescribe import handoff
    from pg.storage import get_bytes

    version = ctx.figs.efm_version
    if version is None:
        raise TivorError("invalid", "INPUTS_NOT_READY", "There are no locked numbers for this job.",
                         "Wait for the numbers to be put together.")
    try:
        panel = json.loads(get_bytes(panel_key(job["id"], version)))
    except (OSError, KeyError, ValueError) as exc:
        raise TivorError("invalid", "INPUTS_NOT_READY", "The checked Solution panel of step 12 is not stored for "
                         "these locked numbers.", "Wait for step 12 to pass on the current locked numbers.") from exc
    row = conn.execute("""SELECT j.code, j.problem_enc, c.name, c.currency, j.settings_snapshot
                          FROM jobs j JOIN clients c ON c.id = j.client_id WHERE j.id = %s""", (job["id"],)).fetchone()
    code, problem, name, client_currency, settings = row
    data = handoff.writer_data(conn, job["id"])
    visible = [{"solution_id": r[0], "problem_id": r[1]} for r in conn.execute(
        """SELECT id::text, problem_id FROM solutions WHERE job_id = %s AND client_visible
             AND status <> 'superseded' ORDER BY ordinal, id""", (job["id"],)).fetchall()]
    sha = _model_sha(conn, job["id"])
    labels = _tree_labels(conn, job["id"], version)
    cap = int(((settings or {}).get("radar_max_items")) or 3)
    from pg.rediagnosis.view import since_last_time
    since = since_last_time(conn, job["id"])
    return BuildInputs(job_ref=code, efm_sha256=sha, registry_sha=registry_sha, currency=client_currency,
                       question=bytes(problem).decode("utf-8", "replace") if problem else "",
                       client_name=name or "", panel=panel, handoff=data, visible_solutions=visible,
                       tree_labels=labels, radar_cap=cap, trust=job_trust(conn, job["id"]),
                       names=_names(conn, job["id"], version), since_last=since)


def _names(conn, job_id: str, version: int) -> dict[str, str]:
    """The client's copy prints real names (§9.2 item 77; D-63 applied); a party with none is left out."""
    from pg.render.load import load_world

    parties = load_world(conn, job_id, version, mode="client").job.parties
    return {k: p["real_name"] for k, p in parties.items() if p.get("real_name")}


def _model_sha(conn, job_id: str) -> str:
    row = conn.execute("""SELECT e.sha256 FROM jobs j JOIN efm_versions e ON e.id = j.current_efm_id
                          WHERE j.id = %s""", (job_id,)).fetchone()
    return bytes(row[0]).hex() if row and row[0] is not None else ""


def _tree_labels(conn, job_id: str, version: int) -> dict[str, str]:
    from services.orchestrator import hooks

    hook = hooks.get("step10_findings")
    subs = hook(conn, job_id, version) if hook else None
    return {n["node_id"]: str(n.get("text") or n["node_id"]) for s in subs or []
            for n in s["payload"].get("tree") or []}


# =============================================================== figures and rich text ========================

def _fmt_short(value: str, currency: str | None) -> str | None:
    from pg.core.format import fmt
    try:
        return fmt(value, "money_short", currency=currency)
    except (ValueError, TypeError, InvalidOperation):
        return None


FILE_PROOF_WHERE = "from your files"      # a file-place proof item: its printed value, never an internal file id
PLACE_KEYS = ("file_id", "page", "line", "sheet", "cell", "row", "field", "part", "path", "xpath")


def place_prov(link: dict) -> str:
    """The id a file-place proof item opens in provenance.json (plan 2026-11-27 gap 3.5, owner's choice (a)): made
    from the place itself, so the same place always opens the same entry, and it names no file."""
    import hashlib

    key = json.dumps({k: str(link[k]) for k in PLACE_KEYS if link.get(k) is not None}, sort_keys=True)
    return "place:" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]


def period_words(period_id: str | None) -> str:
    """A period id in words (CLAUDE.md §9.3 display labels) without the client's calendar: "FY 2025-26",
    "Q1 FY 2025-26", "FY 2025", "Apr 2025", "All years". A US off-cycle year prints without "(ends ...)"; an id of no
    known form prints as it is."""
    import calendar as _cal

    from pg.core import periods as P

    pid = str(period_id or "")
    if pid == P.ALL:
        return "All years"
    m = re.fullmatch(r"M(\d{4})-(\d{2})", pid)
    if m and 1 <= int(m.group(2)) <= 12:
        return f"{_cal.month_abbr[int(m.group(2))]} {m.group(1)}"
    fy, _, q = pid.partition("Q")
    if P._FY_IN.fullmatch(fy):
        a, b = fy[2:].split("-")
        text = f"FY 20{a}-{b}"
    elif P._FY_US.fullmatch(fy):
        text = f"FY {fy[2:]}"
    else:
        return pid
    return f"Q{q} {text}" if q.isdigit() else text


def metric_name(metric_id: str) -> str | None:
    """The registry's plain name of a metric (a proof item prints it beside the figure, never the raw id)."""
    from pg.render.placeholders import registry_metric_defs

    mid = str(metric_id).split("[", 1)[0]
    if mid in PROOF_NAMES:
        return PROOF_NAMES[mid]
    name = (registry_metric_defs().get(mid) or {}).get("display_name")
    return str(name) if name else None


def client_words(value):
    """Every string in `value` (dicts and lists walked) with CLIENT_WORDS swapped, keeping a capital first letter."""
    if isinstance(value, str):
        for old, new in CLIENT_WORDS:
            value = re.sub(r"\b" + re.escape(old) + r"\b", lambda m, new=new: new[0].upper() + new[1:] if m.group(0)[0].isupper()
                           else new, value, flags=re.I)
        return value
    if isinstance(value, list):
        return [client_words(v) for v in value]
    if isinstance(value, dict):
        return {k: client_words(v) for k, v in value.items()}
    return value


def _target_words(line: str) -> str:
    """The card prints "Target and date: ..." before the line, so a line that itself starts "Target and date" drops
    those words ("Target: Target and date set by owner at review" read as a slip, J-2026-41D95A)."""
    rest = re.sub(r"^\s*target and date\s*:?\s*", "", str(line or ""), flags=re.I)
    return rest or str(line or "")


def action_sentence(panel: dict, action: dict) -> str | None:
    """The panel's own sentence stating the action (its `sentence_ref`, 04 §6.7 sentence counting), without heading
    hashes or list marker. None when the ref does not point at a sentence of the stored panel."""
    from pg.render import sentences as S

    n = S.ref_number(str(action.get("sentence_ref") or ""))
    if n is None:
        return None
    hit = next((s for s in S.split(str(panel.get("markdown_with_placeholders") or "")) if s.n == n), None)
    words = S.strip_markup(hit.text) if hit else ""
    return words or None


def chip_state(chip: dict, ftags: dict[str, str], gapped: bool,
               leaves: dict[str, str] | None = None) -> tuple[str, str]:
    """(status, words) a chip is shown with, judged by code from the evidence of its whole branch (09 §5.4;
    J-2026-41D95A's tester judged each branch by every finding and figure under it, while the composer cited some):
    `leaves` = the status of each metric under the branch in the main period (proved / assumption / not_measurable
    / missing). The branch is measured when a cited finding measures a proved figure or a leaf is proved; it is
    whole when every leaf is proved, no cited finding rests on an assumption, no records are missing and it has no gap.
    - measured and whole: "Proved" (or "Disproved" when the composer said so);
    - measured, not whole: "Proved in part";
    - not measured: "Can't tell from this data", unless the composer said proved and a cited finding is verified
      (a branch answered in words, such as what the files cannot show): "Proved in part".
    With no finding tags served, the composer's own status stands."""
    status = str(chip.get("status") or "")
    if not ftags:
        return status, CHIP_WORDS.get(status, status)
    leaves = leaves or {}
    tags = [ftags.get(f, "") for f in chip.get("finding_ids") or []]
    said = "disproved" if status == "disproved" else "proved"
    measured = any(t in ("VERIFIED+m", "DERIVED+m") for t in tags) or "proved" in leaves.values()
    if not measured:
        backed = [t for t in tags if t]
        if (status == "proved" and not leaves and backed
                and all(t.startswith(("VERIFIED", "DERIVED")) for t in backed)):
            return said, CHIP_WORDS[said]                      # answered in words, every cited finding verified
        if status in ("proved", "disproved") and any(t.startswith(("VERIFIED", "DERIVED")) for t in tags):
            return said, CHIP_PART_WORDS[said]
        return "cant_tell", CHIP_WORDS["cant_tell"]
    whole = (not gapped and not chip.get("missing_tpl") and not any(t.startswith("ASSUMPTION") for t in tags)
             and all(v == "proved" for v in leaves.values()))
    return said, (CHIP_WORDS if whole else CHIP_PART_WORDS)[said]


def panel_parts(panel: dict, rt) -> list[dict]:
    """The checked panel cut at its `###` headings, every figure a tagged figure object (J-2026-41D95A's tester: the
    flat text printed figures with no V/D/A tag and the whole plan a second time). The plan section is left out: the
    plan cards print it. A `{{block:...}}` line is code's own text, taken from the same section of the filled panel."""
    def cut(text: str) -> list[tuple[str, list[str]]]:
        out: list[tuple[str, list[str]]] = []
        for line in (text or "").splitlines():
            if re.match(r"^#{1,3}\s+\S", line):
                out.append((re.sub(r"^#{1,3}\s+", "", line).strip(), []))
            elif out:
                out[-1][1].append(line)
        return out

    def paras(lines: list[str]) -> list[tuple[str, str]]:
        blocks, cur = [], None
        for line in lines + [""]:
            item = re.match(r"^\s*(?:[-*]|\d+\.)\s+(.*)$", line)
            if not line.strip():
                cur = None
            elif item:
                cur = ["li", item.group(1)]
                blocks.append(cur)
            elif re.match(r"^#{4,6}\s", line):
                cur = None
            elif cur is not None and cur[0] == "p":
                cur[1] += " " + line.strip()
            else:
                cur = ["p", line.strip()]
                blocks.append(cur)
        return [(k, t) for k, t in blocks]

    filled = dict(cut(str(panel.get("filled") or "")))
    parts = []
    for title, lines in cut(str(panel.get("markdown_with_placeholders") or "")):
        if title.strip().lower() == "the plan":
            continue
        own, theirs = paras(lines), paras(filled.get(title, []))
        blocks = []
        for i, (kind, text) in enumerate(own):
            if "{{block:" in text:
                if i < len(theirs):
                    blocks.append({"kind": theirs[i][0], "text": [{"text": theirs[i][1].replace("**", "")}]})
                continue
            blocks.append({"kind": kind, "text": rt(text.replace("**", ""))})
        if blocks:
            parts.append({"title": title, "blocks": blocks})
    return parts


def panel_plan(panel: dict, hand: dict, rt, fig, problems: list[str],
               places: dict[str, dict] | None = None) -> list[dict]:
    """The Solution panel's plan (06 U-REC-10; owner answer W5-Q1, 2026-11-26): one block per action of the checked
    panel, in the panel's order, each the confirmed `playbook_action` row the playbook's action was confirmed from
    (recommend.view, 04 §6.8): the target-and-date line step 12 printed, strength, Why, the proof items (a metric
    opens where the number came from), Against this, What would change this. An action with no confirmed row is a
    build problem, never shown without its row."""
    from pg.render.content_db import action_subject_id

    job_id = str(hand.get("job_id") or "")
    rows = {b.get("subject_id"): b for b in hand.get("playbook_actions") or []}
    targets = panel.get("targets") or {}
    out = []
    for a in sorted(panel.get("actions") or [], key=lambda a: int(str(a.get("order") or "0"))):
        aid = str(a.get("action_id") or "")
        block = rows.get(action_subject_id(job_id, aid)) if job_id and aid else None
        if block is None:
            problems.append(f"plan action {aid}: no confirmed recommendation row, so it cannot be shown")
            continue
        proof = []
        for p in block.get("proof") or []:
            ref = p.get("link") if isinstance(p.get("link"), dict) else {}
            if p.get("kind") == "metric" and ref.get("metric_id"):
                name = metric_name(ref["metric_id"])
                where = f"{name}, {period_words(ref.get('period_id'))}" if name and ref.get("period_id") else name
                proof.append({"kind": "metric", "figure": fig(ref["metric_id"], ref.get("period_id")),
                              **({"where": where} if where else {})})
            else:
                item = {"kind": p.get("kind"), "printed_value": p.get("printed_value"), "where": FILE_PROOF_WHERE}
                if p.get("kind") == "file_locator" and ref.get("file_id") and places is not None:
                    item["prov"] = place_prov(ref)          # opens "where this number came from" (U-REC-10)
                    places[item["prov"]] = {"link": {k: str(ref[k]) for k in PLACE_KEYS if ref.get(k) is not None},
                                            "printed": p.get("printed_value")}
                proof.append(item)
        mind = block.get("what_would_change_our_mind") or {}
        target = targets.get(aid)
        said = action_sentence(panel, a)
        out.append({"action_id": aid, "rec_id": block.get("rec_id"), "order": str(len(out) + 1),
                    # the card is headed by the action itself; the target-and-date line goes under it (J-2026-41D95A)
                    "text": rt(said) if said else ([{"text": target}] if target else None),
                    "target": [{"text": _target_words(target)}] if target and said else None,
                    "strength": (block.get("recommendation") or {}).get("strength"),
                    "why": rt(block.get("why")), "proof": proof,
                    "against": rt(mind.get("counter_evidence")) if mind.get("counter_evidence") else None,
                    "would_change_our_mind": rt(mind.get("would_change_if")) if mind.get("would_change_if") else None})
    return out


@lru_cache(maxsize=4)
def _display_defs_at(path: str, mtime_ns: int) -> dict[str, dict]:
    import yaml

    rows = (yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}).get("metrics") or []
    return {m["id"]: m for m in rows if isinstance(m, dict) and "id" in m}


def display_definition(metric_id: str) -> dict:
    """A metric's display settings (decimal places, sign) from the product registry the locked model was computed
    with (registry/metrics.yaml, `evidence.METRICS_REGISTRY`), never the Diagnose stream's own copy (owner decision 4
    of 2026-12-01). A table row (`category_out[rent]`) or an unknown id gives {} (the defaults)."""
    from pg.analysis.input_gate import evidence

    if "[" in metric_id:
        return {}
    path = Path(evidence.METRICS_REGISTRY)
    return dict(_display_defs_at(str(path), path.stat().st_mtime_ns).get(metric_id) or {})


def figure(ctx, metric_id: str, period: str | None, currency: str | None) -> dict:
    """The figure object of 04 §19.3, made by code from the locked model (never typed by an AI)."""
    from pg.diagnose.placeholders import render_metric

    m = ctx.figs.by_ref.get((metric_id, period))
    if m is None or m.get("value") is None or m.get("status") == "not_measurable":
        return {"id": metric_id, "period": period, "amount": None, "currency": None, "display": "—",
                "displayShort": "—", "tag": (m or {}).get("tag"), "status": "not_measurable",
                "prov": f"{metric_id}@{period}"}
    m = dict(m, type=m.get("type") or "money")         # every locked metric has a type; a bare test figure may not
    money = m["type"] == "money"
    cur = currency if money else None
    display = render_metric(m, None, with_period=False, currency=cur or "USD", defs=display_definition)
    short = _fmt_short(str(m["value"]), cur) if money else None
    return {"id": metric_id, "period": period, "amount": str(m["value"]), "currency": cur, "display": display,
            "displayShort": short or display, "tag": m.get("tag"), "status": m.get("status"),
            "prov": f"{metric_id}@{period}", "records": str((m.get("provenance") or {}).get("record_count") or "")}


def rich_text(text: str | None, ctx, currency: str | None, vocab: dict, problems: list[str]) -> list[dict]:
    """Text runs and figure objects in reading order. `{{m:...}}` becomes a figure; `{{t:...}}` the table's name;
    any other placeholder is a build problem (it would reach the client as code)."""
    out: list[dict] = []
    text = _TOKEN.sub(lambda mt: str(vocab.get(mt.group(1), mt.group(0))), text or "")
    pos = 0
    for mt in _PH.finditer(text):
        if mt.start() > pos:
            out.append({"text": text[pos:mt.start()]})
        kind, body = mt.group(1), mt.group(2)
        if kind == "m":
            ref = body.split("|", 1)[0]
            mid, _, period = ref.rpartition("@")
            fig = figure(ctx, mid, period, currency)
            if (mid, period) not in ctx.figs.by_ref:
                problems.append(f"{{{{m:{ref}}}}} is not in the locked numbers")
            out.append({"figure": fig})
        elif kind == "t":
            tid, _, period = body.rpartition("@")
            out.append({"text": f"the {tid.replace('_', ' ')} table"})
        else:
            problems.append(f"the placeholder {mt.group(0)} cannot be shown on the dashboard")
            out.append({"text": ""})
        pos = mt.end()
    if pos < len(text):
        out.append({"text": text[pos:]})
    return out


def plain(runs: list[dict]) -> str:
    """Rich text as the reader sees it (figures by their display strings)."""
    return "".join(r["text"] if "text" in r else r["figure"]["display"] for r in runs)


# =============================================================== the build (09 §5.6) ==========================

def build(layout: dict, ctx, inputs: BuildInputs, *, version: int) -> dict:
    """The client-facing instance. `layout` is a validated dashboard_spec.v1 (the composer's submission or a
    person's edited copy). Raises nothing for content problems: they are listed in `build_problems` and fail the
    self-test (SELF-07)."""
    problems: list[str] = []
    places: dict[str, dict] = {}
    pack = ctx.pack
    vocab = pack.get("vocabulary") or {}
    period = ctx.figs.main_period
    cur = inputs.currency
    hand = inputs.handoff or {}

    def rt(text):
        return rich_text(text, ctx, cur, vocab, problems)

    from pg.prescribe.dashboard_spec import FEWER_KEY_NUMBERS, MIN_KEY_NUMBERS, key_number_set

    kpi_def = {k["metric"]: k for k in key_number_set(pack, ctx.figs)}
    tiles = []
    for k in layout.get("kpis") or []:
        mid, _, per = str(k.get("metric_ref", "")).partition("@")
        d = kpi_def.get(mid) or {}
        tile = {"metric_id": mid, "label": d.get("label") or mid, "definition": d.get("definition") or "",
                "figure": figure(ctx, mid, per, cur)}
        second = d.get("second")       # od-1203-1: a second figure on the same tile, shown when it is proved
        if second and ctx.figs.status(second["metric"], per or period) == "proved":
            tile["second"] = {"metric_id": second["metric"], "label": second.get("label") or second["metric"],
                              "definition": second.get("definition") or "",
                              "figure": figure(ctx, second["metric"], per, cur)}
        tiles.append(tile)

    basics = {m: figure(ctx, m, period, cur) for m in MONEY_BASICS}
    measurable = all(f["amount"] is not None for f in basics.values())
    money_basics = {"state": "ok" if measurable else "not_measurable", "figures": basics,
                    "line": None if measurable else NOT_MEASURABLE + "opening and closing bank balances with "
                                                                     "money in and out for the period"}

    from pg.prescribe import chartdata

    cells = chartdata.cells_of(ctx.figs, cur)
    modules = []
    for i, m in enumerate(layout.get("modules") or []):
        reg = ctx.reg.modules.get(m.get("module_id")) or {}
        modules.append({
            "position": i, "module_id": m.get("module_id"), "type": reg.get("type"), "role": m.get("role"),
            "node_id": m.get("node_id"), "branch": (ctx.node_top or {}).get(m.get("node_id")),
            "title": _TOKEN.sub(lambda mt: str(vocab.get(mt.group(1), mt.group(0))), m.get("title_tpl") or ""),
            "subtitle": rt(m.get("subtitle_tpl")), "finding": rt(m.get("finding_tpl")),
            "tag": TAG_OF.get(str(m.get("tag")), m.get("tag")), "finding_ids": list(m.get("finding_ids") or []),
            "figures": [figure(ctx, r.partition("@")[0], r.partition("@")[2], cur) for r in m.get("metric_refs") or []],
            "proof": [_proof(p, ctx, cur) for p in m.get("proof") or []],
            "added_by_person": bool(m.get("added_by_person")),
            **_chart(m.get("module_id"), ctx.figs, cur, inputs.names, cells)})
    # Chip words come from the evidence each chip cites, never from the composer's status alone (J-2026-41D95A: the
    # AI flipped the same branches between "Proved" and "Can't tell" from try to try, and the tester failed both).
    chip_of = {c.get("node_id"): c for c in layout.get("branch_chips") or []}
    gapped = {g.get("node_id") for g in layout.get("branch_gaps") or []}
    per = ctx.figs.main_period
    leaf_status = {n: {m: ctx.figs.ref_status(f"{m}@{per}") for m in (getattr(ctx, "branch_metrics", None) or {})
                       .get(n, [])} for n in chip_of}
    shown = {n: chip_state(c, getattr(ctx, "finding_tags", None) or {}, n in gapped, leaf_status[n])
             for n, c in chip_of.items()}
    answered = {n for n, st in shown.items() if st[0] in ("proved", "disproved")}
    in_words = {n for n, st in shown.items() if st[0] == "proved" and st[1] == CHIP_WORDS["proved"] and not leaf_status[n]}
    branch = {n: plain(rt(c.get("label_tpl"))) for n, c in chip_of.items()}

    def missing_of(g: dict) -> str:
        own = (chip_of.get(g.get("node_id")) or {}).get("missing_tpl")
        return plain(rt(own if own else g.get("missing_tpl")))

    gaps = [{"node_id": g.get("node_id"), "reason": g.get("reason"), "branch": branch.get(g.get("node_id")),
             "line": (NOT_IN_FILES if g.get("node_id") in in_words else PARTLY if g.get("node_id") in answered
                      else NOT_MEASURABLE) + missing_of(g)}
            for g in layout.get("branch_gaps") or []]

    chips = [{"node_id": c.get("node_id"), "label": rt(c.get("label_tpl")),
              "status": shown[c.get("node_id")][0], "status_words": shown[c.get("node_id")][1],
              "finding_ids": list(c.get("finding_ids") or []),
              "missing": None if c.get("missing_tpl") is None else
              (NOT_IN_FILES if c.get("node_id") in in_words else "") + plain(rt(c.get("missing_tpl")))}
             for c in layout.get("branch_chips") or []]

    visible = {s["solution_id"]: s for s in inputs.visible_solutions}
    order = [s for s in layout.get("solution_order") or [] if s in visible]
    order += [s for s in visible if s not in order]          # default: a confirmed solution left out comes last
    b7 = hand.get("block7_solutions") or {}
    views = {v.get("solution_id"): v for v in b7.get("solutions") or []}      # the client view: 8 parts, projection
    tabs = [{"solution_id": s, "problem_id": visible[s]["problem_id"], "build": {"status": "confirmed"},
             "label": (views.get(s) or {}).get("tab"), "view": views.get(s)} for s in order]
    problems += [f"block 7: the solution {s} has no client view" for s in order if views.get(s) is None]
    fixes = {"state": "tabs" if tabs else "none", "tabs": tabs,
             "none_line": None if tabs else (b7.get("none_line") or "The plan above works on its own.")}

    panel = inputs.panel or {}
    radar_block = hand.get("block6_radar") or {}
    radar_items = [{"candidate_id": r.get("candidate_id"), "headline": r.get("headline"),
                    "figure": r.get("figure"), "why": r.get("why"), "proof": r.get("proof") or [],
                    "next": r.get("next"), "who": r.get("who"), "forecast": bool(r.get("forecast"))}
                   for r in radar_block.get("items") or []]
    reason = radar_block.get("reason")
    radar = {"state": "ok" if radar_items else ("empty" if reason in (None, "no_items") else "off"),
             "reason": None if radar_items else reason, "items": radar_items, "max_items": str(inputs.radar_cap)}
    b5b = hand.get("block5b") or {}
    whats_coming = {"state": "ok" if b5b.get("include") else "off", "block": b5b if b5b.get("include") else None}

    notes = list(hand.get("data_notes") or [])
    notes += [n for n in caveat_notes(ctx.figs.caveats) if n not in notes]   # 09 §5 block 8: the model's caveats
    shown = [t["metric_id"] for t in tiles]
    if "after_interest_invoiced" in shown and "after_interest_cash" not in shown:      # U-RND-04 (D-62)
        notes.append(AFTER_INTEREST_INVOICED_ONLY)
    page_figs = [f for t in tiles for f in [t["figure"]]] + [f for mod in modules for f in mod["figures"]]
    for f in page_figs:
        if f.get("tag") == "A":
            notes.append(f"{f['id']} for {f['period']} is an assumption, not a figure from your files.")
    notes += [f"{g['branch']}. {g['line']}" if g.get("branch") else g["line"] for g in gaps]   # which part each covers
    notes.append(NOT_AN_AUDIT)

    since = since_block(inputs.since_last)
    trust = None if inputs.trust is None else {"level": inputs.trust, "label": TRUST_LABELS[inputs.trust]}
    motif = (pack.get("look") or {}).get("motif") or {}     # 09 §8: the names the renderer draws
    return {
        "schema": SCHEMA, "version": version, "job_ref": inputs.job_ref, "efm_sha256": inputs.efm_sha256,
        "registry_sha": inputs.registry_sha, "currency": cur,
        "pack": {"id": ctx.pack_id, "label": pack.get("label"), "layout": (pack.get("look") or {}).get("layout"),
                 "glyph": motif.get("glyph_drawn_as"),
                 "motif": {"pattern": motif.get("pattern_drawn_as"), "glyph": motif.get("glyph_drawn_as")},
                 "hero_type": (pack.get("composition") or {}).get("hero_must_be_type")},
        "client": {"name": inputs.client_name}, "period": {"main": period, "options": [{"id": pid, "label": period_words(pid)} for pid in ctx.figs.periods]},
        "frame": list(RECHECK_FRAME if since else FRAME),
        "trust": trust,
        "header": {"client_name": inputs.client_name, "pack_label": pack.get("label"),
                   "glyph": motif.get("glyph_drawn_as"),
                   "trust_label": trust and trust["label"], "fingerprint_short": inputs.efm_sha256[:12],
                   "fingerprint": inputs.efm_sha256, "legend": ["V", "D", "A"]},
        # the plan cards keep the playbook's own words: step 13 (U-REC-10) holds them equal to the playbook's
        "solutions_panel": {"state": "ok" if panel.get("filled") else "missing",
                            "text": client_words(panel.get("filled")),
                            "parts": client_words(panel_parts(panel, rt)) if panel.get("filled") else [],
                            "actions": panel_plan(panel, hand, rt, lambda mid, per: figure(ctx, mid, per, cur),
                                                  problems, places),
                            "fixes_link": hand.get("block1_quiet_link") if tabs else None},
        **({"since_last_time": since} if since else {}),
        "question": {"asked": inputs.question, "answer_from": "solutions_panel", "chips": chips},
        # J2 (owner, 2026-12-03): fewer than four tiles carry code's fixed line, never AI text
        "key_numbers": {"tiles": tiles, **({"fewer_line": FEWER_KEY_NUMBERS} if tiles and len(tiles) < MIN_KEY_NUMBERS
                                           else {})},
        "money_basics": money_basics,
        "evidence": {"modules": client_words(modules), "gaps": gaps},
        "whats_coming": whats_coming,
        "radar": radar,
        "fixes": fixes,
        "notes": notes,
        "footer": {"fingerprint": inputs.efm_sha256, "not_an_audit": NOT_AN_AUDIT},
        "not_built": [f"chart data of {m['module_id']}" for m in modules if m["data"]["state"] == "not_built"]
        + [f"block 7 tab label of {t['solution_id']}" for t in tabs if not t["label"]] + ["schema file schemas/api/dashboard.spec.v1.json"],
        "build_problems": problems,
        "places": places,                 # file-place proof items (team only: never in spec.json; dashdata.INTERNAL)
    }


def since_block(view: dict | None) -> dict | None:
    """Block 1b from the comparison (pg.rediagnosis.view): every line is code's fixed text (H-9); the projected values
    of "Did the fix work?" stay labelled assumptions next to the measured change; benchmarks are context with their
    source and "as of"; never a headline (N11)."""
    if not view:
        return None
    pick = ("metric_id", "name", "period_before", "period_after", "display_before", "display_after", "tag_before",
            "tag_after", "comparable", "reason", "change_text", "direction", "wording", "sentence")
    return {"title": view["title"], "what_not_why": view["what_not_why"],
            # H-12: one headline per figure, seasonal ones year on year (code's sentence and fixed note)
            "headline_title": view.get("headline_title"),
            "headline": [dict({k: r.get(k) for k in pick}, headline_view=r.get("headline_view"),
                              headline_note=r.get("headline_note")) for r in view.get("headline") or []],
            "views": [{"view": v["view"], "title": v["title"], "rows": [{k: r.get(k) for k in pick} for r in v["rows"]]}
                      for v in view["views"]],
            "restatements": view["restatements"], "fixes": view["fixes"], "projection_line": view["projection_line"],
            "new_problems": view["new_problems"], "forecast_check": view["forecast_check"],
            "industry": view["industry"], "fingerprints": view["fingerprints"]}


def _chart(module_id, figs, cur, names, cells) -> dict:
    from pg.prescribe import chartdata

    if module_id not in chartdata.BUILDERS:
        return {"data": {"state": "not_built", "note": CHART_DATA_NOTE}}
    order = [p for p in figs.periods if p == figs.main_period] + [p for p in figs.periods if p != figs.main_period]
    views = [chartdata.view_of(module_id, figs, p, cur, names, cells) for p in order]
    main = next((v for v in views if v["period"] == figs.main_period), {"state": "not_available"})
    note = "The chart was made by code from the locked numbers." if main["state"] == "ok" else main.get("note")
    return {"views": views, "data": {"state": main["state"], "note": note}}


def _proof(p: dict, ctx, cur: str | None) -> dict:
    if p.get("kind") == "metric":
        mid, _, per = str(p.get("ref")).partition("@")
        # the page prints `where` beside the figure; without it, it printed the raw id ("operating_spend@FY25-26")
        name = metric_name(mid)
        where = f"{name}, {period_words(per)}" if name and per else name
        return {"kind": "metric", "ref": p.get("ref"), "figure": figure(ctx, mid, per, cur),
                **({"where": where} if where else {})}
    return {"kind": p.get("kind"), "ref": p.get("ref")}


def dumps(built: dict) -> bytes:
    """The stored bytes: canonical JSON, so the same inputs give the same bytes (09 §5.6 step 6, DTP-29)."""
    return json.dumps(built, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


# =============================================================== the self-test (code half; 04 §19.4, 09 §3.7) ==

def _figures(node: Any, skip: tuple[str, ...] = ()) -> list[dict]:
    out: list[dict] = []
    if isinstance(node, dict):
        if {"id", "period", "amount", "tag", "prov"} <= set(node):
            out.append(node)
        for k, v in node.items():
            if k not in skip:
                out += _figures(v, skip)
    elif isinstance(node, list):
        for v in node:
            out += _figures(v, skip)
    return out


def page_figures(built: Any) -> list[dict]:
    """Every figure object of the locked model on the built page (forecasts and projections are other kinds)."""
    return [f for f in _figures(built) if f.get("status") not in ("forecast", "projection")]


def _texts(node: Any) -> list[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, dict):
        return [t for v in node.values() for t in _texts(v)]
    if isinstance(node, list):
        return [t for v in node for t in _texts(v)]
    return []


def self_test(built: dict, ctx) -> dict:
    """The rules that code can check on the built instance. Every rule here ran; the rules of NOT_RUN_RULES did
    not and are returned as such. `passed` covers the rules that ran only."""
    ran: list[dict] = []

    def rule(rid: str, ok: bool, note: str = "") -> None:
        ran.append({"rule_id": rid, "pass": bool(ok), "note": "" if ok else note})

    rule("SELF-01", built.get("frame") == frame_for(built) and all(b in built for b in frame_for(built)),
         "the blocks are not in the base-frame order")
    rule("SELF-02", (built.get("frame") or [None, None])[1] == "solutions_panel"
         and (built.get("solutions_panel") or {}).get("state") == "ok",
         "the solutions panel is not directly under the header, or it is empty")
    tabs = (built.get("fixes") or {}).get("tabs") or []
    link = (built.get("solutions_panel") or {}).get("fixes_link")
    rule("SELF-04", bool(link) == bool(tabs), "the quiet link must show exactly when block 7 has a solution")
    outside = {k: v for k, v in built.items() if k not in ("fixes", "whats_coming")}
    pj = [t for t in _texts(outside) if "{{pj:" in t]
    proj = [f for f in _figures(outside) if f.get("status") == "projection"]
    rule("SELF-05", not pj and not proj, "a projection appears outside block 7")
    fc = [f for f in _figures({k: v for k, v in built.items() if k not in ("whats_coming", "radar", "notes")})
          if f.get("status") == "forecast"]
    rule("SELF-06", not fc, "a forecast figure appears outside block 5b")
    figs = _figures({k: v for k, v in built.items() if k in ("key_numbers", "money_basics", "evidence", "question")})
    bad_tag = [f["id"] for f in figs if f.get("amount") is not None and (f.get("tag") not in TAGS or not f.get("prov")
                                                                          or not f.get("status"))]
    problems = built.get("build_problems") or []
    rule("SELF-07", not bad_tag and not problems,
         "; ".join(([f"figure without a known tag, status or source: {', '.join(sorted(set(bad_tag)))}"]
                    if bad_tag else []) + problems))
    fp = built.get("efm_sha256")
    rule("SELF-08", bool(fp) and (built.get("footer") or {}).get("fingerprint") == fp
         and (built.get("header") or {}).get("fingerprint") == fp, "the data fingerprint differs between places")
    visible = {t.get("solution_id") for t in tabs if (t.get("build") or {}).get("status") == "confirmed"}
    rule("SELF-09", len(visible) == len(tabs), "block 7 holds a solution that is not confirmed")
    from pg.prescribe.dashboard_spec import FEWER_KEY_NUMBERS, MAX_KEY_NUMBERS, MIN_KEY_NUMBERS, key_number_set
    kpi_set = {k["metric"] for k in key_number_set(ctx.pack, ctx.figs)}
    kn = built.get("key_numbers") or {}
    tiles = kn.get("tiles") or []
    line_ok = kn.get("fewer_line") == (FEWER_KEY_NUMBERS if len(tiles) < MIN_KEY_NUMBERS else None)
    rule("SELF-10", 1 <= len(tiles) <= MAX_KEY_NUMBERS and all(t["metric_id"] in kpi_set for t in tiles) and line_ok,
         "key numbers are 1 to 6 tiles from the industry's set, and fewer than four carry the fixed line "
         f"'{FEWER_KEY_NUMBERS}'")
    zeros = []
    for f in figs:
        try:
            if f.get("amount") is not None and Decimal(f["amount"]) == 0 and int(f.get("records") or 0) > 0:
                zeros.append(f["id"])
        except (InvalidOperation, ValueError):
            zeros.append(f["id"])
    rule("SELF-11", not zeros, "a zero is shown where records exist: " + ", ".join(sorted(set(zeros))))
    mb = built.get("money_basics") or {}
    if mb.get("state") == "ok":
        f = mb["figures"]
        # money in / money out leave own-account transfers out (registry/metrics.yaml), so the bank balance is
        # checked with bank_in_total / bank_out_total (every line, own transfers included) when the model has them
        # (J-2026-41D95A FY25-26: a ₹98,000 own transfer made the exact balance check fail on a balance that ties).
        def whole(mid: str, shown: str) -> Decimal:
            v = (ctx.figs.by_ref.get((mid, ctx.figs.main_period)) or {}).get("value")
            return Decimal(str(v)) if v is not None else Decimal(f[shown]["amount"])
        lhs = Decimal(f["opening_cash"]["amount"]) + whole("bank_in_total", "money_in") - whole("bank_out_total",
                                                                                              "money_out")
        rule("SELF-12", lhs == Decimal(f["closing_cash"]["amount"]),
             "opening + money in − money out (own transfers included) ≠ closing")
    else:
        rule("SELF-12", bool(mb.get("line")), "money basics are not measurable and show no reason")

    mods = (built.get("evidence") or {}).get("modules") or []
    heroes = [m["position"] for m in mods if m.get("role") == "hero"]
    rule("SELF-40", heroes == [0], "the main picture must be the first section and the only one")
    n_tables = sum(1 for m in mods if m.get("type") == "table")
    rule("SELF-41", len(mods) <= ctx.max_modules and n_tables <= ctx.max_tables,
         f"at most {ctx.max_modules} sections and {ctx.max_tables} table")
    if ctx.top_nodes is None:
        rule("SELF-42", False, ctx.tree_missing)
        rule("SELF-43", False, ctx.tree_missing)
    else:
        covered = {m.get("branch") for m in mods} | {g.get("node_id") for g in (built.get("evidence") or {}).get("gaps") or []}
        rule("SELF-42", all(n in covered for n in ctx.top_nodes),
             "a part of the question has neither a section nor a 'Not measurable' line")
        rank = {n: i for i, n in enumerate(ctx.top_nodes)}
        seq = [rank.get(m.get("branch"), -1) for m in mods[1:] if m.get("branch") != "root"]
        rule("SELF-43", seq == sorted(seq) and -1 not in seq, "sections do not follow the question's order")
    unknown = [m.get("module_id") for m in mods if m.get("module_id") not in ctx.reg.modules
               or m.get("type") not in ctx.reg.types]
    rule("SELF-44", not unknown, "unknown section or section type: " + ", ".join(map(str, unknown)))
    bad_titles = [m.get("title") for m in mods if not 3 <= len(str(m.get("title") or "").strip()) <= 80
                  or _DIGIT.search(str(m.get("title") or ""))]
    rule("SELF-45", not bad_titles, "titles are 3 to 80 characters with no digit")
    rad = built.get("radar") or {}
    items = rad.get("items") or []
    complete = all(i.get("headline") and i.get("figure") and i.get("proof") and i.get("why") and i.get("next")
                   for i in items)
    rule("SELF-46", len(items) <= int(rad.get("max_items") or 3) and complete,
         "block 6 holds too many items or an incomplete item")
    since = built.get("since_last_time")
    if since:                                     # change request 2026-11-22, H-8 and N11 on block 1b
        rows = [r for v in since.get("views") or [] for r in v.get("rows") or []]
        same_look = [r["metric_id"] for r in rows if r.get("comparable") and r.get("direction") in ("improved", "worse")
                     and r.get("display_before") == r.get("display_after")]
        rule("SELF-RD1", not same_look, "improved or worse next to equal-looking numbers: " + ", ".join(same_look))
        bad = [r["metric_id"] for r in rows if not r.get("comparable") and (r.get("direction") or r.get("change_text"))]
        rule("SELF-RD2", not bad, "a not-comparable figure shows a direction or a change: " + ", ".join(bad))
        proj = [f["action_id"] for f in since.get("fixes") or [] if f.get("projected")
                and (f["projected"].get("tag") != "A" or not since.get("projection_line"))]
        rule("SELF-RD3", not proj, "a projection is not labelled an assumption: " + ", ".join(proj))
        rule("SELF-RD4", (built.get("frame") or [])[2:3] == ["since_last_time"],
             "block 1b must sit directly under the Solutions panel")
    return {"ran": ran, "not_run": [{"rule_id": k, "why": v} for k, v in NOT_RUN_RULES.items()],
            "passed": all(r["pass"] for r in ran)}


def as_checks(result: dict) -> list[dict]:
    """The self-test as validation entries: the rules that ran (pass true/false); the rules that did not run carry
    `pass: null` and `not_run: true`, so no reader can count them as passed."""
    out = [{"check_id": r["rule_id"], "pass": r["pass"], "note": r["note"]} for r in result["ran"]]
    out += [{"check_id": r["rule_id"], "pass": None, "not_run": True, "note": "NOT RUN: " + r["why"]}
            for r in result["not_run"]]
    return out
