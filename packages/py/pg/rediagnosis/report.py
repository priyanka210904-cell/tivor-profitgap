"""The before-and-after report (add-on D-14; change request A-10): made by code when a re-check job is approved at
sign-off (owner decision Q-D14-1: automatic). A PDF and its Excel twin (report_xlsx.py) of the same numbers.

    from pg.rediagnosis.report import build, make_pending
    built = build(view, client_name=..., job_code=..., generated_on=...)   # pure: html + rows + checks
    make_pending(conn)                                                      # the orchestrator loop: approved re-checks

Pages (D-14 §4): 1 the key figures before and after; 2 the actions marked done, each target (italic, "[assumption]")
next to the measured change, under the fixed line; 3 what could not be compared and why; last, how we checked this,
the caveat and both models' fingerprints. Every word and number is code's (H-9); it says what changed, never why.

Checks before anything is stored (each blocks the report; none is fixed silently):
  D14-1  every comparison row equals a rediag_diffs row (the view is the only source)
  D14-2  both fingerprints are printed, and they are the models the comparison used
  D14-3  comparable rows show both values; not-comparable rows only the reason
  D14-4  causal-wording scan (pg.render.lints.CAUSAL_PHRASES)                      -> CAUSAL_CLAIM_FOUND
  D14-5  a projection (tag A) never sits in the "after" column
  D14-6  no payment wording (C4: no payment link, no success fee)
  H-10   read-back: every display string is found in the rendered text, exactly
  XLSX   the Excel twin read back with both reading engines: every cell equals the view and the locked values
"""

from __future__ import annotations

import hashlib
import html as html_lib
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from pg.core.log import get_logger

log = get_logger(__name__)

TITLE = "Before and after"
CAVEAT = ("These figures come from the records you sent, proven again this quarter. They show what changed, not why "
          "it changed, and they are not an audit.")
HOW_CHECKED = ("Each figure was read and proven again from this quarter's records and locked. Last quarter's figures "
               "come from last quarter's locked numbers, never from old files. Every change was worked out twice, "
               "by two separate engines, and both gave the same answer. A figure is compared only when its "
               "definition, period length, currency and category mapping are the same both times.")
PAYMENT_WORDS = ("pay now", "payment link", "success fee", "invoice you", "we will charge", "bill you", "pay us")


@dataclass
class Built:
    html: str
    rows: list[dict]
    checks: list[dict] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(c["pass"] for c in self.checks)


def _e(x: Any) -> str:
    return html_lib.escape("" if x is None else str(x), quote=False)


def _page(title: str, body: str) -> str:
    return f'<section class="ba-page"><h2>{_e(title)}</h2>{body}</section>'


def _rows_html(rows: list[dict]) -> str:
    head = "<tr><th>Figure</th><th>Last time</th><th>Now</th><th>Change</th><th>Result</th></tr>"
    body = "".join(
        f"<tr><td>{_e(r['name'])}</td><td>{_e(r['display_before'])} ({_e(r['period_before'])})</td>"
        f"<td>{_e(r['display_after'])} ({_e(r['period_after'])})</td><td>{_e(r.get('change_text') or '')}</td>"
        f"<td>{_e(r['wording'])}</td></tr>" for r in rows)
    return f'<table class="ba-table">{head}{body}</table>'


def build(view: dict, *, client_name: str, job_code: str, generated_on: str) -> Built:
    not_comp = [r for v in view["views"] for r in v["rows"] if not r["comparable"]]
    fixes = view.get("fixes") or []
    fp = view.get("fingerprints") or {}

    p1 = "".join(f"<h3>{_e(v['title'])}</h3>" + _rows_html([r for r in v["rows"] if r["comparable"]])
                 for v in view["views"] if any(r["comparable"] for r in v["rows"]))
    head = [r for r in view.get("headline") or [] if r["comparable"]]       # H-12: seasonal figures year on year
    lead = (f"<h3>{_e(view.get('headline_title'))}</h3><ul>" + "".join(
        f"<li>{_e(r['sentence'])}" + (f" <em>{_e(r['headline_note'])}</em>" if r.get("headline_note") else "") + "</li>"
        for r in head) + "</ul>") if head else ""
    p1 = f"<p>{_e(view['what_not_why'])}</p>" + lead + (p1 or "<p>No figure could be compared like with like.</p>")
    items = []
    for f in fixes:
        proj = f.get("projected")
        meas = f.get("measured")
        left = f"<em>Target set last time: {_e(proj['to'])} [assumption]</em>" if proj else \
            "<em>No target was set last time</em>"
        right = (f"measured {_e(meas['before'])} → {_e(meas['after'])} ({_e(meas.get('change') or '')}, "
                 f"{_e(meas['wording'])})") if meas else _e(f.get("measured_text") or "Not measured yet")
        items.append(f"<li>{_e(f.get('owner_role'))}, marked done on {_e(f.get('done_on'))}: {left}; {right}.</li>")
    p2 = (f"<ul>{''.join(items)}</ul>" if items else "<p>No action from last time was marked done.</p>") + \
        f"<p class=\"ba-fixed\">{_e(view['projection_line'])}</p>"
    p3 = "<ul>" + "".join(f"<li>{_e(r['name'])} ({_e(r['period_after'])}): not comparable ({_e(r['reason'])})</li>"
                          for r in not_comp) + "</ul>" if not_comp else "<p>Every figure could be compared.</p>"
    industry = "".join(f"<p>{_e(b.get('line'))}</p>" for b in view.get("industry") or [])
    last = (f"<p>{_e(HOW_CHECKED)}</p><p>{_e(CAVEAT)}</p>{industry}"
            f"<p>Last quarter's locked numbers: <code>{_e(fp.get('before'))}</code><br>"
            f"This quarter's locked numbers: <code>{_e(fp.get('after'))}</code></p>")
    page = (f"<!doctype html><html><head><meta charset=\"utf-8\"><title>{_e(TITLE)}: {_e(client_name)}</title>"
            f"<meta name=\"efm-sha256\" content=\"{_e(fp.get('after'))}\"><style>{CSS}</style></head><body>"
            f"<header><h1>{_e(TITLE)}</h1><p>{_e(client_name)} · {_e(job_code)} · {_e(generated_on)}</p></header>"
            + _page("What changed in your key figures", p1) + _page("The actions you marked done", p2)
            + _page("What could not be compared", p3) + _page("How we checked this", last) + "</body></html>")

    rows = [{"view": r["view"] if "view" in r else v["view"], "metric_id": r["metric_id"],
             "period_before": r["period_before"], "period_after": r["period_after"], "comparable": r["comparable"],
             "direction": r["direction"], "not_comparable_reason": r["reason"], "action_ref": None,
             "projected_display": None,
             "measured_display": f"{r['display_before']} → {r['display_after']}" if r["comparable"] else None}
            for v in view["views"] for r in v["rows"]]
    for f in fixes:
        meas = f.get("measured") or {}
        rows.append({"view": "action", "metric_id": f.get("metric") or "", "period_before":
                     meas.get("period_before") or "", "period_after": meas.get("period_after") or "",
                     "comparable": bool(f.get("measured")), "direction": meas.get("direction") if meas else None,
                     "not_comparable_reason": None if f.get("measured") else (f.get("measured_text") or "not measured"),
                     "action_ref": f"action:{f['action_id']}",
                     "projected_display": (f.get("projected") or {}).get("to"),
                     "measured_display": f"{meas.get('before')} → {meas.get('after')}" if meas else None})
    return Built(page, rows, checks(page, view, rows))


def _text(page: str) -> str:
    return html_lib.unescape(re.sub(r"<[^>]+>", " ", page))


def checks(page: str, view: dict, rows: list[dict]) -> list[dict]:
    from pg.render.lints import CAUSAL_PHRASES

    text = _text(page)
    low = text.lower()
    fp = view.get("fingerprints") or {}
    comp = [r for v in view["views"] for r in v["rows"]]
    out = []
    shown = {(r["metric_id"], r["view"], r["period_after"]) for r in rows if r["view"] != "action"}
    out.append({"check_id": "D14-1", "pass": shown == {(r["metric_id"], r["view"], r["period_after"]) for r in comp}
                and len(shown) == len([r for r in rows if r["view"] != "action"]),
                "note": "every comparison row is a row of the checked comparison"})
    out.append({"check_id": "D14-2", "pass": bool(fp.get("before")) and bool(fp.get("after"))
                and fp["before"] in text and fp["after"] in text, "note": "both fingerprints printed"})
    bad3 = [r["metric_id"] for r in comp if (r["comparable"] and not (r["display_before"] and r["display_after"]))
            or (not r["comparable"] and (r.get("direction") or r.get("change_text")))]
    out.append({"check_id": "D14-3", "pass": not bad3, "note": ", ".join(bad3) or "both values or only the reason"})
    causal = [p for p in CAUSAL_PHRASES if re.search(r"(?<![a-z])" + re.escape(p) + r"(?![a-z])", low)]
    out.append({"check_id": "D14-4", "pass": not causal,
                "note": ("CAUSAL_CLAIM_FOUND: " + ", ".join(causal)) if causal else "no causal wording"})
    proj_after = [r["metric_id"] for r in comp if r.get("tag_after") == "A"]
    out.append({"check_id": "D14-5", "pass": not proj_after, "note": ", ".join(proj_after) or "no projection as history"})
    pay = [w for w in PAYMENT_WORDS if w in low]
    out.append({"check_id": "D14-6", "pass": not pay, "note": ", ".join(pay) or "no payment wording"})
    from pg.rediagnosis.view import read_back
    missing = read_back(text, view)
    out.append({"check_id": "H-10", "pass": not missing,
                "note": ("not found as printed: " + ", ".join(missing[:5])) if missing else
                "every figure read back exactly as locked"})
    return out


CSS = """
@page { size: A4; margin: 18mm 16mm; @bottom-right { content: counter(page); font-size: 9pt; } }
body { font: 10.5pt/1.45 "Inter", "Helvetica Neue", Arial, sans-serif; color: #111; }
h1 { font-size: 20pt; margin: 0 0 4pt; } h2 { font-size: 14pt; margin: 0 0 8pt; } h3 { font-size: 11pt; }
.ba-page { page-break-before: always; } header + .ba-page { page-break-before: auto; }
.ba-table { width: 100%; border-collapse: collapse; } .ba-table th, .ba-table td { border-bottom: 1px solid #ccc;
  padding: 3pt 4pt; text-align: left; } em { font-style: italic; } .ba-fixed { font-weight: 600; }
code { font-size: 8.5pt; word-break: break-all; }
"""


def render_pdf(page: str) -> bytes | None:
    """PDF bytes with WeasyPrint (the server image); None here, where it is not installed (said in the record)."""
    from pg.render.document import have_weasyprint
    if not have_weasyprint():
        return None
    import weasyprint
    return weasyprint.HTML(string=page).write_pdf()


_RENDER = object()


def exact_values(conn, job_id: str) -> dict:
    """The locked strings behind each comparison row (rediag_diffs), for the Excel twin's exact-value columns."""
    return {(m, v, pa): {"before": b, "after": a, "change": c} for m, v, pa, b, a, c in conn.execute(
        """SELECT metric_id, view, period_after, value_before::text, value_after::text, change_dec::text
             FROM rediag_diffs WHERE job_id = %s""", (job_id,)).fetchall()}


def store(conn, job_id: str, view: dict, built: Built, pdf: bytes | None | object = _RENDER,
          xlsx: bytes | None = None) -> str:
    from pg.storage import put_bytes

    row = conn.execute("""SELECT j.client_id::text, j.code FROM jobs j WHERE j.id = %s""", (job_id,)).fetchone()
    client_id, code = row
    fp = view["fingerprints"]
    html_bytes = built.html.encode("utf-8")
    key = f"jobs/{job_id}/before_after/{fp['after']}"
    put_bytes(f"{key}.html", html_bytes)
    if pdf is _RENDER:
        pdf = render_pdf(built.html)
    if pdf is not None:
        put_bytes(f"{key}.pdf", pdf)
    if xlsx is not None:
        put_bytes(f"{key}.xlsx", xlsx)
    import json
    rid = conn.execute(
        """INSERT INTO before_after_reports (client_id, job_id, baseline_job_id, efm_sha256_before, efm_sha256_after,
                                             html_sha256, html_r2_key, pdf_r2_key, pdf_sha256, xlsx_r2_key,
                                             xlsx_sha256, checks)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb) RETURNING id::text""",
        (client_id, job_id, view["baseline_job_id"], bytes.fromhex(fp["before"]), bytes.fromhex(fp["after"]),
         hashlib.sha256(html_bytes).digest(), f"{key}.html", f"{key}.pdf" if pdf else None,
         hashlib.sha256(pdf).digest() if pdf else None, f"{key}.xlsx" if xlsx else None,
         hashlib.sha256(xlsx).digest() if xlsx else None,
         json.dumps(built.checks + ([] if pdf else [{"check_id": "PDF", "pass": False,
                                                     "note": "not rendered here: needs WeasyPrint (server image)"}]))
         )).fetchone()[0]
    for i, r in enumerate(built.rows):
        conn.execute(
            """INSERT INTO before_after_rows (report_id, client_id, row_no, metric_id, view, period_before,
                   period_after, comparable, direction, not_comparable_reason, action_ref, projected_display,
                   measured_display) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (rid, client_id, i, r["metric_id"], r["view"], r["period_before"], r["period_after"], r["comparable"],
             r["direction"], r["not_comparable_reason"], r["action_ref"], r["projected_display"],
             r["measured_display"]))
    return rid


def make_for_job(conn, job_id: str, today: date | None = None) -> str | None:
    """Build, check and store the report of one approved re-check job. Returns the report id, or None when it was held
    (a check failed: the job owner and the admins are told what failed)."""
    from pg.rediagnosis.view import since_last_time

    from pg.ext.compare import verify_lines
    try:                                           # H-11: the sources were asked again before approval (the engine's
        broken = verify_lines(conn, job_id)        # pass for in_review jobs); after it only the checksums are checked
    except (OSError, FileNotFoundError) as e:      # the stored bytes cannot be read: held, never silent
        broken = [f"unreadable ({type(e).__name__})"]
    if broken:
        _held(conn, job_id, f"H-11: stored outside data {', '.join(map(str, broken))} no longer matches its checksum")
        return None
    view = since_last_time(conn, job_id)
    if not view or not view["views"] or not view["fingerprints"]["after"]:
        return None
    name, code, owner = conn.execute("""SELECT c.name, j.code, j.owner_id::text FROM jobs j JOIN clients c
                                        ON c.id = j.client_id WHERE j.id = %s""", (job_id,)).fetchone()
    built = build(view, client_name=name, job_code=code, generated_on=(today or date.today()).isoformat())
    if not built.passed:
        _held(conn, job_id, "; ".join(f"{c['check_id']}: {c['note']}" for c in built.checks if not c["pass"]))
        return None
    pdf = render_pdf(built.html)
    if pdf is None and pdf_required():             # D-14 promises a PDF; on a server never store it without one
        _held(conn, job_id, "PDF: the PDF could not be made (WeasyPrint is missing from this server)")
        return None
    from pg.rediagnosis.report_xlsx import build_xlsx, check_xlsx
    exact = exact_values(conn, job_id)            # D-14 §4: the Excel twin of the same numbers, read back twice
    meta = {"client_name": name, "job_code": code, "generated_on": (today or date.today()).isoformat()}
    xlsx = build_xlsx(view, exact, **meta)
    problems = check_xlsx(xlsx, view, exact, **meta)
    if problems:
        _held(conn, job_id, "XLSX: " + "; ".join(problems[:5]))
        return None
    built.checks.append({"check_id": "XLSX", "pass": True,
                         "note": "Excel twin read back with both engines; every cell equals the locked values"})
    return store(conn, job_id, view, built, pdf, xlsx)


def pdf_required() -> bool:
    """Staging and production run the server image, which has WeasyPrint: a report with no PDF is held there. On a
    developer's machine without it the report is stored with its PDF check marked not passed."""
    from pg.core.env import setting
    return setting("PG_ENV", "local").strip().lower() in ("staging", "production")


def _held(conn, job_id: str, failed: str) -> None:
    """Tell the job owner once per problem (not on every pass of the loop) what held the report (N8)."""
    owner = conn.execute("SELECT owner_id::text FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
    text = f"The before-and-after report was held: {failed}"
    if not conn.execute("SELECT 1 FROM notifications WHERE job_id = %s AND text = %s", (job_id, text)).fetchone():
        conn.execute("INSERT INTO notifications (user_id, job_id, kind, text) VALUES (%s, %s, 'escalated', %s)",
                     (owner, job_id, text))


def make_pending(conn=None) -> int:
    """Every approved re-check job whose approved locked numbers have no report yet (Q-D14-1: automatic)."""
    from pg.db.connect import connect

    made = 0
    with connect() as c:
        jobs = [r[0] for r in c.execute(
            """SELECT j.id::text FROM jobs j JOIN efm_versions e ON e.id = j.current_efm_id
                WHERE j.recheck_of_job_id IS NOT NULL
                  AND EXISTS (SELECT 1 FROM approvals a WHERE a.job_id = j.id AND a.decision = 'approved'
                              AND a.efm_sha256 = e.sha256)
                  AND NOT EXISTS (SELECT 1 FROM before_after_reports r WHERE r.job_id = j.id
                                  AND r.efm_sha256_after = e.sha256)""").fetchall()]
    for job_id in jobs:
        try:
            with connect() as c:
                made += make_for_job(c, job_id) is not None
        except Exception:
            log.exception("before-and-after report for job %s could not be made", job_id)
    return made
