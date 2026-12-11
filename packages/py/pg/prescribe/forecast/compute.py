"""Sub-step 10c-1 compute: service `forecast.compute` (build/04-PIPELINE.md step 10c; 15 §10.2, §5.13).

    from pg.prescribe.forecast.compute import compute
    result = compute(conn, job_id, efm_version)    # every series through both engines; rows written only on agreement

1. Read the admitted locked model of that EFM version (pg.prescribe.inputs: the analysis input gate decides).
2. Shape one input per registry series the model can feed (metric present at the series' grain); G-F3 (clean
   inputs) runs here, the same for both engines. A series the model cannot feed is listed in `not_attempted`.
3. Run engine A (Python Decimal) and engine B (DuckDB SQL) on every input and compare their canonical JSON byte
   for byte (G-F9). One differing byte anywhere is a bug: `EnginesDiffer` is raised before anything is written
   (04 §2.4: stop and escalate, no retry; P10c-1).
4. Write `forecasts` (one row per series and subject) and `forecast_backtests` (one row per candidate method)
   in one transaction, replacing an earlier run of the same version (idempotent).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from pg.core.errors import TivorError
from pg.prescribe.forecast import backtest as bt
from pg.prescribe.forecast import engine_py, engine_sql

MARGIN = {"wholesale": "gross_margin_pct"}       # 15 §4.1: the pack's margin metric; contribution_pct by default


class EnginesDiffer(TivorError):
    """G-F9 failed: the two engines' canonical outputs differ. A bug, never retried (04 §2.4)."""

    def __init__(self, series_id: str, subject_key: str, where: str) -> None:
        super().__init__("server", "INTERNAL", "The two forecast engines did not give identical results.",
                         "Nothing was written. Tell an admin: this is a bug and the job waits for a fix.",
                         retryable=False, details={"gate": "G-F9", "bug": True, "series_id": series_id,
                                                   "subject_key": subject_key, "first_difference": where})


@dataclass
class ComputeResult:
    job_id: str
    efm_version: int
    registry_sha: str
    series: list[dict] = field(default_factory=list)          # {series_id, subject_key, status, method, cant_reason, sha}
    objects: dict[tuple[str, str], dict] = field(default_factory=dict)   # canonical forecast objects (agreed)
    not_attempted: list[dict] = field(default_factory=list)   # {series_id, reason}


def _index(pid: str, grain: str) -> int | None:
    return bt._month_index(pid) if grain == "month" else (bt._quarter_index(pid) if grain == "quarter" else None)


def prepare(model, cfg: bt.Config, *, industry: str | None, clock_period: str | None
            ) -> tuple[list[bt.SeriesInput], list[dict], list[dict]]:
    """(inputs to run, can't-forecast objects from G-F3, not attempted) for one locked model."""
    inputs, cants, skipped = [], [], []
    by_metric: dict[str, list] = {}
    for f in model.figures:
        by_metric.setdefault(f.metric_id, []).append(f)
    made: dict[str, bt.SeriesInput] = {}
    order = sorted(cfg.series, key=lambda s: (s != "fc_revenue_m", s))       # drivers first
    for sid in order:
        entry = cfg.series[sid]
        grain, metric = entry["grain"], str(entry["metric"])
        if metric == "$pack.margin_metric":
            metric = MARGIN.get(industry or "", "contribution_pct")
        if metric.startswith("party_days_to_pay["):
            subjects = sorted({m[len("party_days_to_pay["):-1] for m in by_metric if m.startswith("party_days_to_pay[")})[:5]
            metrics = [(f"party_days_to_pay[{p}]", f"party:{p}") for p in subjects]
        else:
            metrics = [(metric, "")]
        found = False
        for mid, subject in metrics:
            figs = [f for f in by_metric.get(mid, ()) if _index(f.period, grain) is not None]
            if not figs:
                continue
            found = True
            figs.sort(key=lambda f: _index(f.period, grain))
            # the series ends at its last period with a figure: the model also declares the quarters after the files
            # end (not measurable), which are not missing records (found 2026-11-30, 0-10 job run). A gap inside the
            # series still fails G-F3, and the clock-date staleness check (month series) is unchanged.
            # A series with no figure at all is left whole (it fails G-F3 as before).
            last = max((i for i, f in enumerate(figs) if f.value is not None), default=None)
            if last is not None:
                figs = figs[: last + 1]
            periods, values, tags = [f.period for f in figs], [f.value for f in figs], [f.tag for f in figs]
            scale = 6 if figs[0].type == "money" else 10
            failed = bt.input_gate(periods, values, tags, grain, clock_period=clock_period,
                                   freshness=int(cfg.defaults["freshness_months"]))
            stub = bt.SeriesInput(series_id=sid, subject_key=subject, grain=grain, periods=tuple(periods),
                                  values=(), scale=scale, future=(), candidates=(), min_train=(), simplicity=(),
                                  combo=(), benchmark=entry["benchmark"], error_form=entry["error_form"],
                                  horizon=0, max_mae=None, clip=None, balance=False)
            if failed is not None:
                reason, params = failed
                cants.append(bt.cant(stub, reason, {k: (", ".join(v) if isinstance(v, list) else v)
                                                    for k, v in params.items()}) | {
                    "gates": [{"gate": "G-F3", "result": "fail"}]})
                continue
            driver = made.get(entry["driver"]) if entry.get("driver") else None
            try:
                inp = bt.series_input(sid, periods, values, scale, cfg, subject_key=subject, driver=driver)
            except bt.InputRefused as exc:
                skipped.append({"series_id": sid, "subject_key": subject, "reason": str(exc)})
                continue
            if not inp.candidates:
                skipped.append({"series_id": sid, "subject_key": subject,
                                "reason": "no candidate method can run on these records (needs records by category)"})
                continue
            made[sid] = inp
            inputs.append(inp)
        if not found:
            skipped.append({"series_id": sid, "subject_key": "",
                            "reason": f"the locked model has no {metric} figures by {grain}"})
    return inputs, cants, skipped


def compute(conn, job_id: str, efm_version: int, *, cfg: bt.Config | None = None) -> ComputeResult:
    from pg.audit import append
    from pg.prescribe.inputs import read_inputs

    cfg = cfg or bt.load_config()
    got = read_inputs(conn, job_id, efm_version)
    job = conn.execute("""SELECT j.client_id::text, c.dashboard_pack, j.clock_started_at FROM jobs j
                          JOIN clients c ON c.id = j.client_id WHERE j.id = %s""", (job_id,)).fetchone()
    client_id, industry, clock = job
    clock_period = f"M{clock.year:04d}-{clock.month:02d}" if clock is not None else None
    inputs, cants, skipped = prepare(got.model, cfg, industry=industry, clock_period=clock_period)

    result = ComputeResult(job_id=job_id, efm_version=efm_version, registry_sha=cfg.sha, not_attempted=skipped)
    agreed: list[tuple[dict, str]] = []
    for inp in inputs:                                    # G-F9 on every series before anything is written
        a, b = engine_py.run(inp, cfg), engine_sql.run(inp, cfg)
        ba, bb = bt.canonical_bytes(a), bt.canonical_bytes(b)
        if ba != bb:
            raise EnginesDiffer(inp.series_id, inp.subject_key, bt.first_difference(a, b))
        agreed.append((a, hashlib.sha256(ba).hexdigest()))
    for c in cants:
        agreed.append((c, hashlib.sha256(bt.canonical_bytes(c)).hexdigest()))

    with conn.transaction():
        conn.execute("DELETE FROM forecasts WHERE job_id = %s AND efm_version = %s", (job_id, efm_version))
        for obj, sha in agreed:
            _write(conn, job_id, client_id, efm_version, cfg.sha, obj, sha)
            key = (obj["series_id"], obj["subject_key"])
            result.objects[key] = obj
            result.series.append({"series_id": obj["series_id"], "subject_key": obj["subject_key"],
                                  "status": obj["status"], "method": obj["method"],
                                  "cant_reason": obj["cant_reason"], "sha": sha})
        append(conn, actor_kind="code", channel="code", action="forecast.compute", outcome="ok", job_id=job_id,
               client_id=client_id, output_sha256=hashlib.sha256("".join(s for _, s in agreed).encode()).digest(),
               reason=f"{len(agreed)} series, engines byte-equal (G-F9), {len(skipped)} not attempted")
    return result


def _j(v: Any) -> str | None:
    return None if v is None else json.dumps(v, sort_keys=True)


def _write(conn, job_id: str, client_id: str, efm_version: int, registry_sha: str, o: dict, sha: str) -> None:
    t = o.get("track") or {}
    to = o.get("test_origins") or {}
    num = lambda v: v                                    # noqa: E731  (decimal strings, cast by Postgres)
    fid = conn.execute(
        """INSERT INTO forecasts (job_id, client_id, efm_version, registry_sha, series_id, subject_key, grain, status,
                                  method, params, basis_from, basis_to, horizon, points_enc, track_h1_held,
                                  track_h1_tested, track_far_held, track_far_tested, track_by_h, typical_miss, mase,
                                  miss_share, bias, interval_score, nested_methods, test_origin_from, test_origin_to,
                                  test_origins, change_at, cant_reason, fix_needed_enc, engine_a_sha, engine_b_sha)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb,
                   %s::numeric, %s::numeric, %s::numeric, %s::numeric, %s::numeric, %s::jsonb, %s, %s, %s, %s, %s,
                   %s, %s, %s)
           RETURNING id""",
        (job_id, client_id, efm_version, registry_sha, o["series_id"].replace("[*]", ""), o["subject_key"],
         o["grain"], o["status"], o["method"], _j(o["params"]), o["basis_from"] or "", o["basis_to"] or "",
         int(o["horizon"]), json.dumps(o["points"], sort_keys=True).encode() if o["status"] == "forecast" else None,
         t.get("h1_held"), t.get("h1_tested"), t.get("far_held"), t.get("far_tested"), _j(t.get("by_h")),
         num(t.get("typical_miss")), num(t.get("mase")), num(t.get("miss_share")), num(t.get("bias")),
         num(t.get("interval_score")), _j(o["nested_methods"]), to.get("from"), to.get("to"), to.get("count"),
         o["change_at"], o["cant_reason"],
         json.dumps({"text": o["fix_needed"], "params": o["fix_params"]}, sort_keys=True).encode()
         if o["status"] == "cant_forecast" else None, sha, sha)).fetchone()[0]
    for m, b in sorted(o["backtests"].items()):
        conn.execute(
            """INSERT INTO forecast_backtests (forecast_id, client_id, method, eligible, chosen, origins, mase,
                                               miss_share, typical_miss, interval_score, in_band, held_by_h,
                                               detail_enc, replays_enc)
               VALUES (%s, %s, %s, %s, %s, %s, %s::numeric, %s::numeric, %s::numeric, %s::numeric, %s, %s::jsonb,
                       %s, %s)""",
            (fid, client_id, m, b["eligible"], b["chosen"] and o["status"] == "forecast", int(b["origins"]),
             b["mase"], b["miss_share"], b["typical_miss"], b["interval_score"], b["in_band"], _j(b["held_by_h"]),
             json.dumps(b["detail"], sort_keys=True).encode(),
             json.dumps(o["replays"], sort_keys=True).encode() if b["chosen"] and o.get("replays") else None))
