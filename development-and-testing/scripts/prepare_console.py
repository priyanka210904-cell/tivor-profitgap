"""Interactive console for the Prepare phase (Tasks 1-3): give it a locked financial model, watch the gate decide,
act as the reviewer when it stops, and see the metrics and the three-year comparison. Synthetic data only.

    .venv\\Scripts\\python scripts\\prepare_console.py                 # asks for the model file
    .venv\\Scripts\\python scripts\\prepare_console.py model.json      # model.json + model.sha256 next to it

It only drives the project's own code: development-and-testing/tests/analysis/locked_model_loader.py (manifest check, Tivor's records as
steps 6-9 leave them; a stand-in for step 8, which is not built), pg.analysis.prepare.run_prepare, and the review
actions pg.analysis.input_gate.release_for_analysis / confirm_metric_ids. Needs the local database (DATABASE_URL).
At the end it writes a visual HTML report to build/reports/prepare-console/.
"""

from __future__ import annotations

import html
import json
import os
import sys
import webbrowser
from datetime import datetime
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages" / "py")]
os.chdir(ROOT)
os.environ.setdefault("FILES_DIR", "data/files")
os.environ.setdefault("DATABASE_URL", "postgresql://tivor:tivor@localhost:5432/tivor")
import logging  # noqa: E402

logging.disable(logging.INFO)

from pg.analysis.input_gate import confirm_metric_ids, release_for_analysis  # noqa: E402
from pg.analysis.prepare import run_prepare  # noqa: E402
from pg.core.errors import TivorError  # noqa: E402
from pg.db.connect import connect  # noqa: E402
from tests.analysis import locked_model_loader as lml  # noqa: E402
from tests.analysis.conftest import remove_world  # noqa: E402

if os.name == "nt":
    os.system("")                                     # turn on colour codes in the Windows console
sys.stdout.reconfigure(encoding="utf-8")
B, DIM, RED, GRN, YEL, CYN, RST = "\033[1m", "\033[2m", "\033[31m", "\033[32m", "\033[33m", "\033[36m", "\033[0m"
WIDTH = 96
GROUPS = [("existence", "E"), ("lock", "L"), ("structure", "S"), ("validation", "V"), ("approval", "A"),
          ("periods", "P"), ("provenance", "R")]
METRICS = [("revenue_growth_pct", "Revenue growth"), ("gross_profit", "Gross profit"),
           ("gross_margin_pct", "Gross margin"), ("cogs_pct_of_revenue", "COGS % of revenue"), ("ebitda", "EBITDA"),
           ("ebitda_margin_pct", "EBITDA margin"), ("ebit", "EBIT"), ("ebit_margin_pct", "EBIT margin"),
           ("profit_before_tax", "Profit before tax"), ("interest_coverage_ebit", "Interest coverage (EBIT)"),
           ("pat", "Profit after tax"), ("pat_margin_pct", "PAT margin")]
MARGINS = ["gross_margin_pct", "ebitda_margin_pct", "ebit_margin_pct", "pat_margin_pct"]


# --- drawing --------------------------------------------------------------------------------------------------------

def rule(char="─"):
    print(DIM + char * WIDTH + RST)


def title(text, sub=""):
    print()
    print(B + CYN + "━" * WIDTH + RST)
    print(B + CYN + f" {text}" + RST + (DIM + f"   {sub}" + RST if sub else ""))
    print(B + CYN + "━" * WIDTH + RST)


def status(s):
    return {"PASS": GRN + B + "✓ PASS" + RST, "REVIEW": YEL + B + "! REVIEW" + RST,
            "FAIL": RED + B + "✕ FAIL" + RST}.get(s, s)


def bar(fraction: float, width=24, colour=GRN):
    fraction = max(0.0, min(1.0, fraction))
    full = int(round(fraction * width))
    return colour + "█" * full + RST + DIM + "░" * (width - full) + RST


def table(headers, rows, widths, marks=None):
    """Plain cells are cut to their column; `marks` (one coloured symbol per row) is printed after, uncut."""
    line = "  ".join(f"{{:<{w}}}" for w in widths)
    print(B + line.format(*headers) + RST)
    print(DIM + line.format(*["─" * w for w in widths]) + RST)
    for i, r in enumerate(rows):
        print(line.format(*[str(v)[:w] for v, w in zip(r, widths)]) + ("  " + marks[i] if marks else ""))


def ask(prompt, default=""):
    try:
        answer = input(f"{B}{prompt}{RST} ").strip()
    except EOFError:
        answer = ""
    return answer or default


def wrap(text, indent=6):
    words, line, out = text.split(), "", []
    for w in words:
        if len(line) + len(w) + 1 > WIDTH - indent:
            out.append(line)
            line = w
        else:
            line = f"{line} {w}".strip()
    if line:
        out.append(line)
    return ("\n" + " " * indent).join(out)


# --- steps ----------------------------------------------------------------------------------------------------------

def choose_model() -> lml.Fixture:
    title("1 · INPUT: the locked financial model")
    default = lml.FIXTURE
    path = Path(ask(f"Model file (Enter = {default.relative_to(ROOT)}):", str(default)).strip('"'))
    if not path.is_absolute():
        path = ROOT / path
    manifest = path.with_suffix(".sha256")
    print(f"  file      {path}")
    print(f"  manifest  {manifest}")
    try:
        fx = lml.read_fixture(path, manifest)
    except FileNotFoundError:
        sys.exit(RED + f"  ✕ The file {path} does not exist." + RST)
    except lml.IntegrityError as e:
        sys.exit(RED + B + "  ✕ INTEGRITY: " + RST + RED + str(e) + RST + "\n  Nothing was loaded.")
    print(GRN + f"  ✓ SHA-256 {fx.sha256[:16]}… matches the manifest: the file is unchanged." + RST)
    return fx


def show_model(fx: lml.Fixture):
    m = fx.meta
    print()
    print(f"  {B}{m['model_id']}{RST} version {m['model_version']} · {m.get('model_name', '')}")
    print(f"  years {', '.join(m['fiscal_years'])} · currency {m.get('currency')} ({m.get('scale', '')})")
    print(DIM + f"  The file says: status {m.get('status')}, approval {m.get('approval_status')}, validation "
          f"{m.get('validation_status')}. These claims are shown, not trusted: the gate checks Tivor's own records."
          + RST)
    rows = []
    for f in ("revenue", "cogs", "operating_expenses", "depreciation_amortization", "interest_expense", "tax_expense"):
        rows.append([f] + [f"{Fraction(r[f]):,.0f}" if r.get(f) is not None else "–" for r in fx.data["financial_data"]])
    print()
    table(["input figure"] + [r["fiscal_year"] for r in fx.data["financial_data"]], rows, [26, 20, 20, 20])


def load(fx: lml.Fixture):
    print()
    simulate = ask("Let it arrive WITHOUT an approval, so you can act as the reviewer? [y/N]:", "n").lower() == "y"
    if simulate:
        fx = lml.variant(fx, lambda d: d["model_metadata"].update(approval_status="PENDING", approver_id=None))
    try:
        with connect() as conn:
            loaded = lml.load(conn, fx)
    except lml.SourceError as e:
        sys.exit(RED + B + "  ✕ SOURCE: " + RST + RED + str(e) + RST + "\n  Nothing was loaded.")
    w = loaded.world
    print(GRN + f"  ✓ Loaded as synthetic job {w.job_code}: locked model version 1." + RST)
    for n in loaded.notes:
        print(DIM + "  · " + wrap(n, 4) + RST)
    return fx, w


def show_gate(d: dict, attempt: int):
    g = d["task1_gate"]
    title(f"2 · TASK 1: analysis input gate · run {attempt}", f"gate_result_id {g.get('gate_result_id', '')[:8]}…")
    print(f"  Decision: {status(g.get('status'))}    {g.get('checks_passed')} of {g.get('checks_total')} checks passed")
    print()
    bad = {c["check_id"]: c for c in g.get("not_passed", [])}
    for name, prefix in GROUPS:
        total = {"E": 5, "L": 4, "S": 9, "V": 10, "A": 5, "P": 6, "R": 6}[prefix]
        failed = [k for k in bad if k.startswith(prefix)]
        ok = total - len(failed)
        colour = GRN if not failed else (YEL if all(bad[k]["status"] == "review" for k in failed) else RED)
        mark = GRN + "✓" + RST if not failed else colour + "✕" + RST
        print(f"  {mark} {name:<11} {bar(ok / total, 20, colour)} {ok:>2}/{total}  "
              + (colour + ", ".join(failed) + RST if failed else ""))
    real = [c for c in g.get("not_passed", []) if c["status"] != "not_run"]
    for c in real:
        colour = YEL if c["status"] == "review" else RED
        print()
        print(f"  {colour}{B}{c['check_id']} {c['reason_code']}{RST}")
        print("      " + wrap(c["explanation"]))
    if d.get("error"):
        print()
        print(f"  {B}Stopped:{RST} {d['error']['message']}")
        print(f"  {B}What to do:{RST} " + wrap(d["error"]["fix"], 14))
        print(DIM + "  Financial metrics and the comparison did not run (0 metric runs stored)." + RST)


def review(d: dict, w, fx) -> tuple[bool, dict | None]:
    """The reviewer's turn. Returns (go on?, what was recorded or refused)."""
    reasons = set(d["error"]["details"].get("reason_codes", [])) if d.get("error") and d["error"].get("details") else set()
    title("HUMAN REVIEW", "you act as the Reviewer")
    options = []
    if any(r.startswith("RELEASE") for r in reasons):
        options.append(("1", "Release version 1 for analysis (as the Reviewer)"))
    if "METRIC_REGISTRY_UNAVAILABLE" in reasons:
        options.append(("2", "Confirm the model's figure ids (as the Reviewer)"))
    options.append(("3", "Try the same as the JOB OWNER (to see the maker-checker refusal)"))
    options.append(("4", "Stop here"))
    for k, text in options:
        print(f"  [{k}] {text}")
    if not any(k in ("1", "2") for k, _ in options):
        print(YEL + "  This stop needs a fix in the model or its records, not a review decision." + RST)
    choice = ask("Your choice:", "4")
    if choice == "4":
        return False, None
    wants_confirm = "METRIC_REGISTRY_UNAVAILABLE" in reasons and (choice == "2" or (choice == "3" and not any(
        r.startswith("RELEASE") for r in reasons)))
    user = w.owner_id if choice == "3" else w.reviewer_id
    who = "job owner" if choice == "3" else "Reviewer"
    try:
        with connect() as conn:
            if wants_confirm:
                ids = sorted({m["id"] for m in lml.model_doc(fx, w.job_code)["metrics"]})
                print(f"\n  The figure ids you are confirming ({len(ids)}):")
                print("  " + DIM + wrap(", ".join(ids), 2) + RST)
                if choice == "2" and ask("Confirm these exact ids? [Y/n]:", "y").lower() != "y":
                    return True, {"result": "not confirmed", "detail": "the reviewer declined"}
                out = confirm_metric_ids(conn, w.job_id, 1, user, via="web")
                what = f"confirmed {len(out['metric_ids'])} figure ids"
            else:
                out = release_for_analysis(conn, w.job_id, 1, user, via="web")
                what = "released version 1 for analysis"
        print(GRN + f"\n  ✓ The {who} {what}." + RST)
        print(DIM + f"    Recorded: human decision {out['decision_id']} · audit row {out['audit_seq']}" + RST)
        return True, {"result": f"{who}: {what}", "detail": f"decision {out['decision_id']}, audit row {out['audit_seq']}"}
    except TivorError as e:
        print(RED + B + f"\n  ✕ Refused ({e.reason}): " + RST + e.message)
        print(DIM + "    " + e.fix + RST)
        return True, {"result": f"{who}: refused ({e.reason})", "detail": e.message}


def show_metrics(d: dict):
    m, c = d["task2_metrics"], d["task3_comparison"]
    years = [p["period"] for p in c["periods"]]
    title("3 · TASK 2: financial metrics", f"run {m['run_id'][:8]}… · {m['counts'].get('calculated', 0)} calculated")
    rows = []
    for mid, name in METRICS:
        cells = []
        for y in years:
            r = next((x for x in m["results"] if x["metric_id"] == mid and x["period"] == y), None)
            cells.append(r["display_text"] if r and r["calculation_status"] == "calculated" else
                         ("– " + r["reason_code"].lower() if r else "–"))
        rows.append([name] + cells)
    table(["metric"] + years, rows, [26, 20, 20, 20])
    print()
    print(B + "  Margins by year" + RST)
    for mid in MARGINS:
        name = dict(METRICS)[mid]
        for i, y in enumerate(years):
            r = next(x for x in m["results"] if x["metric_id"] == mid and x["period"] == y)
            v = float(Fraction(r["value"])) if r["value"] else 0.0
            label = name if i == 0 else ""
            print(f"  {label:<16} {y}  {bar(v / 0.5, 30, CYN)} {r['display_text']}")
        print()


def show_comparison(d: dict):
    c = d["task3_comparison"]
    title("4 · TASK 3: three-year comparison", f"three full years: {c['three_year_complete']}")
    want = {"revenue_invoiced": "Revenue", **dict(METRICS)}
    rows, marks = [], []
    for r in c["rows"]:
        if r["status"] != "calculated" or r["metric_id"] not in want or r["metric_id"] == "revenue_growth_pct":
            continue
        ch = r["display"].get("pct_change") or r["display"].get("points_change") or r["display"].get("absolute_change")
        delta = Fraction(r["current_value"]) - Fraction(r["previous_value"])
        marks.append(GRN + "▲ up" + RST if delta > 0 else RED + "▼ down" + RST if delta < 0 else DIM + "■ same" + RST)
        rows.append([want[r["metric_id"]], f"{r['previous_period']} → {r['current_period']}", r["display"]["previous"],
                     r["display"]["current"], ch])
    table(["metric", "years", "before", "after", "change"], rows, [24, 18, 16, 16, 22], marks)


def write_html(fx, w, runs, reviews) -> Path:
    final = runs[-1]
    m, c = final.get("task2_metrics"), final.get("task3_comparison")
    e = html.escape
    years = [p["period"] for p in c["periods"]] if c else []
    css = ("body{font:14px/1.5 Inter,Segoe UI,Arial,sans-serif;max-width:1000px;margin:24px auto;padding:0 16px;"
           "color:#171717}h1{font-size:22px}h2{font-size:16px;margin-top:28px;border-bottom:1px solid #ddd;"
           "padding-bottom:4px}table{border-collapse:collapse;width:100%;font-size:13px}td,th{border:1px solid #ddd;"
           "padding:5px 8px;text-align:left}th{background:#f3f3f3}.pass{color:#11741f;font-weight:700}"
           ".review{color:#9a6700;font-weight:700}.fail{color:#b42318;font-weight:700}.n{font-family:Consolas,"
           "monospace}.note{color:#555;font-size:12.5px}")
    parts = [f"<!doctype html><meta charset=utf-8><title>Prepare console {e(w.job_code)}</title><style>{css}</style>",
             f"<h1>Prepare phase · {e(fx.meta['model_id'])} v{e(fx.meta['model_version'])}</h1>",
             f"<p class=note>Synthetic job {e(w.job_code)} · {datetime.now():%Y-%m-%d %H:%M} · file SHA-256 "
             f"{e(fx.sha256)} matches its manifest · synthetic data only</p><h2>Gate runs and reviews</h2><table>"
             "<tr><th>#</th><th>Step</th><th>Result</th><th>Detail</th></tr>"]
    for i, (kind, item) in enumerate(reviews, 1):
        if kind == "run":
            g = item["task1_gate"]
            s = g.get("status", "")
            reasons = ", ".join(c2["reason_code"] for c2 in g.get("not_passed", []) if c2["status"] != "not_run")
            parts.append(f"<tr><td>{i}</td><td>Gate run</td><td class={s.lower()}>{e(s)} "
                         f"({g.get('checks_passed')}/{g.get('checks_total')})</td><td>{e(reasons or 'all checks passed')}</td></tr>")
        else:
            parts.append(f"<tr><td>{i}</td><td>Human review</td><td>{e(item['result'])}</td><td>{e(item['detail'])}</td></tr>")
    parts.append("</table>")
    if m and c:
        parts.append("<h2>Task 2 · financial metrics</h2><table><tr><th>Metric</th>"
                     + "".join(f"<th>{e(y)}</th>" for y in years) + "</tr>")
        for mid, name in METRICS:
            cells = ""
            for y in years:
                r = next((x for x in m["results"] if x["metric_id"] == mid and x["period"] == y), None)
                cells += f"<td class=n>{e(r['display_text']) if r and r['calculation_status'] == 'calculated' else '–'}</td>"
            parts.append(f"<tr><td>{e(name)}</td>{cells}</tr>")
        parts.append("</table><h2>Margins by year</h2>")
        bw, gap, h = 26, 6, 200
        svg = [f"<svg viewBox='0 0 {len(MARGINS) * (len(years) * (bw + gap) + 40) + 20} {h + 50}' width=100% "
               "role=img aria-label='Margins by year'>"]
        x = 20
        for mid in MARGINS:
            for i, y in enumerate(years):
                r = next(z for z in m["results"] if z["metric_id"] == mid and z["period"] == y)
                v = float(Fraction(r["value"])) if r["value"] else 0
                bh = v / 0.5 * h
                svg.append(f"<rect x={x} y={h - bh + 10} width={bw} height={bh} fill='{['#222', '#666', '#aaa'][i % 3]}'/>"
                           f"<text x={x + bw / 2} y={h - bh + 5} font-size=9 text-anchor=middle>{e(r['display_text'])}</text>")
                x += bw + gap
            svg.append(f"<text x={x - (len(years) * (bw + gap)) / 2 - gap / 2} y={h + 28} font-size=11 "
                       f"text-anchor=middle>{e(dict(METRICS)[mid])}</text>")
            x += 40
        svg.append(f"<line x1=10 x2={x} y1={h + 10} y2={h + 10} stroke='#999'/></svg>")
        parts.append("".join(svg))
        parts.append("<p class=note>" + " · ".join(f"<span style='color:{['#222', '#666', '#aaa'][i % 3]}'>&#9632;</span> "
                                                   f"{e(y)}" for i, y in enumerate(years)) + "</p>")
        parts.append("<h2>Task 3 · three-year comparison</h2><table><tr><th>Metric</th><th>Years</th><th>Before</th>"
                     "<th>After</th><th>Change</th></tr>")
        want = {"revenue_invoiced": "Revenue", **dict(METRICS)}
        for r in c["rows"]:
            if r["status"] == "calculated" and r["metric_id"] in want and r["metric_id"] != "revenue_growth_pct":
                ch = r["display"].get("pct_change") or r["display"].get("points_change") or r["display"].get("absolute_change")
                parts.append(f"<tr><td>{e(want[r['metric_id']])}</td><td>{e(r['previous_period'])} → "
                             f"{e(r['current_period'])}</td><td class=n>{e(r['display']['previous'])}</td><td class=n>"
                             f"{e(r['display']['current'])}</td><td class=n>{e(ch)}</td></tr>")
        parts.append("</table>")
    parts.append(f"<h2>Outcome</h2><p class={'pass' if final['outcome'] == 'completed' else 'fail'}>"
                 f"{e(final['outcome'])}</p>")
    out = ROOT / "build" / "reports" / "prepare-console" / f"{w.job_code}.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(parts), encoding="utf-8")
    return out


def main() -> int:
    print(B + "\n  TIVOR · ANALYSIS · PREPARE PHASE CONSOLE" + RST + DIM + "   (synthetic data; not company figures)" + RST)
    fx = choose_model()
    show_model(fx)
    fx, w = load(fx)
    runs, log = [], []
    try:
        attempt = 0
        while True:
            attempt += 1
            d = run_prepare(w.job_id, 1).to_dict()
            runs.append(d)
            log.append(("run", d))
            show_gate(d, attempt)
            if d["outcome"] == "completed":
                break
            go_on, entry = review(d, w, fx)
            if entry:
                log.append(("review", entry))
            if not go_on or attempt >= 6:
                break
        final = runs[-1]
        if final["outcome"] == "completed":
            show_metrics(final)
            show_comparison(final)
        title("RESULT")
        colour = GRN if final["outcome"] == "completed" else YEL
        print(f"  {colour}{B}{final['outcome'].replace('_', ' ').upper()}{RST}"
              + ("   gate passed · metrics calculated · three years compared · ready for Diagnosis"
                 if final["outcome"] == "completed" else "   the phase stopped at the gate"))
        report = write_html(fx, w, runs, log)
        print(f"\n  Visual report: {report}")
        if ask("Open the visual report in your browser? [Y/n]:", "y").lower() == "y":
            webbrowser.open(report.as_uri())
    finally:
        if ask("Remove the synthetic job from the database? [Y/n]:", "y").lower() == "y":
            with connect() as conn:
                remove_world(conn, w)
            print(DIM + "  Removed." + RST)
    return 0


if __name__ == "__main__":
    sys.exit(main())
